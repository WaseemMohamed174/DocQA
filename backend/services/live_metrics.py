# ============== [LIVE METRICS] ==============
# In-memory, thread-safe live view of the ACTIVE generation job: tokens streamed so far,
# the current tokens/sec and the reasons questions were skipped. The LLM client reports
# every streamed chunk here, the job/stats endpoints read it. Nothing is persisted: the
# DB still gets the final numbers from the Ollama response metadata (FR-30).
#
# Why: the old client used a non-streaming chat() call, so the first number arrived only
# when a whole call (30-80 s on CPU) was finished and the UI counter sat at 0 tok/s.

import threading
import time

_LOCK = threading.Lock()
_STATE: dict = {}
_THINKING_ENABLED = True   # the owner's "Thinking mode" switch; begin() does NOT reset it
MAX_NOTES = 20
MAX_THINKING_CHARS = 8000   # point 7: the live thinking buffer is bounded (tail kept)
MAX_RAW_CHARS = 4000        # the raw-output fallback for models that do not think


def _blank(job_id: str | None) -> dict:
    return {"job_id": job_id, "tokens_done": 0, "call_tokens": 0, "call_started": None,
            "call_first_token": None, "rate": 0.0, "notes": [], "updated": time.time(),
            # v2.0.0 (point 6): the pipeline's plan - lets /api/jobs/{id} animate the bar
            # INSIDE a running call without touching the DB (see services/progress.py)
            "stage": None, "stage_base": 0, "stage_span": 100,
            "call_units": 0, "call_expected": 0, "call_peak": 0, "high_water": 0,
            # point 7: the current question's live reasoning (or raw output as a fallback)
            "thinking": "", "raw": "", "think_mode": "off", "question_index": 0,
            # model loading phase: the counters (elapsed / tokens) only start AFTER it
            "phase": None, "load_started": None, "load_expected": 0.0, "load_error": "",
            "load_model": "", "load_seconds": 0.0, "gen_started": None,
            # segmented question bar: N equal segments (one per planned question). 'ok' / 'skip'
            # per FINISHED question, plus the live fill of the call that is writing the next ones
            "seg_total": 0, "seg_states": [], "call_budget": 0, "call_spent": 0,
            # what the current call is doing right now, so the UI never looks frozen:
            # waiting (nothing streamed yet) -> thinking -> answering (reasoning done, the
            # question is being written) | writing (thinking off). retry_reason explains a
            # restarted call ('cut' = reasoning too long, 'switch' = the owner flipped the switch)
            "call_phase": "idle", "call_think": False, "retry_reason": "",
            "restart_requested": False}


def begin(job_id: str) -> None:
    """A new job starts: forget the previous job's numbers."""
    with _LOCK:
        _STATE.clear()
        _STATE.update(_blank(job_id))


def begin_model_load(model: str, expected_seconds: float) -> None:
    """Ollama is loading `model` into memory: phase 'loading_model', the run clock is NOT running."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE.update(phase="loading_model", load_started=time.monotonic(),
                      load_expected=max(1.0, float(expected_seconds)), load_error="",
                      load_model=str(model), gen_started=None)


def end_model_load() -> float:
    """The model is ready. Returns how long the load took (0.0 when it was never begun)."""
    with _LOCK:
        started = _STATE.get("load_started")
        took = (time.monotonic() - started) if started else 0.0
        if _STATE:
            _STATE.update(load_started=None, load_seconds=took)
            if _STATE.get("phase") == "loading_model":
                _STATE["phase"] = None
        return took


def fail_model_load(message: str) -> None:
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE.update(load_error=str(message)[:300], load_started=None)
        _STATE["notes"].append(str(message)[:300])
        del _STATE["notes"][:-MAX_NOTES]


def set_stage(stage: str, base: int, span: int) -> None:
    """The pipeline entered a stage that owns [base, base + span] percent of the bar."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["phase"] = stage if stage in ("outline", "generate") else _STATE.get("phase")
        if _STATE.get("gen_started") is None:
            _STATE["gen_started"] = time.monotonic()   # the run clock starts with the first real stage
        _STATE.update(stage=stage, stage_base=int(base), stage_span=int(span),
                      call_units=0, call_expected=0, call_peak=0)


