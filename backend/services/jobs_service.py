# ============== [JOBS SERVICE] ==============
# The background execution model (FR-33): a FastAPI endpoint inserts a jobs row and
# spawns a threading.Thread; cancellation is cooperative through jobs.status; one job
# at a time; the heartbeat lives in app_state for /api/health (R7.Q12-Q16). No Celery,
# no Redis.

import threading
import time
from datetime import datetime, timezone

from core.errors import ConflictError, readable_error
from core.logging import get_logger
from database.queries import jobs as jobs_queries
from database.queries.app_state import app_state_get, app_state_set
from shared.constants import (
    HEARTBEAT_INTERVAL_S,
    HEARTBEAT_STALE_S,
    WORKER_STATE_KEY,
)

logger = get_logger("jobs")

_threads: set[str] = set()
_thread_lanes: dict[str, str] = {}   # job id -> 'ingest' | 'generate' (uploads never block generation)
_threads_lock = threading.Lock()


def _lane_of(job_id: str) -> str:
    row = jobs_queries.jobs_get_by_id(job_id)
    return "ingest" if row is not None and row["kind"] == "ingest" else "generate"

# C26 (J1): the admission lock - ONE process-wide gate around spawn's decision, so
# concurrent routes can never interleave check-then-act anymore.
_admission_lock = threading.Lock()

# C26 (J6): the 'worker' app_state key has TWO writer families - the jobs heartbeat
# here and the model reload in models_service. EVERY read-modify-write on the key
# holds THIS lock; reentrant because the reload paths nest (begin -> stale recovery).
worker_state_lock = threading.RLock()

# C26 (J5): the heartbeat loop is a process singleton.
_heartbeat_thread: threading.Thread | None = None
_heartbeat_lock = threading.Lock()


def spawn(job_id: str, target) -> None:
    """Start ONE background thread for the job. One job at a time (R7.Q16).
    C26 (J1): the admission is ATOMIC - one lock plus jobs_try_admit's single
    UPDATE ... WHERE NOT EXISTS transaction; a loser deletes its own queued row, so
    a conflict can never leave an orphan 'queued' job behind. C26 (J2/Q1): a live
    thread still closing after a cancel ALSO blocks a new job - 409 with the old
    message while rows are active, "the previous job is still stopping" otherwise.
    C26 (J8): a failing thread.start() marks the job failed instead of leaving a
    'running' row and a ghost id behind."""
    with _admission_lock:
        lane = _lane_of(job_id)
        lane_threads = [j for j in list(_threads) if _thread_lanes.get(j, "generate") == lane]
        if lane_threads:
            # a live thread in THIS lane means: a running job (its DB row answers with the
            # classic message) or a cancelled job still finishing (no active row
            # left -> the Q1 message). Either way this request cannot start now.
            if jobs_queries.jobs_active_count(exclude=job_id, lane=lane) > 0:
                jobs_queries.jobs_delete_queued(job_id)
                raise ConflictError("another job is already queued or running - cancel it first")
            jobs_queries.jobs_delete_queued(job_id)
            raise ConflictError("the previous job is still stopping - try again in a moment")
        if not jobs_queries.jobs_try_admit(job_id):
            raise ConflictError("another job is already queued or running - cancel it first")
        thread = threading.Thread(target=_run_wrapped, args=(job_id, target), daemon=True)
        with _threads_lock:
            _threads.add(job_id)
            _thread_lanes[job_id] = lane
        try:
            thread.start()
        except Exception as exc:
            with _threads_lock:
                _threads.discard(job_id)
                _thread_lanes.pop(job_id, None)
            jobs_queries.jobs_update_status(job_id, "failed", readable_error(exc))
            raise


def ensure_free(lane: str = "generate") -> None:
    """C26 (J1): routes call this BEFORE inserting any rows - a busy worker answers
    the standard 409 before anything is written. spawn() stays the atomic backstop
    for the race between this pre-check and the spawn. The check is per LANE: an upload
    ('ingest') is accepted while a generation runs, and vice-versa."""
    if jobs_queries.jobs_active_count(lane=lane) > 0:
        raise ConflictError("another job is already queued or running - cancel it first")


