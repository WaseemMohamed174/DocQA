# CORE_FEATURE: F01
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: the model has ONE source of truth + errors are human readable (C17)
"""test_F01_model_single_source (core, no daemon): apply_model writes selection.json
ATOMICALLY with exactly {"model": tag}; load_selected_model, the client factory, the
settings registry and generation_runs.model (MockClient) all follow the switch; reset
restores the default. Plus C17 (1.3): a missing-model failure stores a READABLE error
in document.error and job.error - no paths, no bare class names."""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/model_source.db"
os.environ["PYTHONPATH"] = str(ROOT)

from database.init_db import initialize  # noqa: E402

initialize()

from core.config import load_selected_model, SELECTION_FILE  # noqa: E402
from core.errors import ModelNotInstalledError  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import models_service, settings_service  # noqa: E402
from services.ai.clients import MockClient  # noqa: E402
from services import pipeline  # noqa: E402

DEFAULT = "lfm3:1.7b"
NEW_TAG = "lfm3:3b"

# the core phase has no daemon: the INSTALL GATE is verified functionally
# (settings_model_not_installed_rejected) - here we prove the WRITE mechanics
models_service._verify_installed = lambda tag: []

# ---- 1) the switch: apply_model is the ONE writer ----
models_service.apply_model(NEW_TAG)
raw = SELECTION_FILE.read_text(encoding="utf-8")
data = json.loads(raw)
assert data == {"model": NEW_TAG}, f"selection.json must be exactly the FR-11 shape, got {raw!r}"
assert set(data) == {"model"}, f"selection.json must carry ONLY the model key, got {set(data)}"
assert not SELECTION_FILE.with_name(SELECTION_FILE.name + ".tmp").exists(), \
    "the atomic write must not leave the temp file behind"
assert load_selected_model() == NEW_TAG, "load_selected_model must read the NEW tag"
from services.ai.clients import make_llm_client  # noqa: E402
assert make_llm_client().model == NEW_TAG, "the client factory must build with the NEW tag"
assert settings_service.get_value("model.name") == NEW_TAG, \
    "GET /api/settings serves model.name from selection.json (the mirror follows)"

# ---- 2) generation_runs.model follows (the route calls load_selected_model for runs_insert) ----
doc_id = documents_queries.documents_insert(
    "single-source.txt", ".txt", 40, "sha-single-source",
    str(Path(tempfile.mkdtemp()) / "single-source.txt"), "en")
outline = {"title": "Single Source", "language": "en",
           "sections": [{"id": "sec_1", "title": "Basics",
                         "summary": "One section with one chunk."}]}
from database.queries.app_state import app_state_set  # noqa: E402
app_state_set(f"doc_structure:{doc_id}", json.dumps(outline))
run_id = runs_queries.runs_insert(doc_id, load_selected_model(), ["sec_1"], ["mcq"], 1, "en", 1)
job_id = jobs_queries.jobs_insert("generate", doc_id, run_id, "queued", 1)
pipeline.make_llm_client = lambda: MockClient(model=NEW_TAG, scripted=(
    '{"type": "mcq", "question": "Which tag is selected?",'
    ' "options": ["A) lfm3:3b", "B) lfm3:1.7b", "C) qwen", "D) none"],'
    ' "answer": "A) lfm3:3b"}'))
pipeline.run_generate_job(job_id, run_id, doc_id, ["sec_1"], ["mcq"], 1, "en", 0.7, 1, 256)
run = runs_queries.runs_get_by_id(run_id)
assert run["model"] == NEW_TAG, f"generation_runs.model must be the NEW tag, got {run['model']}"

# ---- 3) reset writes the default back THROUGH selection.json ----
settings_service.reset_value("model.name")
assert load_selected_model() == DEFAULT, "reset must restore the default model"
assert json.loads(SELECTION_FILE.read_text(encoding="utf-8")) == {"model": DEFAULT}, \
    "reset must rewrite selection.json with the default"

# ---- 4) C17 (1.3): a missing model fails INGEST with a readable error ----
class MissingModelClient(MockClient):
    def ask_json(self, system_prompt: str, user_prompt: str, max_tokens: int,
                 temperature: float, json_mode: bool = True):
        raise ModelNotInstalledError(
            "model 'lfm3:9b' is not installed - run: ollama pull lfm3:9b")


ingest_doc = documents_queries.documents_insert(
    "missing-model.txt", ".txt", 26, "sha-missing-model",
    str(Path(tempfile.mkdtemp()) / "missing-model.txt"), "en")
missing_file = Path(tempfile.mkdtemp()) / "missing-model.txt"
missing_file.write_text("Tiny text for the extraction stage.", encoding="utf-8")
ingest_job = jobs_queries.jobs_insert("ingest", ingest_doc, None, "queued", 5)
pipeline.make_llm_client = lambda: MissingModelClient(model=DEFAULT)
try:  # run_ingest_job re-raises after marking the document failed (by design)
    pipeline.run_ingest_job(ingest_job, ingest_doc, str(missing_file), ".txt", "en")
    raise AssertionError("the missing-model ingest must raise")
except ModelNotInstalledError:
    pass
doc = documents_queries.documents_get_by_id(ingest_doc)
assert doc["status"] == "failed", f"the document must be failed, got {doc['status']}"
assert "not installed - run: ollama pull lfm3:9b" in str(doc["error"]), \
    f"document.error must be the readable message, got {doc['error']!r}"
assert "/home/" not in str(doc["error"]) and "\\" not in str(doc["error"]) and \
    ".py" not in str(doc["error"]), f"document.error must not leak a path: {doc['error']!r}"
assert str(doc["error"]) != "ModelNotInstalledError", "no bare class names"

# the wrapped runner stores the readable message (the path the spawn thread takes)
from services import jobs_service  # noqa: E402
job_id2 = jobs_queries.jobs_insert("ingest", ingest_doc, None, "queued", 5)


def failing_target() -> None:
    raise ModelNotInstalledError("model 'lfm3:9b' is not installed - run: ollama pull lfm3:9b")


jobs_service._run_wrapped(job_id2, failing_target)
job = jobs_queries.jobs_get_by_id(job_id2)
assert job["status"] == "failed" and "not installed - run: ollama pull lfm3:9b" in str(job["error"]), \
    f"job.error must carry the readable message, got {job['error']!r}"
assert "/home/" not in str(job["error"]) and ".py" not in str(job["error"])
assert str(job["error"]) != "ModelNotInstalledError"
print("test_F01_model_single_source: OK - one source of truth + readable errors")
