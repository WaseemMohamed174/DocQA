# tests/test_F01_settings_registry.py
# CORE_FEATURE: F01
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: settings registry defaults, validation, reset roundtrip
"""sst_settings_registry: every registered setting has a default, validation rejects
out-of-range values, set+get roundtrips, reset restores the default."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/settings.db"
os.environ["PYTHONPATH"] = str(ROOT)

from database.init_db import initialize  # noqa: E402  (database package)

initialize()

from core.errors import ConflictError, ModelRejectedError, ValidationError  # noqa: E402
from services import models_service, settings_service  # noqa: E402

# C17: the core phase has NO daemon contract - the INSTALL GATE (ModelNotInstalledError)
# is verified by the FUNCTIONAL settings_model_not_installed_rejected test. Here the
# write mechanics must work with any syntactically valid tag:
models_service._verify_installed = lambda tag: []
from services.settings_service import _FIELDS  # noqa: E402  (the registry contract itself)

defaults = settings_service.defaults()
assert defaults["generation.max_sections"] == 10, "max_sections default must be 10 (FR-14)"
assert defaults["generation.max_per_section"] == 5, "max_per_section default must be 5"
assert defaults["generation.per_section_default"] == 1, "per_section default must be 1"
assert defaults["model.num_ctx"] == 4096, "num_ctx default must be 4096 (FR-04)"
assert defaults["model.name"] == "lfm3:1.7b", "model default must be lfm3:1.7b (FR-02)"

groups = settings_service.groups()
assert [g["group"] for g in groups] == ["generation", "chunking", "retrieval", "evidence", "model"], \
    f"the five groups (R3.Q5) must exist in order, got {[g['group'] for g in groups]}"

# set + get roundtrip on a known input
restart = settings_service.set_value("generation.max_sections", 8)
assert restart == [], "generation group applies instantly (no restart)"
assert settings_service.get_value("generation.max_sections") == 8

# validation boundaries
for bad in (0, 11, "ten", None):
    try:
        settings_service.set_value("generation.max_sections", bad)
        raise AssertionError(f"invalid value {bad!r} was accepted")
    except ValidationError:
        pass

# restart-required groups
restart = settings_service.set_value("chunking.chunk_size", 2000)
assert restart == ["chunking"], f"chunking must require a restart, got {restart}"
restart = settings_service.set_value("model.name", "lfm3:3b")
assert restart == ["model"], f"model group must require a restart, got {restart}"

# ---- A5: registry shape (added before the F01 fixes - SST first) ----
# every field has a default inside its own [min, max]; unique keys; every group in
# _GROUP_ORDER; only the supported kinds appear
_seen_keys = set()
for _f in _FIELDS:
    assert _f["key"] not in _seen_keys, f"duplicate registry key: {_f['key']}"
    _seen_keys.add(_f["key"])
    assert _f["group"] in ("generation", "chunking", "retrieval", "evidence", "model")
    assert _f["kind"] in ("int", "float", "bool", "lfm3", "host"), _f["key"]
    if _f["kind"] == "int":
        assert _f["min"] <= _f["default"] <= _f["max"], f"{_f['key']} default outside [min,max]"
    elif _f["kind"] == "float":
        assert _f["min"] <= _f["default"] <= _f["max"], f"{_f['key']} default outside [min,max]"
    elif _f["kind"] == "bool":
        assert isinstance(_f["default"], bool), _f["key"]
    else:
        # C24: model.ollama_host has a DYNAMIC default (OLLAMA_HOST env > constant,
        # resolved at call time, C23) so its registry row carries None - the EFFECTIVE
        # default comes from _field_default
        _default = settings_service._field_default(_f)
        assert isinstance(_default, str) and _default, _f["key"]

# every registered key is reachable through get_value (defaults before any write)
for _key in _seen_keys:
    settings_service.get_value(_key)  # must not raise

# ---- B2: ONE validator everywhere - the registry must use the strict client regex ----
try:
    settings_service.set_value("model.name", "lfm3" + "x" * 70)   # too long for the strict regex
    raise AssertionError("B2: the registry accepted a 70-char tail the strict regex rejects")
except (ValidationError, ModelRejectedError):
    pass  # the ONE validator raises its own 400 type (MODEL_REJECTED) - both are 400s

# ---- B3: host validation - structure matters (written before the fix; MUST FAIL) ----
for _bad_host in ("http://evil/x", "a;b", "[::", "http://user:pass@127.0.0.1:11434"):
    try:
        settings_service.set_value("model.ollama_host", _bad_host)
        raise AssertionError(f"B3: host {_bad_host!r} was accepted")
    except ValidationError:
        pass

# ---- B4: cross-field - per_section_default must never exceed max_per_section ----
try:
    settings_service.set_value("generation.max_per_section", 2)
    settings_service.set_value("generation.per_section_default", 5)
    raise AssertionError("B4: per_section_default 5 accepted while max_per_section is 2")
except ValidationError:
    pass
settings_service.set_value("generation.max_per_section", 5)  # restore the pair

# ---- B5: evidence.enabled is a compatibility key - only false is accepted ----
try:
    settings_service.set_value("evidence.enabled", True)
    raise AssertionError("B5: evidence.enabled accepted True (ERD: always false)")
except ValidationError:
    pass

# ---- B6: a no-op write must not report a restart ----
settings_service.set_value("chunking.chunk_size", 1500)
assert settings_service.set_value("chunking.chunk_size", 1500) == [], \
    "B6: re-writing the SAME chunking value still reports restart_required"

# ---- B7: a corrupted stored value falls back to the default ----
from database.queries.app_state import app_state_set, app_state_delete  # noqa: E402
app_state_set("settings.chunking.chunk_size", "abc")
assert settings_service.get_value("chunking.chunk_size") == 1200, \
    "B7: a corrupt stored value must fall back to the default, not raise"
app_state_delete("settings.chunking.chunk_size")

# ---- C24: a hand-edited BAD host in app_state is CORRUPT, never used ----
# (the old _effective only coerced; a raw host row bypassed the structural validation)
_host_field = settings_service._FIELDS_BY_KEY["model.ollama_host"]
try:
    app_state_set("settings.model.ollama_host", "bad host with spaces")
    _value, _corrupt = settings_service._effective(_host_field)
    assert _corrupt is True, "a corrupt stored host must be flagged"
    assert _value == settings_service._field_default(_host_field), f"fallback was {_value!r}"
    assert settings_service.get_value("model.ollama_host") == _value
finally:
    app_state_delete("settings.model.ollama_host")

# ---- B1: the model registry has ONE source of truth (selection.json) ----
from core.config import load_selected_model, SELECTION_FILE  # noqa: E402
from services.ai.clients import make_llm_client  # noqa: E402
_before = load_selected_model()
try:
    try:
        models_service.apply_model("lfm3:3b")
    except ConflictError:
        # a reload from the validation writes above may still be counting - the tag is
        # already persisted (apply_model writes BEFORE the reload), so the assertions
        # below hold either way
        pass
    assert load_selected_model() == "lfm3:3b", \
        "B1: apply_model must write selection.json (the source of truth)"
    assert make_llm_client().model == "lfm3:3b", \
        "B1: the client factory must build with the NEW tag after the switch"
    settings_service.set_value("model.name", "lfm3:3b")   # no-op mirror: must NOT restart
    assert settings_service.set_value("model.name", "lfm3:3b") == [], \
        "B6/B1: re-setting the SAME model.name must be a no-op"
finally:
    settings_service.reset_value("model.name")            # reset writes the default back
    assert load_selected_model() == "lfm3:1.7b", "B1: reset must restore selection.json"
    assert SELECTION_FILE.exists(), "B1: selection.json must exist after the switch"

# the LFM3 guard: qwen is rejected, lfm3 tags pass (the ONE validator's error type)
for rejected in ("qwen:7b", "gguf:model", "llama3"):
    try:
        settings_service.set_value("model.name", rejected)
        raise AssertionError(f"non-LFM3 model {rejected!r} was accepted")
    except (ValidationError, ModelRejectedError):
        pass

# reset roundtrip
settings_service.reset_value("generation.max_sections")
assert settings_service.get_value("generation.max_sections") == 10
settings_service.set_value("chunking.chunk_size", 3000)
settings_service.reset_all()
assert settings_service.get_value("chunking.chunk_size") == 1200

# compatibility keys stay editable but their groups never restart (G3)
restart = settings_service.set_value("retrieval.top_k", 7)
assert restart == [] and settings_service.get_value("retrieval.top_k") == 7

print("PASS sst_settings_registry")

# ---- clean end state: the switch tests above must leave the default model selected ----
settings_service.reset_value("model.name")
assert load_selected_model() == "lfm3:1.7b", "the SST must end with the default model"
print("sst_settings_registry: OK (incl. A5 shape, B1/B2/B3/B4/B5/B6/B7)")
