import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient


class LingxiAuthAndDialogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp_dir = tempfile.TemporaryDirectory()
        os.environ["LINGXI_DATA_KEY"] = "unit-test-data-key"
        os.environ["LINGXI_JWT_SECRET"] = "unit-test-jwt-secret-0123456789abcdef"
        os.environ["LINGXI_DB_PATH"] = str(Path(cls.temp_dir.name) / "lingxi-test.db")
        import lingxi_backend.ai as ai_module
        import lingxi_backend.shared as shared_module
        import lingxi_backend.vision as vision_module
        import main

        cls.ai = importlib.reload(ai_module)
        cls.shared = importlib.reload(shared_module)
        cls.vision = importlib.reload(vision_module)
        cls.main = importlib.reload(main)
        cls.client = TestClient(cls.main.app)

    @classmethod
    def tearDownClass(cls):
        try:
            cls.temp_dir.cleanup()
        except PermissionError:
            pass

    def unique_phone(self, suffix: int) -> str:
        return f"1380013{suffix:04d}"

    def request_code(self, phone: str, purpose: str = "register") -> str:
        resp = self.client.post("/api/auth/request-code", data={"phone": phone, "purpose": purpose})
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["dev_code"]

    def register_user(self, suffix: int = 1) -> tuple[str, dict]:
        phone = self.unique_phone(suffix)
        code = self.request_code(phone, "register")
        resp = self.client.post(
            "/api/auth/register",
            data={
                "name": "张三",
                "nickname": "小张",
                "age": "28",
                "visual_impairment_type": "低视力",
                "visual_impairment_custom": "",
                "gender": "男",
                "phone": phone,
                "sms_code": code,
                "password": "Abcd1234",
                "id_card": "",
                "email": "zs@example.com",
            },
        )
        self.assertEqual(resp.status_code, 201, resp.text)
        data = resp.json()
        return phone, data

    def test_register_login_logout_and_status(self):
        phone, data = self.register_user(11)
        token = data["token"]
        status = self.client.get("/api/auth/status", params={"auth_token": token})
        self.assertEqual(status.status_code, 200)
        self.assertTrue(status.json()["authenticated"])
        self.assertEqual(status.json()["role"], "user")

        login = self.client.post("/api/auth/login", data={"phone": phone, "password": "Abcd1234"})
        self.assertEqual(login.status_code, 200, login.text)

        logout = self.client.post("/api/auth/logout", data={"auth_token": login.json()["token"]})
        self.assertEqual(logout.status_code, 200)
        status2 = self.client.get("/api/auth/status", params={"auth_token": login.json()["token"]})
        self.assertFalse(status2.json()["authenticated"])

    def test_duplicate_register_is_rejected(self):
        phone, _ = self.register_user(12)
        again = self.client.post("/api/auth/request-code", data={"phone": phone, "purpose": "register"})
        self.assertEqual(again.status_code, 400)

    def test_wrong_password_is_rejected(self):
        phone, _ = self.register_user(14)
        wrong = self.client.post("/api/auth/login", data={"phone": phone, "password": "Wrong1234"})
        self.assertEqual(wrong.status_code, 401)
        correct = self.client.post("/api/auth/login", data={"phone": phone, "password": "Abcd1234"})
        self.assertEqual(correct.status_code, 200)

    def test_password_reset_invalidates_old_token(self):
        phone, data = self.register_user(15)
        old_token = data["token"]
        code = self.request_code(phone, "reset")
        reset = self.client.post(
            "/api/auth/password/reset",
            data={"phone": phone, "sms_code": code, "new_password": "Xyz12345"},
        )
        self.assertEqual(reset.status_code, 200, reset.text)
        old_status = self.client.get("/api/auth/status", params={"auth_token": old_token})
        self.assertFalse(old_status.json()["authenticated"])
        new_login = self.client.post("/api/auth/login", data={"phone": phone, "password": "Xyz12345"})
        self.assertEqual(new_login.status_code, 200)

    def test_guest_cannot_access_privacy_export(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_case"}).json()
        denied = self.client.get("/api/privacy/export", params={"auth_token": guest["token"]})
        self.assertEqual(denied.status_code, 403)

    def test_profile_update_persists_to_database(self):
        phone, data = self.register_user(16)
        token = data["token"]
        update = self.client.post(
            "/api/profile",
            data={
                "auth_token": token,
                "nickname": "新昵称",
                "email": "new@example.com",
                "phone": phone,
                "avatar_url": "https://cdn.example.com/avatar.png",
            },
        )
        self.assertEqual(update.status_code, 200, update.text)
        login = self.client.post("/api/auth/login", data={"phone": phone, "password": "Abcd1234"})
        self.assertEqual(login.status_code, 200)
        profile = self.client.get("/api/profile", params={"auth_token": login.json()["token"]})
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.json()["profile"]["nickname"], "新昵称")

    def test_tts_clean_filters_emotion_tokens_and_ellipsis(self):
        cleaned = self.shared._tts_clean("好的[微笑]……我来帮你看看……然后再继续。[捂脸]")
        self.assertNotIn("[微笑]", cleaned)
        self.assertNotIn("[捂脸]", cleaned)
        self.assertNotIn("点点点", cleaned)
        self.assertIn("稍等", cleaned)

    def test_dialogue_postprocess_batch_samples(self):
        samples = []
        for i in range(50):
            samples.append(f"好的[微笑]……我先看看第{i + 1}个情况，然后再告诉你结果。")
        for sample in samples:
            polished = self.shared._postprocess_ai_reply(sample, {})
            self.assertTrue(polished.endswith("。"))
            self.assertNotIn("[微笑]", polished)
            self.assertIn("稍等", polished)

    def test_postprocess_prefers_pure_chinese_reply(self):
        polished = self.shared._postprocess_ai_reply("OK，我会调用GPS和Web API继续navigation。", {})
        self.assertIn("好的", polished)
        self.assertIn("定位", polished)
        self.assertIn("网络", polished)
        self.assertIn("接口", polished)
        self.assertNotIn("GPS", polished)
        self.assertNotIn("API", polished)
        self.assertNotIn("navigation", polished)

    def test_vision_class_label_is_normalized_to_chinese(self):
        self.assertEqual(self.vision._to_cn_label("person"), "人")
        self.assertEqual(self.vision._to_cn_label("traffic light"), "红绿灯")
        self.assertEqual(self.vision._to_cn_label("class_7"), "障碍物")

    def test_vision_direction_guidance_can_suggest_turn_adjustment(self):
        level, alert = self.vision._guidance_from_direction({"direction": "left_bias", "confidence": 0.9})
        self.assertEqual(level, "caution")
        self.assertIn("向右调整", alert)

    def test_fresh_search_query_adds_current_year(self):
        query = self.shared._freshen_search_query("最新 iPhone 型号")
        self.assertIn(str(self.shared.datetime.now().year), query)

    def test_dedupe_and_rank_sources_prefers_latest_unique(self):
        sources = [
            {"title": "新闻 A", "snippet": "旧内容", "url": "https://a.com?a=1&utm_source=x", "_ts": 10},
            {"title": "新闻 A", "snippet": "新内容", "url": "https://a.com?a=1", "_ts": 20},
            {"title": "新闻 B", "snippet": "其他内容", "url": "https://b.com", "_ts": 15},
        ]
        ranked = self.shared._dedupe_and_rank_sources(sources, 5)
        self.assertEqual(len(ranked), 2)
        self.assertEqual(ranked[0]["title"], "新闻 A")
        self.assertEqual(ranked[1]["title"], "新闻 B")

    def test_normalize_tavily_results_uses_published_date_and_dedupes(self):
        payload = {
            "results": [
                {
                    "title": "最新新闻 A",
                    "url": "https://example.com/a?utm_source=test",
                    "content": "较新的内容",
                    "published_date": "2026-04-18T10:00:00Z",
                    "score": 0.9,
                },
                {
                    "title": "最新新闻 A",
                    "url": "https://example.com/a",
                    "content": "重复内容",
                    "published_date": "2026-04-18T09:00:00Z",
                    "score": 0.8,
                },
                {
                    "title": "新闻 B",
                    "url": "https://example.com/b",
                    "content": "其他内容",
                    "published_date": "2026-04-17T09:00:00Z",
                    "score": 0.7,
                },
            ]
        }
        out = self.shared._normalize_tavily_results(payload, 5)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["title"], "最新新闻 A")
        self.assertEqual(out[1]["title"], "新闻 B")

    def test_health_reports_local_dual_brain_status(self):
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["vision_model"], "local_yolo_dual_brain")
        self.assertIn("vision_status", data)
        self.assertIn("supported_tasks", data["vision_status"])

    def test_frontend_routes_disable_cache(self):
        resp = self.client.get("/")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.headers.get("Cache-Control"), "no-store, no-cache, must-revalidate, max-age=0")
        self.assertEqual(resp.headers.get("Pragma"), "no-cache")

    def test_static_assets_disable_cache(self):
        resp = self.client.get("/static/app.css")
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.headers.get("Cache-Control"), "no-store, no-cache, must-revalidate, max-age=0")

    def test_speech_transcribe_endpoint_returns_text(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_speech_transcribe_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "_transcribe_audio_bytes", return_value="带我去厕所"):
            resp = self.client.post(
                "/api/speech/transcribe",
                data={"auth_token": token, "lang": "zh-CN"},
                files={"audio": ("speech.webm", b"fake-audio", "audio/webm")},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["text"], "带我去厕所")

    def test_eye_endpoint_normalizes_legacy_task_to_local_general(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_eye_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        fake_result = {
            "vision": "前方正前方有路障。",
            "need_retake": False,
            "retake_instruction": "",
            "hazard_level": "",
            "alert": "",
            "detections": [{"class": "barrier"}],
            "direction": {"direction": "center", "confidence": 0.9},
        }
        analyze_mock = AsyncMock(return_value=fake_result)
        with patch.object(self.ai, "analyze_frame_async", analyze_mock):
            resp = self.client.post(
                "/api/eye",
                data={"auth_token": token, "session_id": "s-eye", "task": "face"},
                files={"image": ("frame.jpg", b"fake-image", "image/jpeg")},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        analyze_mock.assert_awaited_once()
        self.assertEqual(analyze_mock.await_args.kwargs["task"], "general")
        data = resp.json()
        self.assertEqual(data["vision"], fake_result["vision"])
        self.assertEqual(data["detections"][0]["class"], "barrier")

    def test_brain_records_user_turn_without_prior_ear_request(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_brain_turn_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "text_llm_call_async", AsyncMock(return_value="你好")):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-brain-direct", "transcript": "测试直接发给大脑"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        session = self.shared._get_session("s-brain-direct")
        messages = session.get("messages") if isinstance(session, dict) else []
        self.assertTrue(any(item.get("role") == "user" and item.get("content") == "测试直接发给大脑" for item in messages))

    def test_brain_can_start_visual_navigation_mode(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_visual_nav_start"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        resp = self.client.post(
            "/api/brain",
            data={"auth_token": token, "session_id": "s-visual-nav", "transcript": "开启视觉导航模式"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "start_visual_navigation")
        self.assertTrue(data["route"]["vision_mode"])
        self.assertEqual(data["route"]["mode_kind"], "visual")
        self.assertIn("自动提醒", data["text"])

    def test_brain_can_stop_visual_navigation_mode(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_visual_nav_stop"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        resp = self.client.post(
            "/api/brain",
            data={"auth_token": token, "session_id": "s-visual-nav-stop", "transcript": "关闭视觉导航模式"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "stop_navigation")
        self.assertIn("已停止", data["text"])

    def test_brain_builtin_time_query_does_not_depend_on_llm(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_builtin_time_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "text_llm_call_async", AsyncMock(side_effect=AssertionError("不应调用大模型"))):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-builtin-time", "transcript": "现在几点了"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertIn("现在是", data["text"])

    def test_brain_builtin_weather_query_supports_city_name(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_builtin_weather_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "text_llm_call_async", AsyncMock(side_effect=AssertionError("不应调用大模型"))), patch.object(
            self.ai.navmod,
            "geocode_address",
            return_value={"name": "北京市", "location": {"lat": 39.9042, "lon": 116.4074}},
        ), patch.object(self.ai, "fetch_current_weather", return_value="22℃，晴，风速8公里/小时"):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-builtin-weather", "transcript": "北京天气怎么样"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertIn("北京市", data["text"])
        self.assertIn("22℃", data["text"])

    def test_brain_builtin_news_query_does_not_depend_on_llm(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_builtin_news_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "text_llm_call_async", AsyncMock(side_effect=AssertionError("不应调用大模型"))), patch.object(
            self.ai,
            "_get_tavily_api_key",
            return_value="mock-tavily-key",
        ), patch.object(
            self.ai,
            "fetch_recent_web_sources",
            return_value=[{"title": "要闻甲", "snippet": "要闻甲摘要", "url": "https://example.com/a"}],
        ), patch.object(
            self.ai,
            "refine_web_answer",
            AsyncMock(return_value="我刚整理了几条最新要闻，其中要闻甲最值得关注。"),
        ):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-builtin-news", "transcript": "今天有什么热点"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertIn("要闻甲", data["text"])
        self.assertIn("要闻甲", data["text"])

    def test_brain_recent_hot_topics_is_not_misclassified_as_navigation(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_recent_hot_topics_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "text_llm_call_async", AsyncMock(side_effect=AssertionError("不应调用大模型"))), patch.object(
            self.ai,
            "_get_tavily_api_key",
            return_value="mock-tavily-key",
        ), patch.object(
            self.ai,
            "fetch_recent_web_sources",
            return_value=[{"title": "热点甲", "snippet": "热点甲摘要", "url": "https://example.com/hot"}],
        ), patch.object(
            self.ai,
            "refine_web_answer",
            AsyncMock(return_value="我刚查到的热点里，热点甲讨论度最高。"),
        ):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-recent-hot-topics", "transcript": "最近有什么热点"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertIn("热点甲", data["text"])
        self.assertNotIn("你现在在哪里", data["text"])

    def test_brain_product_release_question_uses_web_search_chain(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_product_release_web_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai, "text_llm_call_async", AsyncMock(side_effect=AssertionError("不应调用大模型"))), patch.object(
            self.ai,
            "_get_tavily_api_key",
            return_value="mock-tavily-key",
        ), patch.object(
            self.ai,
            "fetch_recent_web_sources",
            return_value=[{"title": "华为手机发布进展", "snippet": "最新发布信息", "url": "https://example.com/huawei"}],
        ), patch.object(
            self.ai,
            "refine_web_answer",
            AsyncMock(return_value="我刚联网查到，华为目前已经发布到新的这一代机型。"),
        ):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-product-release-web", "transcript": "华为发布到了第几代"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertTrue(data.get("web_used"))
        self.assertIn("联网", data["text"])

    def test_brain_navigation_combines_route_and_obstacle_monitoring(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_route_nav_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        fake_route = {
            "summary": "已为你规划到医院的步行路线。",
            "destination": "人民医院",
            "mode_text": "步行",
            "steps": ["向前直行"],
        }
        with patch.object(self.ai, "_get_amap_api_key", return_value="mock-amap-key"), patch.object(
            self.ai, "amap_plan_route", return_value=fake_route
        ):
            resp = self.client.post(
                "/api/brain",
                data={
                    "auth_token": token,
                    "session_id": "s-route-nav",
                    "transcript": "带我去最近的医院",
                    "lat": "31.2304",
                    "lon": "121.4737",
                },
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "navigation")
        self.assertTrue(data["route"]["vision_mode"])
        self.assertTrue(data["route"]["integrated_navigation"])
        self.assertEqual(data["route"]["mode_kind"], "route")
        self.assertIn("避障提醒", data["text"])

    def test_brain_navigation_can_resume_after_origin_prompt(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_route_resume_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        first = self.client.post(
            "/api/brain",
            data={"auth_token": token, "session_id": "s-route-resume", "transcript": "带我去人民医院"},
        )
        self.assertEqual(first.status_code, 200, first.text)
        first_data = first.json()
        self.assertIn("你现在在哪里", first_data["text"])
        fake_payload = {"action": "speak", "text": "已开始步行导航。", "nav": {"status": "navigating", "active": True}}
        with patch.object(
            self.ai.navmod,
            "_resolve_origin",
            return_value={"lat": 31.23, "lon": 121.47, "name": "复旦大学附属医院门口", "city": "上海", "source": "voice"},
        ), patch.object(
            self.ai.navmod,
            "_resolve_destination",
            return_value={"lat": 31.231, "lon": 121.475, "name": "人民医院", "address": "人民医院", "city": "上海", "source": "geocode", "query": "人民医院"},
        ), patch.object(self.ai.navmod, "_start_route_navigation", return_value=fake_payload):
            second = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-route-resume", "transcript": "我在复旦大学附属医院门口"},
            )
        self.assertEqual(second.status_code, 200, second.text)
        second_data = second.json()
        self.assertEqual(second_data["nav"]["status"], "navigating")
        self.assertIn("已开始步行导航", second_data["text"])

    def test_brain_can_start_indoor_exploration_mode(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_indoor_explore_start"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        resp = self.client.post(
            "/api/brain",
            data={"auth_token": token, "session_id": "s-indoor-explore", "transcript": "开启导航模块，带我去厕所"},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertEqual(data["nav"]["mode"], "explore")
        self.assertEqual(data["nav"]["status"], "exploring")
        self.assertEqual(data["nav"]["explore"]["goal_type"], "厕所")
        self.assertIn("主动探索模式", data["text"])

    def test_navigation_explore_endpoint_updates_candidate_state(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_indoor_explore_tick"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        fake_observation = {
            "vision": "左前方的导视牌上写着卫生间。",
            "need_retake": False,
            "retake_instruction": "",
            "hazard_level": "",
            "alert": "",
            "detections": [{"class": "门"}],
            "direction": {"direction": "left_bias", "confidence": 0.9},
            "goal_candidates": [{"goal_type": "厕所", "label": "卫生间", "direction": "左前方", "confidence": 0.95}],
            "risk_tags": [],
        }
        analyze_mock = AsyncMock(return_value=fake_observation)
        with patch.object(self.ai.perceptionmod, "analyze_exploration_image", analyze_mock):
            resp = self.client.post(
                "/api/navigation/explore",
                data={"auth_token": token, "session_id": "s-indoor-explore-tick", "query": "开启导航模块，带我去厕所"},
                files={"image": ("frame.jpg", b"fake-image", "image/jpeg")},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["nav"]["mode"], "explore")
        self.assertEqual(data["nav"]["status"], "candidate_found")
        self.assertEqual(data["nav"]["explore"]["goal_type"], "厕所")
        self.assertEqual(data["nav"]["state_machine"]["current_state"], "near_target_confirm")
        self.assertIn("world_state", data["nav"])
        self.assertIn("action_plan", data["nav"])
        self.assertEqual(data["observation"]["scene_type"], "wayfinding_sign")
        self.assertTrue(data["observation"]["candidates"])
        self.assertIn("左前方", data["text"])
        self.assertEqual(data["observation"]["goal_candidates"][0]["goal_type"], "厕所")

    def test_navigation_explore_endpoint_requires_active_goal(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_indoor_explore_missing"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        resp = self.client.post(
            "/api/navigation/explore",
            data={"auth_token": token, "session_id": "s-indoor-explore-missing"},
            files={"image": ("frame.jpg", b"fake-image", "image/jpeg")},
        )
        self.assertEqual(resp.status_code, 409, resp.text)

    def test_navigation_module_returns_route_preview_points(self):
        import lingxi_backend.navigation as navmod

        session = {}
        state = {}
        origin = {"lat": 31.23, "lon": 121.47, "name": "起点", "city": "上海"}
        destination = {"lat": 31.231, "lon": 121.475, "name": "人民医院", "address": "人民医院", "city": "上海"}
        fake_route = {
            "distance_m": 820.0,
            "duration_s": 720.0,
            "origin": {"lat": 31.23, "lon": 121.47},
            "destination": {"lat": 31.231, "lon": 121.475},
            "steps": [
                {"instruction": "向东北步行一百米", "polyline": "121.4700,31.2300;121.4720,31.2304"},
                {"instruction": "右转继续前进", "polyline": "121.4720,31.2304;121.4750,31.2310"},
            ],
        }
        with patch.object(navmod, "walking_route", return_value=fake_route):
            payload = navmod._start_route_navigation(session, state, origin, destination, key="mock")
        self.assertEqual(payload["nav"]["status"], "navigating")
        self.assertGreaterEqual(len(payload["nav"]["route_points"]), 2)
        self.assertEqual(payload["nav"]["current_instruction"], "向东北步行一百米")
        self.assertEqual(payload["nav"]["turn_hint"], "straight")

    def test_navigation_waiting_destination_accepts_plain_place_name(self):
        import lingxi_backend.navigation as navmod

        session = {"navigation": {"active": True, "stage": "awaiting_destination", "mode": "route"}}
        destination = {"lat": 31.231, "lon": 121.475, "name": "人民医院", "address": "人民医院", "city": "上海"}
        origin = {"lat": 31.23, "lon": 121.47, "name": "当前位置", "city": "上海"}
        fake_payload = {"action": "speak", "text": "已开始步行导航。", "nav": {"status": "navigating", "active": True}}
        with patch.object(navmod, "_resolve_destination", return_value=destination), patch.object(
            navmod, "_resolve_origin", return_value=origin
        ), patch.object(navmod, "_start_route_navigation", return_value=fake_payload) as start_mock:
            payload = navmod.handle_navigation(session, "人民医院", lat="31.23", lon="121.47", key="mock")
        self.assertEqual(payload["nav"]["status"], "navigating")
        start_mock.assert_called_once()

    def test_navigation_normalizes_spoken_destination_phrase(self):
        import lingxi_backend.navigation as navmod

        self.assertEqual(navmod._normalize_destination_query("我要去人民医院啊"), "人民医院")

    def test_navigation_route_failure_keeps_waiting_for_destination(self):
        import lingxi_backend.navigation as navmod

        session = {}
        state = {}
        origin = {"lat": 31.23, "lon": 121.47, "name": "起点", "city": "上海"}
        destination = {"lat": 31.231, "lon": 121.475, "name": "人民医院", "address": "人民医院", "city": "上海"}
        with patch.object(navmod, "walking_route", return_value=None):
            payload = navmod._start_route_navigation(session, state, origin, destination, key="mock")
        self.assertEqual(payload["nav"]["status"], "awaiting_destination")
        self.assertTrue(payload["nav"]["active"])

    def test_navigation_repeat_phrase_like_shuohuaya_returns_current_step(self):
        import lingxi_backend.navigation as navmod

        session = {
            "navigation": {
                "active": True,
                "stage": "navigating",
                "mode": "route",
                "step_index": 0,
                "route": {"steps": [{"instruction": "向前直行二百米"}]},
            }
        }
        payload = navmod.handle_navigation(session, "说话呀", lat="31.23", lon="121.47", key="mock")
        self.assertIsNotNone(payload)
        self.assertEqual(payload["nav"]["status"], "navigating")
        self.assertIn("向前直行二百米", payload["text"])

    def test_navigation_explicit_explore_mode_enters_awaiting_goal(self):
        import lingxi_backend.navigation as navmod

        session = {}
        payload = navmod.handle_navigation(session, "开启自主探索模式", key="mock")
        self.assertIsNotNone(payload)
        self.assertEqual(payload["nav"]["status"], "awaiting_goal")
        self.assertEqual(payload["nav"]["mode"], "explore")
        self.assertIn("请直接说出你要找的目标", payload["text"])

    def test_navigation_explicit_explore_mode_with_goal_starts_exploration(self):
        import lingxi_backend.navigation as navmod

        session = {
            "navigation": {
                "active": True,
                "stage": "awaiting_destination",
                "mode": "route",
                "destination_query": "人民医院",
                "origin_query": "图书馆",
                "origin": {"name": "图书馆"},
                "destination": {"name": "人民医院"},
                "route": {"steps": [{"instruction": "向前直行"}]},
            }
        }
        payload = navmod.handle_navigation(session, "开启自主探索模式，帮我找厕所", key="mock")
        self.assertIsNotNone(payload)
        self.assertEqual(payload["nav"]["mode"], "explore")
        self.assertIn(payload["nav"]["status"], ("exploring", "goal_confirmed", "action_requested"))
        self.assertIn("厕所", payload["text"])
        state = session["navigation"]
        self.assertEqual(state["mode"], "explore")
        self.assertEqual(state["destination_query"], "")
        self.assertEqual(state["origin_query"], "")
        self.assertEqual(state["route"], {})

    def test_navigation_stop_works_while_waiting_destination(self):
        import lingxi_backend.navigation as navmod

        session = {"navigation": {"active": True, "stage": "awaiting_destination", "mode": "route"}}
        payload = navmod.handle_navigation(session, "结束导航", key="mock")
        self.assertIsNotNone(payload)
        self.assertEqual(payload["nav"]["status"], "stopped")
        self.assertFalse(payload["nav"]["active"])

    def test_navigation_stop_works_for_explicit_explore_stop_phrase(self):
        import lingxi_backend.navigation as navmod

        session = {"navigation": {"active": True, "stage": "awaiting_explore_goal", "mode": "explore"}}
        payload = navmod.handle_navigation(session, "退出探索模式", key="mock")
        self.assertIsNotNone(payload)
        self.assertEqual(payload["nav"]["status"], "stopped")
        self.assertFalse(payload["nav"]["active"])

    def test_brain_navigation_exception_degrades_instead_of_500(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_nav_exception_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        with patch.object(self.ai.navmod, "handle_navigation", side_effect=RuntimeError("boom")):
            resp = self.client.post(
                "/api/brain",
                data={"auth_token": token, "session_id": "s-nav-exception", "transcript": "后来我该怎么走"},
            )
        self.assertEqual(resp.status_code, 200, resp.text)
        data = resp.json()
        self.assertEqual(data["action"], "speak")
        self.assertIn("导航状态", data["text"])

    def test_navigation_submit_goal_and_request_action_endpoints(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_submit_goal_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        submit = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-submit-goal", "goal_type": "厕所"},
        )
        self.assertEqual(submit.status_code, 200, submit.text)
        submit_data = submit.json()
        self.assertEqual(submit_data["nav"]["mode"], "explore")
        self.assertEqual(submit_data["nav"]["goal"]["type"], "toilet")
        action = self.client.post(
            "/api/navigation/request_action",
            data={"auth_token": token, "session_id": "s-submit-goal"},
        )
        self.assertEqual(action.status_code, 200, action.text)
        action_data = action.json()
        self.assertEqual(action_data["nav"]["status"], "action_requested")
        self.assertIn("speech_text", action_data["nav"]["action_plan"])
        self.assertIn("action_id", action_data["nav"]["action_plan"])
        self.assertIn("feedback", action_data["nav"]["action_plan"])

    def test_navigation_report_action_result_endpoint_supports_replan(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_action_result_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-action-result", "goal_type": "出口"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        result = self.client.post(
            "/api/navigation/report_action_result",
            data={
                "auth_token": token,
                "session_id": "s-action-result",
                "result_json": "{\"success\": false, \"note\": \"前方被施工围挡阻断\"}",
            },
        )
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        self.assertEqual(data["nav"]["status"], "action_result")
        self.assertEqual(data["nav"]["state_machine"]["current_state"], "replan")
        self.assertEqual(data["nav"]["outcome"]["status"], "replan")

    def test_navigation_report_action_result_supports_confirmed_target(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_action_confirm_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-action-confirm", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        report = self.client.post(
            "/api/navigation/report_observation",
            data={
                "auth_token": token,
                "session_id": "s-action-confirm",
                "observation_json": "{\"vision\":\"左前方看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.9}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
            },
        )
        self.assertEqual(report.status_code, 200, report.text)
        result = self.client.post(
            "/api/navigation/report_action_result",
            data={
                "auth_token": token,
                "session_id": "s-action-confirm",
                "result_json": "{\"execution_status\":\"confirmed\",\"source\":\"user_confirmation\",\"command\":\"approach_target\",\"action_type\":\"move\",\"user_confirmed\":true,\"target_confirmed\":true,\"success\":true,\"note\":\"用户已确认目标位置。\"}",
            },
        )
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        self.assertEqual(data["nav"]["status"], "completed")
        self.assertEqual(data["nav"]["state_machine"]["current_state"], "complete")
        self.assertTrue(data["nav"]["world_state"]["target_confirmed"])

    def test_navigation_report_action_result_supports_spoken_feedback(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_action_spoken_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-action-spoken", "goal_type": "服务台"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        result = self.client.post(
            "/api/navigation/report_action_result",
            data={
                "auth_token": token,
                "session_id": "s-action-spoken",
                "result_json": "{\"execution_status\":\"spoken\",\"source\":\"frontend_prompt\",\"command\":\"turn_left\",\"action_type\":\"observe\",\"success\":true,\"note\":\"前端已播报左转动作。\"}",
            },
        )
        self.assertEqual(result.status_code, 200, result.text)
        data = result.json()
        self.assertEqual(data["nav"]["status"], "action_result")
        self.assertEqual(data["nav"]["outcome"]["status"], "awaiting_execution")
        self.assertEqual(data["nav"]["world_state"]["last_action_status"], "spoken")
        self.assertTrue(data["nav"]["world_state"]["last_receipt_matched"])

    def test_policy_service_assesses_risk_and_confidence(self):
        import lingxi_backend.policy as policymod

        safety = policymod.assess_observation_safety(
            {"risk": ["stairs"], "scene_type": "risk_avoidance"},
            {"hazard_level": "danger"},
        )
        self.assertTrue(safety["should_stop"])
        self.assertEqual(policymod.decide_failure_state(3), "replan")
        self.assertEqual(policymod.decide_failure_state(5), "escalate")
        self.assertEqual(policymod.decide_candidate_state(0.8, 1, "wayfinding_sign", "mid"), "near_target_confirm")
        self.assertEqual(policymod.decide_candidate_state(0.92, 2, "near_target_confirmation", "near"), "complete")
        reviewed = policymod.review_agent_decision(
            default_decision={
                "phase": "inspect_candidate",
                "action": {"action_type": "observe", "command": "inspect_candidate", "speech_text": "请继续观察。", "params": {}},
            },
            candidate_decision={
                "phase": "complete",
                "action": {"action_type": "interaction", "command": "stop_navigation", "speech_text": "已经到了。", "params": {}},
            },
            confidence=0.8,
            fail_count=0,
            risk_level="",
            candidate_direction="左前方",
            observation={"scene_type": "wayfinding_sign"},
        )
        self.assertEqual(reviewed["phase"], "inspect_candidate")
        self.assertEqual(reviewed["action"]["command"], "inspect_candidate")
        self.assertTrue(reviewed["policy_review"]["used_default_phase"])

    def test_navigation_report_observation_accepts_structured_json_without_image(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_report_observation_json"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-report-observation-json", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        report = self.client.post(
            "/api/navigation/report_observation",
            data={
                "auth_token": token,
                "session_id": "s-report-observation-json",
                "observation_json": "{\"vision\":\"左前方看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.88}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
            },
        )
        self.assertEqual(report.status_code, 200, report.text)
        data = report.json()
        self.assertEqual(data["nav"]["mode"], "explore")
        self.assertEqual(data["observation"]["scene_type"], "wayfinding_sign")
        self.assertIn("short_term_memory", data["nav"])
        self.assertTrue(data["nav"]["short_term_memory"]["recent_events"])
        self.assertIn("observation_trend", data["nav"]["short_term_memory"])
        self.assertIn("action_history", data["nav"]["short_term_memory"])
        self.assertIn("receipt_history", data["nav"]["short_term_memory"])
        self.assertIn("failure_pattern", data["nav"]["short_term_memory"])
        self.assertIn("confidence_trend", data["nav"]["short_term_memory"]["observation_trend"])
        self.assertIn("direction_strategy_hint", data["nav"]["short_term_memory"]["observation_trend"])
        self.assertIn("direction_comparison_summary", data["nav"]["short_term_memory"]["observation_trend"])
        self.assertIn("competition_strength", data["nav"]["short_term_memory"]["observation_trend"])
        self.assertIn("recent_failure_types", data["nav"]["short_term_memory"]["failure_pattern"])
        self.assertIn("recovery_suggestion", data["nav"]["short_term_memory"]["failure_pattern"])

    def test_task_perception_and_world_state_services(self):
        import lingxi_backend.perception_service as perceptionmod
        import lingxi_backend.task_service as taskmod
        import lingxi_backend.world_state_service as worldstatemod

        self.assertEqual(taskmod.extract_goal("带我去洗手间"), "厕所")
        goal = taskmod.build_goal("出口")
        self.assertEqual(goal["type"], "exit")
        observation = perceptionmod.normalize_exploration_observation(
            {
                "vision": "右前方有出口箭头",
                "goal_candidates": [{"goal_type": "出口", "label": "出口", "direction": "右前方", "confidence": 0.82}],
                "risk_tags": [],
            },
            expected_goal="出口",
        )
        self.assertEqual(observation["scene_type"], "wayfinding_sign")
        runtime = {"current_state": "search_hint", "explored_directions": ["右侧"], "blocked_directions": [], "fail_count": 0}
        world_state = worldstatemod.sync_world_state(runtime, observation)
        self.assertEqual(world_state["last_scene_type"], "wayfinding_sign")
        world_state = worldstatemod.apply_action_feedback(runtime, {"execution_status": "confirmed", "source": "user_confirmation", "target_confirmed": True})
        self.assertTrue(world_state["target_confirmed"])

    def test_execution_gateway_standardizes_action_plan_and_receipt(self):
        import lingxi_backend.execution_gateway as execgateway

        runtime = {}
        plan = execgateway.issue_action(
            runtime,
            {
                "action_type": "move",
                "command": "approach_target",
                "speech_text": "请向前确认目标。",
                "params": {"direction": "front"},
            },
            phase="near_target_confirm",
            source="openclaw",
        )
        self.assertEqual(plan["action_id"], "act-1")
        self.assertTrue(plan["feedback"]["requires_confirmation"])
        receipt = execgateway.normalize_action_receipt(
            runtime,
            {"action_id": "act-1", "execution_status": "confirmed", "source": "user_confirmation", "target_confirmed": True},
        )
        self.assertTrue(receipt["matched_pending_action"])
        self.assertEqual(runtime["execution_gateway"]["pending_action_id"], "")

        turn_plan = execgateway.issue_action(
            runtime,
            {
                "action_type": "observe",
                "command": "turn_left",
                "speech_text": "请缓慢向左转动。",
                "params": {"yaw_delta_deg": 30},
            },
            phase="search_hint",
            source="openclaw",
        )
        self.assertEqual(turn_plan["feedback"]["frontend_mode"], "device_turn")
        self.assertEqual(turn_plan["feedback"]["sensor_mode"], "heading_delta")
        turn_receipt = execgateway.normalize_action_receipt(
            runtime,
            {
                "action_id": turn_plan["action_id"],
                "execution_status": "executed",
                "source": "device_sensor",
                "sensor_mode": "heading_delta",
                "auto_detected": True,
                "device_feedback": {"detected_delta_deg": 31},
            },
        )
        self.assertTrue(turn_receipt["matched_pending_action"])
        self.assertTrue(turn_receipt["auto_detected"])
        self.assertEqual(turn_receipt["device_feedback"]["detected_delta_deg"], 31)

    def test_openclaw_runtime_can_override_candidate_action(self):
        import lingxi_backend.exploration as exploremod

        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_openclaw_agent_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-openclaw-agent", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        with patch.object(exploremod.openclawmod, "is_available", return_value=True), patch.object(
            exploremod.openclawmod,
            "decide_exploration_action",
            return_value={
                "phase": "inspect_candidate",
                "action": {
                    "action_type": "observe",
                    "command": "inspect_candidate",
                    "speech_text": "请先观察左前方导视牌下方的门牌信息。",
                    "params": {"direction": "left_front"},
                },
                "reason": "先做近距离复核比直接靠近更稳妥。",
                "engine": "openclaw",
                "model": "deepseek-reasoner",
                "agent_confidence": 0.84,
            },
        ) as decide_mock:
            report = self.client.post(
                "/api/navigation/report_observation",
                data={
                    "auth_token": token,
                    "session_id": "s-openclaw-agent",
                    "observation_json": "{\"vision\":\"左前方看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.9}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
                },
            )
        self.assertEqual(report.status_code, 200, report.text)
        data = report.json()
        self.assertEqual(data["nav"]["agent_runtime"]["engine"], "openclaw")
        self.assertEqual(data["nav"]["action_plan"]["command"], "inspect_candidate")
        self.assertEqual(data["nav"]["state_machine"]["current_state"], "inspect_candidate")
        self.assertIn("short_term_memory", data["nav"])
        self.assertTrue(data["nav"]["short_term_memory"]["recent_events"])
        self.assertIn("observation_trend", data["nav"]["short_term_memory"])
        self.assertIn("action_history", data["nav"]["short_term_memory"])
        self.assertIn("receipt_history", data["nav"]["short_term_memory"])
        self.assertIn("failure_pattern", data["nav"]["short_term_memory"])
        self.assertEqual(data["nav"]["short_term_memory"]["observation_trend"]["confidence_trend"], "insufficient")
        kwargs = decide_mock.call_args.kwargs
        self.assertIn("short_term_memory", kwargs)
        self.assertTrue(kwargs["short_term_memory"]["recent_events"])
        self.assertIn("目标:厕所", kwargs["short_term_memory"]["summary"])
        self.assertIn("observation_trend", kwargs["short_term_memory"])
        self.assertIn("failure_pattern", kwargs["short_term_memory"])
        self.assertIn("direction_comparison_summary", kwargs["short_term_memory"]["observation_trend"])
        self.assertIn("competition_strength", kwargs["short_term_memory"]["observation_trend"])
        self.assertIn("recovery_suggestion", kwargs["short_term_memory"]["failure_pattern"])

    def test_openclaw_runtime_uses_internal_tool_protocol(self):
        import lingxi_backend.openclaw_runtime as openclawmod

        specs = openclawmod.get_tool_specs()
        self.assertTrue(specs)
        self.assertIn("executor_type", specs[0])
        with patch.object(openclawmod, "_native_agent_available", return_value=False), patch.object(openclawmod, "_embedded_agent_available", return_value=True), patch.object(
            openclawmod,
            "deepseek_call",
            side_effect=[
                "{\"kind\":\"tool_call\",\"tool\":\"read_short_term_memory\",\"arguments\":{}}",
                "{\"kind\":\"tool_call\",\"tool\":\"request_execution_action\",\"arguments\":{\"phase\":\"inspect_candidate\",\"action_type\":\"observe\",\"command\":\"inspect_candidate\",\"speech_text\":\"请先复核左前方导视。\",\"params\":{\"direction\":\"left_front\"},\"reason\":\"短时记忆显示左前方线索在上升。\",\"confidence\":0.86}}",
            ],
        ):
            decision = openclawmod.decide_exploration_action(
                goal={"type": "toilet", "label": "厕所"},
                world_state={"current_state": "search_hint"},
                observation={"scene_type": "wayfinding_sign"},
                short_term_memory={"summary": "目标:厕所", "observation_trend": {"confidence_trend": "rising"}},
                execution_gateway={},
                hypotheses=[],
                last_action={},
                last_outcome={},
                event_type="candidate_detected",
                candidate_direction="左前方",
                default_decision={
                    "phase": "search_hint",
                    "action": {"action_type": "observe", "command": "turn_left", "speech_text": "请向左看。", "params": {}},
                },
            )
        self.assertEqual(decision["engine"], "openclaw")
        self.assertEqual(decision["protocol"], "app-contained-v1")
        self.assertEqual(decision["phase"], "inspect_candidate")
        self.assertEqual(decision["action"]["command"], "inspect_candidate")
        self.assertGreaterEqual(len(decision["tool_trace"]), 2)
        self.assertEqual(decision["tool_trace"][0]["tool"], "read_short_term_memory")
        self.assertEqual(decision["tool_trace"][1]["tool"], "request_execution_action")
        self.assertEqual(decision["runtime_state"]["status"], "proposal_generated")
        self.assertEqual(decision["runtime_state"]["step_budget"]["used_steps"], 2)
        self.assertEqual(decision["runtime_state"]["tool_budget"]["used_tool_calls"], 2)
        self.assertEqual(decision["runtime_state"]["observation_budget"]["used_observation_reads"], 0)
        self.assertIn("read_short_term_memory", decision["runtime_state"]["tools_used"])
        self.assertTrue(decision["runtime_state"]["step_history"])
        self.assertEqual(decision["runtime_state"]["final_decision_source"], "tool:request_execution_action")
        self.assertEqual(decision["backend"], "embedded_openclaw_loop")

    def test_openclaw_runtime_prefers_native_sdk_when_available(self):
        import lingxi_backend.openclaw_runtime as openclawmod

        with patch.object(openclawmod, "_native_agent_available", return_value=True), patch.object(
            openclawmod,
            "_native_execute",
            return_value="{\"kind\":\"final\",\"phase\":\"inspect_candidate\",\"action\":{\"action_type\":\"observe\",\"command\":\"inspect_candidate\",\"speech_text\":\"请复核左前方导视。\",\"params\":{\"direction\":\"left_front\"}},\"reason\":\"native sdk decision\",\"confidence\":0.83}",
        ), patch.object(openclawmod, "deepseek_call", side_effect=AssertionError("should not call embedded model")):
            decision = openclawmod.decide_exploration_action(
                goal={"type": "toilet", "label": "厕所"},
                world_state={"current_state": "search_hint"},
                observation={"scene_type": "wayfinding_sign"},
                short_term_memory={"summary": "目标:厕所"},
                execution_gateway={},
                hypotheses=[],
                last_action={},
                last_outcome={},
                event_type="candidate_detected",
                candidate_direction="左前方",
                default_decision={
                    "phase": "search_hint",
                    "action": {"action_type": "observe", "command": "turn_left", "speech_text": "请向左看。", "params": {}},
                },
            )
        self.assertEqual(decision["backend"], "native_openclaw_sdk")
        self.assertEqual(decision["phase"], "inspect_candidate")
        self.assertEqual(decision["native_agent_id"], "indoor-exploration")
        self.assertIn("lingxi-explore", decision["session_name"])

    def test_openclaw_tool_executor_returns_controlled_proposal(self):
        import lingxi_backend.openclaw_runtime as openclawmod

        executor = openclawmod.ToolExecutor(
            {
                "goal": {"type": "toilet", "label": "厕所"},
                "default_decision": {
                    "phase": "search_hint",
                    "action": {"action_type": "observe", "command": "turn_left", "speech_text": "请向左看。", "params": {}},
                },
            }
        )
        result = executor.execute(
            "request_execution_action",
            {
                "phase": "inspect_candidate",
                "action_type": "observe",
                "command": "inspect_candidate",
                "speech_text": "请复核左前方导视。",
                "params": {"direction": "left_front"},
                "reason": "左前方置信更高。",
                "confidence": 0.8,
            },
        )
        self.assertEqual(result["proposal"]["phase"], "inspect_candidate")
        self.assertEqual(result["proposal"]["action"]["command"], "inspect_candidate")
        self.assertEqual(result["proposal"]["confidence"], 0.8)

    def test_openclaw_runtime_falls_back_when_tool_budget_exhausted(self):
        import lingxi_backend.openclaw_runtime as openclawmod

        with patch.object(openclawmod, "_native_agent_available", return_value=False), patch.object(openclawmod, "_embedded_agent_available", return_value=True), patch.object(
            openclawmod,
            "deepseek_call",
            side_effect=[
                "{\"kind\":\"tool_call\",\"tool\":\"read_goal\",\"arguments\":{}}",
                "{\"kind\":\"tool_call\",\"tool\":\"read_world_state\",\"arguments\":{}}",
                "{\"kind\":\"tool_call\",\"tool\":\"read_observation\",\"arguments\":{}}",
                "{\"kind\":\"tool_call\",\"tool\":\"read_short_term_memory\",\"arguments\":{}}",
            ],
        ):
            decision = openclawmod.decide_exploration_action(
                goal={"type": "toilet", "label": "厕所"},
                world_state={"current_state": "search_hint"},
                observation={"scene_type": "wayfinding_sign"},
                short_term_memory={"summary": "目标:厕所"},
                execution_gateway={},
                hypotheses=[],
                last_action={},
                last_outcome={},
                event_type="candidate_detected",
                candidate_direction="左前方",
                default_decision={
                    "phase": "search_hint",
                    "action": {"action_type": "observe", "command": "turn_left", "speech_text": "请向左看。", "params": {}},
                },
            )
        self.assertEqual(decision["phase"], "search_hint")
        self.assertEqual(decision["action"]["command"], "turn_left")
        self.assertEqual(decision["runtime_state"]["status"], "heuristic_fallback")
        self.assertEqual(decision["runtime_state"]["fallback_reason"], "tool_budget_exhausted")
        self.assertEqual(decision["runtime_state"]["tool_budget"]["used_tool_calls"], 3)
        self.assertEqual(decision["runtime_state"]["final_decision_source"], "default_fallback")

    def test_openclaw_runtime_tracks_observation_budget(self):
        import lingxi_backend.openclaw_runtime as openclawmod

        with patch.object(openclawmod, "_native_agent_available", return_value=False), patch.object(openclawmod, "_embedded_agent_available", return_value=True), patch.object(
            openclawmod,
            "deepseek_call",
            side_effect=[
                "{\"kind\":\"tool_call\",\"tool\":\"read_observation\",\"arguments\":{}}",
                "{\"kind\":\"tool_call\",\"tool\":\"read_observation\",\"arguments\":{}}",
                "{\"kind\":\"tool_call\",\"tool\":\"read_observation\",\"arguments\":{}}",
            ],
        ):
            decision = openclawmod.decide_exploration_action(
                goal={"type": "toilet", "label": "厕所"},
                world_state={"current_state": "search_hint"},
                observation={"scene_type": "wayfinding_sign"},
                short_term_memory={"summary": "目标:厕所"},
                execution_gateway={},
                hypotheses=[],
                last_action={},
                last_outcome={},
                event_type="candidate_detected",
                candidate_direction="左前方",
                default_decision={
                    "phase": "search_hint",
                    "action": {"action_type": "observe", "command": "turn_left", "speech_text": "请向左看。", "params": {}},
                },
            )
        self.assertEqual(decision["runtime_state"]["status"], "heuristic_fallback")
        self.assertEqual(decision["runtime_state"]["fallback_reason"], "observation_budget_exhausted")
        self.assertEqual(decision["runtime_state"]["observation_budget"]["used_observation_reads"], 2)

    def test_exploration_accepts_only_policy_reviewed_openclaw_decision(self):
        import lingxi_backend.exploration as exploremod

        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_policy_gate_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-policy-gate", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        with patch.object(exploremod.openclawmod, "is_available", return_value=True), patch.object(
            exploremod.openclawmod,
            "decide_exploration_action",
            return_value={
                "phase": "complete",
                "action": {
                    "action_type": "interaction",
                    "command": "stop_navigation",
                    "speech_text": "已完成定位。",
                    "params": {"confirm": True},
                },
                "reason": "模型认为可以直接完成。",
                "engine": "openclaw",
                "model": "deepseek-reasoner",
                "agent_confidence": 0.91,
                "protocol": "app-contained-v1",
            },
        ):
            report = self.client.post(
                "/api/navigation/report_observation",
                data={
                    "auth_token": token,
                    "session_id": "s-policy-gate",
                    "observation_json": "{\"vision\":\"左前方看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.8}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
                },
            )
        self.assertEqual(report.status_code, 200, report.text)
        data = report.json()
        self.assertNotEqual(data["nav"]["state_machine"]["current_state"], "complete")
        self.assertNotEqual(data["nav"]["action_plan"]["command"], "stop_navigation")
        self.assertIn("policy_review", data["nav"]["agent_runtime"]["last_decision"])
        self.assertTrue(data["nav"]["agent_runtime"]["last_decision"]["policy_review"]["used_default_phase"])
        self.assertIn("runtime_state", data["nav"]["agent_runtime"])
        self.assertIn("last_trace_summary", data["nav"]["agent_runtime"])
        self.assertIn("step_history", data["nav"]["agent_runtime"])
        self.assertIn("observation_budget", data["nav"]["agent_runtime"])
        self.assertIn("final_decision_source", data["nav"]["agent_runtime"])

    def test_observation_trend_tracks_direction_confidence_trend(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_confidence_trend_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-confidence-trend", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        first = self.client.post(
            "/api/navigation/report_observation",
            data={
                "auth_token": token,
                "session_id": "s-confidence-trend",
                "observation_json": "{\"vision\":\"左前方看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.72}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
            },
        )
        self.assertEqual(first.status_code, 200, first.text)
        second = self.client.post(
            "/api/navigation/report_observation",
            data={
                "auth_token": token,
                "session_id": "s-confidence-trend",
                "observation_json": "{\"vision\":\"左前方再次看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.88}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
            },
        )
        self.assertEqual(second.status_code, 200, second.text)
        data = second.json()
        trend = data["nav"]["short_term_memory"]["observation_trend"]
        self.assertEqual(trend["dominant_direction"], "左前方")
        self.assertEqual(trend["confidence_trend"], "rising")
        self.assertEqual(trend["direction_strategy_hint"], "hold_direction")
        self.assertGreaterEqual(len(trend["dominant_direction_confidences"]), 2)
        self.assertIn("左前方:rising", trend["direction_comparison_summary"])
        self.assertIn(trend["competition_strength"], {"clear_lead", "moderate_lead", "close_competition"})

    def test_observation_trend_builds_multi_direction_comparison(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_direction_compare_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-direction-compare", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        left = self.client.post(
            "/api/navigation/report_observation",
            data={
                "auth_token": token,
                "session_id": "s-direction-compare",
                "observation_json": "{\"vision\":\"左前方看到卫生间导视\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"左前方\",\"confidence\":0.74}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
            },
        )
        self.assertEqual(left.status_code, 200, left.text)
        right = self.client.post(
            "/api/navigation/report_observation",
            data={
                "auth_token": token,
                "session_id": "s-direction-compare",
                "observation_json": "{\"vision\":\"右前方出现卫生间图标\",\"goal_candidates\":[{\"goal_type\":\"厕所\",\"label\":\"卫生间\",\"direction\":\"右前方\",\"confidence\":0.86}],\"risk_tags\":[],\"hazard_level\":\"\",\"alert\":\"\"}",
            },
        )
        self.assertEqual(right.status_code, 200, right.text)
        data = right.json()
        trend = data["nav"]["short_term_memory"]["observation_trend"]
        self.assertTrue(trend["direction_profiles"])
        self.assertIn("左前方", trend["direction_comparison_summary"])
        self.assertIn("右前方", trend["direction_comparison_summary"])
        self.assertIn("competition_gap", trend)
        self.assertIn("switch_threshold_hint", trend)
        self.assertIn(trend["competition_strength"], {"clear_lead", "moderate_lead", "close_competition"})

    def test_failure_pattern_classifies_timeout_failure(self):
        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_failure_type_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-failure-type", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        for _ in range(3):
            report = self.client.post(
                "/api/navigation/report_action_result",
                data={
                    "auth_token": token,
                    "session_id": "s-failure-type",
                    "result_json": "{\"action_id\":\"act-1\",\"execution_status\":\"timeout\",\"source\":\"device_sensor\",\"note\":\"timeout\"}",
                },
            )
            self.assertEqual(report.status_code, 200, report.text)
        data = report.json()
        failure = data["nav"]["short_term_memory"]["failure_pattern"]
        self.assertIn("user_timeout", failure["recent_failure_types"])
        self.assertEqual(failure["dominant_failure_type"], "user_timeout")
        self.assertGreaterEqual(failure["failure_type_counts"].get("user_timeout", 0), 1)
        self.assertEqual(failure["recovery_suggestion"], "retry_same_action")
        self.assertIn(failure["recovery_priority"], {"medium", "high"})

    def test_heuristic_fallback_consumes_recovery_suggestion_on_action_failure(self):
        import lingxi_backend.exploration as exploremod

        guest = self.client.post("/api/auth/guest", data={"guest_session_id": "guest_heuristic_recovery_case"})
        self.assertEqual(guest.status_code, 200, guest.text)
        token = guest.json()["token"]
        start = self.client.post(
            "/api/navigation/submit_goal",
            data={"auth_token": token, "session_id": "s-heuristic-recovery", "goal_type": "厕所"},
        )
        self.assertEqual(start.status_code, 200, start.text)
        start_data = start.json()
        initial_plan = start_data["nav"]["action_plan"]
        with patch.object(exploremod.openclawmod, "is_available", return_value=False):
            report = self.client.post(
                "/api/navigation/report_action_result",
                data={
                    "auth_token": token,
                    "session_id": "s-heuristic-recovery",
                    "result_json": f"{{\"action_id\":\"{initial_plan['action_id']}\",\"execution_status\":\"timeout\",\"source\":\"device_sensor\",\"note\":\"timeout\"}}",
                },
            )
        self.assertEqual(report.status_code, 200, report.text)
        data = report.json()
        self.assertEqual(data["nav"]["agent_runtime"]["engine"], "heuristic")
        self.assertEqual(data["nav"]["action_plan"]["command"], initial_plan["command"])
        self.assertEqual(data["nav"]["short_term_memory"]["failure_pattern"]["recovery_suggestion"], "retry_same_action")

    def test_heuristic_recovery_uses_switch_threshold_hint(self):
        import lingxi_backend.exploration as exploremod

        runtime = exploremod.build_runtime("厕所")
        runtime["candidate_direction"] = "右前方"
        exploremod._remember_event(runtime, "observation", "右前方看到卫生间导视", {"direction": "右前方", "candidate_direction": "右前方", "confidence": 0.92})
        runtime["candidate_direction"] = "左前方"
        exploremod._remember_event(runtime, "observation", "左前方看到卫生间导视", {"direction": "左前方", "candidate_direction": "左前方", "confidence": 0.72})
        runtime["candidate_direction"] = "左前方"
        exploremod._remember_event(runtime, "observation", "左前方再次看到卫生间导视", {"direction": "左前方", "candidate_direction": "左前方", "confidence": 0.88})
        runtime["candidate_direction"] = "右前方"
        exploremod._remember_event(runtime, "observation", "右前方线索变弱", {"direction": "右前方", "candidate_direction": "右前方", "confidence": 0.7})
        phase, action, _ = exploremod._recovery_default_decision(
            runtime,
            goal_type="厕所",
            fallback_target="总导览图",
            current_action={"action_type": "observe", "command": "inspect_candidate", "speech_text": "请继续观察当前线索。", "params": {}},
            failure_status="replan",
            failure_reason="insufficient_evidence",
        )
        self.assertEqual(phase, "search_hint")
        self.assertEqual(action["command"], "turn_left")
        self.assertIn("切到左侧", action["speech_text"])

    def test_high_priority_recovery_uses_shorter_speech(self):
        import lingxi_backend.exploration as exploremod

        runtime = exploremod.build_runtime("厕所")
        runtime["risk_level"] = "danger"
        phase, action, reason = exploremod._recovery_default_decision(
            runtime,
            goal_type="厕所",
            fallback_target="总导览图",
            current_action=None,
            failure_status="replan",
            failure_reason="insufficient_evidence",
        )
        self.assertEqual(phase, "replan")
        self.assertEqual(action["command"], "search_fallback_hint")
        self.assertEqual(action["speech_text"], "先别走当前方向，改找总导览图。")
        self.assertIn("风险", reason)


if __name__ == "__main__":
    unittest.main()
