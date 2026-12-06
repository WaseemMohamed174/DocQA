# tests/test_F09_menu.py
# CORE_FEATURE: F09
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: the model menu lists installed lfm3 tags only (B2), survives hostile/digit input (B1), and rejects every injection (B3)
"""C27 SST proof of the model-menu contract against the real Launcher, with a faked
/api/tags answer (no daemon needed): only lfm3* tags are listed and non-lfm3 is
filtered (FR-06, B2 - the old test ran against a MISSING daemon and proved nothing
about the display), the digit battery ("2", superscript "2", Arabic-Indic digits, 0,
99, padded, signed, dotted) never raises - rejected entries re-prompt with the SAME
rejection message (B1, PROBE-proven ValueError crash on the old isdigit()+int() code) -
non-lfm3 names are rejected with the exact message and only then fall back to the
default, and every hostile/injection string (shell metacharacters, traversal, the
fullwidth colon, an over-long tag) is rejected while the acceptance table still admits
the real lfm3 shapes. UX, numbering and the rejection message are UNCHANGED."""
import importlib.util
import io
import json
import os
import sys
import tempfile
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/menu.db"

spec = importlib.util.spec_from_file_location("docqa_launcher_menu", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()
launcher.paths.ENV_FILE = Path(tempfile.mkdtemp()) / ".env"   # never the project .env

REJECTION = f"Only LFM3 models are allowed (names like '{launcher.DOCQA_MODEL_PREFIX}:1.7b';"

FAKE_TAGS = json.dumps({"models": [{"name": "lfm3:3b"}, {"name": "qwen:7b"},
                                   {"name": "lfm3:1.7b"}]})
saved_daemon_get = launcher.docqa_daemon_get
launcher.docqa_daemon_get = lambda path: (200, FAKE_TAGS) if path == "/api/tags" else (0, "")


class PatchedInput:
    """Canned answers; the contextual fallback "" (Enter) is safe for EVERY prompt of
    the model menu - it either takes the default or re-prompts."""

    def __init__(self, answers):
        self.queue = list(answers)
        import builtins
        self._original = builtins.input

    def __enter__(self):
        import builtins
        builtins.input = lambda prompt="": self.queue.pop(0) if self.queue else ""
        return self

    def __exit__(self, *exc):
        import builtins
        builtins.input = self._original
        return False


def ask_model(answers):
    buffer = io.StringIO()
    with redirect_stdout(buffer), PatchedInput(answers):
        tag = launcher.docqa_ask_model(False)
    return tag, launcher.strip(buffer.getvalue())


try:
    # 1) menu_lists_installed_lfm3_only (B2): the fake /api/tags holds lfm3:3b,
    #    qwen:7b, lfm3:1.7b -> the menu shows ONLY the lfm3 pair, "2" picks lfm3:3b,
    #    and "3" (the free-text slot) accepts a valid typed tag.
    tag, out = ask_model(["2"])
    assert tag == "lfm3:3b", f"menu choice 2 must pick the second listed tag, got {tag!r}"
    assert "lfm3:3b" in out and "lfm3:1.7b" in out, f"installed lfm3 tags not displayed: {out!r}"
    assert "qwen:7b" not in out, f"a non-lfm3 tag leaked into the menu (FR-06): {out!r}"
    assert "1." in out and "2." in out and "3." in out, f"menu numbering broken: {out!r}"
    tag, out = ask_model(["3", "lfm3:1.7b"])
    assert tag == "lfm3:1.7b", f"the free-text slot must accept a valid lfm3 tag, got {tag!r}"
    print("PASS menu_lists_installed_lfm3_only")

    # 2) menu_digit_edge_cases (B1): every hostile digit shape survives; the rejected
    #    ones re-prompt with the SAME message and finally land on the default.
    for bad, via_entry in (("\u00b2", False), ("\u0663", True), ("0", False),
                           ("99", False), ("+1", False), ("1.0", False)):
        tag, out = ask_model([bad])
        assert tag == launcher.DOCQA_DEFAULT_MODEL, \
            f"{bad!r}: the rejected entry must fall back to the default, got {tag!r}"
        assert REJECTION in out, f"{bad!r}: the rejection message never printed: {out!r}"
    tag, out = ask_model(["  2  "])   # padded but a REAL number: accepted (same UX as before)
    assert tag == "lfm3:3b", f"a padded valid number must still be accepted, got {tag!r}"
    # the direct contract of the ONE numeric reader
    assert launcher._menu_int("\u0663") == 3 and launcher._menu_int("\u00b2") is None \
        and launcher._menu_int(" 2 ") == 2 and launcher._menu_int("+1") is None \
        and launcher._menu_int("1.0") is None and launcher._menu_int("") is None \
        and launcher._menu_int("999999") == 999999 and launcher._menu_int("1000000") is None, \
        "_menu_int violates its translate + fullmatch contract"
    print("PASS menu_digit_edge_cases")

    # 3) menu_rejects_non_lfm3: the message is asserted, the returned tag is the
    #    default ONLY after the rejection (B3: the old test passed on any default).
    tag, out = ask_model(["qwen:7b", "not-a-model", ""])
    assert tag == launcher.DOCQA_DEFAULT_MODEL, f"a rejected model must not be returned: {tag!r}"
    assert out.count(REJECTION) == 2, \
        f"each hostile entry must print the SAME rejection message: {out!r}"
    print("PASS menu_rejects_non_lfm3")

    # 4) menu_injection_all_rejected (B3, strengthened): shell/traversal/unicode-hostile
    #    strings never come back as the tag; the acceptance table still works.
    HOSTILE = ("lfm3; rm -rf /", "lfm3$(id)", "../../etc/passwd",
               "lfm3\uFF1A1",            # fullwidth colon - NOT the ASCII one the regex allows
               "lfm3:" + "x" * 100)      # over the 60-char tag budget
    for hostile in HOSTILE:
        tag, out = ask_model([hostile])
        assert tag == launcher.DOCQA_DEFAULT_MODEL, \
            f"hostile string was returned as the model: {hostile!r} -> {tag!r}"
        assert hostile not in tag and tag.startswith("lfm3"), \
            f"hostile text leaked into the returned tag: {hostile!r} -> {tag!r}"
        assert REJECTION in out, f"{hostile!r}: no rejection message: {out!r}"
    for accepted in ("lfm3", "lfm3:1.7b", "lfm3:3b", "lfm3-x"):
        tag, out = ask_model([accepted])
        assert tag == accepted, f"the acceptance table must admit {accepted!r}, got {tag!r}"
        assert REJECTION not in out, f"a valid tag {accepted!r} must not be rejected: {out!r}"
    print("PASS menu_injection_all_rejected")
finally:
    launcher.docqa_daemon_get = saved_daemon_get

print("PASS model menu (lfm3-only display / digit battery / rejection message / injection table)")
