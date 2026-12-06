# ============== [PIPELINE] ==============
# The outline-driven pipeline (FR-29, R7.Q8/T3): extract -> outline -> generate.
# F31: the UPLOAD no longer touches the LLM. The ingestion job is extract + chunk +
# FTS5 only and ends with the document READY; the outline (the one LFM3 step before
# the questions) is built LAZILY by the generation job, the first time a document is
# turned into questions (stage chips: ingest = extract; generate job = outline, generate).

import threading
import time

from core.config import load_selected_model
from core.errors import NotFoundError, ValidationError, readable_error
from core.logging import get_logger
from database.queries import documents as documents_queries
from database.queries import chunks as chunks_queries
from database.queries import jobs as jobs_queries
from database.queries import runs as runs_queries
from database.queries import stats as stats_queries
from database.queries.app_state import app_state_delete, app_state_get, app_state_set
from services import extraction_service, storage_service
from services import jobs_service, live_metrics, progress
from services.ai import generation_service, outline_service
from services.ai.clients import make_llm_client
from services.chunking_service import Chunk, chunk_text
from shared.constants import (
    DOC_STRUCTURE_PREFIX,
    LANGUAGE_AR,
    LANGUAGE_EN,
    LLM_MAX_TOKENS_ESSAY,
    LLM_MAX_TOKENS_PER_QUESTION,
    STAGE_EXTRACT,
    STAGE_GENERATE,
    STAGE_OUTLINE,
)

logger = get_logger("pipeline")


def run_ingest_job(job_id: str, doc_id: str, stored_path: str, ext: str,
                   language: str) -> None:
    """The ingestion thread target: extract -> chunk -> FTS5 -> outline -> ready.
    Any failure marks the DOCUMENT failed with the reason (the UI shows it inline)."""
    try:
        _run_ingest_steps(job_id, doc_id, stored_path, ext, language)
    except Exception as exc:
        logger.exception("ingest failed for %s", doc_id)
        # C17 (1.3): the owner saw "ValidationError" - store the sanitized MESSAGE instead
        documents_queries.documents_update_status(doc_id, "failed", readable_error(exc))
        raise


def _mark_ingest_cancelled(doc_id: str) -> None:
    """C33 (D13-b/c): a cancelled ingest leaves the document FAILED with the readable
    'ingest cancelled' line - the owner can simply upload it again (a re-ingest reuses
    the doc_id, C24). No outline is stored and the status is never 'ready'."""
    documents_queries.documents_update_status(doc_id, "failed", "ingest cancelled")


def _run_ingest_steps(job_id: str, doc_id: str, stored_path: str, ext: str,
                      language: str) -> None:
    """F31: extract -> chunk -> FTS5 -> READY. No LLM call anywhere in the upload."""
    jobs_queries.jobs_update_progress(job_id, STAGE_EXTRACT, 5, 0, 3)
    text, pages = extraction_service.extract_text(stored_path, ext)
    if jobs_service.should_stop(job_id):
        _mark_ingest_cancelled(doc_id)   # C33 (D13-c): never leaves the doc stuck 'uploaded'
        return
    jobs_queries.jobs_update_progress(job_id, STAGE_EXTRACT, 40, 1, 3)
    chunks = chunk_text(text)
    chunks_queries.chunks_replace_for_document(
        doc_id,
        [{"seq": c.seq, "text": c.text, "section_title": c.section_title, "page": c.page}
         for c in chunks],
    )
    # C24 (2a): a re-ingest (failed-document retry) reuses the doc_id - the OLD outline
    # would pair with the NEW chunks. Drop it; the next generation builds a fresh one.
    app_state_delete(f"{DOC_STRUCTURE_PREFIX}{doc_id}")
    documents_queries.documents_update_counts(doc_id, pages, len(chunks))
    if jobs_service.should_stop(job_id):
        _mark_ingest_cancelled(doc_id)   # C33 (D13-c)
        return
    documents_queries.documents_update_status(doc_id, "ready")
    jobs_queries.jobs_update_progress(job_id, STAGE_EXTRACT, 100, 3, 3)
    logger.info("ingest done for %s (%d chunks) - no LLM involved", doc_id, len(chunks))


