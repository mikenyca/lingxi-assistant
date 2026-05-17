from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import ssl
import time
import urllib.error
import urllib.request
from datetime import datetime

import edge_tts
from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse

from .auth import _require_auth_token
from . import navigation as navmod
from . import perception_service as perceptionmod
from . import task_service as taskmod
from .shared import (
    _append_turn,
    _append_turn_if_new,
    _compact_text,
    _dedupe_and_rank_sources,
    _freshen_search_query,
    _get_amap_api_key,
    _get_qwen_api_key,
    _get_session,
    _get_tavily_api_key,
    _postprocess_ai_reply,
    _query_needs_freshness,
    _text_llm_available,
    _tts_clean,
    amap_plan_route,
    fetch_current_weather,
    fetch_latest_news_items,
    fetch_recent_web_sources,
    normalize_nav_mode,
    text_llm_call_async,
    try_parse_json_object,
)
from .vision import analyze_frame_async, normalize_vision_task

router = APIRouter()
_TRAFFIC_RESULT_CACHE: dict[str, dict] = {}
_TRAFFIC_RESULT_TTL_SEC = 0.30


def _parse_json_form(text: str) -> dict:
    raw = (text or "").strip()
    if not raw:
        return {}
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return try_parse_json_object(raw) or {}


def _build_multipart_form_data(fields: dict[str, str], file_field: str, file_name: str, file_bytes: bytes, content_type: str) -> tuple[str, bytes]:
    boundary = f"----LingxiBoundary{int(time.time() * 1000)}"
    body = bytearray()
    for key, value in fields.items():
        body.extend(f"--{boundary}\r\n".encode("utf-8"))
        body.extend(f'Content-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
        body.extend(str(value).encode("utf-8"))
        body.extend(b"\r\n")
    body.extend(f"--{boundary}\r\n".encode("utf-8"))
    body.extend(f'Content-Disposition: form-data; name="{file_field}"; filename="{file_name}"\r\n'.encode("utf-8"))
    body.extend(f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"))
    body.extend(file_bytes)
    body.extend(b"\r\n")
    body.extend(f"--{boundary}--\r\n".encode("utf-8"))
    return boundary, bytes(body)


def _guess_audio_content_type(file_name: str) -> str:
    lower = (file_name or "").lower()
    if lower.endswith(".m4a") or lower.endswith(".mp4"):
        return "audio/mp4"
    if lower.endswith(".ogg") or lower.endswith(".oga"):
        return "audio/ogg"
    if lower.endswith(".wav"):
        return "audio/wav"
    if lower.endswith(".mp3"):
        return "audio/mpeg"
    return "audio/webm"


def _guess_audio_mime(file_name: str) -> str:
    lower = (file_name or "").lower()
    if lower.endswith(".m4a") or lower.endswith(".mp4"):
        return "audio/mp4"
    if lower.endswith(".ogg") or lower.endswith(".oga"):
        return "audio/ogg"
    if lower.endswith(".wav"):
        return "audio/wav"
    if lower.endswith(".mp3"):
        return "audio/mpeg"
    return "audio/webm"


def _transcribe_audio_bytes(audio_bytes: bytes, file_name: str, lang: str = "zh-CN") -> str:
    api_key = _get_qwen_api_key()
    if not api_key:
        raise HTTPException(status_code=503, detail="未配置语音转写服务，请先设置 QWEN_API_KEY。")
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="上传的音频为空。")
    model = (os.environ.get("QWEN_AUDIO_MODEL") or "qwen3-asr-flash").strip() or "qwen3-asr-flash"
    language = "zh" if (lang or "").lower().startswith("zh") else ((lang or "").split("-")[0] or "auto")
    mime = _guess_audio_mime(file_name)
    encoded = base64.b64encode(audio_bytes).decode("ascii")
    data_uri = f"data:{mime};base64,{encoded}"
    body = json.dumps({
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_audio",
                        "input_audio": {
                            "data": data_uri
                        }
                    }
                ]
            }
        ],
        "stream": False,
        "asr_options": {
            "language": language,
            "enable_itn": False
        }
    }, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    ctx = ssl.create_default_context()
    try:
        with urllib.request.urlopen(req, timeout=45, context=ctx) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise HTTPException(status_code=502, detail=f"语音转写服务调用失败：{detail or exc.reason or '上游返回错误'}") from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"语音转写失败：{exc}") from exc
    if not isinstance(raw, dict):
        raise HTTPException(status_code=502, detail="语音转写返回格式异常。")
    choices = raw.get("choices") if isinstance(raw.get("choices"), list) else []
    if not choices or not isinstance(choices[0], dict):
        raise HTTPException(status_code=502, detail="语音转写未返回有效结果。")
    message = choices[0].get("message") if isinstance(choices[0].get("message"), dict) else {}
    text = str(message.get("content") or "").strip()
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        raise HTTPException(status_code=502, detail="语音转写未返回有效文本。")
    return text[:200]


