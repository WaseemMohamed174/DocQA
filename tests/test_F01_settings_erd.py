# CORE_FEATURE: F01
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: the settings registry matches the ERD app_state key registry (both directions)
"""settings_registry_matches_erd: the keys in settings_service and the authoritative
app_state key registry in WORKFLOW_UML_ERD.md must be EXACTLY the same set; the defaults
the ERD mentions must match the registry."""
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/erd.db"
os.environ["PYTHONPATH"] = str(ROOT)

from database.init_db import initialize  # noqa: E402

initialize()

from core.config import ROOT  # noqa: E402
from services import settings_service  # noqa: E402
from services.settings_service import _FIELDS  # noqa: E402

erd_text = (ROOT / "Docs" / "WORKFLOW_UML_ERD.md").read_text(encoding="utf-8")
registry_block = erd_text.split("app_state key registry (authoritative):")[1]
registry_block = registry_block.split("## 8. API Contract")[0]

erd_keys: set[str] = set()
for backticked in re.findall(r"`([^`]+)`", registry_block):
    if backticked.startswith("settings."):
        if backticked.endswith(".*"):
            group = backticked.split(".")[1]
            erd_keys.update(f["key"] for f in _FIELDS if f["group"] == group)
        else:
            erd_keys.add(backticked[len("settings."):])
    elif backticked.startswith("ui."):
        erd_keys.add(backticked)

service_keys = {f["key"] for f in _FIELDS} | set(settings_service.UI_KEYS)
missing_in_erd = sorted(service_keys - erd_keys)
extra_in_erd = sorted(erd_keys - service_keys)
assert not missing_in_erd, f"registry keys MISSING from the ERD registry: {missing_in_erd}"
assert not extra_in_erd, f"ERD registry keys MISSING from the code registry: {extra_in_erd}"

# the defaults the ERD states explicitly must match the registry
defaults = settings_service.defaults()
for key, expected in (("generation.max_sections", 10), ("generation.max_per_section", 5),
                      ("generation.per_section_default", 1), ("model.name", "lfm3:1.7b"),
                      ("model.num_ctx", 4096)):
    assert defaults[key] == expected, f"ERD says {key}={expected}, registry says {defaults[key]}"
print("settings_registry_matches_erd: OK - the registry and the ERD agree in both directions")
