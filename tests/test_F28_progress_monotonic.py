# tests/test_F28_progress_monotonic.py
# CORE_FEATURE: F28
# CORE_RUNTIME: backend
# CORE_TITLE: the generation bar never goes down, moves inside a running call, and does not fall back to 0 at the outline -> generate hand-over
"""v2.0.0 (point 6) proof on a scratch DB with a scripted LLM:
1. progress_math - weights, in-call fraction (monotone, capped below the call's end).
2. bar_monotonic_and_moves_inside_call - the value /api/jobs/{id} reports (DB boundary +
   in-call estimate + high-water mark) never decreases across a whole run and takes
   values BETWEEN two unit boundaries while a call is still streaming.
3. outline_to_generate_never_resets - a document with NO stored outline (the lazy outline
   step) keeps the bar rising through the stage change (it used to return to 0)."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f28.db"

from database.init_db import initialize  # noqa: E402

initialize()

import services.pipeline as pipeline_module  # noqa: E402
from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import live_metrics, progress  # noqa: E402
from services.ai.outline_service import store_outline  # noqa: E402
from services.pipeline import run_generate_job  # noqa: E402

TMP = Path(tempfile.mkdtemp())

# ---------------------------------------------------------------- 1) the math
assert progress.stage_window(False, "generate") == (0, 100)
assert progress.stage_window(True, "outline") == (0, 20)
assert progress.stage_window(True, "generate") == (20, 80)
assert progress.generate_percent(0, 4, 20, 80) == 20 and progress.generate_percent(4, 4, 20, 80) == 100
last = -1.0
for tokens in range(0, 3000, 50):
    value = progress.call_fraction(tokens, 600)
    assert value >= last and value < progress.CALL_CAP + 1e-9, (tokens, value)
    last = value
assert progress.call_fraction(0, 600) == 0.0
print("PASS progress_math")

MCQ = {"type": "mcq", "question": "Q{n}?", "options": ["a", "b", "c", "d"], "answer": "a"}


class StreamingLLM:
    """Scripted double: every call streams 60 chunks through live_metrics (like the real
    client) and samples the value the API would report after each one."""

    def __init__(self, job_id, outline_first=False):
        self.job_id, self.outline_first, self.calls = job_id, outline_first, 0
        self.samples: list[tuple[str, int]] = []

    def _sample(self, tag):
        job = dict(jobs_queries.jobs_get_by_id(self.job_id))
        shown = progress.live_percent(job, live_metrics.snapshot(self.job_id))
        shown = live_metrics.raise_high_water(self.job_id, shown)
        self.samples.append((tag, shown))

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        self.calls += 1
        is_outline = self.outline_first and self.calls == 1
        live_metrics.call_started()
        for _ in range(60):
            live_metrics.chunk(1)
            self._sample("outline" if is_outline else "generate")
        live_metrics.call_finished(60, 25.0)
        if is_outline:
            text = json.dumps({"title": "Doc", "sections": [
                {"id": "sec_1", "title": "Plants", "summary": "s", "questions": 2,
                 "chunk_range": [0, 0]}]})
        else:
            text = json.dumps({"questions": [dict(MCQ, question=f"Q{self.calls}-{i}?") for i in range(2)]})
        return type("R", (), {"text": text, "tokens_generated": 60, "tokens_per_sec": 25.0})()


def make_run(name, with_outline):
    doc_id = documents_queries.documents_insert(name, ".txt", 1, f"sha-{name}", str(TMP / name), "en")
    chunks_queries.chunks_replace_for_document(
        doc_id, [{"seq": 0, "text": "Plants make food from light.", "section_title": "Plants", "page": 1}])
    if with_outline:
        store_outline(doc_id, {"title": name, "language": "en", "sections": [
            {"id": "sec_1", "title": "Plants", "summary": "", "questions": 2, "chunk_range": [0, 0]}]})
    run_id = runs_queries.runs_insert(doc_id, "lfm3:1.7b", ["sec_1"] if with_outline else [],
                                      ["mcq", "mcq"], 2, "en", 4)
    job_id = jobs_queries.jobs_insert("generate", doc_id, run_id, "generate", 4)
    jobs_queries.jobs_start(job_id)
    return doc_id, run_id, job_id


def execute(doc_id, run_id, job_id, llm, with_outline):
    pipeline_module.make_llm_client = lambda: llm
    run_generate_job(job_id, run_id, doc_id, ["sec_1"] if with_outline else [],
                     ["mcq", "mcq"], 2, "en", 0.5, 0, 300, section_count=1)


# ------------------------------------------- 2) stored outline: monotonic + in-call
doc_id, run_id, job_id = make_run("f28-a", True)
llm = StreamingLLM(job_id)
execute(doc_id, run_id, job_id, llm, True)
values = [v for _, v in llm.samples]
assert values == sorted(values), f"the bar went DOWN: {values}"
assert len(set(values)) > 6, f"the bar must move inside a call, saw only {sorted(set(values))}"
first_call = values[:60]
assert max(first_call) > 0 and max(first_call) < 50, \
    f"inside call 1 of 2 the bar must sit strictly between 0 and the boundary, got {max(first_call)}"
assert jobs_queries.jobs_get_by_id(job_id)["progress"] == 100
print("PASS bar_monotonic_and_moves_inside_call")

# ------------------------------------------- 3) lazy outline -> generate: no reset
doc_id, run_id, job_id = make_run("f28-b", False)
llm = StreamingLLM(job_id, outline_first=True)
execute(doc_id, run_id, job_id, llm, False)
values = [v for _, v in llm.samples]
assert values == sorted(values), f"the bar went DOWN across outline -> generate: {values}"
outline_max = max(v for tag, v in llm.samples if tag == "outline")
generate_min = min(v for tag, v in llm.samples if tag == "generate")
assert outline_max < 20 and generate_min >= outline_max, (outline_max, generate_min)
assert generate_min >= 2, "generate must not restart from 0 after the outline"
assert jobs_queries.jobs_get_by_id(job_id)["progress"] == 100
print("PASS outline_to_generate_never_resets")
print("PASS test_F28_progress_monotonic (3/3)")
