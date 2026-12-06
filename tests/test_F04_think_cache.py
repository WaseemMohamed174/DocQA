# tests/test_F04_think_cache.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: C23: think=False rejection memory is per (host, model) and STRICTLY matched
"""ollama_think_cache_per_model: a model that rejects think=False stops SENDING the
flag - for THAT model+host only; another model keeps think=False, and an error that
merely contains the word 'think' flips nothing. The old global flag poisoned every
model and host until restart. C23 (2b)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/think.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services.ai import clients as clients_module  # noqa: E402
from services.ai.clients import OllamaClient, reset_think_cache  # noqa: E402

HOST = "127.0.0.1:11434"
HOST_NORM = "http://127.0.0.1:11434"   # the memory key uses the NORMALIZED host


class ScriptedDaemon:
    """ollama.Client stand-in: per-model think rejection script, records every call."""

    def __init__(self):
        self.calls: list[tuple[str, bool | None]] = []

    def chat(self, think=None, **kwargs):
        model = kwargs["model"]
        self.calls.append((model, think))
        if model == "lfm3:stubborn" and think is False:
            raise RuntimeError("model lfm3:stubborn does not support thinking")
        if model == "lfm3:noisy" and self.calls.count(("lfm3:noisy", False)) == 0:
            raise RuntimeError("the noisy pipeline thinks this request is heavy")
        return {"message": {"role": "assistant", "content": '{"ok": true}'},
                "eval_count": 4, "eval_duration": 1_000_000_000}


try:
    reset_think_cache()
    daemon = ScriptedDaemon()

    stubborn = OllamaClient(model="lfm3:stubborn", host=HOST)
    stubborn.client = daemon
    polite = OllamaClient(model="lfm3:polite", host=HOST)
    polite.client = daemon

    # model A: first call sends think=False, gets rejected, retries WITHOUT it - success
    result = stubborn.ask_json("sys", "user", 64, 0.5)
    assert result is not None and result.text == '{"ok": true}'
    assert ("lfm3:stubborn", False) in daemon.calls, daemon.calls
    assert ("lfm3:stubborn", None) in daemon.calls, daemon.calls

    # model A again: the memory holds - ONE call, and think is never sent again
    calls_before = len(daemon.calls)
    stubborn.ask_json("sys", "user", 64, 0.5)
    assert len(daemon.calls) == calls_before + 1, daemon.calls
    assert daemon.calls[-1] == ("lfm3:stubborn", None), daemon.calls

    # model B on the SAME host: still sends think=False (the old global flag broke this)
    polite.ask_json("sys", "user", 64, 0.5)
    assert daemon.calls[-1] == ("lfm3:polite", False), daemon.calls

    # an error that merely CONTAINS the word 'think' must flip nothing
    noisy = OllamaClient(model="lfm3:noisy", host=HOST)
    noisy.client = daemon
    noisy.ask_json("sys", "user", 64, 0.5)          # call 1: generic error -> plain retry
    assert daemon.calls[-1] == ("lfm3:noisy", False), daemon.calls   # think STILL sent
    key = (HOST_NORM, "lfm3:noisy")
    assert key not in clients_module._THINK_UNSUPPORTED, clients_module._THINK_UNSUPPORTED
    assert (HOST_NORM, "lfm3:stubborn") in clients_module._THINK_UNSUPPORTED

    # a DIFFERENT host must have its own memory for the same model tag
    elsewhere = OllamaClient(model="lfm3:stubborn", host="127.0.0.1:9999")
    elsewhere.client = daemon
    elsewhere.ask_json("sys", "user", 64, 0.5)
    assert ("lfm3:stubborn", False) in daemon.calls[daemon.calls.index(("lfm3:stubborn", None)) + 1:], \
        "the second host must try think=False again"
finally:
    reset_think_cache()

print("PASS ollama_think_cache_per_model")
