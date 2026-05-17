import json
import os
from pathlib import Path


_PROJECT_OVERRIDE_KEYS = {
    "AMAP_WEB_API_KEY",
    "AMAP_API_KEY",
    "QWEN_API_KEY",
    "DOUBAO_API_KEY",
    "DEEPSEEK_API_KEY",
    "TAVILY_API_KEY",
    "LINGXI_DATA_KEY",
    "LINGXI_JWT_SECRET",
    "OPENCLAW_AGENT_ID",
    "OPENCLAW_SESSION_PREFIX",
    "OPENCLAW_GATEWAY_WS_URL",
    "OPENCLAW_OPENAI_BASE_URL",
    "OPENCLAW_MODEL",
}


def _mark_env_source(env_name: str, source: str) -> None:
    os.environ[f"LINGXI_ENV_SOURCE__{env_name}"] = source


def _set_env_value(env_name: str, env_value: str, source: str, override: bool = False) -> None:
    if not env_name:
        return
    if env_name in os.environ and not override:
        if not os.environ.get(f"LINGXI_ENV_SOURCE__{env_name}"):
            _mark_env_source(env_name, "process")
        return
    os.environ[env_name] = env_value
    _mark_env_source(env_name, source)

import uvicorn


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return
    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        env_name = key.strip()
        if not env_name:
            continue
        env_value = value.strip().strip('"').strip("'")
        override = env_name in _PROJECT_OVERRIDE_KEYS
        _set_env_value(env_name, env_value, "dotenv", override=override)


def _load_local_env() -> None:
    root = Path(__file__).resolve().parent
    _load_env_file(root / ".env")


def _load_local_secrets() -> None:
    secret_file = Path(__file__).resolve().parent / ".lingxi_secrets.json"
    if not secret_file.exists():
        return
    try:
        payload = json.loads(secret_file.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(payload, dict):
        return
    data_key = str(payload.get("data_key") or "").strip()
    jwt_secret = str(payload.get("jwt_secret") or "").strip()
    if data_key:
        _set_env_value("LINGXI_DATA_KEY", data_key, "local_secrets", override=False)
    if jwt_secret:
        _set_env_value("LINGXI_JWT_SECRET", jwt_secret, "local_secrets", override=False)


_load_local_env()
_load_local_secrets()

from lingxi_backend import create_app

app = create_app()


if __name__ == "__main__":
    uvicorn.run("main:app", host="0.0.0.0", port=8080, reload=True)
