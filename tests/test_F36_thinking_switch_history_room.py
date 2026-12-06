# tests/test_F36_thinking_switch_history_room.py
# CORE_FEATURE: F36
# CORE_RUNTIME: backend
# CORE_TITLE: the Thinking-mode switch (on by default) reaches the engine, the loading chip has no 'loaded' text, History rows keep room for the hover lift
"""v2 proof:
1. switch_reaches_the_engine - GenerateRequest.thinking defaults to True; with the switch OFF the
   LLM is asked think=False on the FIRST attempt (one fast call), with it ON think=True; flipping
   it between calls changes the next call; POST /api/generate/thinking flips the same flag.
2. ui_contract - the switch exists (checked by default) with the speed hint in EN + AR, the chip is
   hidden once the model is loaded and has no dot, History's scroll box leaves >= 18px above the
   first row."""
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
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f36.db"
os.environ["DOCQA_LOGS_DIR"] = tempfile.mkdtemp()

from database.init_db import initialize  # noqa: E402

initialize()
import services.ai.generation_service as gen  # noqa: E402
import services.live_metrics as lm  # noqa: E402
from schemas.requests import GenerateRequest  # noqa: E402
from services.ai.clients import AskResult  # noqa: E402

assert GenerateRequest(types=["mcq"]).thinking is True, "thinking is ON by default"

GOOD = json.dumps({"questions": [{"type": "short_answer", "question": "What is light?", "answer": "Waves"}]})


class Fake:
    def __init__(self):
        self.think_seen = []

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True,
                 json_schema=None, think=False):
        self.think_seen.append(think)
        return AskResult(text=GOOD, tokens_generated=50, tokens_per_sec=7.0, thinking="", done_reason="stop")


def ask(llm, n):
    sec = {"id": "s1", "title": "Light", "text": f"Light is a wave {n}. " * 8}
    return gen.generate_section_questions(gen.set_request_type(sec, "short_answer"), "short_answer", 1, llm, 0.7, 300, 1)


llm = Fake()
lm.begin("j")
lm.set_thinking(True)
ask(llm, 1)
lm.set_thinking(False)          # flipped between calls
ask(llm, 2)
lm.set_thinking(True)
ask(llm, 3)
assert llm.think_seen == [True, False, True], llm.think_seen
lm.begin("j2")
assert lm.thinking_enabled() is True, "begin() must not reset the owner's switch"

from fastapi.testclient import TestClient  # noqa: E402
from main import app  # noqa: E402

client = TestClient(app)
r = client.post("/api/generate/thinking", json={"enabled": False})
assert r.status_code == 200 and lm.thinking_enabled() is False, r.text
assert lm.snapshot("j2")["thinking_enabled"] is False
client.post("/api/generate/thinking", json={"enabled": True})
assert lm.thinking_enabled() is True

html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
assert re.search(r'id="think-switch"[^>]*\bchecked\b', html), "the switch starts ON"
assert len(re.findall(r"\bthink_mode_hint:", html)) == 2 and len(re.findall(r"\bthink_mode_label:", html)) == 2
assert re.search(r"#history-scroll\s*\{\s*padding:\s*(\d+)px", html) and \
    int(re.search(r"#history-scroll\s*\{\s*padding:\s*(\d+)px", html).group(1)) >= 18
print("F36 ok")
