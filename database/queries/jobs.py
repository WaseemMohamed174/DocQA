# ============== [JOBS QUERIES] ==============
# Jobs are the threading.Thread coordination surface (FR-33): the route inserts a row,
# the thread updates progress/stage, cancellation sets status='cancelled' and the thread
# checks it before each step. One job at a time is enforced by jobs_active_count().

import uuid

from database.connection import db, tx, utc_now

JOB_ACTIVE_STATUSES = ("queued", "running")

# C33 (D13-a): the readable line a mid-ingest document carries after a restart repair.
STALE_INGEST_MESSAGE = "the ingest was interrupted by a restart - upload it again"


def jobs_mark_stale_cancelled() -> int:
    """recover_stale: at startup, any job left queued/running from a dead process is
    cancelled (the threading model keeps no external broker state) - and since C33
    (D13-a) the state its thread was driving is repaired IN THE SAME transaction:
    a generate run left queued/running reads 'cancelled' (the old code left a ghost
    run that answered DELETE /api/runs with 409 forever while /api/jobs cancel said
    404), and a document whose ingest was in flight (uploaded/processing/outline_ready)
    reads 'failed' with a readable line so the owner can simply re-upload. DONE runs
    and READY documents are never touched; the return stays the JOB count (int)."""
    with tx() as conn:
        stale = conn.execute(
            "SELECT kind, document_id, run_id FROM jobs WHERE status IN (?, ?)",
            (*JOB_ACTIVE_STATUSES,),
        ).fetchall()
        cursor = conn.execute(
            "UPDATE jobs SET status = 'cancelled', error = 'stale job recovered at startup',"
            " finished_at = ? WHERE status IN (?, ?)",
            (utc_now(), *JOB_ACTIVE_STATUSES),
        )
        recovered = cursor.rowcount
        for row in stale:
            if row["run_id"]:
                conn.execute(
                    "UPDATE generation_runs SET status = 'cancelled'"
                    " WHERE id = ? AND status IN ('queued', 'running')",
                    (row["run_id"],),
                )
            if row["kind"] == "ingest" and row["document_id"]:
                conn.execute(
                    "UPDATE documents SET status = 'failed', error = ?"
                    " WHERE id = ? AND status IN ('uploaded', 'processing', 'outline_ready')",
                    (STALE_INGEST_MESSAGE, row["document_id"]),
                )
        return recovered


def jobs_insert(kind: str, document_id: str, run_id: str | None,
                stage: str, total_units: int, note: str | None = None) -> str:
    """C32 (D10-ب): an optional NOTE is stored in the EXISTING error column (no new
    API field) - the truncation notice surfaces through the job's own message while
    the job is still active; a failed job's error keeps its real meaning."""
    job_id = f"job_{uuid.uuid4().hex[:12]}"
    with tx() as conn:
        conn.execute(
            "INSERT INTO jobs(id, kind, document_id, run_id, status, stage, progress,"
            " done_units, total_units, error, created_at, finished_at)"
            " VALUES(?, ?, ?, ?, 'queued', ?, 0, 0, ?, ?, ?, NULL)",
            (job_id, kind, document_id, run_id, stage, total_units, note, utc_now()),
        )
    return job_id


def jobs_get_by_id(job_id: str):
    with db() as conn:
        return conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()


