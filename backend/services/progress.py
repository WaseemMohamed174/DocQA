# ============== [PROGRESS] ==============
# v2.0.0 (point 6): ONE place for the generation bar's math, so it is monotonic and moves
# while a question is still being written.
#
# The bar of a GENERATE job is split into stages with fixed weights:
#   - the document already has an outline: Generate owns 0..100
#   - this job also builds the outline (first run on a document): Outline owns 0..20,
#     Generate owns 20..100  (Extract is the upload job's own bar - it never runs here)
# The DB value only moves at unit boundaries (a finished call); between boundaries the
# API adds a smooth estimate from the tokens streamed so far, capped below the next
# boundary, and never reports less than it already reported (high-water mark).

import math

OUTLINE_SHARE = 20   # percent of a generate job that the lazy outline step owns
OUTLINE_TOKEN_SCALE = 1500.0
CALL_CAP = 0.95      # the in-call estimate never reaches the full call


def stage_window(outline_built_here: bool, stage: str) -> tuple[int, int]:
    """(base, span) of a stage inside the 0..100 bar."""
    if stage == "outline":
        return 0, OUTLINE_SHARE
    if outline_built_here:
        return OUTLINE_SHARE, 100 - OUTLINE_SHARE
    return 0, 100


def generate_percent(done_units: int, total_units: int, base: int, span: int) -> int:
    """The bar value once `done_units` of `total_units` are finished."""
    if total_units <= 0:
        return base
    ratio = max(0.0, min(1.0, done_units / total_units))
    return int(base + span * ratio)


def call_fraction(peak_tokens: int, expected_tokens: int) -> float:
    """0..CALL_CAP: smooth and monotone in the streamed tokens - it slows down instead
    of stopping or overshooting when the model writes more than expected."""
    if expected_tokens <= 0 or peak_tokens <= 0:
        return 0.0
    return CALL_CAP * (1.0 - math.exp(-1.2 * peak_tokens / expected_tokens))


def live_percent(job: dict, live: dict | None) -> int:
    """The value /api/jobs/{id} reports for a RUNNING job: the DB boundary value plus
    the in-call estimate. A finished job reports its stored value unchanged."""
    base_value = int(job.get("progress") or 0)
    if job.get("status") not in ("queued", "running") or not live:
        return base_value
    plan = live.get("plan") or {}
    total = int(job.get("total_units") or 0)
    if job.get("stage") == "outline":
        span = int(plan.get("span") or OUTLINE_SHARE)
        streamed = int(live.get("tokens") or 0)
        extra = span * CALL_CAP * (1.0 - math.exp(-streamed / OUTLINE_TOKEN_SCALE))
        return min(base_value + int(extra), plan.get("base", 0) + span - 1)
    if job.get("stage") == "generate" and total > 0:
        units = int(plan.get("call_units") or 0)
        frac = call_fraction(int(plan.get("call_peak") or 0), int(plan.get("call_expected") or 0))
        extra = int(plan.get("span") or 100) * (units * frac) / total
        return min(99, base_value + int(extra))
    return base_value