def run_generate_job(job_id: str, run_id: str, doc_id: str, sections: list[str],
                     types: list[str], per_section: int, language: str,
                     temperature: float, retry_count: int, max_tokens: int,
                     section_count: int | None = None, thinking: bool = True) -> None:
    """The generation thread target: per outline section x type x per_section.
    C30 (P1/D3-ز): ANY exception marks the RUN failed before re-raising - the old
    code marked it 'running' and caught nothing, so the History tab showed a run that
    never finished while only the JOB row went failed."""
    live_metrics.begin(job_id)   # the live tok/s + token counter belongs to THIS job
    live_metrics.set_thinking(thinking)   # the form's Thinking-mode switch (on by default)
    try:
        _run_generate_steps(job_id, run_id, doc_id, sections, types, per_section,
                            language, temperature, retry_count, max_tokens,
                            section_count)
    except Exception:
        run = runs_queries.runs_get_by_id(run_id)
        if run is not None and run["status"] in ("queued", "running"):
            runs_queries.runs_update_status(run_id, "failed")
        raise


def _run_generate_steps(job_id: str, run_id: str, doc_id: str, sections: list[str],
                        types: list[str], per_section: int, language: str,
                        temperature: float, retry_count: int, max_tokens: int,
                        section_count: int | None = None) -> None:
    llm = make_llm_client()
    started = time.monotonic()
    if not _ensure_model_loaded(llm, job_id):   # cancelled while Ollama was loading the model
        _finalize(job_id, run_id, started, 0, 0, 0, 0.0,
                  max(1, (section_count or 1) * len(types) * per_section), cancelled=True)
        return
    outline = outline_service.load_outline(doc_id)
    outline_built_here = outline is None   # point 6: decides the stage weights of the bar
    if outline is None:
        # F31: the FIRST generation for this document builds its outline here (the one
        # LFM3 step before the questions). A cancel landing between its LLM calls ends
        # the run 'cancelled' - nothing is stored, the document stays ready.
        planned = max(1, (section_count or 1) * len(types) * per_section)
        live_metrics.set_stage(STAGE_OUTLINE, *progress.stage_window(True, STAGE_OUTLINE))
        jobs_queries.jobs_update_progress(job_id, STAGE_OUTLINE, 2, 0, planned)
        # the stored rows back to Chunk objects (build_outline reads .seq / .text)
        chunks = [Chunk(seq=int(r["seq"]), text=str(r["text"] or ""),
                        section_title=r["section_title"], page=r["page"])
                  for r in chunks_queries.chunks_list_for_document(doc_id)]
        if not chunks:
            raise ValidationError("the document has no text - upload it again")
        try:
            outline = outline_service.build_outline(
                doc_id, chunks, llm,
                should_stop=lambda: jobs_service.should_stop(job_id))
        except outline_service.OutlineCancelled:
            _finalize(job_id, run_id, started, 0, 0, 0, 0.0, planned, cancelled=True)
            return
        if jobs_service.should_stop(job_id):
            app_state_delete(f"{DOC_STRUCTURE_PREFIX}{doc_id}")   # a cancelled run stores nothing
            _finalize(job_id, run_id, started, 0, 0, 0, 0.0, planned, cancelled=True)
            return
    if not sections:
        # F31: resolve the first N sections now that the outline exists
        known = [s.get("id") for s in outline.get("sections", []) if s.get("id")]
        sections = known[:max(1, section_count or len(known))]
        new_total = max(1, len(sections) * len(types) * per_section)
        runs_queries.runs_update_plan(run_id, sections, new_total)
        # point 6: the bar used to fall back to 0 here (outline -> generate); the generate
        # stage now STARTS where the outline stage ended
        gen_base, _ = progress.stage_window(outline_built_here, STAGE_GENERATE)
        jobs_queries.jobs_update_progress(job_id, STAGE_GENERATE, gen_base, 0, new_total)
    if not outline.get("sections"):
        raise ValidationError("the document has no usable outline - try another document")
    chosen = [s for s in outline.get("sections", []) if s.get("id") in sections] or \
        outline.get("sections", [])
    _attach_section_text(doc_id, chosen)
    run = runs_queries.runs_get_by_id(run_id)
    if run is None:
        raise NotFoundError("run not found")
    runs_queries.runs_update_status(run_id, "running")
    # C30 (P4/D3-و): the run form's language choice finally reaches the prompt;
    # 'auto' resolves to the document's detected language (the upload-time heuristic).
    if language not in (LANGUAGE_AR, LANGUAGE_EN):
        document = documents_queries.documents_get_by_id(doc_id)
        doc_language = str(document["language"]) if document is not None else ""
        language = doc_language if doc_language in (LANGUAGE_AR, LANGUAGE_EN) else LANGUAGE_EN
    total_planned = max(1, len(chosen) * len(types) * per_section)
    gen_base, gen_span = progress.stage_window(outline_built_here, STAGE_GENERATE)
    live_metrics.set_stage(STAGE_GENERATE, gen_base, gen_span)
    jobs_queries.jobs_update_progress(job_id, STAGE_GENERATE, gen_base, 0, total_planned)
    live_metrics.set_segments(total_planned)   # the bar splits into one equal segment per question
    done = 0
    skipped = 0
    tokens_total = 0
    tokens_weighted = 0.0
    from database.queries import questions as questions_queries
    seen_questions: dict[str, set[str]] = {}

    for section in chosen:
        if jobs_service.should_stop(job_id):
            _finalize(job_id, run_id, started, done, skipped, tokens_total, tokens_weighted,
                      total_planned, cancelled=True)
            return
        for qtype in types:
            if jobs_service.should_stop(job_id):
                _finalize(job_id, run_id, started, done, skipped, tokens_total, tokens_weighted,
                          total_planned, cancelled=True)
                return
            generation_service.set_request_type(section, qtype)
            # essay answers are the long ones; every other type fits 300 tokens and a
            # smaller num_predict finishes the call earlier on CPU
            # FIX: ONE call returns ALL per_section questions as a JSON array, so the
            # budget scales with the count (a flat 300 truncated the JSON mid-array and
            # every question of the call was lost). Capped below num_ctx.
            per_question = LLM_MAX_TOKENS_ESSAY if qtype == "essay" else LLM_MAX_TOKENS_PER_QUESTION
            type_tokens = min(max(per_question * per_section + 128, max_tokens), 2048)
            # point 6: tell the live view how big this call is so the bar moves INSIDE it
            finished_units = done + skipped
            avg_tokens = (tokens_total / finished_units) if finished_units and tokens_total else 0
            expected_each = avg_tokens or per_question * 0.6
            live_metrics.set_call_plan(per_section, int(expected_each * per_section),
                                       first_index=finished_units + 1)
            questions, skipped_now, tokens_now, rate_sum_now = \
                generation_service.generate_section_questions(
                    section, qtype, per_section, llm, temperature, type_tokens, retry_count,
                    language, seen_questions.setdefault(str(section.get("id")), set()),
                )
            skipped += skipped_now
            tokens_total += tokens_now
            tokens_weighted += rate_sum_now
            for question in questions:
                questions_queries.questions_insert(
                    run_id, question.get("section_id"), question.get("topic"),
                    question["type"], question["question"], question.get("options"),
                    question["answer"], None, None, question.get("thinking"),
                )
                done += 1
            runs_queries.runs_update_counters(run_id, done, skipped)
            live_metrics.segment_results(len(questions), skipped_now)   # segments close: ok / skipped
            # C30 (P8a/D3): the bar counts done + skipped so it always reaches 100%
            # when the job ends - the old math froze it under total_planned whenever
            # the model's answers were partly skipped.
            jobs_queries.jobs_update_progress(
                job_id, STAGE_GENERATE,
                progress.generate_percent(done + skipped, total_planned, gen_base, gen_span),
                done + skipped, total_planned,
            )
            stats_queries.stats_upsert(
                run_id, tokens_total, _avg_rate(tokens_weighted, tokens_total),
                int(time.monotonic() - started),
                done, skipped,
            )
    _finalize(job_id, run_id, started, done, skipped, tokens_total, tokens_weighted,
              total_planned)


