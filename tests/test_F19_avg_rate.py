# tests/test_F19_avg_rate.py
# CORE_FEATURE: F19
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: tokens_per_sec_avg is TOKEN-WEIGHTED per LLM call (rate x tokens / total tokens), all-skipped runs still report a rate, zero tokens stay 0.0
"""C31 (D7) SST proof through the REAL pipeline (run_generate_job on a scratch DB,
a scripted LLM standing in for the daemon). PROBE-proven on the OLD code: one call
serving per_section=5 questions at 25 tok/s stored 5.0 (the old math divided the
call's rate by the NUMBER OF QUESTIONS), two calls of 10 tok/s x 100 tokens and
30 tok/s x 300 tokens stored 20.0 instead of the token-weighted truth 25.0, and an
all-skipped run that still burned tokens stored 0.0. The C31 fix makes the 4th tuple
value of generate_section_questions the weighted numerator SUM(rate_i x tokens_i)
over the successful calls, and _avg_rate divides by the TOTAL tokens of those calls -
zero tokens is a clean 0.0, never a ZeroDivision. run_stats keeps its exact columns
and the API shape is unchanged; test_F06_job_finalize passes tokens_weighted without
asserting its derived value (checked - no assertion pins the old equation) and the
test_F14 unpackers never read the 4th value, so NO old assertion is weakened.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f19_avg.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from database.queries import stats as stats_queries  # noqa: E402
from services import pipeline  # noqa: E402
from services.ai import outline_service  # noqa: E402
from services.ai.clients import AskResult  # noqa: E402


def mcq_batch(n: int, tag: str) -> str:
    return json.dumps({"questions": [
        {"type": "mcq", "question": f"{tag} unique question {i}",
         "options": ["A", "B", "C", "D"], "answer": "A"} for i in range(n)]})


class ScriptedLLM:
    """One AskResult per ask_json call, exactly as the Ollama metadata reports it."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        self.calls += 1
        return self.answers.pop(0)


def run_case(name: str, answers, sections, per_section: int):
    doc = documents_queries.documents_insert(f"{name}.txt", ".txt", 3, f"sha-{name}",
                                             f"/tmp/{name}.txt", "en")
    outline_service.store_outline(doc, {"sections": [
        {"id": "sec_1", "title": "T", "summary": "body text", "chunk_range": [0, 0]},
        {"id": "sec_2", "title": "U", "summary": "more body", "chunk_range": [0, 0]}]})
    run_id = runs_queries.runs_insert(doc, "lfm3:mock", sections, ["mcq"], per_section,
                                      "en", len(sections) * per_section)
    job_id = jobs_queries.jobs_insert("generate", doc, run_id, "generate", 99)
    llm = ScriptedLLM(answers)
    real_factory = pipeline.make_llm_client
    pipeline.make_llm_client = lambda: llm
    try:
        pipeline.run_generate_job(job_id, run_id, doc, sections, ["mcq"], per_section,
                                  "en", 0.7, 0, 256)
    finally:
        pipeline.make_llm_client = real_factory
    return (llm, stats_queries.stats_get_by_run(run_id),
            runs_queries.runs_get_by_id(run_id))


# 1) ONE call serves per_section=5 questions at 25 tok/s -> the rate IS 25.0
llm, stats, run = run_case("one_call_five_q",
                           [AskResult(text=mcq_batch(5, "a"), tokens_generated=10,
                                      tokens_per_sec=25.0)],
                           ["sec_1"], 5)
assert run["done"] == 5, f"setup: 5 questions generated, got {run['done']}"
assert llm.calls == 1, f"setup: one call asked for all 5, got {llm.calls}"
assert stats["tokens_per_sec_avg"] == 25.0, \
    (f"D7: ONE call at 25 tok/s must store 25.0 (the old code stored 5.0), "
     f"got {stats['tokens_per_sec_avg']}")
assert stats["tokens_generated"] == 10, \
    f"D7: tokens_generated stays the call sum, got {stats['tokens_generated']}"
print("PASS stats_avg_one_call_serving_five_questions")

# 2) two calls: 10 tok/s x 100 tokens, 30 tok/s x 300 tokens -> (1000+9000)/400 = 25.0
llm, stats, run = run_case("two_calls_weighted",
                           [AskResult(text=mcq_batch(1, "b"), tokens_generated=100,
                                      tokens_per_sec=10.0),
                            AskResult(text=mcq_batch(1, "c"), tokens_generated=300,
                                      tokens_per_sec=30.0)],
                           ["sec_1", "sec_2"], 1)
assert llm.calls == 2 and run["done"] == 2, f"setup: two calls, got {llm.calls}/{run['done']}"
assert stats["tokens_per_sec_avg"] == 25.0, \
    (f"D7: the token-weighted mean of (10x100, 30x300) is 25.0 (the old code stored "
     f"20.0), got {stats['tokens_per_sec_avg']}")
assert stats["tokens_generated"] == 400, \
    f"D7: tokens_generated is the sum over the calls, got {stats['tokens_generated']}"
print("PASS stats_avg_is_token_weighted_per_call")

# 3) every answer invalid -> all skipped, but tokens WERE generated -> a non-zero rate
llm, stats, run = run_case("all_skipped_with_tokens",
                           [AskResult(text="completely not json at all",
                                      tokens_generated=50, tokens_per_sec=20.0),
                            AskResult(text="still not json", tokens_generated=30,
                                      tokens_per_sec=15.0)],
                           ["sec_1", "sec_2"], 1)
assert run["done"] == 0 and run["skipped"] == 2, \
    f"setup: both answers skipped, got {run['done']}/{run['skipped']}"
assert stats["tokens_per_sec_avg"] == round((20.0 * 50 + 15.0 * 30) / 80, 2), \
    (f"D7: a fully-skipped run still reports the rate of the tokens it burned "
     f"(the old code stored 0.0), got {stats['tokens_per_sec_avg']}")
assert stats["tokens_per_sec_avg"] != 0.0 and stats["tokens_generated"] == 80
print("PASS stats_avg_survives_all_skipped_runs")

# 4) zero tokens -> a clean 0.0, never a ZeroDivision
llm, stats, run = run_case("zero_tokens",
                           [AskResult(text=mcq_batch(2, "d"), tokens_generated=0,
                                      tokens_per_sec=0.0)],
                           ["sec_1"], 2)
assert run["done"] == 2, f"setup: the batch parsed, got {run['done']}"
assert stats["tokens_per_sec_avg"] == 0.0, \
    f"D7: zero tokens must stay 0.0, got {stats['tokens_per_sec_avg']}"
print("PASS stats_avg_zero_tokens_stays_zero")

print("PASS F19 token-weighted avg rate")
