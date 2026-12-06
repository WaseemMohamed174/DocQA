# tests/test_F37_numbered_source_switch_lanes.py
# CORE_FEATURE: F37
# CORE_RUNTIME: backend
# CORE_TITLE: numbered questions + source file, strong delete warning, thinking switch restart, live phases, uploads beside a run, max_tokens 2048
"""Proof of the owner's six points:
1. questions carry `seq` (1..N inside the run) and `document_name`; the UI shows both instead of the type chip.
2. deleting a file deletes its questions (cascade) - the UI warns with the REAL counts; a file with a live job is refused (409).
3. a CONFIRMED thinking flip stops the streaming call, the same question restarts without consuming a retry.
4. the live card knows its phase (waiting -> thinking -> answering) and the wait text says 'thinking to start'.
5. an upload (ingest lane) is accepted while a generation runs; two generations still conflict.
6. generation.max_tokens defaults to 2048."""
import os
import re
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f37.db"
os.environ["DOCQA_LOGS_DIR"] = tempfile.mkdtemp()

from database.init_db import initialize  # noqa: E402

initialize()
import json  # noqa: E402

import services.ai.generation_service as gen  # noqa: E402
import services.live_metrics as lm  # noqa: E402
from core.errors import ConflictError  # noqa: E402
from database.queries import documents as docs_q  # noqa: E402
from database.queries import jobs as jobs_q  # noqa: E402
from database.queries import questions as q_q  # noqa: E402
from database.queries import runs as runs_q  # noqa: E402
from services import jobs_service, settings_service  # noqa: E402
from services.ai.clients import AskResult, OllamaClient  # noqa: E402

# ---- 6) default 2048
assert settings_service.defaults()["generation.max_tokens"] == 2048, "max_tokens default must be 2048"

# ---- 1) seq + document_name
doc = docs_q.documents_insert("physics-notes.pdf", "pdf", 10, "sha-f37", "/x", "en")
run = runs_q.runs_insert(doc, "m", [], ["mcq"], 1, "en", 3)
for i in range(3):
    q_q.questions_insert(run, "s1", "t", "short_answer", f"Question text {i}?", None, "a", None, None)
listing = q_q.questions_list_for_run(run)
assert [x["seq"] for x in listing["items"]] == [1, 2, 3], listing
assert all(x["document_name"] == "physics-notes.pdf" for x in listing["items"])
after = q_q.questions_list_for_run(run, listing["items"][1]["id"])["items"]
assert [x["seq"] for x in after] == [3], "the incremental feed must continue the numbering"
bank = q_q.questions_list_filtered()
assert all(x["document_name"] == "physics-notes.pdf" for x in bank["items"])

# ---- 3) a confirmed switch restarts the SAME question and costs no retry
GOOD = json.dumps({"questions": [{"type": "short_answer", "question": "What is light?", "answer": "Waves"}]})


class Switcher:
    def __init__(self):
        self.calls = []

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True,
                 json_schema=None, think=False):
        self.calls.append(think)
        lm.call_started(think)
        if len(self.calls) == 1:
            assert lm.set_thinking(False, restart=True) is True, "a streaming call must accept the restart"
            lm.call_finished(7, 5.0)
            return AskResult(text="", tokens_generated=7, tokens_per_sec=5.0, thinking="half", done_reason="switch_restart")
        lm.call_finished(20, 5.0)
        return AskResult(text=GOOD, tokens_generated=20, tokens_per_sec=5.0, thinking="", done_reason="stop")


lm.begin("j37")
lm.set_thinking(True)
llm = Switcher()
sec = {"id": "s1", "title": "Light", "text": "Light is a wave. " * 10}
valid, skipped, _t, _w = gen.generate_section_questions(
    gen.set_request_type(sec, "short_answer"), "short_answer", 1, llm, 0.3, 300, 0)   # retry_count=0
assert llm.calls == [True, False], f"restart must re-ask WITHOUT thinking: {llm.calls}"
assert len(valid) == 1 and skipped == 0, (valid, skipped)
assert lm.restart_requested() is False
assert lm.snapshot("j37")["retry_reason"] == "switch"
print("PASS switch_restarts_same_question")

