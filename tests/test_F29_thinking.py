# tests/test_F29_thinking.py
# CORE_FEATURE: F29
# CORE_RUNTIME: backend
# CORE_TITLE: question generation streams the model's reasoning live, falls back cleanly when the model cannot think, stores it per question and migrates old databases
"""v2.0.0 (point 7):
1. thinking_streams_live_and_is_returned - think=True is sent, every reasoning chunk lands in
   live_metrics BEFORE the call ends, AskResult.thinking carries the joined text, the answer
   text stays untouched.
2. unsupported_model_falls_back_without_error - a daemon that rejects think=True is remembered
   per (host, model), the call still succeeds, think_mode reads 'unsupported', the raw output
   is streamed instead and result.thinking is ''.
3. thinking_is_stored_per_question - a run through the pipeline stores the call's reasoning
   in questions.thinking and the API row carries it.
4. old_database_gets_the_column - a legacy questions table without the column is upgraded in
   place, idempotently, old rows keep NULL."""
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f29.db"

from database.init_db import ensure_questions_thinking, initialize  # noqa: E402

initialize()

import services.pipeline as pipeline_module  # noqa: E402
from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import questions as questions_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import live_metrics  # noqa: E402
from services.ai.clients import OllamaClient, reset_think_cache  # noqa: E402
from services.ai.outline_service import store_outline  # noqa: E402
from services.pipeline import run_generate_job  # noqa: E402

reset_think_cache()
seen_thinking: list[str] = []


class ThinkingDaemon:
    def __init__(self, supports_think: bool):
        self.supports_think, self.calls = supports_think, []

    def chat(self, think=None, **kwargs):
        self.calls.append((think, kwargs["options"]["num_predict"]))
        if think is True and not self.supports_think:
            raise RuntimeError("model does not support thinking")

        def gen():
            if think is True:
                for word in ("first ", "then ", "answer"):
                    yield {"message": {"content": "", "thinking": word}, "done": False}
                    seen_thinking.append(live_metrics.snapshot()["thinking"])
            for word in ('{"a"', ": 1}"):
                yield {"message": {"content": word}, "done": False}
            yield {"message": {"content": ""}, "done": True, "eval_count": 5, "eval_duration": 1_000_000_000}
        return gen()


# 1) ------------------------------------------------------------ live + returned
daemon = ThinkingDaemon(True)
client = OllamaClient(model="lfm3:think", host="127.0.0.1:11434", num_ctx=4096)
client.client = daemon
live_metrics.begin("job_think")
result = client.ask_json("sys", "user", 100, 0.3, think=True)
assert daemon.calls[0][0] is True, daemon.calls
assert daemon.calls[0][1] > 100, f"the reasoning needs its own token headroom: {daemon.calls}"
assert result.thinking == "first then answer", result.thinking
assert result.text == '{"a": 1}', result.text
assert seen_thinking == ["first ", "first then ", "first then answer"], seen_thinking
assert live_metrics.snapshot("job_think")["thinking_mode"] == "on"
print("PASS thinking_streams_live_and_is_returned")

# 2) ------------------------------------------------------------ unsupported model
daemon2 = ThinkingDaemon(False)
client2 = OllamaClient(model="lfm3:plain", host="127.0.0.1:11434", num_ctx=4096)
client2.client = daemon2
live_metrics.begin("job_plain")
result2 = client2.ask_json("sys", "user", 100, 0.3, think=True)
assert result2.text == '{"a": 1}' and result2.thinking == "", result2
snap = live_metrics.snapshot("job_plain")
assert snap["thinking_mode"] == "unsupported" and snap["thinking"] == "", snap
assert snap["raw_output"] == '{"a": 1}', f"the raw output must stream instead: {snap}"
before = len(daemon2.calls)
client2.ask_json("sys", "user", 100, 0.3, think=True)
assert len(daemon2.calls) == before + 1, "the rejection must be remembered - no second think=True probe"
print("PASS unsupported_model_falls_back_without_error")

# 3) ------------------------------------------------------------ stored per question
MCQ = {"type": "mcq", "question": "What is stored?", "options": ["a", "b", "c", "d"], "answer": "a"}


class ThinkingLLM:
    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True,
                 json_schema=None, think=False):
        assert think is True, "question generation must ask for reasoning"
        return type("R", (), {"text": json.dumps({"questions": [MCQ]}), "tokens_generated": 10,
                              "tokens_per_sec": 20.0, "thinking": "I will ask about storage."})()


doc_id = documents_queries.documents_insert("f29", ".txt", 1, "sha-f29", str(Path(tempfile.mkdtemp()) / "f29"), "en")
chunks_queries.chunks_replace_for_document(doc_id, [{"seq": 0, "text": "Plants store energy.", "section_title": "P", "page": 1}])
store_outline(doc_id, {"title": "f29", "language": "en", "sections": [
    {"id": "sec_1", "title": "P", "summary": "", "questions": 1, "chunk_range": [0, 0]}]})
run_id = runs_queries.runs_insert(doc_id, "lfm3:1.7b", ["sec_1"], ["mcq"], 1, "en", 1)
job_id = jobs_queries.jobs_insert("generate", doc_id, run_id, "generate", 1)
jobs_queries.jobs_start(job_id)
pipeline_module.make_llm_client = lambda: ThinkingLLM()
run_generate_job(job_id, run_id, doc_id, ["sec_1"], ["mcq"], 1, "en", 0.5, 0, 300)
rows = questions_queries.questions_list_for_run(run_id)["items"]
assert len(rows) == 1 and dict(rows[0])["thinking"] == "I will ask about storage.", [dict(r) for r in rows]
print("PASS thinking_is_stored_per_question")

# 4) ------------------------------------------------------------ old database upgrade
legacy = sqlite3.connect(":memory:")
legacy.row_factory = sqlite3.Row
legacy.execute("CREATE TABLE questions (id INTEGER PRIMARY KEY, run_id TEXT, qtype TEXT, question TEXT, answer TEXT)")
legacy.execute("INSERT INTO questions(run_id, qtype, question, answer) VALUES('r', 'mcq', 'old?', 'a')")
assert ensure_questions_thinking(legacy) == ["added questions.thinking"]
assert ensure_questions_thinking(legacy) == [], "the upgrade must be idempotent"
old = legacy.execute("SELECT question, thinking FROM questions").fetchone()
assert old["question"] == "old?" and old["thinking"] is None
print("PASS old_database_gets_the_column")
print("PASS test_F29_thinking (4/4)")
