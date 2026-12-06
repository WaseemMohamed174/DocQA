# ============== [SETTINGS + MODELS + STATS ROUTES] ==============

from fastapi import APIRouter

from core.errors import ValidationError
from schemas.requests import ModelSelectRequest, SettingsReset, SettingsUpdate
from services import models_service, settings_service, stats_service

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/settings")
def get_settings():
    ui = {
        "theme": settings_service.get_value("ui.theme"),
        "language": settings_service.get_value("ui.language"),
    }
    return {"ok": True, "data": {"groups": settings_service.groups(), "ui": ui}, "error": None}


@router.put("/settings")
def put_setting(request: SettingsUpdate):
    # C16: the service owns the change detection (no-op writes never report a restart,
    # B6) and the reload start; warnings[] carries the host privacy notice (B3).
    result = settings_service.update(request.key, request.value)
    return {"ok": True,
            "data": {"key": request.key,
                     "restart_required": result["restart_required"],
                     "warnings": result["warnings"],
                     "reload_started": result["reload_started"]},
            "error": None}


@router.post("/settings/reset")
def reset_settings(request: SettingsReset):
    if request.all:
        result = settings_service.reset_everything()
        return {"ok": True,
                "data": {"reset": "all",
                         "restart_required": result["restart_required"],
                         "warnings": result["warnings"],
                         "reload_started": result["reload_started"]},
                "error": None}
    if not request.key:
        raise ValidationError("provide a key or all: true")
    result = settings_service.reset_one(request.key)
    return {"ok": True,
            "data": {"key": request.key,
                     "restart_required": result["restart_required"],
                     "warnings": result["warnings"],
                     "reload_started": result["reload_started"]},
            "error": None}


@router.get("/settings/reload-status")
def reload_status():
    return {"ok": True, "data": models_service.reload_status(), "error": None}


@router.get("/models")
def get_models():
    # C23 (2f): ONE daemon call for the whole payload (reachable = the list call itself)
    return {"ok": True, "data": models_service.models_overview(), "error": None}


@router.post("/models/select")
def select_model(request: ModelSelectRequest):
    return {"ok": True, "data": models_service.select_model(request.model), "error": None}


@router.get("/stats")
def get_stats(run_id: str | None = None, historical: bool = False,
              limit: int | None = None, offset: int = 0):
    """C32 (D8-ب/د): an unknown run_id answers the SAME 404 envelope on both the
    live and the historical shape; the historical listing gains optional limit/offset
    (bounded + clamped in the query layer; the {items, total} shape is unchanged)."""
    if historical:
        return {"ok": True, "data": stats_service.historical(run_id, limit, offset),
                "error": None}
    return {"ok": True, "data": stats_service.live_stats(run_id), "error": None}