def _exploration_query_for_goal(goal_type: str, query: str) -> str:
    return taskmod.exploration_query_for_goal(goal_type, query)


def _format_exploration_observation(observation: dict) -> dict:
    return perceptionmod.format_exploration_observation(observation)


def _is_visual_navigation_start(query: str) -> bool:
    text = re.sub(r"\s+", "", (query or ""))
    if not text:
        return False
    patterns = (
        r"(开启|打开|开始)(视觉|自动)?导航模式",
        r"(开启|打开|开始)(视觉|自动)?导盲模式",
        r"(开启|打开|开始)(路况提醒|障碍提醒|自动提醒)",
        r"进入(视觉|自动)?导航模式",
    )
    return any(re.search(pattern, text) for pattern in patterns)


def _is_visual_navigation_stop(query: str) -> bool:
    text = re.sub(r"\s+", "", (query or ""))
    if not text:
        return False
    patterns = (
        r"(关闭|退出|停止|结束)(视觉|自动)?导航模式",
        r"(关闭|退出|停止|结束)(视觉|自动)?导盲模式",
        r"(关闭|退出|停止|结束)(路况提醒|障碍提醒|自动提醒)",
    )
    return any(re.search(pattern, text) for pattern in patterns)


def _extract_weather_city(query: str) -> str:
    text = re.sub(r"\s+", "", (query or ""))
    if not text:
        return ""
    patterns = (
        r"([^，。！？!?；;、]{2,10})天气(?:怎么样|如何|咋样|呢|呀)?$",
        r"([^，。！？!?；;、]{2,10})(?:现在|今天|今日)?(?:气温|温度|天气)",
        r"(?:查|看看|查询)([^，。！？!?；;、]{2,10})天气",
    )
    excluded = ("我这", "这里", "现在", "今天", "今日", "当前", "附近", "本地")
    for pattern in patterns:
        matched = re.search(pattern, text)
        if not matched:
            continue
        city = str(matched.group(1) or "").strip("的")
        if city and city not in excluded:
            return city
    return ""


def _detect_builtin_tool(query: str) -> dict | None:
    text = re.sub(r"\s+", "", (query or ""))
    if not text:
        return None
    if re.search(r"(现在几点|几点了|当前时间|什么时间|今天几号|几月几号|星期几|礼拜几|日期)", text):
        return {"type": "tool", "tool": "time", "args": {}}
    if re.search(r"(天气|气温|温度|下雨|降雨|风大|风速)", text):
        city = _extract_weather_city(query)
        return {"type": "tool", "tool": "weather", "args": {"city": city} if city else {}}
    if re.search(r"(新闻|热点|热搜|时事|要闻|头条)", text):
        return {"type": "tool", "tool": "news", "args": {}}
    # 第一模式优先使用联网检索处理时效性问题，而不是落回本地闲聊回答。
    if _get_tavily_api_key():
        realtime_patterns = (
            r"(发布|出到|更新到|迭代到).{0,10}(第几代|哪一代|哪一款|什么版本)",
            r"(现在|目前|当前|最新).{0,12}(第几代|哪一代|哪一款|什么版本|多少钱|价格|股价|市值)",
            r"(华为|苹果|小米|荣耀|特斯拉|英伟达|高通|OpenAI|openai).{0,12}(发布到|出到|第几代|哪一代|哪一款|最新款)",
        )
        if _query_needs_freshness(query) or any(re.search(pattern, text, re.IGNORECASE) for pattern in realtime_patterns):
            return {"type": "tool", "tool": "web", "args": {}}
    return None


