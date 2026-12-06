# ============== [APP] ==============
# The FastAPI entry point: routers, /api/health (the Launcher health check), the
# global error handler (Backend/03 section 7), baseline security headers, and the
# single-file UI served from frontend/ (one service, one port - Backend/04).

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from api import documents, generate, runs, settings
from core.config import frontend_dir
from core.errors import AppError
from core.logging import configure, get_logger
from services import jobs_service, stats_service
from shared.constants import CODE_INTERNAL

configure()
logger = get_logger("main")

app = FastAPI(title="DocQA", version="2.0.0", docs_url="/docs", redoc_url=None)

app.include_router(documents.router)
app.include_router(generate.router)
app.include_router(runs.router)
app.include_router(settings.router)


@app.get("/api/health")
def health():
    """Worker heartbeat + Ollama reachability (FR-09 banner + FR-33 heartbeat)."""
    from services.ai.clients import make_llm_client
    reachable = False
    model_present = False
    try:
        client = make_llm_client()
        reachable = client.health()
        if reachable:
            model_present = client.model in client.list_models()
    except Exception as exc:
        logger.warning("health ollama probe failed: %s", exc)
    return {
        "ok": True,
        "data": {
            "api": "ok",
            "version": "2.0.0",
            "worker_alive": jobs_service.worker_alive(),
            "worker_state": jobs_service._current_state(),
            "ollama": {"reachable": reachable, "model_present": model_present},
        },
        "error": None,
    }


@app.websocket("/ws/stats")
async def ws_stats(websocket: WebSocket):
    """Live stats push (FR-31): one payload immediately, then every WS_PUSH_INTERVAL_S
    while connected; same-origin only (WORKFLOW section 10) - a foreign Origin header
    is rejected. The browser measures ui_fps itself; it never travels over the socket."""
    import asyncio

    from shared.constants import WS_PUSH_INTERVAL_S

    origin = websocket.headers.get("origin")
    if origin:
        host = websocket.headers.get("host", "")
        if host and origin not in (f"http://{host}", f"https://{host}"):
            await websocket.close(code=1008)
            return
    await websocket.accept()
    try:
        while True:
            await websocket.send_json(stats_service.live_stats())
            try:
                await asyncio.wait_for(websocket.receive_text(), timeout=WS_PUSH_INTERVAL_S)
            except asyncio.TimeoutError:
                continue
    except WebSocketDisconnect:
        return
    except Exception:
        return


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError):
    return JSONResponse(
        status_code=exc.http_status,
        content={"ok": False, "data": None,
                 "error": {"code": exc.code, "message": exc.user_message}},
    )


@app.exception_handler(Exception)
async def unexpected_handler(request: Request, exc: Exception):
    logger.exception("unexpected error")
    return JSONResponse(
        status_code=500,
        content={"ok": False, "data": None,
                 "error": {"code": CODE_INTERNAL, "message": "unexpected error"}},
    )


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    # the UI ships one inline <style> and one inline <script> - 'unsafe-inline' is
    # scoped to exactly those two directives, everything else is locked to 'self'
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    )
    return response


@app.on_event("startup")
async def startup():
    from database.init_db import initialize
    initialize()
    # C29 (F12/D1): the one-time selection.json migration - a legacy {"backend": ...}
    # file (or any hostile content) collapses to the canonical {"model": <tag>} shape
    # before anything reads it. Any failure is a WARNING: a broken model file must
    # never keep the server down (load_selected_model tolerates it too).
    from core import config as core_config
    try:
        migrated = core_config.migrate_selection_file()
        if migrated:
            logger.info("selection.json migration ok (model=%s)", migrated)
    except Exception as exc:
        logger.warning("selection.json migration skipped: %s", exc)
    jobs_service.recover_stale()
    from services import models_service
    models_service.recover_stale_reload()   # C21: a crash mid-reload must not hang the banner
    jobs_service.start_heartbeat_loop()


_STATIC = frontend_dir() / "static"
if _STATIC.is_dir():
    app.mount("/static", StaticFiles(directory=str(_STATIC)), name="static")


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """Browsers ask for /favicon.ico on their own - answer with the same D icon."""
    icon = _STATIC / "favicon.svg"
    if not icon.is_file():
        return JSONResponse(status_code=404, content={"ok": False, "data": None,
                             "error": {"code": "NOT_FOUND", "message": "no icon"}})
    return FileResponse(icon, media_type="image/svg+xml")


@app.get("/")
def index():
    index_file = frontend_dir() / "index.html"
    if not index_file.is_file():
        return JSONResponse(status_code=404, content={"ok": False, "data": None,
                             "error": {"code": "NOT_FOUND", "message": "UI not built"}})
    return FileResponse(index_file, media_type="text/html")
