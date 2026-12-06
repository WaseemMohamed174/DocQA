# tests/test_F04_request_shape.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: FR-01/FR-04: the REAL request ask_json builds (num_ctx, num_predict, format, think, keep_alive)
"""ollama_client_request_shape: the existing contract test inspects object attributes;
THIS one captures the actual kwargs the client sends to the daemon with a recording
stub and asserts every FR-01/FR-04 field, plus the AskResult metadata coming from
eval_count/eval_duration. C23 (2g)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/shape.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services.ai.clients import OllamaClient  # noqa: E402


class RecordingDaemon:
    """Stands in for ollama.Client: records chat kwargs, answers a fixed Ollama
    response with token metadata."""

    def __init__(self):
        self.calls: list[dict] = []

    def chat(self, **kwargs):
        self.calls.append(kwargs)
        return {
            "message": {"role": "assistant", "content": '{"echo": true}'},
            "eval_count": 42,
            "eval_duration": 2_000_000_000,   # 2 s -> 21.0 tok/s
        }


daemon = RecordingDaemon()
client = OllamaClient(model="lfm3:1.7b", host="127.0.0.1:11434", num_ctx=4096)
client.client = daemon   # the recording stub sits exactly where the library client sits

result = client.ask_json("reply with strict JSON", '{"echo": true}', 128, 0.5,
                         json_mode=True)
assert result is not None, "engine returned None - the swallowed-exception classic"
assert result.text == '{"echo": true}', result.text
assert result.tokens_generated == 42, result.tokens_generated
assert result.tokens_per_sec == 21.0, result.tokens_per_sec   # 42 tokens / 2 s

assert len(daemon.calls) == 1, f"one chat call expected, got {len(daemon.calls)}"
request = daemon.calls[0]
assert request["model"] == "lfm3:1.7b"
options = request["options"]
assert options["num_ctx"] == 4096, options          # FR-04: the default on EVERY request
assert options["num_predict"] == 128, options       # num_predict == max_tokens
assert options["temperature"] == 0.5, options
assert request["format"] == "json", request         # json_mode=True constrains the decode
assert request["think"] is False, request           # hidden reasoning is never paid for
assert "keep_alive" in request, request             # back-to-back pipeline calls

# a different num_ctx reaches the wire, and json_mode=False sends NO format key
client_ctx = OllamaClient(model="lfm3:1.7b", host="127.0.0.1:11434", num_ctx=8192)
client_ctx.client = daemon
client_ctx.ask_json("sys", "user", 300, 1.5, json_mode=False)
assert len(daemon.calls) == 2
second = daemon.calls[1]
assert second["options"]["num_ctx"] == 8192, second
assert second["options"]["num_predict"] == 300, second
assert "format" not in second, second               # plain text mode
assert second["think"] is False, second

print("PASS ollama_client_request_shape")
