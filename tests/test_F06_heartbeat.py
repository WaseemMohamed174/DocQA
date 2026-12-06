# tests/test_F06_heartbeat.py
# CORE_FEATURE: F06
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: heartbeat loop idempotence, reload-field preservation, no lost update on the worker key
"""C26 SST proof of the heartbeat contract (J5/J6) on a scratch DB - no server:
start_heartbeat_loop is idempotent (double call = ONE thread), the heartbeat keeps
the reload fields (state/components/error) intact, and a heartbeat read-modify-write
cannot lose a reload write that lands mid-flight (the deterministic interleaving
that motivated the shared worker-state lock)."""
import contextlib
import json
import os
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/heartbeat.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries.app_state import app_state_get, app_state_set  # noqa: E402
from services import jobs_service  # noqa: E402

WORKER_KEY = "worker"


def seed_worker(state: str, progress: int, components: list, error: str | None) -> None:
    app_state_set(WORKER_KEY, json.dumps({
        "state": state, "progress": progress, "heartbeat": datetime.now(timezone.utc).isoformat(),
        "components": components, "error": error,
    }))


def read_worker() -> dict:
    raw = app_state_get(WORKER_KEY)
    return json.loads(raw["value"])


# 1) heartbeat_preserves_reload_fields: the loop must not wipe components/error/state
seed_worker("ready", 42, ["model"], "boom")
jobs_service.heartbeat_worker()
payload = read_worker()
assert payload["state"] == "ready", f"the worker state was wiped: {payload}"
assert payload["components"] == ["model"], f"the reload components were wiped: {payload}"
assert payload["error"] == "boom", f"the reload error was wiped: {payload}"
assert payload["progress"] == 42, f"the last progress was wiped: {payload}"
assert "heartbeat" in payload, "the heartbeat stamp is missing"
assert "active_threads" in payload, "the active_threads field is missing"
print("PASS heartbeat_preserves_reload_fields")

# 2) heartbeat_loop_single_thread (J5): repeated calls start at most ONE thread.
#    The loop keeps ticking for the rest of the process - part 3 silences it.
jobs_service.start_heartbeat_loop()
time.sleep(0.2)
jobs_service.start_heartbeat_loop()
time.sleep(0.2)
jobs_service.start_heartbeat_loop()
time.sleep(0.2)
loops = [t for t in threading.enumerate() if t.name.startswith("docqa-heartbeat")]
assert len(loops) == 1, \
    f"start_heartbeat_loop must be idempotent, found {len(loops)} heartbeat threads"
print("PASS heartbeat_loop_single_thread")

# 3) heartbeat_no_lost_update (J6): a reload write landing BETWEEN the heartbeat's
#    read and its write must survive. The interference is deterministic (events, not
#    luck): on the fixed code the reload writer takes the SAME lock the heartbeat
#    holds, so it is queued until the heartbeat's write completes; on the old code
#    the write lands mid-RMW and the heartbeat's stale payload wipes it. The
#    background loop from part 2 is silenced so ONLY the choreography writes here.
real_heartbeat = jobs_service.heartbeat_worker
lock = getattr(jobs_service, "worker_state_lock", None)
gate = threading.Event()      # heartbeat -> writer: I am inside my read-modify-write
entered = threading.Event()   # writer -> heartbeat: I am about to take the lock
real_get, real_set = jobs_service.app_state_get, jobs_service.app_state_set
state = {"reads": 0}


def racing_get(key: str):
    row = real_get(key)
    state["reads"] += 1
    if key == WORKER_KEY and state["reads"] == 2:
        # the SECOND read happens inside _payload, after the values were captured:
        # from here on, a reload write may land before the heartbeat's write
        gate.set()
        entered.wait(timeout=5)
        time.sleep(0.1)   # let the writer land (old code) or queue on the lock (fixed)
    return row


def reload_writer() -> None:
    gate.wait(timeout=5)
    entered.set()
    # exactly what models_service does on a reload tick, under the same lock
    with (lock if lock is not None else contextlib.nullcontext()):
        real_set(WORKER_KEY, json.dumps({
            "state": "reloading", "progress": 0,
            "heartbeat": datetime.now(timezone.utc).isoformat(),
            "components": ["model"], "error": None,
        }))


seed_worker("ready", 10, ["stale"], None)
jobs_service.heartbeat_worker = lambda *args, **kwargs: None   # silence the loop only
jobs_service.app_state_get = racing_get
writer = threading.Thread(target=reload_writer, daemon=True)
try:
    writer.start()
    real_heartbeat()
    writer.join(timeout=5)
finally:
    jobs_service.app_state_get = real_get
    jobs_service.heartbeat_worker = real_heartbeat
final = read_worker()
assert final["components"] == ["model"], \
    f"LOST UPDATE: the heartbeat wiped the reload fields mid-flight: {final}"
assert final["state"] == "reloading", \
    f"LOST UPDATE: the heartbeat rolled the reload state back: {final}"
print("PASS heartbeat_no_lost_update")

print("PASS heartbeat (preserved fields / idempotent loop / no lost update)")
