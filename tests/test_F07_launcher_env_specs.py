# tests/test_F07_launcher_env_specs.py
# CORE_FEATURE: F07
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: launcher resolves requirement specs per env (no llama/torch/qdrant/redis/celery/gguf), offline missing_specs
"""C26 SST proof of the dependency resolution (L1) - loads the real Launcher.py, no
network: read_specs resolves the '-r' include so every environment's spec list is
REAL, base_name normalizes the way pip does, no heavy/banned library is anywhere in
the resolved backend/database/test sets, and missing_specs classifies installed /
missing / outdated purely from the local interpreter."""
import os
import sys
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

spec = importlib.util.spec_from_file_location("docqa_launcher_envspecs", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

FORBIDDEN = ("llama-cpp", "torch", "qdrant", "redis", "celery", "gguf")

# 1) launcher_env_specs_resolved: the '-r' include is expanded, names are normalized
envs = {e["name"]: launcher.env_specs(e) for e in launcher.CFG["environments"]}
assert set(envs) == {"backend", "database", "test"}, f"environments wrong: {sorted(envs)}"
backend_names = [launcher.base_name(s) for s in envs["backend"]]
assert "uvicorn" in backend_names and "fastapi" in backend_names, \
    f"the backend specs never parsed past the include: {backend_names}"
assert not any(s.startswith("-r") or "../database" in s for s in envs["backend"]), \
    "an include line leaked into the resolved specs as a literal spec"
database_names = [launcher.base_name(s) for s in envs["database"]]
test_names = [launcher.base_name(s) for s in envs["test"]]
assert "playwright" in test_names and "pillow" in test_names, \
    f"the test environment is not covered by the resolution: {test_names}"
assert launcher.base_name("uvicorn[standard]>=0.30") == "uvicorn"
assert launcher.base_name("python-docx>=1.1") == "python-docx"
assert launcher.base_name("Pillow>=11.0") == "pillow"
all_names = backend_names + database_names + test_names
heavy = sorted({n for n in all_names if any(w in n for w in FORBIDDEN)})
assert not heavy, f"the Launcher would install a heavy/banned library: {heavy}"
print("PASS launcher_env_specs_resolved")

# 2) launcher_missing_specs_offline: installed / missing / outdated from the LOCAL
#    interpreter only - no index, no network, no install
py = Path(sys.executable)
assert launcher.missing_specs(py, ["pip"]) == [], "pip is installed here - not missing"
assert launcher.missing_specs(py, ["docqa-no-such-lib>=99"]) == [("docqa-no-such-lib>=99", "missing")], \
    "a spec nothing provides must be classified missing"
outdated = launcher.missing_specs(py, ["pip<1"])
assert outdated and outdated[0][1] == "outdated", \
    f"an unsatisfiable range on an installed lib must be outdated: {outdated}"
assert launcher.missing_specs(Path("/nonexistent/interpreter"), ["anything>=1"]) == \
    [("anything>=1", "missing")], "a missing interpreter means everything is missing"
print("PASS launcher_missing_specs_offline")

print("PASS launcher env specs (resolved includes / offline classification)")