def jobs_recent(limit: int = 20) -> list:
    """The newest jobs first - the UI badge and the test harness poll this to see
    whether the one-job worker is free."""
    with db() as conn:
        rows = conn.execute(
            "SELECT id, kind, document_id, run_id, stage, status, progress,"
            " done_units, total_units, error, created_at"
            " FROM jobs ORDER BY created_at DESC, rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]


def _lane_clause(lane: str | None) -> str:
    """Two independent lanes: 'ingest' (reading an uploaded file - no model involved) and
    'generate' (everything that talks to the model). An upload must NEVER wait for, or be
    refused because of, a running generation - the model has nothing to do with the files
    being uploaded - so the one-job-at-a-time rule is applied PER LANE. None = all lanes."""
    if lane == "ingest":
        return " AND kind = 'ingest'"
    if lane == "generate":
        return " AND kind != 'ingest'"
    return ""


def jobs_active_count(exclude: str | None = None, lane: str | None = None) -> int:
    placeholders = ", ".join("?" for _ in JOB_ACTIVE_STATUSES)
    params: list = list(JOB_ACTIVE_STATUSES)
    extra = _lane_clause(lane)
    if exclude:
        extra += " AND id != ?"
        params.append(exclude)
    with db() as conn:
        row = conn.execute(
            f"SELECT COUNT(*) AS n FROM jobs WHERE status IN ({placeholders}){extra}",
            params,
        ).fetchone()
        return row["n"]


def jobs_active_ids() -> list[str]:
    """C26 (Q1): the ids of every queued/running row - the service unions them with
    the live thread ids so /api/jobs reports the HONEST worker load."""
    placeholders = ", ".join("?" for _ in JOB_ACTIVE_STATUSES)
    with db() as conn:
        rows = conn.execute(
            f"SELECT id FROM jobs WHERE status IN ({placeholders})",
            list(JOB_ACTIVE_STATUSES),
        ).fetchall()
        return [row["id"] for row in rows]


def jobs_start(job_id: str) -> None:
    with tx() as conn:
        conn.execute(
            "UPDATE jobs SET status = 'running', progress = 0 WHERE id = ?", (job_id,)
        )


def jobs_try_admit(job_id: str) -> bool:
    """C26 (J1): THE atomic admission - one UPDATE ... WHERE NOT EXISTS in ONE
    transaction. A queued row becomes 'running' only when NO OTHER row is 'running'
    (a pending competitor is decided by the spawn lock order, not by its row); a
    loser deletes its own queued row on the way out, so a conflict can NEVER leave
    an orphan 'queued' job behind (the old check-then-act locked the worker until
    restart). Returns True when this job won the worker."""
    with tx() as conn:
        # the competitor must be in the SAME lane (ingest vs generate are independent)
        cursor = conn.execute(
            "UPDATE jobs SET status = 'running', progress = 0"
            " WHERE id = ? AND status = 'queued'"
            " AND NOT EXISTS (SELECT 1 FROM jobs j2"
            "                 WHERE j2.status = 'running' AND j2.id != ?"
            "                 AND (j2.kind = 'ingest') = (SELECT (kind = 'ingest') FROM jobs WHERE id = ?))",
            (job_id, job_id, job_id),
        )
        if cursor.rowcount == 1:
            return True
        conn.execute("DELETE FROM jobs WHERE id = ? AND status = 'queued'", (job_id,))
        return False


def jobs_delete_queued(job_id: str) -> None:
    """C26 (J1/J2): an admission loser deletes its own still-queued row - no orphan
    stays behind to keep jobs_active_count() > 0 forever."""
    with tx() as conn:
        conn.execute("DELETE FROM jobs WHERE id = ? AND status = 'queued'", (job_id,))


def jobs_update_progress(job_id: str, stage: str, progress: int,
                         done_units: int, total_units: int) -> None:
    """C26 (J7): progress is clamped into [0, 100] and never written onto a finished
    job - done/failed/cancelled rows keep their final numbers."""
    clamped = max(0, min(100, int(progress)))
    with tx() as conn:
        conn.execute(
            "UPDATE jobs SET stage = ?, progress = ?, done_units = ?, total_units = ?"
            " WHERE id = ? AND status IN ('queued', 'running')",
            (stage, clamped, done_units, total_units, job_id),
        )


def jobs_update_status(job_id: str, status: str, error: str | None = None) -> None:
    """C26 (J7): terminal states never regress - a cancelled row stays untouchable
    (as before) and a done/failed row can no longer be overwritten by a late write
    (done -> failed was possible before)."""
    with tx() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, error = ?, finished_at = ?"
            " WHERE id = ? AND status NOT IN ('cancelled', 'done', 'failed')",
            (status, error, utc_now(), job_id),
        )


def jobs_set_status_forced(job_id: str, status: str, error: str | None = None) -> None:
    with tx() as conn:
        conn.execute(
            "UPDATE jobs SET status = ?, error = ?, finished_at = ? WHERE id = ?",
            (status, error, utc_now(), job_id),
        )


def jobs_cancel(job_id: str) -> bool:
    """Cooperative cancel: set the DB flag; the thread stops before its next step."""
    with tx() as conn:
        cursor = conn.execute(
            "UPDATE jobs SET status = 'cancelled', finished_at = ?"
            " WHERE id = ? AND status IN (?, ?)",
            (utc_now(), job_id, *JOB_ACTIVE_STATUSES),
        )
        return cursor.rowcount > 0


def jobs_is_cancelled(job_id: str) -> bool:
    with db() as conn:
        row = conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return row is None or row["status"] == "cancelled"


def jobs_active_for_document(document_id: str) -> int:
    """Queued/running jobs that belong to this document (an ingest or a generation).
    Deleting the document under a live thread would cascade-delete its rows mid-write."""
    placeholders = ", ".join("?" for _ in JOB_ACTIVE_STATUSES)
    with db() as conn:
        return conn.execute(
            f"SELECT COUNT(*) AS n FROM jobs WHERE document_id = ? AND status IN ({placeholders})",
            [document_id, *JOB_ACTIVE_STATUSES],
        ).fetchone()["n"]