MODEL_LOAD_DEFAULT_S = 8.0
MODEL_LOAD_KEY_PREFIX = "model.last_load_seconds:"


def _ensure_model_loaded(llm, job_id: str) -> bool:
    """Phase 0 of a generate job: make sure Ollama holds the model in memory BEFORE the
    outline/questions start, so the run clock and the token counters only measure real work.
    A model that is already loaded skips the phase entirely (no flash). Returns False when the
    job was cancelled during the load. Load errors re-raise (typed) after being published."""
    model = str(getattr(llm, "model", "") or "")
    check = getattr(llm, "model_loaded", None)
    if check is None or not hasattr(llm, "warm_up"):   # a client without warm-up support: nothing to wait for
        return True
    try:
        if check():
            logger.info("model phase: skipped for job %s (%s already loaded)", job_id, model)
            return True
        row = app_state_get(f"{MODEL_LOAD_KEY_PREFIX}{model}")
        try:
            expected = float(row["value"]) if row else MODEL_LOAD_DEFAULT_S
        except (TypeError, ValueError):
            expected = MODEL_LOAD_DEFAULT_S
        live_metrics.begin_model_load(model, expected)
        outcome: dict = {}

        def _load() -> None:
            try:
                llm.warm_up()
            except Exception as error:   # re-raised on the job thread below
                outcome["error"] = error
            outcome["done"] = True

        worker = threading.Thread(target=_load, name="model-warmup", daemon=True)
        worker.start()
        while not outcome.get("done"):
            if jobs_service.should_stop(job_id):
                live_metrics.end_model_load()
                return False
            worker.join(timeout=0.3)
        if "error" in outcome:
            live_metrics.fail_model_load(str(outcome["error"]))
            raise outcome["error"]
        took = live_metrics.end_model_load()
        logger.info("model phase: %s loaded in %.1fs for job %s (the bar had estimated %.1fs)",
                    model, took, job_id, expected)
        if took > 0:
            app_state_set(f"{MODEL_LOAD_KEY_PREFIX}{model}", f"{took:.1f}")
        return True
    except Exception:
        raise