# flipping with no call in flight only stores the value
lm.call_finished(0, 0.0)
assert lm.set_thinking(True, restart=True) is False and lm.thinking_enabled() is True

# the REAL stream loop stops on a restart request and reports it
class FakeStream:
    def __init__(self):
        self.n = 0
        self.closed = False

    def __iter__(self):
        return self

    def __next__(self):
        self.n += 1
        if self.n == 3:
            lm.set_thinking(False, restart=True)
        if self.n > 50:
            raise StopIteration
        return {"message": {"content": "", "thinking": "t"}, "done": False}

    def close(self):
        self.closed = True


class FakeClient:
    def __init__(self, stream):
        self.stream = stream

    def chat(self, **kwargs):
        return self.stream


oc = OllamaClient.__new__(OllamaClient)
stream = FakeStream()
oc.client = FakeClient(stream)
lm.begin("j37b")
lm.set_thinking(True)
lm.call_started(True)
out = oc._stream({"model": "m"}, think_cap=10000, think=True)
assert out["done_reason"] == "switch_restart" and stream.closed and stream.n < 10, (out["done_reason"], stream.n)
print("PASS stream_stops_on_confirmed_switch")

# ---- 4) live phases
lm.begin("j37c")
lm.call_started(True)
assert lm.snapshot("j37c")["call_phase"] == "waiting" and lm.snapshot("j37c")["call_thinking"] is True
lm.thinking_chunk("hmm")
assert lm.snapshot("j37c")["call_phase"] == "thinking"
lm.raw_chunk("{")
assert lm.snapshot("j37c")["call_phase"] == "answering", "reasoning done + content streaming = preparing the question"
lm.call_started(False)
lm.raw_chunk("{")
assert lm.snapshot("j37c")["call_phase"] == "writing"
print("PASS live_phases")

# ---- 5) lanes: upload beside a run
release = threading.Event()
started = threading.Event()


def blocker():
    started.set()
    release.wait(10)


gen_job = jobs_q.jobs_insert("generate", doc, run, "generate", 1)
jobs_service.spawn(gen_job, blocker)
assert started.wait(5)
jobs_service.ensure_free("ingest")                      # must NOT raise: the model is not involved
ing_job = jobs_q.jobs_insert("ingest", doc, None, "extract", 1)
jobs_service.spawn(ing_job, lambda: None)               # accepted while the generation runs
gen2 = jobs_q.jobs_insert("generate", doc, run, "generate", 1)
try:
    jobs_service.ensure_free("generate")
    raise AssertionError("a second generation must still be refused")
except ConflictError:
    pass
try:
    jobs_service.spawn(gen2, lambda: None)
    raise AssertionError("a second generation must still be refused")
except ConflictError:
    pass
# deleting a file with a live job is refused
from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)
r = client.delete(f"/api/documents/{doc}")
assert r.status_code == 409, f"a file with a running job must not be deleted: {r.status_code} {r.text}"
release.set()
import time  # noqa: E402

for _ in range(100):
    if jobs_q.jobs_active_count() == 0:
        break
    time.sleep(0.05)
print("PASS upload_beside_run")

# ---- 2) delete cascades the questions
r = client.delete(f"/api/documents/{doc}")
assert r.status_code == 200, r.text
assert q_q.questions_list_filtered(document_id=doc)["total"] == 0, "the file's questions must be gone"
print("PASS delete_removes_questions")

# ---- UI contract
html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
assert "think_waiting: \"Waiting for thinking to start\"" in html
assert "Waiting for the first tokens" not in html
for key in ("confirm_delete_doc_title", "think_switch_off_title", "think_switch_on_title", "think_done_preparing",
            "q_from_file", "bank_source", "think_retry_cut"):
    assert len(re.findall(rf"\b{key}:", html)) == 2, f"{key} must exist in EN and AR"
assert 'data-testid", "q-source"' in html and 'data-testid", "q-num"' in html
assert "restart: true" in html, "the confirmed flip must ask for the restart"
assert "jobTimers" in html and "let jobTimer " not in html, "upload and run poll independently"
assert "currentDocument = { id: data.document_id" not in html, "an upload must never select itself"
assert "gen-results-file" in html and "setGenFile(" in html
print("F37 ok")
