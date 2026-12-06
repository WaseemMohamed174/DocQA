# tests/test_F07_launcher_envfile.py
# CORE_FEATURE: F07
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: .env roundtrip is byte-exact (C26 L4 fix) and OLLAMA_HOST matches _validate_host shapes
"""C26 SST proof of the .env and env-var contract (L4/L5) against the real Launcher,
in a TEMP .env (the project file is never touched): every value round-trips through
envfile_save_key + envfile_read byte-exact - including values whose edges are
whitespace or quotes (the C26 fix) - update-in-place keeps sibling keys, invalid
names/newlines are rejected, chmod 600 is applied on POSIX (skipped on Windows), and
the OLLAMA_HOST pattern accepts/rejects exactly the shapes settings_service's
_validate_host accepts/rejects (shape parity, NO octet range - 256.256.256.256 stays
valid)."""
import os
import sys
import importlib.util
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/envfile.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_envfile", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

# sandbox the .env: the real project file is NEVER written by a test
tmp_env = Path(tempfile.mkdtemp()) / ".env"
launcher.paths.ENV_FILE = tmp_env

# 1) launcher_envfile_roundtrip (L4): save -> read must be byte-exact
CASES = [
    "plain",
    "with #hash",
    "two  spaces",
    "a'b",
    'a"b',
    '"edge"',           # pre-fix: the parser ate the quotes -> 'edge'
    "'edge'",           # pre-fix: same
    "mix \"q\" and 's'",  # pre-fix: lost the trailing quote
    "trailing ",        # pre-fix: trailing space was stripped
    " leading",         # pre-fix: leading space was stripped
    "",
    "#start",
    '"""',
    "tab\tend",
    "semi;colon",
]
for index, value in enumerate(CASES):
    name = f"K{index}"
    launcher.envfile_save_key(name, value)
    back = launcher.envfile_read(tmp_env).get(name)
    assert back == value, f"roundtrip broken for {name}: saved={value!r} read={back!r}"
launcher.envfile_save_key("K0", "replaced")
body = launcher.envfile_read(tmp_env)
assert body["K0"] == "replaced", "update-in-place did not replace the value"
assert body["K1"] == "with #hash", "update-in-place lost a sibling key"
assert len(tmp_env.read_text(encoding="utf-8").splitlines()) == len(CASES), \
    "an update must rewrite the key in place, not append a duplicate"
if os.name != "nt":
    assert tmp_env.stat().st_mode & 0o777 == 0o600, "the .env must be chmod 600"
for bad_name in ("BAD-NAME", "9VAR", "A B", ""):
    try:
        launcher.envfile_save_key(bad_name, "x")
        raise AssertionError(f"an invalid variable name was accepted: {bad_name!r}")
    except ValueError:
        pass
for bad_value in ("a\nb", "a\rb"):
    try:
        launcher.envfile_save_key("KX", bad_value)
        raise AssertionError("a newline inside a value was accepted")
    except ValueError:
        pass
print("PASS launcher_envfile_roundtrip")

# 2) launcher_ollama_host_pattern (L5 / owner decision Q2): ONE validation - the
#    Launcher pattern must accept/reject the SAME shapes _validate_host does.
#    Documented deviation: the length<=255 rule and edge-whitespace stripping live in
#    settings_service; the pattern is shape-only (and tolerant to edge whitespace).
from services.settings_service import _validate_host  # noqa: E402

spec_ollama = launcher.ENV_SCHEMA["OLLAMA_HOST"]
ACCEPT = (
    "127.0.0.1:11434", "localhost", "localhost:11434", "my-host_1.example:80",
    "256.256.256.256", "256.256.256.256:11434",          # shape-valid, NO octet range check
    "http://127.0.0.1:11434", "https://my.host:8443", "HTTP://LOCALHOST:11434",
    "[::1]", "[::1]:11434",
    "host:1", "host:65535",
    "host:0777", "host:07770", "host:065535",            # leading zeros = int(port) parsing
)
REJECT = (
    "", "not a host", "host:", "host:0", "host:00", "host:65536", "host:-1",
    "host:077777",                                       # int 77777 > 65535 -> both reject
    "http://host/path", "http://user@host", "ftp://host", "http://",
    "::1", "::1:8000", "[::1", "[::1]:", "host:8080 extra", "host:80#frag",
)
for value in ACCEPT:
    assert launcher._valid_env_value(spec_ollama, value), \
        f"the pattern must ACCEPT a shape-valid host: {value!r}"
    _validate_host(value)   # must NOT raise - the two validations agree
for value in REJECT:
    assert not launcher._valid_env_value(spec_ollama, value), \
        f"the pattern must REJECT a malformed host: {value!r}"
    try:
        _validate_host(value)
        raise AssertionError(f"settings_service accepts what the pattern rejects: {value!r}")
    except Exception:
        pass
assert launcher._valid_env_value(spec_ollama, spec_ollama["default"]), \
    "the shipped OLLAMA_HOST default must satisfy its own pattern"
print("PASS launcher_ollama_host_pattern")

print("PASS launcher envfile (byte-exact roundtrip / host-shape parity)")
