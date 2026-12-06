# tests/test_F04_ollama_client.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: LLM contract: MockClient == OllamaClient contract, factory + LFM3 guard
"""sst_ollama_client_contract: the ONE interface (ask_json -> AskResult with token
metadata) is satisfied by the real client (request built with num_ctx) and the mock;
the factory reads selection.json; non-LFM3 names are rejected (FR-01/FR-04/FR-06)."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/llm.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import ModelRejectedError  # noqa: E402
from services.ai.clients import (  # noqa: E402
    MockClient,
    OllamaClient,
    make_llm_client,
    validate_lfm3_tag,
)

KNOWN_SYSTEM = "reply with strict JSON"
KNOWN_USER = '{"echo": true}'

# level 3 (runs): the mock executes the SAME contract on a known input
mock = MockClient(scripted='{"echo": true}')
result = mock.ask_json(KNOWN_SYSTEM, KNOWN_USER, 128, 0.5)
assert result is not None, "engine returned None - the swallowed-exception classic"
assert result.text == '{"echo": true}', f"unexpected mock output: {result.text!r}"
assert result.tokens_generated > 0 and result.tokens_per_sec >= 0, "token metadata missing"

# the real client builds its request with num_ctx (FR-04) - inspected on the object
client = OllamaClient(model="lfm3:1.7b", host="127.0.0.1:11434", num_ctx=4096)
assert client.host == "http://127.0.0.1:11434", f"host normalization broke: {client.host}"
assert client.num_ctx == 4096
assert client.model == "lfm3:1.7b"
assert client.describe().startswith("OllamaClient")

# the factory reads selection.json = {"model": ...} (FR-11)
with tempfile.TemporaryDirectory() as tmp:
    from core import config as core_config
    selection = Path(tmp) / "selection.json"
    selection.write_text(json.dumps({"model": "lfm3:1.7b"}), encoding="utf-8")
    core_config.SELECTION_FILE = selection
    built = make_llm_client()
    assert isinstance(built, OllamaClient), f"factory must build the real client, got {type(built)}"
    assert built.model == "lfm3:1.7b"
    assert built.num_ctx == 4096

# the LFM3-only guard (FR-06)
assert validate_lfm3_tag("lfm3:1.7b") == "lfm3:1.7b"
for rejected in ("qwen:7b", "gguf", "", "llama3:8b"):
    try:
        validate_lfm3_tag(rejected)
        raise AssertionError(f"non-LFM3 model {rejected!r} passed the guard")
    except ModelRejectedError:
        pass

print("PASS sst_ollama_client_contract")
