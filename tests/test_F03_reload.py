# tests/test_F03_reload.py
# CORE_FEATURE: F03
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: worker reload robustness: failure -> recoverable error state, stale recovery, components merge
"""Direct-code proof of the C21 reload flow on a scratch DB - no daemon:
1) a failing make_llm_client writes state=error with ONE sanitized line (no path, no
   stack, no 'Traceback', <= 200 chars), keeps the last progress (never 100 on
   failure) and a new reload is allowed (the old dead thread left state=reloading
   forever and every later reload hit ConflictError);
2) a stale 'reloading' payload (heartbeat older than RELOAD_STALE_S) is recovered by
   reload-status AND never blocks _begin_reload;
3) components merge (union) into a running reload and survive to the ready write."""
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/reload.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries.app_state import app_state_get, app_state_set  # noqa: E402
from services import models_service  # noqa: E402
from shared.constants import RELOAD_STALE_S, WORKER_STATE_KEY  # noqa: E402


def _state() -> dict:
    raw = app_state_get(WORKER_STATE_KEY)
    assert raw is not None, "the worker row is missing"
    return json.loads(raw["value"])


def _wait_state(expected: str, timeout_s: float = 10.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        state = _state()
        if state["state"] == expected:
            return state
        time.sleep(0.02)
    raise AssertionError(f"the worker never reached {expected!r}: {_state()}")


class HostileError(Exception):
    pass


# 1) failing client -> recoverable error state with a sanitized message
def _boom():
    raise HostileError(
        "open('/etc/secret/models_service.py') failed\nTraceback (most recent call last): "
        + "x" * 500)


models_service.RELOAD_TICK_S = 0.01
models_service.make_llm_client = _boom
models_service._reload_progress(["model"])
state = _state()
assert state["state"] == "error", f"a failing rebuild must store state=error: {state}"
assert state["progress"] == 90, f"the LAST progress is kept, never 100 on failure: {state}"
message = state["error"]
assert message, "the error field must carry a message"
assert len(message) <= 200, f"the stored error must stay short: {len(message)}"
assert "/" not in message and "\\" not in message, f"no paths in the stored error: {message}"
assert "Traceback" not in message, f"no stack marker in the stored error: {message}"
assert "\n" not in message, f"the stored error must be ONE line: {message!r}"

# recoverable: a NEW reload starts (no ConflictError) and reaches ready/100
models_service.make_llm_client = lambda: object()   # the rebuild now "succeeds"
assert models_service._begin_reload(["model"]) is True, \
    "an error state must never block a new reload"
state = _wait_state("ready")
assert state["progress"] == 100, f"a successful reload ends at 100: {state}"
assert state["error"] is None, f"a ready row carries no error: {state}"

# 2) stale 'reloading' (crash leftover) -> recovered on read AND never blocks
old = (datetime.now(timezone.utc) - timedelta(seconds=RELOAD_STALE_S + 60)).isoformat(
    timespec="seconds")
app_state_set(WORKER_STATE_KEY, json.dumps({
    "state": "reloading", "progress": 40, "heartbeat": old,
    "components": ["chunking"], "error": None}))
status = models_service.reload_status()
assert status["state"] == "error", f"a stale reloading state must repair on read: {status}"
assert status["error"] == models_service.RELOAD_INTERRUPTED_MESSAGE, status
assert status["progress"] == 40 and status["components"] == ["chunking"], \
    f"the repair keeps progress and components: {status}"
assert models_service._begin_reload(["model"]) is True, \
    "a stale state must never block a reload (ConflictError forever)"
_wait_state("ready")

# 3) components merge (union) into a RUNNING reload and survive to the ready write
models_service.RELOAD_TICK_S = 0.05
assert models_service._begin_reload(["model"]) is True
time.sleep(0.12)   # the row is seeded + the first tick landed (state=reloading)
assert models_service._begin_reload(["chunking"]) is False, \
    "a running reload must MERGE the new components, not start twice"
state = _wait_state("ready")
assert set(state["components"]) == {"model", "chunking"}, \
    f"the union must survive to the ready write: {state}"
assert state["error"] is None, state

print("PASS worker reload (error state recoverable, stale recovery, components merge)")
