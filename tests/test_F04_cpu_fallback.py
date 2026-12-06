# tests/test_F04_cpu_fallback.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: C35: after an LLM timeout the client retries on CPU (num_gpu=0), per (host, model); a healthy call is untouched
"""A machine whose GPU path hangs (integrated GPU behind Vulkan) made every LLM call time out
at 120 s while CPU inference answers in seconds. The app cannot set the daemon's environment,
so the client adapts: the FIRST timeout for a (host, model) is remembered and every later
request carries options.num_gpu = 0. A refused connection does NOT trigger it, a different
model or host is not affected, and a normal request never carries num_gpu."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/cpufallback.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import LLMUnavailableError  # noqa: E402
from services.ai import clients  # noqa: E402
from services.ai.clients import OllamaClient  # noqa: E402


class ReadTimeout(Exception):
    """Class NAME matches the httpx timeout the real library raises (names decide)."""


class ConnectionError(Exception):  # noqa: A001 - same name the library wraps ConnectError as
    pass


class Daemon:
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return {"message": {"role": "assistant", "content": "{}"}, "eval_count": 1, "eval_duration": 1_000_000_000}


def make(model, host, script):
    client = OllamaClient(model=model, host=host, num_ctx=4096)
    client.client = Daemon(script)
    return client


clients._CPU_FALLBACK.clear()

# 1) a healthy call carries NO num_gpu and does not arm the fallback
ok = make("lfm3:1.7b", "127.0.0.1:11434", [None])
ok.ask_json("s", "u", 50, 0.2)
assert "num_gpu" not in ok.client.calls[0]["options"], ok.client.calls[0]["options"]
assert not clients._CPU_FALLBACK, clients._CPU_FALLBACK

# 2) a refused connection is NOT a timeout: no fallback
refused = make("lfm3:1.7b", "127.0.0.1:11434", [ConnectionError("refused")])
try:
    refused.ask_json("s", "u", 50, 0.2)
    raise AssertionError("expected LLMUnavailableError")
except LLMUnavailableError:
    pass
assert not clients._CPU_FALLBACK, "a refused connection must not switch to CPU"

# 3) a timeout arms the fallback; the NEXT request (same host+model) carries num_gpu=0
slow = make("lfm3:1.7b", "127.0.0.1:11434", [ReadTimeout("timed out"), None])
try:
    slow.ask_json("s", "u", 50, 0.2)
    raise AssertionError("expected LLMUnavailableError on the timeout")
except LLMUnavailableError as error:
    assert error.retryable is True, "a timeout stays retryable (the outline/generation retry loops rely on it)"
assert "num_gpu" not in slow.client.calls[0]["options"], "the FIRST attempt is the normal GPU-capable request"
slow.ask_json("s", "u", 50, 0.2)
assert slow.client.calls[1]["options"]["num_gpu"] == 0, slow.client.calls[1]["options"]

# 4) other model / other host are untouched
other_model = make("lfm3:3b", "127.0.0.1:11434", [None])
other_model.ask_json("s", "u", 50, 0.2)
assert "num_gpu" not in other_model.client.calls[0]["options"]
other_host = make("lfm3:1.7b", "10.0.0.5:11434", [None])
other_host.ask_json("s", "u", 50, 0.2)
assert "num_gpu" not in other_host.client.calls[0]["options"]

clients._CPU_FALLBACK.clear()
print("OK")
