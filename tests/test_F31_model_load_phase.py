# tests/test_F31_model_load_phase.py
# CORE_FEATURE: F31
# CORE_RUNTIME: backend
# CORE_TITLE: a generate job loads the model FIRST (phase loading_model, no clock/tokens), skips the phase when loaded, can be cancelled, and reports load errors
"""v2.0.0 proof on a scratch DB with a scripted LLM:
1. phase_order - an unloaded model: the snapshot reports phase 'loading_model' with a growing,
   capped, never-decreasing estimate and run_elapsed None; once loaded the phase moves on to
   outline/generate and run_elapsed starts near 0; no tokens were counted during the load.
2. loaded_model_skips_phase - model_loaded() True: the phase never appears.
3. cancel_during_load - cancelling while the model loads ends the run 'cancelled' with no calls.
4. load_error_is_published - a failing warm-up publishes the error (notes + model_load.error) and fails the run.
5. last_load_time_is_remembered - the measured load time is stored and used as the next estimate."""
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f31.db"

from database.init_db import initialize  # noqa: E402

initialize()

import services.pipeline as pipeline_module  # noqa: E402
from core.errors import LLMUnavailableError  # noqa: E402
from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries.app_state import app_state_get  # noqa: E402
from services import jobs_service, live_metrics  # noqa: E402
from services.ai.outline_service import store_outline  # noqa: E402
from services.pipeline import run_generate_job  # noqa: E402

TMP = Path(tempfile.mkdtemp())
MCQ = {"type": "mcq", "question": "Q?", "options": ["a", "b", "c", "d"], "answer": "a"}


class LLM:
    model = "lfm3:1.7b"

    def __init__(self, job_id, loaded=False, load_s=0.0, fail=False):
        self.job_id, self.loaded, self.load_s, self.fail = job_id, loaded, load_s, fail
        self.phases, self.elapsed, self.loads, self.calls, self.tokens_during_load = [], [], [], 0, []

    def model_loaded(self):
        return self.loaded

    def warm_up(self):
        end = time.monotonic() + self.load_s
        while time.monotonic() < end:
            snap = live_metrics.snapshot(self.job_id)
            if snap:
                self.phases.append(snap["phase"]); self.elapsed.append(snap["run_elapsed"])
                self.tokens_during_load.append(snap["tokens"])
                if snap["model_load"]:
                    self.loads.append(snap["model_load"]["percent"])
            time.sleep(0.05)
        if self.fail:
            raise LLMUnavailableError("cannot reach Ollama at http://127.0.0.1:11434")
        self.loaded = True

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True, **kw):
        self.calls += 1
        snap = live_metrics.snapshot(self.job_id)
        self.phases.append(snap["phase"]); self.elapsed.append(snap["run_elapsed"])
        live_metrics.call_started(); live_metrics.chunk(5); live_metrics.call_finished(5, 20.0)
        text = json.dumps({"questions": [dict(MCQ, question="Q-1?")]})
        return type("R", (), {"text": text, "tokens_generated": 5, "tokens_per_sec": 20.0})()


def make_run(name):
    doc_id = documents_queries.documents_insert(name, ".txt", 1, f"sha-{name}", str(TMP / name), "en")
    chunks_queries.chunks_replace_for_document(
        doc_id, [{"seq": 0, "text": "Plants make food from light.", "section_title": "Plants", "page": 1}])
    store_outline(doc_id, {"title": name, "language": "en", "sections": [
        {"id": "sec_1", "title": "Plants", "summary": "", "questions": 1, "chunk_range": [0, 0]}]})
    run_id = runs_queries.runs_insert(doc_id, "lfm3:1.7b", ["sec_1"], ["mcq"], 1, "en", 4)
    job_id = jobs_queries.jobs_insert("generate", doc_id, run_id, "generate", 1)
    jobs_queries.jobs_start(job_id)
    return doc_id, run_id, job_id


def execute(doc_id, run_id, job_id, llm):
    pipeline_module.make_llm_client = lambda: llm
    run_generate_job(job_id, run_id, doc_id, ["sec_1"], ["mcq"], 1, "en", 0.5, 0, 300, section_count=1)


# 1) phase order
doc_id, run_id, job_id = make_run("f31-a")
llm = LLM(job_id, load_s=1.2)
execute(doc_id, run_id, job_id, llm)
assert "loading_model" in llm.phases, f"the load phase never appeared: {llm.phases}"
assert all(e is None for e in llm.elapsed[:len(llm.loads)]), "the run clock must be OFF while loading"
assert all(tok == 0 for tok in llm.tokens_during_load), "no tokens may be counted while loading"
assert llm.loads == sorted(llm.loads) and 0 < max(llm.loads) <= 95, f"estimate must be monotone and capped: {llm.loads}"
after = [p for p in llm.phases if p != "loading_model"]
assert after and after[0] in ("generate", "outline"), f"work must follow the load: {llm.phases}"
assert llm.elapsed[-1] is not None and llm.elapsed[-1] < 3, f"the clock must start AFTER the load: {llm.elapsed[-1]}"
assert llm.calls == 1
print("PASS phase_order")

# 2) loaded model skips the phase
doc_id, run_id, job_id = make_run("f31-b")
llm = LLM(job_id, loaded=True)
execute(doc_id, run_id, job_id, llm)
assert "loading_model" not in llm.phases and llm.calls == 1, llm.phases
print("PASS loaded_model_skips_phase")

# 3) cancel during load
doc_id, run_id, job_id = make_run("f31-c")
llm = LLM(job_id, load_s=3.0)
threading.Timer(0.6, lambda: jobs_service.cancel(job_id)).start()
execute(doc_id, run_id, job_id, llm)
assert llm.calls == 0, "no LLM call may start after a cancel during the load"
assert runs_queries.runs_get_by_id(run_id)["status"] == "cancelled", runs_queries.runs_get_by_id(run_id)["status"]
print("PASS cancel_during_load")

# 4) load error
doc_id, run_id, job_id = make_run("f31-d")
llm = LLM(job_id, load_s=0.3, fail=True)
try:
    execute(doc_id, run_id, job_id, llm)
    raise AssertionError("a failing warm-up must fail the run")
except LLMUnavailableError:
    pass
snap = live_metrics.snapshot(job_id)
assert snap["model_load"] and "Ollama" in snap["model_load"]["error"], snap["model_load"]
assert any("Ollama" in n for n in snap["notes"]) and llm.calls == 0
assert runs_queries.runs_get_by_id(run_id)["status"] == "failed"
print("PASS load_error_is_published")

# 5) remembered load time
row = app_state_get(f"{pipeline_module.MODEL_LOAD_KEY_PREFIX}lfm3:1.7b")
stored = row["value"] if row else None
assert stored and 1.0 <= float(stored) <= 3.0, f"measured load time must be stored, got {stored}"
print("PASS last_load_time_is_remembered")
print("PASS test_F31_model_load_phase (5/5)")
