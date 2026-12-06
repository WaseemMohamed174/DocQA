# tests/test_F04_host_precedence.py
# CORE_FEATURE: F04
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 60
# CORE_TITLE: FR-05 host precedence: Settings row > OLLAMA_HOST env > constant (call-time)
"""ollama_host_env_precedence: the backend must FOLLOW the OLLAMA_HOST environment
variable (the Launcher and the banner already do) - the client host and the
model.ollama_host registry default change with the env WITHOUT a restart, and a stored
Settings row beats the env. C23 (2a)."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/host.db"
_SAVED_ENV = os.environ.pop("OLLAMA_HOST", None)

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries.app_state import app_state_delete, app_state_set  # noqa: E402
from services import settings_service  # noqa: E402
from services.ai.clients import clear_client_cache, make_llm_client  # noqa: E402
from shared.constants import DEFAULT_OLLAMA_HOST, default_ollama_host  # noqa: E402

HOST_ROW = "settings.model.ollama_host"
try:
    # 1) no env var, no stored row -> the constant, in the client AND the registry
    clear_client_cache()
    assert default_ollama_host() == DEFAULT_OLLAMA_HOST, default_ollama_host()
    assert make_llm_client().host == f"http://{DEFAULT_OLLAMA_HOST}", make_llm_client().host
    assert settings_service.get_value("model.ollama_host") == DEFAULT_OLLAMA_HOST
    assert settings_service.defaults()["model.ollama_host"] == DEFAULT_OLLAMA_HOST
    assert settings_service.groups()[-1]["fields"][-1]["default"] == DEFAULT_OLLAMA_HOST

    # 2) the env var wins over the constant - client + registry follow WITHOUT a restart
    os.environ["OLLAMA_HOST"] = "127.0.0.1:9999"
    clear_client_cache()
    assert default_ollama_host() == "127.0.0.1:9999"
    assert make_llm_client().host == "http://127.0.0.1:9999", make_llm_client().host
    assert settings_service.defaults()["model.ollama_host"] == "127.0.0.1:9999"

    # 3) a stored Settings row beats the env (still no restart)
    app_state_set(HOST_ROW, "127.0.0.1:8888")
    clear_client_cache()
    assert make_llm_client().host == "http://127.0.0.1:8888", make_llm_client().host
    assert settings_service.get_value("model.ollama_host") == "127.0.0.1:8888"
    # the DEFAULT stays the env value - only the effective value follows the row
    assert settings_service.defaults()["model.ollama_host"] == "127.0.0.1:9999"

    print("PASS ollama_host_env_precedence")
finally:
    app_state_delete(HOST_ROW)
    if _SAVED_ENV is None:
        os.environ.pop("OLLAMA_HOST", None)
    else:
        os.environ["OLLAMA_HOST"] = _SAVED_ENV
    clear_client_cache()
