# tests/test_F04_model_not_found.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: C23: a missing model is decided by the daemon's HTTP 404, text is fallback only
"""ollama_model_not_found_by_status: ResponseError with status_code=404 converts to
ModelNotInstalledError with the KNOWN C17 message; a ResponseError with a different
status whose message happens to contain 'model' + 'not found' must NOT convert; the
text heuristic stays as the fallback for libraries without the attribute. C23 (2c)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/notfound.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import ModelNotInstalledError  # noqa: E402
from ollama import ResponseError  # noqa: E402
from services.ai.clients import OllamaClient, reset_think_cache  # noqa: E402

TAG = "lfm3:missing"


class FailingDaemon:
    def __init__(self, error: Exception):
        self.error = error

    def chat(self, **kwargs):
        raise self.error


def raises_not_installed(client: OllamaClient) -> str:
    try:
        client.ask_json("sys", "user", 64, 0.5)
        raise AssertionError("ask_json must fail for a missing model")
    except ModelNotInstalledError as error:
        return str(error)


try:
    reset_think_cache()

    # 1) status_code=404 -> the typed C17 message
    client = OllamaClient(model=TAG, host="127.0.0.1:11434")
    client.client = FailingDaemon(ResponseError(f"model '{TAG}' not found", status_code=404))
    message = raises_not_installed(client)
    assert message == f"model '{TAG}' is not installed - run: ollama pull {TAG}", message

    # 2) a 500 whose message happens to contain the words -> NEVER converted
    client = OllamaClient(model=TAG, host="127.0.0.1:11434")
    client.client = FailingDaemon(ResponseError("the model worker not found its weights",
                                                status_code=500))
    try:
        client.ask_json("sys", "user", 64, 0.5)
        raise AssertionError("a 500 must not become ModelNotInstalledError")
    except ModelNotInstalledError:
        raise AssertionError("a 500 with 'not found' words converted - status must decide")
    except ResponseError:
        pass   # the original error passes through untouched

    # 3) a plain exception without status_code keeps the text FALLBACK
    client = OllamaClient(model=TAG, host="127.0.0.1:11434")
    client.client = FailingDaemon(RuntimeError(f"model '{TAG}' not found"))
    message = raises_not_installed(client)
    assert message == f"model '{TAG}' is not installed - run: ollama pull {TAG}", message

    # 4) a 404 for something else (host misroute) still converts - the daemon owns 404
    client = OllamaClient(model=TAG, host="127.0.0.1:11434")
    client.client = FailingDaemon(ResponseError("no such route", status_code=404))
    message = raises_not_installed(client)
    assert "is not installed" in message, message

finally:
    reset_think_cache()

print("PASS ollama_model_not_found_by_status")