def set_segments(total: int) -> None:
    """The generate stage knows how many questions it will try to write: the bar splits into
    `total` equal segments. A new plan starts with no finished segment."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE.update(seg_total=max(0, int(total)), seg_states=[])


def segment_results(ok: int, skipped: int) -> None:
    """A call finished: `ok` questions were stored ('ok'), `skipped` were not ('skip')."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["seg_states"].extend(["ok"] * max(0, int(ok)) + ["skip"] * max(0, int(skipped)))
        _STATE.update(call_budget=0, call_spent=0, call_peak=0)


def begin_attempt(budget_tokens: int) -> None:
    """One LLM attempt of the current call starts with `budget_tokens` (the num_predict it may
    spend, thinking included). Attempts of the SAME call add up, so the bar never moves back."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["call_budget"] += max(1, int(budget_tokens))


def set_thinking(enabled: bool, restart: bool = False) -> bool:
    """The Generated-questions switch: thinking on/off. Read before every LLM attempt.
    restart=True (the owner confirmed a flip DURING a run): when a call is streaming right
    now it is stopped and the same question starts again from its beginning in the new mode.
    Returns True when a running call was asked to restart."""
    global _THINKING_ENABLED
    with _LOCK:
        changed = _THINKING_ENABLED != bool(enabled)
        _THINKING_ENABLED = bool(enabled)
        if restart and changed and _STATE and _STATE.get("call_started") is not None:
            _STATE["restart_requested"] = True
            return True
        return False


def restart_requested() -> bool:
    with _LOCK:
        return bool(_STATE) and bool(_STATE.get("restart_requested"))


def take_restart() -> bool:
    """Consume the restart request (True once). Called by the generation loop after the
    stopped call returned."""
    with _LOCK:
        if _STATE and _STATE.get("restart_requested"):
            _STATE["restart_requested"] = False
            return True
        return False


def set_retry(reason: str) -> None:
    """The NEXT call is a restart of the same question ('cut' | 'switch'); cleared by the
    first streamed token of that call."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["retry_reason"] = str(reason)


def thinking_enabled() -> bool:
    with _LOCK:
        return _THINKING_ENABLED


def is_generating() -> bool:
    """True while an LLM call is streaming - the model is certainly in memory then."""
    with _LOCK:
        return bool(_STATE) and _STATE.get("call_started") is not None


def set_think_mode(mode: str) -> None:
    """'on' = the model streams reasoning, 'unsupported' = the daemon rejected think, 'off'."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["think_mode"] = mode


def thinking_chunk(text: str) -> None:
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["thinking"] = (_STATE["thinking"] + text)[-MAX_THINKING_CHARS:]
        _STATE["call_phase"] = "thinking"
        _STATE["retry_reason"] = ""
        _STATE["updated"] = time.time()


def raw_chunk(text: str) -> None:
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["raw"] = (_STATE["raw"] + text)[-MAX_RAW_CHARS:]
        # reasoning came first -> it is DONE and the question itself is being written
        _STATE["call_phase"] = "answering" if _STATE["thinking"] else "writing"
        _STATE["retry_reason"] = ""


def set_call_plan(units: int, expected_tokens: int, first_index: int = 0) -> None:
    """The next LLM call serves `units` questions and is expected to stream about
    `expected_tokens` tokens - the bar moves inside the call by that estimate."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE.update(call_units=max(0, int(units)), call_expected=max(1, int(expected_tokens)),
                      call_peak=0, call_budget=0, call_spent=0, question_index=int(first_index))


def raise_high_water(job_id: str, value: int) -> int:
    """Monotonic guard: the progress reported for a job never decreases."""
    with _LOCK:
        if not _STATE or _STATE.get("job_id") != job_id:
            return value
        _STATE["high_water"] = max(int(_STATE["high_water"]), int(value))
        return _STATE["high_water"]


def call_started(think: bool = False) -> None:
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        # a new call = a new question attempt: its reasoning buffer starts empty
        _STATE.update(call_tokens=0, call_started=time.monotonic(), call_first_token=None,
                      thinking="", raw="", call_phase="waiting", call_think=bool(think),
                      restart_requested=False)


