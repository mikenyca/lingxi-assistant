import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient


class MainStartupIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        os.environ["LINGXI_DATA_KEY"] = "integration-test-data-key"
        os.environ["LINGXI_JWT_SECRET"] = "integration-test-jwt-secret-0123456789abcdef"
        os.environ["LINGXI_DB_PATH"] = str(Path(self.temp_dir.name) / "lingxi-startup.db")

        import lingxi_backend.navigation as navigation_module
        import main

        self.navmod = importlib.reload(navigation_module)
        self.main = importlib.reload(main)

    def tearDown(self):
        try:
            self.temp_dir.cleanup()
        except PermissionError:
            pass

    def test_main_can_load_local_secrets_file_when_env_missing(self):
        old_data_key = os.environ.pop("LINGXI_DATA_KEY", None)
        old_jwt_secret = os.environ.pop("LINGXI_JWT_SECRET", None)
        try:
            with patch("pathlib.Path.exists", return_value=True), patch(
                "pathlib.Path.read_text",
                return_value='{"data_key":"local-data-key","jwt_secret":"local-jwt-secret"}',
            ):
                self.main._load_local_secrets()
            self.assertEqual(os.environ.get("LINGXI_DATA_KEY"), "local-data-key")
            self.assertEqual(os.environ.get("LINGXI_JWT_SECRET"), "local-jwt-secret")
        finally:
            if old_data_key is None:
                os.environ.pop("LINGXI_DATA_KEY", None)
            else:
                os.environ["LINGXI_DATA_KEY"] = old_data_key
            if old_jwt_secret is None:
                os.environ.pop("LINGXI_JWT_SECRET", None)
            else:
                os.environ["LINGXI_JWT_SECRET"] = old_jwt_secret

    def test_main_can_load_dotenv_file_when_env_missing(self):
        old_amap = os.environ.pop("AMAP_WEB_API_KEY", None)
        old_agent = os.environ.pop("OPENCLAW_AGENT_ID", None)
        try:
            with patch("pathlib.Path.exists", return_value=True), patch(
                "pathlib.Path.read_text",
                return_value='AMAP_WEB_API_KEY=dotenv-amap-key\nOPENCLAW_AGENT_ID="dotenv-agent"\n',
            ):
                self.main._load_local_env()
            self.assertEqual(os.environ.get("AMAP_WEB_API_KEY"), "dotenv-amap-key")
            self.assertEqual(os.environ.get("OPENCLAW_AGENT_ID"), "dotenv-agent")
        finally:
            if old_amap is None:
                os.environ.pop("AMAP_WEB_API_KEY", None)
            else:
                os.environ["AMAP_WEB_API_KEY"] = old_amap
            if old_agent is None:
                os.environ.pop("OPENCLAW_AGENT_ID", None)
            else:
                os.environ["OPENCLAW_AGENT_ID"] = old_agent

    def test_main_dotenv_overrides_stale_project_key_from_process(self):
        old_amap = os.environ.get("AMAP_WEB_API_KEY")
        old_source = os.environ.get("LINGXI_ENV_SOURCE__AMAP_WEB_API_KEY")
        os.environ["AMAP_WEB_API_KEY"] = "stale-process-key"
        try:
            with patch("pathlib.Path.exists", return_value=True), patch(
                "pathlib.Path.read_text",
                return_value='AMAP_WEB_API_KEY=dotenv-fresh-key\n',
            ):
                self.main._load_local_env()
            self.assertEqual(os.environ.get("AMAP_WEB_API_KEY"), "dotenv-fresh-key")
            self.assertEqual(os.environ.get("LINGXI_ENV_SOURCE__AMAP_WEB_API_KEY"), "dotenv")
        finally:
            if old_amap is None:
                os.environ.pop("AMAP_WEB_API_KEY", None)
            else:
                os.environ["AMAP_WEB_API_KEY"] = old_amap
            if old_source is None:
                os.environ.pop("LINGXI_ENV_SOURCE__AMAP_WEB_API_KEY", None)
            else:
                os.environ["LINGXI_ENV_SOURCE__AMAP_WEB_API_KEY"] = old_source

    def test_navigation_accepts_amap_web_api_key_name(self):
        old_key = os.environ.get("AMAP_WEB_API_KEY")
        os.environ["AMAP_WEB_API_KEY"] = "integration-amap-key"
        try:
            self.assertEqual(self.navmod._nav_key(), "integration-amap-key")
            self.assertTrue(self.navmod.has_amap_key())
        finally:
            if old_key is None:
                os.environ.pop("AMAP_WEB_API_KEY", None)
            else:
                os.environ["AMAP_WEB_API_KEY"] = old_key

    def test_main_lifespan_initializes_navigation_and_brain_route_is_available(self):
        with TestClient(self.main.app) as client:
            health = client.get("/api/health")
            self.assertEqual(health.status_code, 200, health.text)
            health_payload = health.json()
            self.assertTrue(health_payload["navigation_initialized"])
            self.assertTrue(health_payload["navigation_status"]["initialized"])
            self.assertGreaterEqual(health_payload["navigation_status"]["startup_count"], 1)
            self.assertIn("classify_model_loaded", health_payload["vision_status"])
            self.assertIn("amap_key_source", health_payload)
            self.assertIn("amap_key_fingerprint", health_payload)

            guest = client.post("/api/auth/guest", data={"guest_session_id": "startup-nav-user"})
            self.assertEqual(guest.status_code, 200, guest.text)
            token = guest.json()["token"]

            brain = client.post(
                "/api/brain",
                data={
                    "auth_token": token,
                    "session_id": "startup-nav-session",
                    "transcript": "开启导航模块，带我去人民广场",
                },
            )
            self.assertEqual(brain.status_code, 200, brain.text)
            brain_payload = brain.json()
            self.assertEqual(brain_payload["action"], "speak")
            self.assertEqual(brain_payload["nav"]["status"], "awaiting_origin")
            self.assertIn("位置", brain_payload["text"])

            tick = client.post("/api/navigation/tick", data={"session_id": "startup-nav-session"})
            self.assertEqual(tick.status_code, 200, tick.text)
            self.assertEqual(tick.json()["action"], "noop")

            runtime_status = self.navmod.get_runtime_status()
            self.assertTrue(runtime_status["initialized"])

        shutdown_status = self.navmod.get_runtime_status()
        self.assertFalse(shutdown_status["initialized"])
        self.assertGreaterEqual(shutdown_status["shutdown_count"], 1)


if __name__ == "__main__":
    unittest.main()
