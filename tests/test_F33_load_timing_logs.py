# tests/test_F33_load_timing_logs.py
# CORE_FEATURE: F33
# CORE_RUNTIME: backend
# CORE_TITLE: the backend writes model-load and per-call timing to Logs/docqa-backend.log (and why an answer was cut)
"""v2 proof with a scripted Ollama double (no daemon):
1. info_goes_to_file_not_console - an INFO record from docqa.* lands in docqa-backend.log, the console
   handler stays at WARNING.
2. call_timing_line - ask_json logs load / prompt / eval / wall / done / content+thinking chars.
3. cut_answer_is_flagged - done_reason=length with a reasoning-heavy answer logs the WARNING that names it.
4. context_mismatch_warns - /api/ps says the model is held with another context than num_ctx -> WARNING.
5. warm_up_logs_load_time - warm_up logs wall + Ollama's load_duration and sends the SAME options as chat
   (num_gpu=0 after a CPU fallback)."""
import logging
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
LOGDIR = tempfile.mkdtemp()
os.environ["DOCQA_LOGS_DIR"] = LOGDIR
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f33.db"

from core import logging as dlog  # noqa: E402

dlog.configure()
import services.ai.clients as clients  # noqa: E402

logfile = Path(LOGDIR) / dlog.LOG_FILE_NAME


def text() -> str:
    for h in logging.getLogger("docqa").handlers:
        h.flush()
    return logfile.read_text(encoding="utf-8")


# 1
logging.getLogger("docqa.x").info("hello-info-line")
assert "hello-info-line" in text()
for h in logging.getLogger().handlers:
    if not isinstance(h, logging.FileHandler):
        assert h.level >= logging.WARNING


class FakeChat:
    def __init__(self, last):
        self.last, self.sent = last, []

    def chat(self, stream=True, **kw):
        self.sent.append(kw)
        yield {"message": {"thinking": "x" * 900, "content": ""}, "done": False}
        yield {"message": {"content": '{ "questions": ['}, "done": False}
        yield {"message": {"content": ""}, "done": True, **self.last}

    def generate(self, **kw):
        self.sent.append(kw)
        return {"load_duration": 4_200_000_000}


class FakePs:
    def __init__(self, ctx):
        self.ctx = ctx

    def ps(self):
        return {"models": [{"model": "lfm3:1.7b", "context_length": self.ctx, "size": 100, "size_vram": 0}]}


llm = clients.OllamaClient("lfm3:1.7b", "127.0.0.1:1", 4096)
llm.client = FakeChat({"eval_count": 1024, "eval_duration": 150_000_000_000, "load_duration": 31_000_000_000,
                       "prompt_eval_count": 800, "prompt_eval_duration": 40_000_000_000,
                       "total_duration": 221_000_000_000, "done_reason": "length"})
result = llm.ask_json("sys", "user", 512, 0.2, think=True)
out = text()
# 2 + 3
assert "llm timing:" in out and "load=31.0s" in out and "prompt=800 tok in 40.0s" in out, out
assert "done=length" in out and "thinking=900 chars" in out and "content=16 chars" in out, out
assert "llm answer CUT by num_predict" in out and "reasoning used the budget" in out, out
assert result.done_reason == "length"

# 4
llm._probe = FakePs(2048)
assert llm.model_loaded() is True
out = text()
assert "already loaded (context=2048, DocQA asks num_ctx=4096" in out, out
assert "will RELOAD it on the first call" in out, out
llm._probe = FakePs(4096)
before = text().count("will RELOAD")
assert llm.model_loaded() is True and text().count("will RELOAD") == before   # matching context: no warning

# 5
llm.warm_up()
assert "model load: lfm3:1.7b ready in" in text() and "load_duration=4.2s" in text()
clients._CPU_FALLBACK.add((llm.host, llm.model))
llm.warm_up()
assert llm.client.sent[-1]["options"].get("num_gpu") == 0, "warm-up must carry the same options as chat"
clients._CPU_FALLBACK.clear()
print("ok: F33 load/timing logs")