def chunk(n_tokens: int = 1) -> None:
    """One streamed chunk (~one token) arrived."""
    now = time.monotonic()
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        if _STATE["call_first_token"] is None:
            _STATE["call_first_token"] = now
        _STATE["call_tokens"] += n_tokens
        _STATE["call_peak"] = max(_STATE["call_peak"], _STATE["call_tokens"])
        span = now - _STATE["call_first_token"]
        if span > 0.25 and _STATE["call_tokens"] > 1:
            _STATE["rate"] = round((_STATE["call_tokens"] - 1) / span, 1)
        _STATE["updated"] = time.time()


def call_finished(tokens: int, per_sec: float) -> None:
    """The call ended: the exact Ollama counters replace the streamed estimate."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["tokens_done"] += max(0, int(tokens))
        _STATE["call_spent"] += max(0, int(tokens))   # segmented bar: attempts of one call add up
        _STATE["call_tokens"] = 0
        _STATE["call_started"] = None
        _STATE["call_first_token"] = None
        _STATE["call_phase"] = "idle"
        if per_sec > 0:
            _STATE["rate"] = float(per_sec)
        _STATE["updated"] = time.time()


def note(message: str) -> None:
    """A human-readable event (e.g. why a question was skipped)."""
    with _LOCK:
        if not _STATE:
            _STATE.update(_blank(None))
        _STATE["notes"].append(str(message)[:300])
        del _STATE["notes"][:-MAX_NOTES]


def snapshot(job_id: str | None = None) -> dict | None:
    """None when the numbers belong to another job (or nothing ran yet)."""
    with _LOCK:
        if not _STATE or (job_id is not None and _STATE.get("job_id") != job_id):
            return None
        generating = _STATE["call_started"] is not None
        return {
            "tokens": _STATE["tokens_done"] + _STATE["call_tokens"],
            "tokens_per_sec": _STATE["rate"] if generating else _STATE["rate"],
            "generating": generating,
            "notes": list(_STATE["notes"]),
            "thinking": _STATE["thinking"], "raw_output": _STATE["raw"],
            "thinking_mode": _STATE["think_mode"], "thinking_enabled": _THINKING_ENABLED,
            "call_phase": _STATE["call_phase"], "call_thinking": _STATE["call_think"],
            "retry_reason": _STATE["retry_reason"],
            "current_question_index": _STATE["question_index"],
            "phase": _STATE["phase"],
            "model_load": _model_load_view(),
            "run_elapsed": (round(time.monotonic() - _STATE["gen_started"], 1)
                            if _STATE["gen_started"] is not None else None),
            "segments": _segments_view(),
            "plan": {"stage": _STATE["stage"], "base": _STATE["stage_base"],
                     "span": _STATE["stage_span"], "call_units": _STATE["call_units"],
                     "call_expected": _STATE["call_expected"], "call_peak": _STATE["call_peak"]},
        }


def _segments_view() -> dict | None:
    """Called with _LOCK held. None until the generate stage published its plan."""
    total = int(_STATE["seg_total"])
    if total <= 0:
        return None
    states = list(_STATE["seg_states"])[:total]
    budget = int(_STATE["call_budget"])
    spent = int(_STATE["call_spent"]) + int(_STATE["call_tokens"])
    fill = min(0.97, spent / budget) if budget > 0 else 0.0   # never "complete" until the call returns
    return {"total": total, "states": states, "call_units": int(_STATE["call_units"]),
            "call_fill": round(fill, 4), "call_budget": budget}


def _model_load_view() -> dict | None:
    """Called with _LOCK held. Honest ESTIMATE: Ollama reports no load progress, so the percent
    follows elapsed/expected time, stops at 95 and only the real 'ready' ends it."""
    if _STATE["phase"] != "loading_model" and not _STATE["load_error"]:
        return None
    started = _STATE["load_started"]
    elapsed = (time.monotonic() - started) if started else 0.0
    expected = _STATE["load_expected"] or 1.0
    percent = 0 if not started else min(95, int(95 * (1.0 - 2.718281828 ** (-2.0 * elapsed / expected))))
    return {"model": _STATE["load_model"], "elapsed": round(elapsed, 1), "expected": expected,
            "percent": percent, "estimated": True, "error": _STATE["load_error"]}


def reset() -> None:
    with _LOCK:
        _STATE.clear()
