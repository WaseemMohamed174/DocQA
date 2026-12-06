# ============== [RUNS / JOBS ROUTES] ==============

from fastapi import APIRouter
from fastapi.responses import Response

from core.errors import ConflictError, NotFoundError, ValidationError
from database.queries import jobs as jobs_queries
from database.queries import questions as questions_queries
from database.queries import runs as runs_queries
from services import jobs_service, live_metrics
from services import progress as progress_service
from services.export_service import FORMATS, export_run

router = APIRouter(prefix="/api", tags=["runs"])


@router.get("/questions")
def list_questions(qtype: str | None = None, search: str = "",
                   document_id: str | None = None,
                   limit: int | None = None, offset: int = 0):
    """The bank filters (FR-17): question type + free text + document, combinable.
    C31 (D5): optional limit/offset (bounded + clamped in the query layer); the
    response shape {items, total} is unchanged - total is now the REAL count."""
    listing = questions_queries.questions_list_filtered(qtype, search, document_id,
                                                        limit, offset)
    return {"ok": True, "data": {"items": [dict(q) for q in listing["items"]],
                                 "total": listing["total"]}, "error": None}


@router.get("/runs")
def list_runs(document_id: str | None = None,
              limit: int | None = None, offset: int = 0):
    """C31 (D5-ب): optional limit/offset (default 200 in the query layer); the
    response shape {items, total} is unchanged."""
    listing = runs_queries.runs_list(document_id, limit, offset)
    return {"ok": True, "data": {"items": [dict(r) for r in listing["items"]],
                                 "total": listing["total"]}, "error": None}


@router.get("/runs/{run_id}/questions")
def run_questions(run_id: str, after: int = 0):
    if runs_queries.runs_get_by_id(run_id) is None:
        raise NotFoundError("run not found")
    listing = questions_queries.questions_list_for_run(run_id, after)
    return {"ok": True, "data": {"items": [dict(q) for q in listing["items"]],
                                 "total": listing["total"]}, "error": None}


@router.delete("/runs/{run_id}")
def delete_run(run_id: str):
    """C31 (D6-أ): deleting a run whose generation is STILL queued/running is a 409
    ConflictError - the PROBE proved the old code cascade-deleted the run AND its job
    row under the live thread, which then died on a raw IntegrityError with no
    readable failure anywhere. Terminal runs (done/failed/cancelled) delete exactly
    as before, cascade included."""
    run = runs_queries.runs_get_by_id(run_id)
    if run is None:
        raise NotFoundError("run not found")
    if run["status"] in ("queued", "running"):
        raise ConflictError("the run is still generating - cancel it first")
    deleted = runs_queries.runs_delete(run_id)
    if not deleted:
        raise NotFoundError("run not found")
    return {"ok": True, "data": {"deleted": True}, "error": None}


@router.get("/runs/{run_id}/export")
def export(run_id: str, format: str = "html"):
    if format not in FORMATS:
        raise ValidationError(f"format must be one of: {', '.join(FORMATS)}")
    content, media_type, filename = export_run(run_id, format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/jobs")
def jobs_list():
    """The recent jobs (newest first, capped) - the UI and the test harness wait on
    this to know when the one-job worker is free. C26 (Q1): `active` is the HONEST
    worker load - DB rows UNION live threads (a cancelled job whose thread is still
    closing keeps the worker busy); the response shape is unchanged."""
    items = jobs_queries.jobs_recent(limit=20)
    return {"ok": True, "data": {"items": items, "active": jobs_service.active_count()},
            "error": None}


@router.get("/jobs/{job_id}")
def job_status(job_id: str):
    job = jobs_queries.jobs_get_by_id(job_id)
    if job is None:
        raise NotFoundError("job not found")
    data = dict(job)
    data["question_label"] = _question_label(job)
    data["live"] = live_metrics.snapshot(job_id)   # streamed tokens / tok/s / skip reasons (or None)
    if data["live"] and data["live"].get("phase") == "loading_model" and job["status"] in ("queued", "running"):
        data["question_label"] = "Loading model"   # the model is being loaded by Ollama - no work counted yet
        data["stage"] = "loading_model"
    # point 6: the bar is the DB boundary value + a smooth in-call estimate, and it
    # NEVER goes down for the same job (high-water mark)
    shown = progress_service.live_percent(data, data["live"])
    if data["status"] in ("queued", "running"):
        shown = live_metrics.raise_high_water(job_id, shown)
    data["progress"] = shown
    return {"ok": True, "data": data, "error": None}


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str):
    cancelled = jobs_service.cancel(job_id)
    if not cancelled:
        raise NotFoundError("job not found or already finished")
    return {"ok": True, "data": {"cancelled": True}, "error": None}


def _question_label(job) -> str:
    # C32 (D10-ب): a truncation NOTE (stored in the existing error column, never on
    # a failed job) surfaces through the job's own message while the run is active;
    # once questions flow, the label returns to the progress form.
    if job["error"] and job["status"] in ("queued", "running"):
        return job["error"]
    if job["kind"] == "generate" and job["status"] in ("queued", "running"):
        # point 6: the label names the CURRENT stage
        if job["stage"] == "outline":
            return "Building outline"
        if job["total_units"]:
            current = min(int(job["done_units"]) + 1, int(job["total_units"]))
            return f"Generating question {current} of {job['total_units']}"
    if job["total_units"] and job["kind"] == "generate":
        return f"Question {job['done_units']} of {job['total_units']}"
    if job["stage"] == "extract":
        return f"Extracting {job['progress']}%"
    return f"{job['stage']} {job['progress']}%"
