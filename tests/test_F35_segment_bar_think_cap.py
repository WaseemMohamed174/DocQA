# tests/test_F35_segment_bar_think_cap.py
# CORE_FEATURE: F35
# CORE_RUNTIME: backend
# CORE_TITLE: reasoning can no longer eat the JSON budget (cap + think=False retry), the run bar is N segments, the model light survives reduced-motion
"""v2 proof:
1. think_cap_stops_a_runaway_reasoning_stream - more reasoning chunks than the headroom and no answer
   -> the stream is closed early, done_reason == 'think_limit'.
2. cut_reasoning_retries_without_thinking - attempt 1 (think=True) ends done=length with an empty
   answer; attempt 2 runs think=False and its question is stored; retry_count=0 still gets that one
   extra attempt; a clean first answer makes exactly ONE call.
3. segments_view - N equal segments, call fill = tokens spent / budget (never 1.0 before the call
   returns), attempts of one call add up, finished questions close as ok / skip.
4. model_name_match - 'lfm3:1.7b' == 'LFM3:1.7B' == 'lfm3:1.7b:latest'; and a streaming call
   makes /api/models answer model_loaded=True without asking the daemon.
5. ui_contract - index.html renders the segments (dividers + red skipped) and the reduced-motion
   exemption for the status dot sits AFTER the blanket 'animation: none !important' rule."""
import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f35.db"
os.environ["DOCQA_LOGS_DIR"] = tempfile.mkdtemp()

from database.init_db import initialize  # noqa: E402

initialize()
import services.ai.clients as clients  # noqa: E402
import services.ai.generation_service as gen  # noqa: E402
import services.live_metrics as lm  # noqa: E402
import services.models_service as ms  # noqa: E402
from services.ai.clients import AskResult  # noqa: E402
from shared.constants import LLM_THINK_EXTRA_TOKENS  # noqa: E402

# ---- 1 ------------------------------------------------------------------------------------
consumed = {"n": 0, "closed": False}


class RunawayStream:
    def __iter__(self):
        return self

    def __next__(self):
        consumed["n"] += 1
        if consumed["n"] > LLM_THINK_EXTRA_TOKENS * 3:
            raise AssertionError("the stream was never closed")
        return {"message": {"thinking": "x", "content": ""}, "done": False}

    def close(self):
        consumed["closed"] = True


class FakeSdk:
    def chat(self, **kwargs):
        return RunawayStream()


llm = clients.OllamaClient("lfm3:1.7b", "127.0.0.1:1", 4096)
llm.client = FakeSdk()
lm.begin("job-f35")
out = llm._stream({"model": "m"}, think_cap=LLM_THINK_EXTRA_TOKENS, think=True)
assert out["done_reason"] == "think_limit", out
assert consumed["closed"] and consumed["n"] <= LLM_THINK_EXTRA_TOKENS + 2, consumed
assert out["message"]["content"] == ""

# ---- 2 ------------------------------------------------------------------------------------
GOOD = json.dumps({"questions": [{"type": "short_answer", "question": "What is light?", "answer": "Waves"}]})


class FakeLlm:
    def __init__(self, replies):
        self.replies, self.think_seen = list(replies), []

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True,
                 json_schema=None, think=False):
        self.think_seen.append(think)
        text, reason = self.replies.pop(0)
        return AskResult(text=text, tokens_generated=100, tokens_per_sec=7.0,
                         thinking="reasoning " * 50 if think else "", done_reason=reason)


section = {"id": "s1", "title": "Light", "text": "Light is an electromagnetic wave. " * 5}
for retries in (1, 0):
    fake = FakeLlm([('{ "questions": [', "length"), (GOOD, "stop")])
    lm.begin("job-f35")
    questions, skipped, tokens, _ = gen.generate_section_questions(
        gen.set_request_type(dict(section), "short_answer"), "short_answer", 1, fake, 0.7, 300, retries)
    assert fake.think_seen == [True, False], (retries, fake.think_seen)
    assert len(questions) == 1 and skipped == 0, (questions, skipped)
