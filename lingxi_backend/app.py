from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from . import ai, auth, navigation as navmod, shared, vision

_STATIC_DIR = Path(__file__).resolve().parent / "static"
_INDEX_FILE = _STATIC_DIR / "index.html"


@asynccontextmanager
async def app_lifespan(app: FastAPI):
    auth._ensure_auth_db()
    app.state.navigation_runtime = navmod.initialize_navigation(key=shared._get_amap_api_key())
    try:
        app.state.vision_runtime = await vision.preload_models_async()
    except Exception as exc:
        app.state.vision_runtime = {"ready": False, "error": str(exc)}
    try:
        yield
    finally:
        app.state.navigation_runtime = navmod.shutdown_navigation()


def create_app() -> FastAPI:
    app = FastAPI(lifespan=app_lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def disable_cache_for_frontend(request, call_next):
        response = await call_next(request)
        if request.url.path in ("/", "/profile") or request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")

    @app.get("/")
    async def read_index():
        return FileResponse(_INDEX_FILE)

    @app.get("/profile")
    async def read_profile():
        return FileResponse(_INDEX_FILE)

    @app.get("/favicon.ico")
    async def favicon():
        return Response(status_code=204)

    @app.get("/api/health")
    async def health():
        qwen_key = shared._get_qwen_api_key()
        doubao_key = shared._get_doubao_api_key()
        amap_key = shared._get_amap_api_key()
        tavily_key = shared._get_tavily_api_key()
        vision_status = vision.get_model_status()
        navigation_status = navmod.get_runtime_status()
        return {
            "ok": True,
            "llm_configured": bool(qwen_key or doubao_key),
            "base_url": shared.BASE_URL,
            "chat_provider": "doubao" if doubao_key else ("qwen" if qwen_key else ""),
            "qwen_configured": bool(qwen_key),
            "doubao_configured": bool(doubao_key),
            "amap_configured": bool(amap_key or navmod.has_amap_key()),
            "amap_key_source": shared.get_env_source("AMAP_WEB_API_KEY") or shared.get_env_source("AMAP_API_KEY"),
            "amap_key_fingerprint": shared.mask_secret_fingerprint(amap_key),
            "tavily_configured": bool(tavily_key),
            "search_provider": "tavily" if tavily_key else "",
            "qwen_key_source": shared.get_env_source("QWEN_API_KEY") or shared.get_env_source("OPENAI_API_KEY"),
            "tavily_key_source": shared.get_env_source("TAVILY_API_KEY"),
            "qwen_base_url": shared.QWEN_BASE_URL,
            "doubao_base_url": shared.DOUBAO_BASE_URL,
            "chat_model": shared._get_text_model_name(),
            "vision_model": "local_yolo_dual_brain",
            "vision_ready": bool(vision_status.get("ready")),
            "vision_status": vision_status,
            "navigation_initialized": bool(navigation_status.get("initialized")),
            "navigation_status": navigation_status,
            "session_ttl_sec": shared.SESSION_TTL_SEC,
            "max_session_messages": shared.MAX_SESSION_MESSAGES,
        }

    app.include_router(auth.router)
    app.include_router(ai.router)
    return app


app = create_app()
