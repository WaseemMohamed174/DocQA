# tests/test_F04_unreachable_error.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: C23: connection refused / timeout -> LLMUnavailableError (503, clean line) + retry rules
"""ollama_unreachable_typed_error: a dead daemon (real connect to a closed loopback
port) makes ask_json raise LLMUnavailableError - http_status 503, code LLM_UNAVAILABLE,
ONE clean line (<= 200 chars, no path, no stack, names 'ollama serve'). The outline and
generation retry layers never retry a refused connection, and retry a timeout exactly
retry_count times. C23 (2d)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/unreach.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import LLMUnavailableError, ValidationError  # noqa: E402
from services.ai import clients as clients_module  # noqa: E402
from services.ai.generation_service import generate_section_questions  # noqa: E402
from services.ai.outline_service import _outline_call_with_retries  # noqa: E402
from services.ai.clients import OllamaClient  # noqa: E402

DEAD_HOST = "http://127.0.0.1:1"   # loopback port 1: connection refused, instantly

# 1) the REAL transport path: nothing listens -> ConnectError -> the typed error
client = OllamaClient(model="lfm3:1.7b", host="127.0.0.1:1")
try:
    client.ask_json("sys", "user", 64, 0.5)
    raise AssertionError("ask_json against a dead daemon must raise LLMUnavailableError")
except LLMUnavailableError as error:
    assert error.http_status == 503, error.http_status
    assert error.code == "LLM_UNAVAILABLE", error.code
    message = str(error)
    assert "not reachable" in message and "ollama serve" in message, message
    assert "http://127.0.0.1:1" in message, message   # the host is the diagnosis
    assert len(message) <= 200, len(message)
    assert "\n" not in message and "Traceback" not in message and "<path>" not in message, message
    assert error.retryable is False, "connection refused must fail fast"


class ScriptedLLM:
    """ask_json double for the retry-layer proofs."""

    def __init__(self, error: Exception):
        self.error = error
        self.calls = 0

    def ask_json(self, *args, **kwargs):
        self.calls += 1
        raise self.error


SECTION = {"id": "s1", "title": "Photosynthesis", "text": "Plants convert light energy."}

# 2) generation: connection refused FAILS FAST - exactly ONE attempt, typed error out
refused = ScriptedLLM(LLMUnavailableError("Ollama is not reachable at http://127.0.0.1:1"
                                          " - start it with: ollama serve", retryable=False))
try:
    generate_section_questions(SECTION, "mcq", 3, refused, 0.7, 300, retry_count=3)
    raise AssertionError("a refused daemon must fail fast - not return as skipped questions")
except LLMUnavailableError as error:
    assert refused.calls == 1, f"refused daemon must not retry, got {refused.calls} calls"
    assert "ollama serve" in str(error), str(error)

# 3) generation: a timeout retries exactly retry_count times, then counts as skipped
#    (the long-standing skip semantics for a model that never answered)
timing_out = ScriptedLLM(LLMUnavailableError("Ollama is not reachable at http://127.0.0.1:2"
                                             " - start it with: ollama serve", retryable=True))
questions, skipped, _tokens, _rate = generate_section_questions(
    SECTION, "mcq", 2, timing_out, 0.7, 300, retry_count=2)
assert timing_out.calls == 3, f"a timeout must retry per retry_count, got {timing_out.calls}"
assert questions == [] and skipped == 2, (questions, skipped)

# 3b) outline: refused fails fast; timeout retries then surfaces the ValidationError
outline_refused = ScriptedLLM(LLMUnavailableError("Ollama is not reachable", retryable=False))
try:
    _outline_call_with_retries(outline_refused, "sys", "user")
    raise AssertionError("outline must not retry a refused daemon")
except LLMUnavailableError:
    assert outline_refused.calls == 1, outline_refused.calls

outline_timeout = ScriptedLLM(LLMUnavailableError("Ollama timed out", retryable=True))
try:
    _outline_call_with_retries(outline_timeout, "sys", "user")
    raise AssertionError("outline with exhausted timeout retries must raise")
except ValidationError as error:
    assert outline_timeout.calls == 3, outline_timeout.calls   # OUTLINE_RETRIES(2) + 1
    assert "Ollama timed out" in str(error), str(error)

# 4) readable_error keeps the typed line intact through the pipeline storage path
from core.errors import readable_error  # noqa: E402

stored = readable_error(LLMUnavailableError(
    "Ollama is not reachable at http://127.0.0.1:1 - start it with: ollama serve"))
assert stored == "Ollama is not reachable at http://127.0.0.1:1 - start it with: ollama serve", stored
assert len(stored) <= 200 and "Traceback" not in stored and "<path>" not in stored

# 5) C33 (D15): a transport TIMEOUT is NOT "not reachable" - the daemon accepted the
#    connection but never answered inside the budget, so the message names the real
#    seconds instead of sending the owner to start a daemon that may already be up.
#    PROBE-proven on the old code (PROBE C33 M1): a hanging socket produced the
#    "not reachable" line with no seconds. A real socket that accepts and never
#    writes; LLM_TIMEOUT_S is patched to 1s for speed (the client reads it at
#    construction, so the message must say "within 1s").
import socket as _socket  # noqa: E402
import threading as _threading  # noqa: E402
import time as _time  # noqa: E402

_hang = _socket.socket()
_hang.setsockopt(_socket.SOL_SOCKET, _socket.SO_REUSEADDR, 1)
_hang.bind(("127.0.0.1", 0))
_hang.listen(4)
_hang_port = _hang.getsockname()[1]
_held_sockets = []   # accept and HOLD - a closed connection would be a transport
                     # error, only a silent open connection forces a real read timeout


def _accept_forever():
    while True:
        try:
            _held_sockets.append(_hang.accept()[0])
        except OSError:
            return


_threading.Thread(target=_accept_forever, daemon=True).start()
_time.sleep(0.2)

clients_module.LLM_TIMEOUT_S = 1.0   # probe speed - the honest message names it
try:
    hanging = OllamaClient(model="lfm3:1.7b", host=f"127.0.0.1:{_hang_port}")
    hanging.ask_json("sys", "user", 64, 0.5)
    raise AssertionError("a hanging daemon must raise LLMUnavailableError")
except LLMUnavailableError as error:
    message = str(error)
    assert "did not answer within 1s" in message, message
    assert "not reachable" not in message, message   # the old misleading line
    assert "ollama serve" not in message, message
    assert "loading or the machine is busy" in message, message
    assert error.retryable is True, error.retryable
    assert error.http_status == 503 and error.code == "LLM_UNAVAILABLE", error
    assert len(message) <= 200, len(message)
finally:
    _hang.close()
    clients_module.LLM_TIMEOUT_S = 120   # restore for anything reading the module later

print("PASS ollama_unreachable_typed_error")
