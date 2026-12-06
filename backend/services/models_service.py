# ============== [MODEL REGISTRY SERVICE] ==============
# LFM3-only model registry (FR-06/FR-15): installed lfm3* tags from the daemon, the
# current tag from selection.json, and the guarded select that rejects any non-LFM3
# name and reloads the worker with a progress bar (FR-13/FR-15).

import json
import os
import threading
import time
from datetime import datetime, timezone

from core.config import load_selected_model, SELECTION_FILE
from core.errors import ModelNotInstalledError, readable_error
from core.logging import get_logger
from database.queries.app_state import app_state_get, app_state_set
from services.ai.clients import make_llm_client, validate_lfm3_tag
from services import live_metrics
from services.jobs_service import worker_state_lock   # C26 (J6): shared writer lock
from shared.constants import (
    DEFAULT_MODEL,
    LFM3_MODEL_PREFIX,
    RELOAD_STALE_S,
    RELOAD_TICK_S,
    WORKER_STATE_KEY,
)

logger = get_logger("models")

_reload_lock = threading.Lock()

# C21: the message stored when a stale 'reloading' state is recovered - one clean
# line, no path, no stack (the same contract as readable_error output).
RELOAD_INTERRUPTED_MESSAGE = "reload interrupted - the app restarted mid-reload"


def models_overview() -> dict:
    """The /api/models payload with ONE daemon call (C23, 2f): reachable = the list
    call itself succeeded (the old route made TWO list calls - health + tags). The
    response fields stay (model, default, ollama_reachable, lfm3_tags) + the additive model_loaded."""
    client = None
    try:
        client = make_llm_client()
        tags = client.list_models()
        reachable = True
    except Exception as exc:
        logger.warning("could not list models: %s", exc)
        tags, reachable = [], False
    # v2: is the model IN MEMORY right now (GET /api/ps)? The badge dot is green only then and
    # a red pulse otherwise (not started yet, or unloaded after keep_alive). Additive field.
    loaded = False
    if live_metrics.is_generating():
        # a call is streaming RIGHT NOW: the model is in memory by definition. A busy CPU daemon
        # can answer /api/ps late, and that must never turn the dot red in the middle of a run.
        reachable, loaded = True, True
    elif reachable and client is not None:
        try:
            loaded = bool(getattr(client, "loaded_quiet", lambda: False)())
        except Exception:
            loaded = False
    return {
        "model": load_selected_model(),
        "default": DEFAULT_MODEL,
        "ollama_reachable": reachable,
        "model_loaded": loaded,
        "lfm3_tags": [t for t in tags if t.startswith(LFM3_MODEL_PREFIX)],
    }


def apply_model(model: str) -> dict:
    """THE one model switch (B1, C16): validate with the strict tag regex, check the
    daemon actually has the tag (C17: 400 MODEL_NOT_INSTALLED, never a silent pull,
    FR-10), write selection.json ATOMICALLY (the source of truth, FR-11 shape
    {"model": "<tag>"}), mirror the tag into the settings.model.name app_state row,
    then start the worker reload. /api/models/select AND PUT /api/settings (model.name)
    both land HERE, so the running model can never diverge from the stored one.
    A rejection happens BEFORE any write: state stays untouched."""
    validate_lfm3_tag(model)
    warnings = _verify_installed(model)
    _write_selection(model)
    app_state_set("settings.model.name", model)
    started = _begin_reload(["model"])
    return {"model": model, "reload_started": started, "warnings": warnings}


def _verify_installed(model: str) -> list[str]:
    """C17 (1.2) + C23 (2f): ONE daemon call - the list IS the reachability probe.
    [] when the daemon has the tag; ["could not verify the tag"] when the daemon is
    unreachable (a syntactically valid tag is then accepted - an offline owner may
    still edit settings); ModelNotInstalledError when the daemon answered and the tag
    is missing."""
    try:
        installed = make_llm_client().list_models()
    except ModelNotInstalledError:
        raise
    except Exception as error:
        logger.info("could not verify the tag against the daemon: %s", error)
        return ["could not verify the tag"]
    if model not in installed:
        raise ModelNotInstalledError(
            f"model '{model}' is not installed - run: ollama pull {model}")
    return []


