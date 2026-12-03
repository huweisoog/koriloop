"""FastAPI application factory, lifespan initialization, and static asset serving."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend import db
from backend.api.routes import router as api_router
from backend.auth import PUBLIC_API_PATHS, is_request_authenticated
from backend.config import AppConfig, ensure_data_dirs, get_config
from backend.services.asr_service import AsrService
from backend.services.deepseek_coach import DeepSeekCoach
from backend.services.tts_service import TtsService


def create_app(
    config: AppConfig | None = None,
    coach: Any = None,
    tts_service: Any = None,
    asr_service: Any = None,
) -> FastAPI:
    """Create a configured KoriLoop FastAPI instance with isolated dependencies."""
    cfg = config or get_config()

    coach_svc = (
        coach
        if coach is not None
        else DeepSeekCoach(
            api_key=cfg.deepseek_api_key,
            base_url=cfg.deepseek_base_url,
            model=cfg.deepseek_model,
        )
    )
    tts_svc = (
        tts_service
        if tts_service is not None
        else TtsService(
            cache_dir=cfg.tts_cache_dir,  # type: ignore[arg-type]
            default_voice=cfg.tts_voice,
            default_rate=cfg.tts_rate,
        )
    )
    asr_svc = (
        asr_service
        if asr_service is not None
        else AsrService(
            recordings_dir=cfg.recordings_dir,  # type: ignore[arg-type]
            model_size=cfg.whisper_model,
            hf_endpoint=cfg.hf_endpoint,
        )
    )

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        ensure_data_dirs(cfg)
        db.init_db(cfg.db_path, seed=True, config=cfg)  # type: ignore[arg-type]

        conn = db.get_connection(cfg.db_path)  # type: ignore[arg-type]
        try:
            settings = db.get_settings_dict(conn, cfg)
        finally:
            conn.close()

        if hasattr(app_instance.state.coach, "configure"):
            app_instance.state.coach.configure(
                api_key=settings["deepseek_api_key"],
                base_url=settings["deepseek_base_url"],
                model=settings["deepseek_model"],
            )
        if hasattr(app_instance.state.tts_service, "configure"):
            app_instance.state.tts_service.configure(
                default_voice=settings["tts_voice"],
                default_rate=settings["tts_rate"],
            )
        if hasattr(app_instance.state.asr_service, "configure"):
            app_instance.state.asr_service.configure(
                model_size=settings["whisper_model"],
                hf_endpoint=settings["hf_endpoint"],
            )

        yield

    app_instance = FastAPI(
        title="KoriLoop",
        description="Local Korean speaking & listening coaching system",
        version="0.1.0",
        lifespan=lifespan,
    )
    app_instance.state.config = cfg
    app_instance.state.coach = coach_svc
    app_instance.state.tts_service = tts_svc
    app_instance.state.asr_service = asr_svc

    @app_instance.middleware("http")
    async def access_gate_middleware(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if (
            cfg.access_token
            and path.startswith("/api/")
            and path not in PUBLIC_API_PATHS
            and not is_request_authenticated(request, cfg.access_token)
        ):
            return JSONResponse(
                {"detail": "Access token required", "auth_required": True},
                status_code=401,
            )
        return await call_next(request)

    app_instance.include_router(api_router, prefix="/api")

    frontend_dir = Path(cfg.frontend_dir)  # type: ignore[arg-type]

    @app_instance.get("/", include_in_schema=False)
    def serve_index() -> Any:
        index_path = frontend_dir / "index.html"
        if index_path.is_file():
            return FileResponse(index_path)
        return JSONResponse({"detail": "Frontend not found"}, status_code=404)

    @app_instance.get("/manifest.json", include_in_schema=False)
    def serve_manifest() -> Any:
        manifest_path = frontend_dir / "manifest.json"
        if manifest_path.is_file():
            return FileResponse(manifest_path, media_type="application/manifest+json")
        return JSONResponse({"detail": "Manifest not found"}, status_code=404)

    css_dir = frontend_dir / "css"
    if css_dir.is_dir():
        app_instance.mount("/css", StaticFiles(directory=css_dir), name="css")

    js_dir = frontend_dir / "js"
    if js_dir.is_dir():
        app_instance.mount("/js", StaticFiles(directory=js_dir), name="js")

    return app_instance


app = create_app()
