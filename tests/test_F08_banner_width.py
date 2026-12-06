# tests/test_F08_banner_width.py
# CORE_FEATURE: F08
# CORE_RUNTIME: system
# CORE_TIMEOUT: 120
# CORE_TITLE: banner fits the terminal or degrades (A1) + the default is announced (A7) + zero ANSI without color
"""C27 SST proof of the banner width contract against the real Launcher (no server):
at monkeypatched widths 80/60/40/20 the ART never overflows - every visible art line
stays <= the width, and a terminal narrower than the art degrades to the version line
(+ the announced default model) with no art block at all (A1 + A7/FR-02). The version
text stays literal at every width; the two owner-mandated literals (the version line of
51 columns and the separator's 20-dash engine floor) are the only lines wider than a
20/40-column monkeypatched terminal, asserted explicitly. PROBE-proven on the old code:
a 200-column banner.py art was returned unchanged while width() floors at 78."""
import importlib.util
import io
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

os.environ["NO_COLOR"] = "1"   # the zero-ANSI contract (the subprocess pipe already implies it)

spec = importlib.util.spec_from_file_location("docqa_launcher_banner_width", ROOT / "Launcher.py")
launcher = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = launcher
# C29: the owner's saved bind answers / model are USER state, never test input.
# Popped BEFORE exec_module because _REAL_ENV = set(os.environ) is computed at
# import time - a leaked DOCQA_* would count as explicit and skip the questions.
for _leaked in ("DOCQA_HOST", "DOCQA_PORT", "DOCQA_MODEL", "DOCQA_NO_BANNER_ART"):
    os.environ.pop(_leaked, None)
spec.loader.exec_module(launcher)
launcher.init_paths()

VERSION_LINE = launcher.DOCQA_VERSION_LINE
DEFAULT_SUFFIX = f" · default model: {launcher.DOCQA_DEFAULT_MODEL}"

# 1) banner_fits_width_or_degrades (A1): wide-enough terminals show the art, every
#    visible ART line <= width, and the narrowest terminal degrades to "".
assert launcher.width() >= 78, "the real width() floors at 78 - the monkeypatch drives it"
for columns in (80, 60, 40):
    launcher.width = lambda columns=columns: columns   # noqa: B023 - intentional monkeypatch
    art = launcher.docqa_banner_text()
    assert art, f"width {columns}: the embedded fallback art must fit a {columns}-column terminal"
    longest = max(launcher._w(line) for line in art.splitlines())
    assert longest <= columns, \
        f"width {columns}: the art overflows by {longest - columns} columns"
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        launcher.docqa_banner()
    out = launcher.strip(buffer.getvalue())
    assert VERSION_LINE in out, f"width {columns}: the literal version line is missing"
    assert DEFAULT_SUFFIX.strip() in out, f"width {columns}: the default model is not announced (A7/FR-02)"
    # every printed line fits, with the version line as the ONLY owner-mandated exception
    # (51 columns of literal text the owner requires verbatim at every width)
    overflowing = [line for line in launcher.strip(buffer.getvalue()).splitlines()
                   if launcher._w(line) > columns and line.strip() != (VERSION_LINE + DEFAULT_SUFFIX).strip()]
    assert not overflowing, f"width {columns}: lines other than the mandated version line overflow: {overflowing}"
print("PASS banner_fits_width_or_degrades_wide")

launcher.width = lambda: 20   # narrower than the art: degrade
art = launcher.docqa_banner_text()
assert art == "", f"width 20: the art must degrade to the version line only, got {art[:40]!r}"
buffer = io.StringIO()
with redirect_stdout(buffer):
    launcher.docqa_banner()
out = launcher.strip(buffer.getvalue())
assert VERSION_LINE in out and DEFAULT_SUFFIX.strip() in out, \
    f"the degrade path must keep the version line + the default (owner C27): {out!r}"
art_lines = [line for line in out.splitlines()
             if line.strip() and ("|" in line or line.strip().startswith(("_____", "|_", "| ")))]
assert not art_lines, f"degraded output must not contain art block lines: {art_lines}"
print("PASS banner_degrades_to_version_line_only")

# 2) zero ANSI when NO_COLOR-style output is requested (the engine's _paint honours it)
launcher.width = lambda: 80
launcher._COLOR = False
buffer = io.StringIO()
with redirect_stdout(buffer):
    launcher.docqa_banner()
assert "\033[" not in buffer.getvalue(), "ANSI escape codes leaked while colors are off (NO_COLOR contract)"
print("PASS banner_zero_ansi_without_color")

# 3) a hostile render_banner (wide art, a raising function, a non-string, an empty string)
#    never crashes and still yields the version line - docqa_banner_text stays exception-safe.
saved_render = launcher.render_banner
try:
    launcher.width = lambda: 80
    launcher.render_banner = lambda *a, **k: ("X" * 200) + "\n"
    art = launcher.docqa_banner_text()
    assert art == "", \
        f"a 200-column art must degrade to '' at width 80 (A1), got {len(art)} chars"

    def _raising(*a, **k):
        raise RuntimeError("hostile banner")
    launcher.render_banner = _raising
    art = launcher.docqa_banner_text()
    assert max((launcher._w(line) for line in art.splitlines()), default=0) <= 80, \
        "a raising render_banner falls back to the embedded art, still width-safe"
    launcher.render_banner = lambda *a, **k: 12345
    launcher.docqa_banner_text()   # a non-string art must be tolerated (no exception)
finally:
    launcher.render_banner = saved_render
print("PASS banner_hostile_render_safe")

# 4) DOCQA_NO_BANNER_ART=1 (what Test.py sets for the Launcher runs it starts) prints no art
os.environ["DOCQA_NO_BANNER_ART"] = "1"
try:
    launcher.width = lambda: 80
    assert launcher.docqa_banner_text() == "", "DOCQA_NO_BANNER_ART=1 must hide the art"
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        launcher.docqa_banner()
    out = launcher.strip(buffer.getvalue())
    assert VERSION_LINE in out and "Welcome to DocQA" in out, f"version line + welcome must remain: {out!r}"
finally:
    os.environ.pop("DOCQA_NO_BANNER_ART", None)
print("PASS banner_art_hidden_by_env")

print("PASS banner width (fits-or-degrades / version+default announced / zero ANSI / hostile-safe / art hidden by env)")