def _attach_section_text(doc_id: str, sections: list[dict]) -> None:
    """Materialize each section's text from its chunk_range (WORKFLOW: the outline
    replaces retrieval - generation reads the section's covered chunks).
    C30 (P2/D3-أ): the REAL chunk text is the source for EVERY section - the old
    code skipped any section carrying a model summary, so questions were built from a
    one-line summary instead of the document. The summary stays ONLY as the fallback
    when no chunks cover the range. The prompt window itself is bounded later by
    _fit_section_text (the three-slice), so no 8000-char head-cut lives here anymore."""
    if not sections:
        return
    by_seq = {}
    for chunk in chunks_queries.chunks_list_for_document(doc_id):
        by_seq[int(chunk["seq"])] = str(chunk["text"] or "")
    if not by_seq:
        return
    highest = max(by_seq)
    for section in sections:
        try:
            start, end = section.get("chunk_range") or (0, highest)
            start = max(0, min(int(start), highest))
            end = max(start, min(int(end), highest))
        except (TypeError, ValueError):
            start, end = 0, highest
        texts = [by_seq[s] for s in range(start, end + 1) if s in by_seq]
        if texts:
            section["text"] = "\n".join(texts)
        # a section with no covered chunks keeps its model summary as the fallback


def _finalize(job_id: str, run_id: str, started: float, done: int, skipped: int,
              tokens_total: int, tokens_weighted: float, total_planned: int | None = None,
              cancelled: bool = False) -> None:
    """C26 (J3): a cancel landing AFTER the pipeline's last should_stop must not be
    overwritten - the finalize re-reads the flag once and stores 'cancelled' in BOTH
    the job and the run when it lost the race with the user's cancel.
    C30 (P8a): a finished run ends with the job bar at 100% (done + skipped);
    total_planned is optional so non-pipeline callers (the F06 unit tests) keep working."""
    if not cancelled and jobs_service.should_stop(job_id):
        cancelled = True
    status = "cancelled" if cancelled else "done"
    runs_queries.runs_update_status(run_id, status)
    stats_queries.stats_upsert(
        run_id, tokens_total, _avg_rate(tokens_weighted, tokens_total),
        int(time.monotonic() - started), done, skipped,
    )
    if not cancelled and total_planned is not None:
        jobs_queries.jobs_update_progress(
            job_id, STAGE_GENERATE, 100, done + skipped, total_planned,
        )
    jobs_queries.jobs_set_status_forced(job_id, status)


def _avg_rate(weighted_num: float, token_total: int) -> float:
    """C31 (D7): the token-weighted mean over the successful CALLS -
    SUM(rate_i x tokens_i) / SUM(tokens_i). The old math divided the calls' rate sum
    by the NUMBER OF QUESTIONS, so one call serving 5 questions at 25 tok/s stored 5.0
    (PROBE-proven) and an all-skipped run that burned tokens stored 0.0. Zero tokens
    is a clean 0.0, never a ZeroDivision."""
    return round(weighted_num / token_total, 2) if token_total else 0.0


def run_delete_job(job_id: str, doc_id: str) -> None:
    documents_queries.documents_update_status(doc_id, "deleting")
    documents_queries.documents_delete(doc_id)