async def llm_router_reply(history: list, question: str) -> dict:
    today = datetime.now().strftime("%Y-%m-%d %H:%M")
    query = (question or "").strip()
    prompt = (
        "你是灵犀助手。你必须只输出 JSON，不要输出其它文字。\n"
        "可选 type：\n"
        "1) {\"type\":\"final\",\"reply\":\"...\"}\n"
        "2) {\"type\":\"need_eye\",\"preface\":\"...\",\"task\":\"face|closeup|scene|general\"}\n"
        "3) {\"type\":\"tool\",\"tool\":\"time|weather|news|web|navigate\",\"args\":{...}}\n\n"
        "额外字段（可选）：\n"
        "- confidence：0~1 的小数，表示你对路由判断的把握\n\n"
        "args 规则：\n"
        "- 对 web：args 可选 {\"query\":\"用于联网检索的更合适关键词\"}，要短、可检索，必要时用英文品牌名，并优先包含年份\n"
        "- 对 navigate：args 必须是 {\"destination\":\"目的地\"}，系统永远使用步行导航，不需要也不允许询问出行方式\n"
        "- 对其它 tool：args 为空对象即可\n\n"
        "规则：\n"
        "- 若问题需要看当前画面才能答（颜值打分/外观/读文字/识别物体/你看到了什么/这是什么等），返回 need_eye，并选择合适的 task。\n"
        "- 若用户在问时间/日期/星期，返回 tool=time。\n"
        "- 若用户在问当地天气/温度/下雨/风，返回 tool=weather。\n"
        "- 若用户要最新新闻/热点/时事，返回 tool=news。\n"
        "- 若用户要求导航、规划路线、怎么去某地、从当前位置去某地，返回 tool=navigate。系统永远默认步行导航，绝不要问用户是步行还是骑行还是开车。\n"
        "- 若用户的问题涉及“此刻/当前/最新进展/最新发布/现在到第几代/价格变动”等时效性信息，返回 tool=web，并在 args.query 里给出更利于检索的关键词（尽量包含年份/对象）。\n"
        "- 否则直接 final 给出自然口语化回答，必须是简洁中文，禁止夹杂英文缩写，除非用户明确要求。\n"
        "示例：\n"
        "- 用户：iPhone 现在发布到哪一款/第几代了？ => {\"type\":\"tool\",\"tool\":\"web\",\"args\":{\"query\":\"latest iPhone model 2026\"}}\n"
        "- 用户：现在几点？ => {\"type\":\"tool\",\"tool\":\"time\",\"args\":{}}\n"
        "- 用户：我这儿天气怎么样？ => {\"type\":\"tool\",\"tool\":\"weather\",\"args\":{}}\n"
        "- 用户：今天有什么热点？ => {\"type\":\"tool\",\"tool\":\"news\",\"args\":{}}\n"
        "- 用户：导航去最近的地铁站 => {\"type\":\"tool\",\"tool\":\"navigate\",\"args\":{\"destination\":\"最近的地铁站\"}}\n"
        "- 用户：我好看吗？ => {\"type\":\"need_eye\",\"preface\":\"...\",\"task\":\"face\"}\n"
        f"当前时间：{today}\n"
        f"用户问题：{query}"
    )
    hist = history[-6:] if isinstance(history, list) else []
    messages = [{"role": "system", "content": "只输出 JSON。"}, *hist, {"role": "user", "content": prompt}]
    raw = ""
    for attempt in range(2):
        try:
            raw = await text_llm_call_async(messages, temperature=0.05, max_tokens=260, timeout=12)
        except Exception:
            raw = ""
        obj = try_parse_json_object(raw)
        if isinstance(obj, dict) and isinstance(obj.get("type"), str):
            item_type = str(obj.get("type") or "").strip()
            if item_type == "tool":
                tool = str(obj.get("tool") or "").strip()
                if tool not in ("time", "weather", "news", "web", "navigate"):
                    return {"type": "final", "reply": ""}
                if not isinstance(obj.get("args"), dict):
                    obj["args"] = {}
                if tool == "navigate":
                    args = obj.get("args") if isinstance(obj.get("args"), dict) else {}
                    destination = str(args.get("destination") or "").strip()
                    if not destination:
                        return {"type": "final", "reply": "你想导航去哪里？请直接告诉我目的地。"}
                    obj["args"] = {"destination": destination[:80], "mode": "walking"}
            elif item_type == "final":
                if not isinstance(obj.get("reply"), str):
                    obj["reply"] = ""
            elif item_type != "need_eye":
                return {"type": "final", "reply": ""}
            return obj
        if attempt == 0:
            messages = [
                {"role": "system", "content": "只输出 JSON。严禁输出代码块、解释、前后缀文字。"},
                {"role": "user", "content": prompt},
            ]
    return {"type": "final", "reply": ""}


async def llm_web_query_rewrite(question: str, lang: str = "zh-CN") -> str:
    query = (question or "").strip()
    if not query:
        return ""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    is_zh = (lang or "").lower().startswith("zh")
    if is_zh:
        prompt = (
            "你是联网检索的查询词生成器。你必须只输出 JSON，不要输出其它文字。\n"
            "输出 schema：{\"query\":\"string\"}\n"
            "要求：\n"
            "- query 要短、可检索，尽量包含关键实体与年份\n"
            "- 如果问题是国际品牌/产品型号，优先用英文品牌名/型号关键词\n"
            "- 不要编造事实，只生成检索关键词\n"
            f"当前时间：{now}\n"
            f"用户问题：{query}"
        )
    else:
        prompt = (
            "你是联网检索的查询词生成器。你必须只输出 JSON，不要输出其它文字。\n"
            "输出 schema：{\"query\":\"string\"}\n"
            "要求：query 要短、可检索，必要时包含年份，不要编造事实。\n"
            f"当前时间：{now}\n"
            f"用户问题：{query}"
        )
    messages = [{"role": "system", "content": "只输出 JSON。"}, {"role": "user", "content": prompt}]
    raw = await text_llm_call_async(messages, temperature=0.1, max_tokens=120, timeout=10)
    obj = try_parse_json_object(raw) or {}
    result = obj.get("query") if isinstance(obj, dict) and isinstance(obj.get("query"), str) else ""
    result = re.sub(r"\s+", " ", (result or "")).strip()
    if not result or "{" in result or "}" in result or "```" in result:
        return ""
    return result[:120]