def active_count() -> int:
    """C26 (Q1): the honest worker load for /api/jobs - DB queued/running rows UNION
    live threads (a cancelled job whose thread is still closing keeps the worker
    busy). The response shape is unchanged; only the number became truthful."""
    with _threads_lock:
        live = set(_threads)
    return len(live | set(jobs_queries.jobs_active_ids()))


def cancel(job_id: str) -> bool:
    return jobs_queries.jobs_cancel(job_id)


def heartbeat_worker(state: str | None = None) -> None:
    """Refresh the worker heartbeat, PRESERVING the current state unless asked
    (a reload in progress must not be overwritten by the loop). C26 (J6): the
    read-modify-write on the 'worker' key is atomic against the reload writers
    through the shared worker_state_lock."""
    with worker_state_lock:
        if state is None:
            state = _current_state()
        app_state_set(WORKER_STATE_KEY, _payload(state))


def _current_state() -> str:
    raw = app_state_get(WORKER_STATE_KEY)
    if raw is None:
        return "ready"
    try:
        import json
        return json.loads(raw["value"]).get("state", "ready")
    except (ValueError, KeyError):
        return "ready"


def start_heartbeat_loop() -> None:
    """C26 (J5): idempotent - repeated (or racing) calls start at most ONE heartbeat
    thread per process instead of one thread per call."""
    global _heartbeat_thread
    with _heartbeat_lock:
        if _heartbeat_thread is not None and _heartbeat_thread.is_alive():
            return
        _heartbeat_thread = threading.Thread(target=_heartbeat_loop, daemon=True,
                                             name="docqa-heartbeat")
        _heartbeat_thread.start()


def worker_alive() -> bool:
    from database.queries.app_state import app_state_get
    raw = app_state_get(WORKER_STATE_KEY)
    if raw is None:
        return False
    try:
        import json
        data = json.loads(raw["value"])
        stamp = datetime.fromisoformat(data["heartbeat"])
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        return age <= HEARTBEAT_STALE_S
    except (ValueError, KeyError, TypeError):
        return False


def should_stop(job_id: str) -> bool:
    """Cooperative cancel check - called between pipeline steps (R7.Q15). C26 (J4):
    the old throttle was dead code (both branches ran the same query) with a
    timestamp shared across ALL jobs - removed; every call reads the job's own row."""
    return jobs_queries.jobs_is_cancelled(job_id)


def recover_stale() -> int:
    """Startup recovery adapted for the threading model: anything left queued/running
    by a dead process is cancelled (no broker state to reconnect to)."""
    recovered = jobs_queries.jobs_mark_stale_cancelled()
    if recovered:
        logger.warning("recovered %d stale job(s) at startup", recovered)
    return recovered


def _run_wrapped(job_id: str, target) -> None:
    try:
        target()
        jobs_queries.jobs_update_status(job_id, "done")
    except Exception as exc:
        logger.exception("job %s failed", job_id)
        # C17 (1.3): the readable message (no class name, no path) reaches the UI
        jobs_queries.jobs_update_status(job_id, "failed", readable_error(exc))
    finally:
        with _threads_lock:
            _threads.discard(job_id)
            _thread_lanes.pop(job_id, None)


def _heartbeat_loop() -> None:
    while True:
        try:
            heartbeat_worker()
        except Exception:
            logger.exception("heartbeat failed")
        time.sleep(HEARTBEAT_INTERVAL_S)


def _payload(state: str) -> str:
    """The heartbeat row keeps the LAST progress value AND the C21 reload fields
    (components / error): a worker reload writes {state, progress, components, error}
    into the same key and the loop must not wipe any of them."""
    import json
    raw = app_state_get(WORKER_STATE_KEY)
    progress = 0
    error = None
    components: list = []
    if raw is not None:
        try:
            parsed = json.loads(raw["value"])
            progress = int(parsed.get("progress", 0))
            error = parsed.get("error") or None
            components = list(parsed.get("components") or [])
        except (ValueError, KeyError, TypeError):
            progress = 0
    return json.dumps({
        "state": state,
        "progress": progress,
        "heartbeat": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "components": components,
        "error": error,
        "active_threads": len(_threads),
    })
