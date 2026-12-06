# tests/test_F14_validation_edges.py
# CORE_FEATURE: F14
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: mcq answer normalization, option/duplicate/fill_blank validation, top-up within the retry budget, no swallowed exceptions, progress reaches 100%
"""C30 (P6 + P7 + P8) SST proof: mcq answers given as a bare letter ('A', 'A)', 'A.',
'b.') or as the option text without its prefix normalize to the FULL option (small
models do this constantly - the old code skipped them all); duplicate or EMPTY options
and a fill_blank without '____' are rejected; a duplicated question inside one batch or
across types within the section is stored ONCE; a partial batch is TOPPED UP by a second
attempt asking (count - valid) within the SAME retry_count budget (PROBE-proven: the old
loop broke on the first non-empty answer); a generic Exception under the LLM call is
RAISED, never swallowed as a silent retry (PROBE-proven); skipped == count - valid always;
and a run that ends with skipped questions still finishes with the job progress at 100%.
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

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f14_edges.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services.ai import generation_service  # noqa: E402
from services.ai.clients import AskResult, MockClient  # noqa: E402


class SeqLLM(MockClient):
    """One scripted answer per ask_json call (a small-model day in order)."""

    def __init__(self, scripted_list):
        super().__init__(scripted=None)
        self._answers = list(scripted_list)
        self.calls = 0

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        self.calls += 1
        answer = self._answers.pop(0) if self._answers else '{"questions": []}'
        return AskResult(text=answer, tokens_generated=10, tokens_per_sec=25.0)


class BoomLLM(MockClient):
    """A generic programming error under the LLM call - NOT a typed retryable one."""

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        raise RuntimeError("boom: a bug, not a timeout")


MCQ_OPTIONS = ["A) light", "B) water", "C) soil", "D) sound"]


def mcq(answer, options=None):
    return {"type": "mcq", "question": "What do chloroplasts absorb?",
            "options": options if options is not None else MCQ_OPTIONS, "answer": answer}


def section(qtype="mcq"):
    return generation_service.set_request_type(
        {"id": "sec_1", "title": "Photosynthesis", "summary": "body text",
         "chunk_range": [0, 0]}, qtype)


# (P6a) mcq answer normalization: bare letters with any suffix, case-insensitive
for answer, expected in (("A", "A) light"), ("A)", "A) light"), ("A.", "A) light"),
                         ("b.", "B) water"), ("B)", "B) water"), ("d", "D) sound"),
                         ("light", "A) light")):
    parsed = generation_service._parse_question(json.dumps(mcq(answer)), "mcq")
    assert parsed is not None, f"P6a: answer {answer!r} must be accepted"
    assert parsed["answer"] == expected, \
        f"P6a: answer {answer!r} must normalize to {expected!r}, got {parsed['answer']!r}"
print("PASS question_validation_mcq_answer_normalizes")

# still rejected: a letter with no option behind it, or text matching nothing
for answer in ("E", "E)", "nope", "4"):
    parsed = generation_service._parse_question(json.dumps(mcq(answer)), "mcq")
    assert parsed is None, f"P6a: answer {answer!r} must stay rejected"
print("PASS question_validation_mcq_answer_still_strict")

# (P6b) duplicate options and EMPTY options are rejected; normalization applies first
for options in (["A) light", "A) light", "C) soil", "D) sound"],
                ["A) light", "B) water", "C) soil", ""],
                ["A) light", "B) water", "C) soil", " light "]):
    parsed = generation_service._parse_question(json.dumps(mcq("A", options)), "mcq")
    assert parsed is None, f"P6b: options {options!r} must be rejected"
print("PASS question_validation_option_edges")

# (P6c) a fill_blank question without the ____ marker is rejected
parsed = generation_service._parse_question(
    json.dumps({"type": "fill_blank", "question": "Chloroplasts absorb light.",
                "options": None, "answer": "light"}), "fill_blank")
assert parsed is None, "P6c: fill_blank without '____' must be rejected"
parsed = generation_service._parse_question(
    json.dumps({"type": "fill_blank", "question": "Chloroplasts absorb ____.",
                "options": None, "answer": "light"}), "fill_blank")
assert parsed is not None, "P6c: fill_blank WITH '____' must stay accepted"
print("PASS question_validation_fill_blank_marker")

# (P6d) a duplicated question inside ONE batch is stored once, counted as skipped once
seen = set()
llm = SeqLLM([json.dumps({"questions": [mcq("A"), mcq("A")]})])
qs, skipped, tokens, rate = generation_service.generate_section_questions(
    section(), "mcq", 2, llm, 0.7, 256, 0, "en", seen)
assert len(qs) == 1, f"P6d: the duplicate must be dropped, got {len(qs)}"
assert skipped == 1, f"P6d: skipped == count - valid, got {skipped}"
print("PASS question_validation_in_batch_dedupe")

# (P6d) the SAME question arriving under another TYPE in the same section is dropped too
tf = {"type": "true_false", "question": "What do chloroplasts absorb?",
      "options": ["True", "False"], "answer": "True"}
llm = SeqLLM([json.dumps({"questions": [tf]})])
qs2, skipped2, _, _ = generation_service.generate_section_questions(
    section("true_false"), "true_false", 1, llm, 0.7, 256, 0, "en", seen)
assert qs2 == [] and skipped2 == 1, \
    f"P6d: a cross-type duplicate must be dropped (got {len(qs2)} questions, skipped {skipped2})"
print("PASS question_validation_cross_type_dedupe")

# (P7) top-up: a partial first answer is topped up within the SAME retry budget
OPTS = MCQ_OPTIONS
llm = SeqLLM([
    json.dumps({"questions": [mcq("A"), "garbage-item"]}),          # 1 valid of 5
    json.dumps({"questions": [
        {"type": "mcq", "question": "Second question?", "options": OPTS, "answer": "B) water"},
        {"type": "mcq", "question": "Third question?", "options": OPTS, "answer": "C) soil"},
        {"type": "mcq", "question": "Fourth question?", "options": OPTS, "answer": "D) sound"},
        {"type": "mcq", "question": "Fifth question?", "options": OPTS, "answer": "A) light"}]}),
])
qs7, skipped7, _, _ = generation_service.generate_section_questions(
    section(), "mcq", 5, llm, 0.7, 256, 2, "en", set())
assert len(qs7) == 5, f"P7: the top-up must complete the batch, got {len(qs7)}"
assert skipped7 == 0, f"P7: skipped == count - valid, got {skipped7}"
assert llm.calls == 2, f"P7: exactly the top-up call ran (calls={llm.calls})"
print("PASS question_validation_topup_completes_batch")

# (P7) the budget is NEVER exceeded: garbage forever -> retry_count + 1 calls total
llm = SeqLLM(["not json"] * 4)
qs8, skipped8, _, _ = generation_service.generate_section_questions(
    section(), "mcq", 5, llm, 0.7, 256, 2, "en", set())
assert qs8 == [] and skipped8 == 5, "P7: garbage stays skipped == count"
assert llm.calls == 3, f"P7: the retry budget bounds the calls (got {llm.calls})"
print("PASS question_validation_topup_within_retry_budget")

# (P8b) a generic exception RAISES - never swallowed as a silent retry
try:
    generation_service.generate_section_questions(section(), "mcq", 1, BoomLLM(),
                                                  0.7, 256, 1, "en", set())
    raise AssertionError("P8b: a RuntimeError under the LLM call must propagate")
except RuntimeError:
    pass
print("PASS question_validation_generic_exception_raises")

# (P8a) pipeline-level: a run that ends with skipped questions still hits progress 100%
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import pipeline  # noqa: E402
from services.ai import outline_service  # noqa: E402

DOC = "f14-progress"
documents_queries.documents_insert("f14-progress.txt", ".txt", 10, "sha-f14-p",
                                   "/tmp/f14-p", "en", DOC)
outline_service.store_outline(DOC, {"sections": [{"id": "sec_1", "title": "T",
                                                  "summary": "body", "chunk_range": [0, 0]}]})
run_id = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "auto", 1)
job_id = jobs_queries.jobs_insert("generate", DOC, run_id, "generate", 1)
real_factory = pipeline.make_llm_client
pipeline.make_llm_client = lambda: SeqLLM(["completely not json"])   # 1 valid of 1? no: skipped
try:
    pipeline.run_generate_job(job_id, run_id, DOC, ["sec_1"], ["mcq"], 1, "auto", 0.7, 1, 256)
finally:
    pipeline.make_llm_client = real_factory
job = jobs_queries.jobs_get_by_id(job_id)
run = runs_queries.runs_get_by_id(run_id)
assert run["done"] == 0 and run["skipped"] == 1, \
    f"P8a: counters must be done=0 skipped=1, got {run['done']}/{run['skipped']}"
assert job["progress"] == 100, \
    f"P8a: a finished run with skips must end at 100% progress, got {job['progress']}"
assert job["done_units"] == 1 and job["total_units"] == 1, \
    f"P8a: done_units counts done+skipped, got {job['done_units']}/{job['total_units']}"
print("PASS question_validation_progress_reaches_100")

print("PASS question_validation_edges")