async def refine_web_answer(question: str, sources: list[dict], lang: str = "zh-CN") -> str:
    query = (question or "").strip()
    if not query or not isinstance(sources, list) or not sources:
        return ""
    is_zh = (lang or "").lower().startswith("zh")
    today = datetime.now().strftime("%Y-%m-%d")
    packed = []
    for index, item in enumerate(sources[:8]):
        if not isinstance(item, dict):
            continue
        title = _compact_text(str(item.get("title") or ""), 80)
        snippet = _compact_text(str(item.get("snippet") or ""), 360)
        url = _compact_text(str(item.get("url") or ""), 200)
        if not (title or snippet):
            continue
        line = f"[{index + 1}] {title}".strip()
        if snippet:
            line += f" | {snippet}"
        if url:
            line += f" | {url}"
        packed.append(line)
    if not packed:
        return ""
    if is_zh:
        prompt = (
            "你是联网检索结果的“答案撰写器”。你必须只输出 JSON，不要输出其它文字。\n"
            "目标：用下面 sources 里的信息，回答用户问题；不能编造；信息不足要明确说明哪里不足。\n"
            "输出 schema：{\"reply\":\"string\"}\n"
            "写作要求：\n"
            "- reply 是一段自然口语化中文（单段落），像正常人回答，不要分点，不要出现“结论/要点/根据资料/来源/网页/新闻”等提示词\n"
            "- 内容要具体一些：给出可操作的信息、关键事实、适用范围与注意点（在不编造前提下）\n"
            "- 不要逐条复述标题或原文，不要长段引用；必须用自己的话概括\n"
            "- 字数控制在 220~420 中文字符左右（太短会空泛，太长会啰嗦）\n"
            "- 如果用户问的是“现在/目前/最新”这类问题，优先使用 sources 中带有较新时间线索的内容；如 sources 时间不明确或偏旧，要在 reply 里用自然措辞说明可能不够新，并建议用户给出地区/时间范围或更精确关键词\n"
            "- 不要输出 Markdown\n"
            f"今天日期：{today}\n"
            f"用户问题：{query}\n"
            "sources:\n"
            + "\n".join(packed)
        )
    else:
        prompt = (
            "你是联网检索结果整理助手。你必须只输出 JSON，不要输出其它文字。\n"
            "输出 schema：{\"reply\":\"string\"}\n"
            "要求：不要编造；信息不足要说明缺什么；只写一段自然中文，不要列标题。\n"
            f"用户问题：{query}\n"
            "sources:\n"
            + "\n".join(packed)
        )
    messages = [{"role": "system", "content": "只输出 JSON。"}, {"role": "user", "content": prompt}]
    raw = await text_llm_call_async(messages, temperature=0.25, max_tokens=520, timeout=18)
    obj = try_parse_json_object(raw) or {}
    reply = obj.get("reply") if isinstance(obj, dict) and isinstance(obj.get("reply"), str) else ""
    if not reply.strip():
        return ""
    if "{" in reply or "}" in reply or "```" in reply or "�" in reply:
        return ""
    return _compact_text(reply, 480)


@router.post("/api/route")
async def route_api(transcript: str = Form(""), vision: str = Form(""), lang: str = Form("zh-CN"), session_id: str = Form(""), auth_token: str = Form("")):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    query = (transcript or "").strip()
    history = session.get("messages", [])
    if vision and str(vision).strip():
        return {"type": "need_eye", "preface": "好的，我需要看一眼画面才能回答。", "task": "general", "lang": lang}
    builtin = _detect_builtin_tool(query)
    if builtin:
        routed = builtin
    else:
        routed = await llm_router_reply(history, query) if _text_llm_available() else {"type": "final", "reply": "请先配置大模型服务接口，再使用智能问答。"}
    if isinstance(routed, dict):
        routed["lang"] = lang
    return routed