fake = FakeLlm([(GOOD, "stop")])
questions, skipped, _, _ = gen.generate_section_questions(
    gen.set_request_type(dict(section), "short_answer"), "short_answer", 1, fake, 0.7, 300, 2)
assert fake.think_seen == [True] and len(questions) == 1, "a clean first answer must cost ONE call"

# ---- 2b: a repaired cut shows NO note; a lost question explains itself; 2 cuts stop the thinking
lm.begin("job-notes")
fake = FakeLlm([('{ "questions": [', "length"), (GOOD, "stop")])
gen.generate_section_questions(gen.set_request_type(dict(section), "short_answer"), "short_answer", 1, fake, 0.7, 300, 1)
assert lm.snapshot("job-notes")["notes"] == [], lm.snapshot("job-notes")["notes"]
lm.begin("job-notes")
fake = FakeLlm([("", "length"), ("", "stop")])
_, lost, _, _ = gen.generate_section_questions(gen.set_request_type(dict(section), "short_answer"), "short_answer", 1, fake, 0.7, 300, 1)
assert lost == 1 and lm.snapshot("job-notes")["notes"], "a skipped question must say why"
fake = FakeLlm([("", "length"), (GOOD, "stop"), ("", "length"), (GOOD, "stop"), (GOOD, "stop")])
for _ in range(3):
    gen.generate_section_questions(gen.set_request_type(dict(section), "short_answer"), "short_answer", 1, fake, 0.7, 300, 1)
    section = {**section, "text": section["text"] + " more"}
assert fake.think_seen == [True, False, True, False, False], fake.think_seen

# ---- 3 ------------------------------------------------------------------------------------
lm.begin("job-seg")
assert lm.snapshot("job-seg")["segments"] is None, "no plan yet -> no segments"
lm.set_segments(4)
lm.set_call_plan(2, 600)
lm.begin_attempt(1000)
lm.call_started()
lm.chunk(1)
for _ in range(499):
    lm.chunk(1)
seg = lm.snapshot("job-seg")["segments"]
assert seg["total"] == 4 and seg["states"] == [] and seg["call_units"] == 2, seg
assert abs(seg["call_fill"] - 0.5) < 0.01, seg
for _ in range(2000):
    lm.chunk(1)
assert lm.snapshot("job-seg")["segments"]["call_fill"] < 1.0, "never full before the call returns"
lm.call_finished(500, 7.0)
lm.begin_attempt(1000)   # a retry of the SAME call: the budgets add up, the bar does not jump back
seg = lm.snapshot("job-seg")["segments"]
assert seg["call_budget"] == 2000 and abs(seg["call_fill"] - 0.25) < 0.01, seg
lm.segment_results(1, 1)
seg = lm.snapshot("job-seg")["segments"]
assert seg["states"] == ["ok", "skip"] and seg["call_fill"] == 0.0, seg

# ---- 4 ------------------------------------------------------------------------------------
assert clients._same_model("LFM3:1.7B", "lfm3:1.7b") and clients._same_model("lfm3:1.7b:latest", "lfm3:1.7b")
assert not clients._same_model("lfm3:8b", "lfm3:1.7b") and not clients._same_model(None, "lfm3:1.7b")


class Boom:
    def list_models(self):
        return ["lfm3:1.7b"]

    def loaded_quiet(self):
        raise AssertionError("the daemon must not be asked while a call is streaming")


ms.make_llm_client = lambda: Boom()
lm.begin("job-live")
lm.call_started()
data = ms.models_overview()
assert data["model_loaded"] is True and data["ollama_reachable"] is True, data
lm.call_finished(0, 0.0)

# ---- 5 ------------------------------------------------------------------------------------
html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
assert "function renderSegments" in html and ".seg-div" in html and ".seg-skip" in html
blanket = html.index("*, *::before, *::after { animation: none !important")
exempt = html.index(".model-badge .dot:not(.ok), .model-state .dot:not(.ok) { animation: dot-fade", blanket)
assert exempt > blanket, "the dot exemption must come AFTER the blanket reduced-motion rule"
assert re.search(r"@keyframes dot-fade", html)
print("F35 ok")
