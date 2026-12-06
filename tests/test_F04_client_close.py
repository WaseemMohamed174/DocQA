# tests/test_F04_client_close.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: C23: the factory caches (no accumulation), evicts + closes stale clients
"""ollama_client_closes_resources: make_llm_client returns the SAME client for the
same (host, num_ctx, model) instead of building two fresh Clients per call; a changed
host builds a NEW client (never the stale cached one); eviction closes the oldest
entry, and a closed client is never handed out again. C23 (2e)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/close.db"
_SAVED_ENV = os.environ.pop("OLLAMA_HOST", None)

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries.app_state import app_state_delete, app_state_set  # noqa: E402
from services.ai import clients as clients_module  # noqa: E402
from services.ai.clients import OllamaClient, clear_client_cache, make_llm_client  # noqa: E402

try:
    clear_client_cache()

    # 1) repeated factory calls with the same key REUSE one client (no accumulation)
    first = make_llm_client()
    second = make_llm_client()
    third = make_llm_client()
    assert first is second is third, "the factory must reuse the cached client"
    assert isinstance(first, OllamaClient)

    # 2) a changed host builds a NEW client - the cached one is never reused
    app_state_set("settings.model.ollama_host", "127.0.0.1:8888")
    other_host = make_llm_client()
    assert other_host is not first, "a changed host must not return the old client"
    assert other_host.host == "http://127.0.0.1:8888", other_host.host

    # 3) eviction: exceeding CLIENT_CACHE_MAX closes the OLDEST entry (oldest = first)
    app_state_delete("settings.model.ollama_host")
    os.environ["OLLAMA_HOST"] = "127.0.0.1:7777"       # a distinct key per round
    built: list[OllamaClient] = [first, other_host]
    for round_no in range(3, clients_module.CLIENT_CACHE_MAX + 4):
        os.environ["OLLAMA_HOST"] = f"127.0.0.1:{7000 + round_no}"
        built.append(make_llm_client())
    closed = [c for c in built if c.closed]
    assert closed, "eviction must close the stale clients"
    assert len(closed) == len(built) - clients_module.CLIENT_CACHE_MAX, \
        f"exactly the evicted clients must be closed: {len(closed)}/{len(built)}"
    assert closed[0] is first, "the oldest entry must be evicted first"

    # 4) a closed client is NEVER handed out again - the factory rebuilds instead
    survivor = built[-1]
    assert not survivor.closed
    survivor.close()
    again = make_llm_client()
    assert again is not survivor, "a closed cached client must be rebuilt, not reused"
    assert again.host == survivor.host

    # 5) clear_client_cache closes everything the factory still holds
    before = again
    clear_client_cache()
    assert before.closed, "clear_client_cache must close the cached clients"
finally:
    if _SAVED_ENV is None:
        os.environ.pop("OLLAMA_HOST", None)
    else:
        os.environ["OLLAMA_HOST"] = _SAVED_ENV
    app_state_delete("settings.model.ollama_host")
    clear_client_cache()

print("PASS ollama_client_closes_resources")