@router.post("/api/eye")
async def eye(
    query: str = Form(""),
    task: str = Form("general"),
    lang: str = Form("zh-CN"),
    session_id: str = Form(""),
    auth_token: str = Form(""),
    image: UploadFile = File(...),
):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    img = await image.read()
    clean_task = normalize_vision_task(task)
    if clean_task == "traffic":
        cache_key = hashlib.sha1(img).hexdigest()
        now = time.time()
        cached = _TRAFFIC_RESULT_CACHE.get(cache_key)
        if isinstance(cached, dict) and now - float(cached.get("ts") or 0.0) <= _TRAFFIC_RESULT_TTL_SEC:
            obj = cached.get("value") if isinstance(cached.get("value"), dict) else {}
        else:
            try:
                obj = await analyze_frame_async(img, task=clean_task)
            except Exception as exc:
                raise HTTPException(status_code=500, detail=f"本地视觉模型分析失败：{exc}") from exc
            _TRAFFIC_RESULT_CACHE[cache_key] = {"ts": now, "value": obj}
    else:
        try:
            obj = await analyze_frame_async(img, task=clean_task)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"本地视觉模型分析失败：{exc}") from exc
    vision = obj.get("vision") if isinstance(obj, dict) and isinstance(obj.get("vision"), str) else ""
    need_retake = bool(obj.get("need_retake", False)) if isinstance(obj, dict) else False
    retake_instruction = obj.get("retake_instruction", "") if isinstance(obj, dict) and isinstance(obj.get("retake_instruction"), str) else ""
    hazard_level = str(obj.get("hazard_level") or "").strip().lower() if isinstance(obj, dict) else ""
    if hazard_level not in ("safe", "caution", "danger"):
        hazard_level = "safe" if clean_task == "traffic" else ""
    alert = obj.get("alert", "") if isinstance(obj, dict) and isinstance(obj.get("alert"), str) else ""
    if clean_task != "traffic":
        _append_turn(session, "assistant", vision if isinstance(vision, str) else "")
    return {
        "vision": vision,
        "need_retake": need_retake,
        "retake_instruction": retake_instruction,
        "hazard_level": hazard_level,
        "alert": alert.strip(),
        "detections": obj.get("detections", []) if isinstance(obj, dict) else [],
        "direction": obj.get("direction", {}) if isinstance(obj, dict) else {},
        "goal_candidates": obj.get("goal_candidates", []) if isinstance(obj, dict) else [],
        "candidates": obj.get("candidates", []) if isinstance(obj, dict) else [],
        "scene_type": obj.get("scene_type", "") if isinstance(obj, dict) else "",
        "ocr_text": obj.get("ocr_text", []) if isinstance(obj, dict) else [],
        "risk_tags": obj.get("risk_tags", []) if isinstance(obj, dict) else [],
        "image_quality": obj.get("image_quality", "") if isinstance(obj, dict) else "",
        "lang": lang,
    }


@router.post("/api/navigation/explore")
async def navigation_explore(
    query: str = Form(""),
    lang: str = Form("zh-CN"),
    session_id: str = Form(""),
    auth_token: str = Form(""),
    image: UploadFile = File(...),
):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    clean_query = (query or "").strip()
    if clean_query:
        nav_response = navmod.handle_navigation(session, clean_query, lang=lang)
        if isinstance(nav_response, dict):
            nav_meta = nav_response.get("nav") if isinstance(nav_response.get("nav"), dict) else {}
            if nav_meta.get("mode") != "explore":
                nav_response["lang"] = lang
                return nav_response
    if not navmod.is_exploration_active(session):
        raise HTTPException(status_code=409, detail="当前没有激活室内探索任务，请先说出要找的目标。")
    img = await image.read()
    try:
        observation = await perceptionmod.analyze_exploration_image(img)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"室内探索视觉分析失败：{exc}") from exc
    response = navmod.handle_exploration_observation(session, observation, transcript=clean_query, lang=lang)
    if not isinstance(response, dict):
        raise HTTPException(status_code=409, detail="当前探索状态无效，请重新发起目标。")
    response["observation"] = _format_exploration_observation(observation)
    response["lang"] = lang
    return response


@router.post("/api/navigation/submit_goal")
async def navigation_submit_goal(
    query: str = Form(""),
    goal_type: str = Form(""),
    lang: str = Form("zh-CN"),
    session_id: str = Form(""),
    auth_token: str = Form(""),
):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    request_text = _exploration_query_for_goal(goal_type, query)
    if not request_text:
        raise HTTPException(status_code=400, detail="请提供探索目标或语音指令。")
    response = navmod.handle_navigation(session, request_text, lang=lang)
    if not isinstance(response, dict):
        raise HTTPException(status_code=409, detail="当前请求未能激活室内探索任务。")
    response["lang"] = lang
    return response


@router.post("/api/navigation/report_observation")
async def navigation_report_observation(
    query: str = Form(""),
    goal_type: str = Form(""),
    observation_json: str = Form(""),
    lang: str = Form("zh-CN"),
    session_id: str = Form(""),
    auth_token: str = Form(""),
    image: UploadFile | None = File(None),
):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    request_text = _exploration_query_for_goal(goal_type, query)
    if request_text:
        nav_response = navmod.handle_navigation(session, request_text, lang=lang)
        if isinstance(nav_response, dict):
            nav_meta = nav_response.get("nav") if isinstance(nav_response.get("nav"), dict) else {}
            if nav_meta.get("mode") != "explore":
                nav_response["lang"] = lang
                return nav_response
    if not navmod.is_exploration_active(session):
        raise HTTPException(status_code=409, detail="当前没有激活室内探索任务，请先提交目标。")
    observation = _parse_json_form(observation_json)
    if image is not None:
        img = await image.read()
        try:
            observation = await perceptionmod.analyze_exploration_image(img)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"室内探索视觉分析失败：{exc}") from exc
    if not isinstance(observation, dict) or not observation:
        raise HTTPException(status_code=400, detail="请提供 observation_json 或上传图像。")
    response = navmod.handle_exploration_observation(session, observation, transcript=(query or "").strip(), lang=lang)
    if not isinstance(response, dict):
        raise HTTPException(status_code=409, detail="当前探索状态无效，请重新发起目标。")
    response["observation"] = _format_exploration_observation(observation)
    response["lang"] = lang
    return response


