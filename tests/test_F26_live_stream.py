# tests/test_F26_live_stream.py
# CORE_FEATURE: F26
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: streamed tokens feed the live tok/s counter, schema format is sent, skip reasons are logged
"""1) OllamaClient streams (stream=True): every chunk bumps live_metrics BEFORE the call ends
and the final chunk's eval_count/eval_duration become the exact AskResult numbers.
2) a JSON schema is sent as `format` when given (structured outputs).
3) a skipped question leaves a readable reason in the log AND in live_metrics notes."""
import logging
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f26.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services import live_metrics  # noqa: E402
from services.ai import generation_service  # noqa: E402
from services.ai.clients import MockClient, OllamaClient  # noqa: E402

seen_during_stream: list[int] = []


class StreamDaemon:
    def __init__(self):
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)

        def gen():
            for word in ('{"a"', ":", " 1", "}"):
                yield {"message": {"content": word}, "done": False}
                snap = live_metrics.snapshot()
                seen_during_stream.append(snap["tokens"] if snap else -1)
            yield {"message": {"content": ""}, "done": True,
                   "eval_count": 4, "eval_duration": 1_000_000_000}
        return gen()


daemon = StreamDaemon()
client = OllamaClient(model="lfm3:1.7b", host="127.0.0.1:11434", num_ctx=4096)
client.client = daemon
live_metrics.begin("job_test")
schema = generation_service.question_schema("mcq", 2)
result = client.ask_json("sys", "user", 64, 0.3, json_schema=schema)
assert result.text == '{"a": 1}', result.text
assert (result.tokens_generated, result.tokens_per_sec) == (4, 4.0), result
assert daemon.calls[0]["stream"] is True and daemon.calls[0]["format"] == schema
assert seen_during_stream == [1, 2, 3, 4], f"the counter must tick DURING the call: {seen_during_stream}"
assert live_metrics.snapshot("job_test")["tokens"] == 4
assert live_metrics.snapshot("other_job") is None
print("PASS live_stream_ticks_during_call_and_schema_sent")

# --- skip reasons
records: list[logging.LogRecord] = []


class Catch(logging.Handler):
    def emit(self, record):
        records.append(record)


logging.getLogger("docqa.generation").addHandler(Catch())
live_metrics.begin("job_skip")
bad = '{"questions": [{"type": "mcq", "question": "Q?", "options": ["a", "b"], "answer": "a"}]}'
section = {"id": "sec_1", "title": "T", "text": "some text", "_qtype": "mcq"}
questions, skipped, _, _ = generation_service.generate_section_questions(
    section, "mcq", 1, MockClient(scripted=bad), 0.3, 100, 0)
assert questions == [] and skipped == 1
text = " ".join(r.getMessage() for r in records)
assert "exactly 4 distinct" in text and "sec_1" in text, text
notes = live_metrics.snapshot("job_skip")["notes"]
assert notes and "exactly 4 distinct" in notes[0], notes
print("PASS skip_reason_logged_and_surfaced")
