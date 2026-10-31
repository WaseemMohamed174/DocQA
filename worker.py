from __future__ import annotations

import os
import threading
import time
from typing import Any

from celery import Celery
from celery.signals import worker_ready

import config
import db

app = Celery(
    config.CELERY_APP_NAME,
    broker=config.broker_url(),
    backend=None,
)
app.conf.update(
    broker_url=config.broker_url(),
    broker_transport_options=config.broker_transport_options(),
    result_backend=None,
    task_default_queue=config.CELERY_QUEUE,
    task_create_missing_queues=True,
    worker_prefetch_multiplier=1,
    task_acks_late=False,
    task_track_started=False,
    worker_max_tasks_per_child=None,
    task_soft_time_limit=None,
    task_time_limit=None,
)


import logging
log = logging.getLogger("docqa.worker")

_state = {"value": "starting", "error": ""}
_lock = threading.Lock()
_embedder = None
_vector_store = None
_llm = None


def _set_state(value: str, error: str = "") -> None:
    _state["value"] = value
    _state["error"] = error
    log.info("worker state -> %s%s", value, f" ({error})" if error else "")


def _load_models(need_llm: bool = True) -> None:
    global _embedder, _vector_store, _llm
    with _lock:
        if (_embedder is not None and _vector_store is not None
                and (_llm is not None or not need_llm)):
            return
        _set_state("loading_models")
        try:
            from pipeline import Embedder, VectorStore, LLM

            if _embedder is None:
                log.info("loading embedder from %s ...", config.EMBEDDER_DIR)
                _embedder = Embedder(str(config.EMBEDDER_DIR))

            if _vector_store is None:
                log.info("opening Qdrant at %s ...", config.QDRANT_DIR)
                _vector_store = VectorStore(
                    str(config.QDRANT_DIR), config.COLLECTION_NAME,
                    config.EMBEDDER_DIM,
                )

            _set_state("ready")

            if need_llm and _llm is None:
                _set_state("loading_llm")
                log.info("loading %s from %s ...",
                         config.LLM_MODEL_NAME, config.LLM_PATH)
                _llm = LLM(str(config.LLM_PATH))
                _set_state("ready")
        except Exception as e:
            log.exception("FAILED to load models")
            _set_state("failed", str(e))


def get_models(need_llm: bool = True) -> tuple[Any, Any, Any]:
    _load_models(need_llm)
    if (_embedder is None or _vector_store is None
            or (need_llm and _llm is None)):
        raise RuntimeError(f"models not loaded: {_state['error']}")
    return _embedder, _vector_store, _llm


def _heartbeat_loop() -> None:
    log.info("heartbeat thread started (interval=%ss)", config.WORKER_HEARTBEAT_INTERVAL)
    while True:
        try:
            db.set_state("worker", _state["value"])
        except Exception as e:
            log.warning("heartbeat failed to write: %s", e)
        time.sleep(config.WORKER_HEARTBEAT_INTERVAL)


@worker_ready.connect
def _on_worker_ready(**kwargs) -> None:
    log.info("worker_ready signal received - starting heartbeat + model loading")
    threading.Thread(target=_heartbeat_loop, daemon=True).start()
    threading.Thread(
        target=_load_models,
        kwargs={"need_llm": False},
        daemon=True,
    ).start()


@app.task(name="worker.ingest_document")
def ingest_document(job_id: str) -> str:
    from pipeline import run_ingest
    try:
        embedder, vs, _ = get_models(need_llm=False)
        run_ingest(job_id, embedder, vs)
    except Exception as e:
        db.update_job(job_id, status="failed", error=f"worker: {e}",
                      finished_at=db.now())
        job = db.get_job(job_id)
        if job:
            doc = db.get_document(job["document_id"])
            if doc and doc["status"] == "processing":
                db.update_document(doc["id"], status="failed",
                                   error=f"worker: {e}")
    return job_id


@app.task(name="worker.generate_questions")
def generate_questions(job_id: str) -> str:
    from pipeline import run_generate
    try:
        embedder, vs, llm = get_models(need_llm=True)
        run_generate(job_id, embedder, vs, llm)
    except Exception as e:
        db.update_job(job_id, status="failed", error=f"worker: {e}",
                      finished_at=db.now())
        job = db.get_job(job_id)
        if job and job["run_id"]:
            db.update_run(job["run_id"], status="failed")
    return job_id


@app.task(name="worker.delete_document")
def delete_document(doc_id: str) -> str:
    from pipeline import run_delete
    try:
        _, vs, _ = get_models(need_llm=False)
        run_delete(doc_id, vs)
    except Exception as e:
        db.update_document(doc_id, status="failed", error=f"worker: {e}")
    return doc_id