def _write_selection(model: str) -> None:
    """selection.json (FR-11): exactly {"model": "<tag>"}, written atomically - a temp
    file in the same directory + os.replace, so a crash never leaves a torn file."""
    SELECTION_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = SELECTION_FILE.with_name(SELECTION_FILE.name + ".tmp")
    tmp.write_text(json.dumps({"model": model}, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, SELECTION_FILE)


def select_model(model: str) -> dict:
    """Guarded select (FR-06): anything not matching lfm3* is REJECTED."""
    return apply_model(model)


def reload_status() -> dict:
    """FR-13 poll payload. C21 keeps progress/state AND adds "error" (None or one
    sanitized line) and "components" (what the running reload covers) - additive
    only, no existing field changed or removed. A stale 'reloading' state (crash
    leftover, heartbeat older than RELOAD_STALE_S) is repaired ON READ so the UI
    banner clears and a new reload is allowed."""
    raw = app_state_get(WORKER_STATE_KEY)
    parsed: dict = {}
    if raw is not None:
        try:
            parsed = json.loads(raw["value"])
        except (ValueError, KeyError, TypeError):
            parsed = {}
    if parsed.get("state") == "reloading" and _heartbeat_stale(parsed):
        recover_stale_reload()
        return reload_status()   # one re-read: the row now carries the error state
    data = {"progress": _safe_progress(parsed),
            "state": parsed.get("state", "starting"),
            "error": parsed.get("error") or None,
            "components": [str(c) for c in (parsed.get("components") or [])]}
    # a READY worker is DONE - the startup heartbeat writes ready/progress:0,
    # which hangs any client that is waiting for progress >= 100
    if data["state"] == "ready":
        data["progress"] = 100
    return data


def _safe_progress(parsed: dict) -> int:
    try:
        return int(parsed.get("progress", 0))
    except (ValueError, TypeError):
        return 0


def _heartbeat_stale(parsed: dict) -> bool:
    """C21: True when the payload says 'reloading' but its heartbeat is older than
    RELOAD_STALE_S - or the heartbeat is missing/unparsable: a payload that cannot
    prove freshness is treated as dead. A live reload cannot trip this: the jobs
    heartbeat loop rewrites the row (fresh heartbeat) every HEARTBEAT_INTERVAL_S."""
    if parsed.get("state") != "reloading":
        return False
    try:
        age = (datetime.now(timezone.utc)
               - datetime.fromisoformat(str(parsed.get("heartbeat")))).total_seconds()
    except (ValueError, TypeError):
        return True
    return age > RELOAD_STALE_S


def recover_stale_reload() -> bool:
    """C21: a crash mid-reload leaves state=reloading with a frozen heartbeat - every
    later reload then died on ConflictError and the UI banner hung forever. Called at
    startup (main.py) and on read (reload-status): mark it error - one readable line,
    no path, no stack - keep the last progress/components and allow a new reload.
    C26 (J6): the read-modify-write holds the shared worker-state lock."""
    with worker_state_lock:
        raw = app_state_get(WORKER_STATE_KEY)
        if raw is None:
            return False
        try:
            parsed = json.loads(raw["value"])
        except (ValueError, KeyError, TypeError):
            return False
        if not _heartbeat_stale(parsed):
            return False
        app_state_set(WORKER_STATE_KEY, _reload_payload(
            _safe_progress(parsed), "error", [str(c) for c in (parsed.get("components") or [])],
            RELOAD_INTERRUPTED_MESSAGE))
    logger.warning("recovered a stale 'reloading' state (heartbeat older than %ss)", RELOAD_STALE_S)
    return True


def begin_reload_quietly(components: list[str]) -> bool:
    """Best-effort reload start for the settings PUT path: a reload already running is
    fine (C21: the new components are MERGED into it and it picks up the newest
    values) - never raise to the caller."""
    try:
        return _begin_reload(components)
    except Exception as exc:  # defensive: the settings path must never 500 on this
        logger.info("reload not started: %s", exc)
        return False


def _begin_reload(components: list[str]) -> bool:
    """The worker reload with a progress bar (FR-13/FR-15): app_state.worker counts
    while the client is rebuilt; the UI polls /api/settings/reload-status. C21: the
    callers pass the COMPONENTS the reload covers; while one reload runs, another
    request MERGES its components into the running payload (union) instead of dying
    on ConflictError - the banner then names every affected component. A stale
    'reloading' state is recovered first, so it can never block a reload."""
    components = [str(c) for c in dict.fromkeys(components) if c]   # dedupe, keep order
    with _reload_lock:
        # C26 (J6): the read-modify-write on the shared 'worker' key is atomic
        # against the jobs heartbeat through the reentrant worker-state lock.
        with worker_state_lock:
            raw = app_state_get(WORKER_STATE_KEY)
            parsed: dict = {}
            if raw is not None:
                try:
                    parsed = json.loads(raw["value"])
                except (ValueError, KeyError, TypeError):
                    parsed = {}
            if parsed.get("state") == "reloading" and not _heartbeat_stale(parsed):
                _merge_components(parsed, components)
                logger.info("reload already running - merged components %s", components)
                return False
            if _heartbeat_stale(parsed):
                recover_stale_reload()
            # C21: seed the row with THIS reload's components (progress 0) - the previous
            # ready row's components must not leak into the new reload's union, and the
            # banner flips to 'reloading' the moment the request lands.
            app_state_set(WORKER_STATE_KEY, _reload_payload(0, "reloading", components))
        thread = threading.Thread(target=_reload_progress, args=(components,), daemon=True)
        thread.start()
        logger.info("worker reload started for %s", components)
        return True


def _merge_components(parsed: dict, components: list[str]) -> None:
    """C21 (2e): two fast PUTs (chunking then model) land while ONE reload runs - the
    union is stored immediately so the banner names BOTH; the running thread keeps the
    union on every tick by re-reading the stored components. C26 (J6): under the
    shared lock (reentrant - the caller may already hold it)."""
    union = [str(c) for c in dict.fromkeys([*(parsed.get("components") or []), *components]) if c]
    with worker_state_lock:
        app_state_set(WORKER_STATE_KEY, _reload_payload(_safe_progress(parsed), "reloading", union))


def _union_components(own: list[str]) -> list[str]:
    """The components for this tick: whatever the stored row carries (a concurrent
    merge may have widened it) plus this thread's own - order-stable, deduped."""
    raw = app_state_get(WORKER_STATE_KEY)
    stored: list = []
    if raw is not None:
        try:
            stored = list(json.loads(raw["value"]).get("components") or [])
        except (ValueError, KeyError, TypeError):
            stored = []
    return [str(c) for c in dict.fromkeys([*stored, *own]) if c]


def _reload_progress(components: list[str]) -> None:
    """C21 (2a/2d): the thread can NO LONGER die silently - progress ticks to 90 while
    the client is rebuilt; progress 100 + state ready is written ONLY after
    make_llm_client() actually succeeded; any failure writes state=error with ONE
    sanitized line (readable_error: no path, no stack, <= 200 chars), keeps the last
    progress and ALLOWS a new reload (the old dead thread left state=reloading
    forever and every later reload hit ConflictError with a hanging banner)."""
    progress = 0
    try:
        for step in range(1, 10):   # 9 ticks x RELOAD_TICK_S - 100 comes only AFTER success
            progress = step * 10
            with worker_state_lock:   # C26 (J6): read-union-write stays atomic vs the heartbeat
                app_state_set(WORKER_STATE_KEY,
                              _reload_payload(progress, "reloading", _union_components(components)))
            time.sleep(RELOAD_TICK_S)
        make_llm_client()
        done = _union_components(components)
        with worker_state_lock:
            app_state_set(WORKER_STATE_KEY, _reload_payload(100, "ready", done))
        logger.info("worker reload finished for %s", done)
    except Exception as exc:
        message = readable_error(exc)
        with worker_state_lock:
            app_state_set(WORKER_STATE_KEY,
                          _reload_payload(progress, "error", _union_components(components), message))
        logger.warning("worker reload failed: %s", message)


def _reload_payload(progress: int, state: str, components: list[str],
                    error: str | None = None) -> str:
    """The worker row: state/progress/heartbeat (FR-13) + the C21 additions
    components[] (what this reload covers) and error (None, or ONE sanitized line)."""
    return json.dumps({
        "state": state,
        "progress": int(progress),
        "heartbeat": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "components": [str(c) for c in components],
        "error": error,
    })