@router.post("/api/navigation/request_action")
async def navigation_request_action(lang: str = Form("zh-CN"), session_id: str = Form(""), auth_token: str = Form("")):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    response = navmod.request_exploration_action(session)
    if not isinstance(response, dict):
        raise HTTPException(status_code=409, detail="当前没有可执行的室内探索动作。")
    response["lang"] = lang
    return response


@router.post("/api/navigation/report_action_result")
async def navigation_report_action_result(
    result_json: str = Form(""),
    lang: str = Form("zh-CN"),
    session_id: str = Form(""),
    auth_token: str = Form(""),
):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    result = _parse_json_form(result_json)
    if not result:
        raise HTTPException(status_code=400, detail="请提供结构化动作结果 result_json。")
    response = navmod.report_exploration_action_result(session, result, lang=lang)
    if not isinstance(response, dict):
        raise HTTPException(status_code=409, detail="当前没有激活室内探索任务。")
    response["lang"] = lang
    return response


@router.post("/api/brain")
async def brain(
    transcript: str = Form(""),
    vision: str = Form(""),
    lang: str = Form("zh-CN"),
    lat: str = Form(""),
    lon: str = Form(""),
    session_id: str = Form(""),
    auth_token: str = Form(""),
):
    _require_auth_token(auth_token)
    session = _get_session(session_id)
    query = (transcript or "").strip()
    _append_turn_if_new(session, "user", query)
    history = session.get("messages", [])

    try:
        nav_response = navmod.handle_navigation(session, query, lat, lon, lang)
    except Exception:
        nav_response = {
            "action": "speak",
            "text": "导航状态暂时异常，请你再说一次目的地，或者说重复当前路线。",
            "nav": {"status": "failed"},
        }
    if isinstance(nav_response, dict):
        nav_response["lang"] = lang
        return nav_response

    if query and not navmod.contains_wake_word(query):
        direct_destination = str(navmod.extract_destination(query) or "").strip()
        if direct_destination and (any(prefix in query for prefix in navmod.NAV_VERBS) or navmod.extract_nearby_keyword(query)):
            try:
                la = float(lat) if lat else None
                lo = float(lon) if lon else None
            except Exception:
                la, lo = None, None
            if la is not None and lo is not None and _get_amap_api_key():
                try:
                    route = await asyncio.to_thread(amap_plan_route, la, lo, direct_destination, "walking")
                    route["mode_kind"] = "route"
                    route["vision_mode"] = True
                    route["integrated_navigation"] = True
                    reply = str(route.get("summary") or "路线已生成。").strip() + " 我会结合语音识别、地图路线和摄像头避障提醒，持续带你前进。"
                    reply = _postprocess_ai_reply(reply, session)
                    _append_turn(session, "assistant", reply)
                    return {"action": "navigation", "text": reply, "lang": lang, "route": route}
                except Exception:
                    pass
        try:
            direct_nav_response = navmod.handle_navigation(session, f"开启导航模块，{query}", lat, lon, lang)
        except Exception:
            direct_nav_response = {
                "action": "speak",
                "text": "导航状态暂时异常，请重新说一次终点。",
                "nav": {"status": "failed"},
            }
        if isinstance(direct_nav_response, dict):
            direct_nav_response["lang"] = lang
            return direct_nav_response

    if _is_visual_navigation_stop(query) or re.search(r"(停止|结束|取消).{0,4}(导航|路况提醒)", query):
        reply = "好的，已停止视觉导航和路况提醒。"
        _append_turn(session, "assistant", reply)
        return {"action": "stop_navigation", "text": reply, "lang": lang}
    if _is_visual_navigation_start(query):
        reply = "好的，已开启视觉导航模式。我会持续分析你前方的障碍物和路况变化，有风险时自动提醒你，不需要你再主动询问。"
        _append_turn(session, "assistant", reply)
        return {
            "action": "start_visual_navigation",
            "text": reply,
            "lang": lang,
            "route": {"destination": "前方道路", "mode_text": "视觉导航", "mode_kind": "visual", "vision_mode": True, "integrated_navigation": False},
        }
    if vision and vision.strip():
        explore_response = navmod.handle_exploration_observation(session, {"vision": vision}, transcript=query, lang=lang)
        if isinstance(explore_response, dict):
            explore_response["lang"] = lang
            return explore_response
        system = (
            "你是灵犀助手的大脑。你将得到用户说的话，以及眼睛看到的摘要。"
            "请直接给出结论与建议，口语化、简短，只能用中文，不要使用格式标记。"
        )
        messages = [{"role": "system", "content": system}] + history[-6:] + [
            {"role": "user", "content": f"用户：{query}\n眼睛摘要：{vision}\n请回答用户。"}
        ]
        reply = await text_llm_call_async(messages, temperature=0.2, top_p=0.8, max_tokens=520, timeout=18)
        reply = _postprocess_ai_reply(reply, session)
        _append_turn(session, "assistant", reply)
        return {"action": "speak", "text": reply, "lang": lang}

    builtin = _detect_builtin_tool(query)
    if builtin:
        routed = builtin
    else:
        routed = await llm_router_reply(history, query) if _text_llm_available() else {"type": "final", "reply": "请先配置大模型服务接口，再使用智能问答。"}
    rtype = (routed.get("type") or "").strip()
    if rtype == "need_eye":
        preface = routed.get("preface") if isinstance(routed.get("preface"), str) else "好的，我需要看一眼画面才能回答。"
        preface = _postprocess_ai_reply(preface, session)
        task = routed.get("task") if isinstance(routed.get("task"), str) else "general"
        _append_turn(session, "assistant", preface)
        return {"action": "need_eye", "preface": preface, "task": task, "lang": lang}

    if rtype == "tool":
        tool = routed.get("tool")
        args = routed.get("args") if isinstance(routed.get("args"), dict) else {}
        if tool == "time":
            reply = _postprocess_ai_reply(f"现在是{datetime.now():%Y年%m月%d日 %H时%M分}。", session)
            _append_turn(session, "assistant", reply)
            return {"action": "speak", "text": reply, "lang": lang}
        if tool == "weather":
            try:
                la = float(lat) if lat else None
                lo = float(lon) if lon else None
            except Exception:
                la, lo = None, None
            city = str(args.get("city") or "").strip() if isinstance(args, dict) else ""
            city_name = city
            if (la is None or lo is None) and city:
                geo = navmod.geocode_address(city, city=city) or navmod.geocode_address(city)
                location = geo.get("location") if isinstance(geo, dict) and isinstance(geo.get("location"), dict) else {}
                la = float(location.get("lat")) if location.get("lat") is not None else None
                lo = float(location.get("lon")) if location.get("lon") is not None else None
                city_name = str(geo.get("name") or city)
            if la is None or lo is None:
                reply = _postprocess_ai_reply("我可以联网查天气。请允许定位权限，或者告诉我城市名。", session)
                _append_turn(session, "assistant", reply)
                return {"action": "speak", "text": reply, "lang": lang}
            try:
                weather = await asyncio.to_thread(fetch_current_weather, la, lo)
                reply = f"我查到{city_name or '你附近'}当前{weather}。"
            except Exception:
                reply = "天气查询失败，请稍后再试。"
            reply = _postprocess_ai_reply(reply, session)
            _append_turn(session, "assistant", reply)
            return {"action": "speak", "text": reply, "lang": lang}
        if tool == "news":
            if not _get_tavily_api_key():
                reply = _postprocess_ai_reply("还没有配置联网检索服务，暂时无法进行实时新闻检索。", session)
                _append_turn(session, "assistant", reply)
                return {"action": "speak", "text": reply, "lang": lang}
            search_query = query or "今天有什么热点"
            try:
                sources = await asyncio.to_thread(fetch_recent_web_sources, search_query, 8)
                reply = await refine_web_answer(query or "今天有什么热点", sources, lang) if sources else ""
                if not (reply or "").strip():
                    items = await asyncio.to_thread(fetch_latest_news_items, 5)
                    titles = [str(item.get("title") or "").strip() for item in items if isinstance(item, dict)]
                    titles = [title for title in titles if title]
                    reply = "我给你简要播报几条最新要闻。" + "。".join(titles[:5]) if titles else "我没能获取到实时新闻，请稍后再试。"
            except Exception:
                reply = "新闻获取失败，请稍后再试。"
            reply = _postprocess_ai_reply(reply, session)
            _append_turn(session, "assistant", reply)
            return {"action": "speak", "text": reply, "lang": lang}
        if tool == "web":
            sources: list[dict] = []
            search_query = str(args.get("query") or "").strip() if isinstance(args, dict) else ""
            if not search_query:
                try:
                    search_query = await llm_web_query_rewrite(query, lang)
                except Exception:
                    search_query = ""
            if not search_query:
                search_query = query
            if not _get_tavily_api_key():
                reply = _postprocess_ai_reply("还没有配置联网检索服务，暂时无法进行实时联网搜索。", session)
                _append_turn(session, "assistant", reply)
                return {"action": "speak", "text": reply, "lang": lang, "web_used": False}
            try:
                sources = await asyncio.to_thread(fetch_recent_web_sources, search_query, 8)
            except Exception:
                sources = []
            reply = ""
            if sources:
                try:
                    reply = await refine_web_answer(query, sources, lang)
                except Exception:
                    reply = ""
            if not (reply or "").strip():
                heads = [str(source.get("title") or "").strip() for source in sources[:6] if isinstance(source, dict)]
                heads = [head for head in heads if head]
                reply = (
                    ("我整理到一些联网线索，但还不足以直接回答你的问题。你可以换个更具体的关键词，或补充时间/地点/对象。" + (" 线索：" + "；".join(heads) if heads else ""))
                    if sources
                    else "我没能从联网检索里找到相关信息。你可以换个关键词，或者告诉我更具体的对象，比如机构名、地点或时间。"
                )
            reply = _postprocess_ai_reply(reply, session)
            _append_turn(session, "assistant", reply)
            return {"action": "speak", "text": reply, "lang": lang, "web_used": True}
        if tool == "navigate":
            destination = str(args.get("destination") or "").strip()
            mode = normalize_nav_mode(str(args.get("mode") or "").strip())
            try:
                la = float(lat) if lat else None
                lo = float(lon) if lon else None
            except Exception:
                la, lo = None, None
            if not destination:
                reply = _postprocess_ai_reply("你想导航去哪里？请直接告诉我目的地。", session)
                _append_turn(session, "assistant", reply)
                return {"action": "speak", "text": reply, "lang": lang}
            if la is None or lo is None:
                reply = _postprocess_ai_reply("开始导航前，我需要你的当前位置。请允许定位权限后再试一次。", session)
                _append_turn(session, "assistant", reply)
                return {"action": "speak", "text": reply, "lang": lang}
            if not _get_amap_api_key():
                reply = _postprocess_ai_reply("还没有配置高德地图接口密钥，暂时无法规划路线。", session)
                _append_turn(session, "assistant", reply)
                return {"action": "speak", "text": reply, "lang": lang}
            try:
                route = await asyncio.to_thread(amap_plan_route, la, lo, destination, mode)
                route["mode_kind"] = "route"
                route["vision_mode"] = True
                route["integrated_navigation"] = True
                reply = str(route.get("summary") or "路线已生成。").strip() + " 我会结合语音识别、地图路线和摄像头避障提醒，持续带你前进。"
                reply = _postprocess_ai_reply(reply, session)
                _append_turn(session, "assistant", reply)
                return {"action": "navigation", "text": reply, "lang": lang, "route": route}
            except RuntimeError as exc:
                err = str(exc)
                if "destination_not_found" in err:
                    reply = f"我没能在高德地图里找到“{destination}”，你可以换一个更完整的地名再试。"
                elif "missing_amap_key" in err:
                    reply = "还没有配置高德地图接口密钥，暂时无法规划路线。"
                else:
                    reply = "路线规划失败了，请换个目的地或稍后再试。"
            except Exception:
                reply = "路线规划失败了，请稍后再试。"
            reply = _postprocess_ai_reply(reply, session)
            _append_turn(session, "assistant", reply)
            return {"action": "speak", "text": reply, "lang": lang}

    reply = routed.get("reply") if isinstance(routed, dict) and isinstance(routed.get("reply"), str) else ""
    if not reply:
        system = "你是灵犀助手。请直接回答用户问题，口语化、简短，只能使用中文，不要使用格式标记。"
        messages = [{"role": "system", "content": system}] + history[-6:] + [{"role": "user", "content": query}]
        reply = await text_llm_call_async(messages, temperature=0.2, top_p=0.8, max_tokens=520, timeout=18)
    reply = _postprocess_ai_reply(reply, session)
    _append_turn(session, "assistant", reply)
    return {"action": "speak", "text": reply, "lang": lang}


