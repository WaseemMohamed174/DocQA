# tests/test_F34_model_dot.py
# CORE_FEATURE: F34
# CORE_RUNTIME: backend
# CORE_TITLE: /api/models says whether the model is IN MEMORY; the UI dot pulses red until then and a chip says loading/loaded
"""v2 proof:
1. models_overview - model_loaded mirrors the client (True / False), is False when the daemon is
   unreachable, and the older fields are untouched.
2. quiet_check - OllamaClient.loaded_quiet() reads /api/ps with NO log line and answers False on a probe error.
3. ui_contract - index.html: a red dot with a pulse animation while not .ok (reduced-motion safe), the dot follows
   model_loaded, the run chip exists, and every new text exists in BOTH languages."""
import logging
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f34.db"
os.environ["DOCQA_LOGS_DIR"] = tempfile.mkdtemp()

from database.init_db import initialize  # noqa: E402

initialize()
import services.ai.clients as clients  # noqa: E402
import services.models_service as ms  # noqa: E402


class Fake:
    def __init__(self, loaded, reach=True):
        self.loaded, self.reach = loaded, reach

    def list_models(self):
        if not self.reach:
            raise ConnectionError("down")
        return ["lfm3:1.7b"]

    def loaded_quiet(self):
        return self.loaded


for loaded in (True, False):
    ms.make_llm_client = lambda l=loaded: Fake(l)
    data = ms.models_overview()
    assert data["model_loaded"] is loaded and data["ollama_reachable"] is True, data
    assert {"model", "default", "ollama_reachable", "lfm3_tags"} <= set(data)
ms.make_llm_client = lambda: Fake(True, reach=False)
assert ms.models_overview()["model_loaded"] is False, "an unreachable daemon is never 'loaded'"

# 2
records = []


class Grab(logging.Handler):
    def emit(self, record):
        records.append(record.getMessage())


logging.getLogger("docqa").addHandler(Grab())
logging.getLogger("docqa").setLevel(logging.INFO)
llm = clients.OllamaClient("lfm3:1.7b", "127.0.0.1:1", 4096)


class Ps:
    def ps(self):
        return {"models": [{"model": "lfm3:1.7b"}]}


class PsBoom:
    def ps(self):
        raise ConnectionError("no daemon")


llm._probe = Ps()
assert llm.loaded_quiet() is True
llm._probe = PsBoom()
assert llm.loaded_quiet() is False
assert not records, f"loaded_quiet must not log: {records}"

# 3
html = (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
assert re.search(r"\.model-badge \.dot:not\(\.ok\)[^{]*\{\s*animation: dot-pulse", html), "red dot must pulse"
assert "@keyframes dot-pulse" in html and "prefers-reduced-motion" in html
assert "badgeModelLoaded = typeof data.model_loaded" in html, "the dot must follow model_loaded"
assert 'id="run-model-state"' in html and "function renderModelState" in html
for key in ("model_state_loading", "model_badge_loaded", "model_badge_idle"):
    assert len(re.findall(r"\b%s:" % key, html)) == 2, f"{key} must exist in EN and AR"
# the chip speaks ONLY while loading and carries no dot of its own (the badge light already pulses)
assert 'id="run-model-state"' in html and 'class="dot"' not in html.split('id="run-model-state"')[1].split("</span></span>")[0]
assert "model_state_loaded" not in html, "no 'Model loaded' text any more"
print("ok: F34 model dot")