@router.post("/api/speech/transcribe")
async def speech_transcribe(
    lang: str = Form("zh-CN"),
    auth_token: str = Form(""),
    audio: UploadFile = File(...),
):
    _require_auth_token(auth_token)
    audio_bytes = await audio.read()
    text = await asyncio.to_thread(_transcribe_audio_bytes, audio_bytes, audio.filename or "speech.webm", lang)
    return {"text": text, "lang": lang}


@router.post("/api/navigation/tick")
async def navigation_tick(lat: str = Form(""), lon: str = Form(""), lang: str = Form("zh-CN"), session_id: str = Form("")):
    session = _get_session(session_id)
    try:
        nav_response = navmod.tick_navigation(session, lat, lon, lang)
    except Exception:
        nav_response = {
            "action": "speak",
            "text": "导航提醒暂时异常，我会继续尝试恢复路线播报。",
            "nav": {"status": "navigating", "active": True},
        }
    if isinstance(nav_response, dict):
        nav_response["lang"] = lang
        return nav_response
    return {"action": "noop", "lang": lang}
@router.get("/api/mouth/tts")
async def mouth_tts(text: str, lang: str = "zh-CN", rate: str = "+6%", pitch: str = "+2Hz", volume: str = "+0%"):
    voice = "zh-CN-XiaoxiaoNeural" if lang.startswith("zh") else "en-US-JennyNeural"
    try:
        clean_text = _tts_clean(text)

        async def gen():
            communicate = edge_tts.Communicate(clean_text, voice, rate=rate, pitch=pitch, volume=volume)
            async for chunk in communicate.stream():
                if chunk["type"] == "audio":
                    yield chunk["data"]

        return StreamingResponse(gen(), media_type="audio/mpeg", headers={"Cache-Control": "no-store"})
    except Exception:
        return Response(status_code=500)
