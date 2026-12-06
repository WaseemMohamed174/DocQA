# tests/test_TestPy_no_undefined_names.py
# CORE_FEATURE: F16
# CORE_RUNTIME: test
# CORE_TIMEOUT: 120
# CORE_TITLE: Test.py static hygiene - zero undefined names (the C31 scoped-away 'expect' import can never return)
"""C32 (D11) SST guard. PROBE (pyflakes 4.1.0 on the stage-66 Test.py): EXACTLY 4
undefined names - 'expect' at lines 5016/5033/5116/5132 (run_submit_gated_until_ingest_done
+ active_job_resumes_after_reload), nothing else. Root cause: the C31 fix said 'expect
imported next to sync_playwright' - correct WORDS, wrong SCOPE: the import lives inside
run_all() (Test.py:1577, pyflakes also flags it as imported-but-unused there), so the two
decorated case functions died on NameError BEFORE any assertion (stage 66: F16 19/2;
V2/V4 still neither proven nor disproven). pyflakes>=3.2 lands in test.requirements.txt
(D11); this test fails on ANY 'undefined name' (and on 'unable to detect undefined names',
the star-import blindness of the same class) so a scoped-away import can never reach the
owner's run again. Static check: no server, no browser, no LLM."""
import io
import sys
from pathlib import Path

TEST_PY = Path(__file__).resolve().parent.parent / "Test.py"

try:
    from pyflakes.api import checkPath
    from pyflakes.reporter import Reporter
except ImportError as error:  # pragma: no cover - D11 keeps pyflakes in test.requirements.txt
    raise SystemExit(
        f"pyflakes is required by this guard (test.requirements.txt, D11): {error}")

assert TEST_PY.is_file(), f"Test.py not found next to tests/: {TEST_PY}"

warnings_io, errors_io = io.StringIO(), io.StringIO()
checkPath(str(TEST_PY), reporter=Reporter(warnings_io, errors_io))
messages = (warnings_io.getvalue() + errors_io.getvalue()).splitlines()

# D11 contract: FAIL on any undefined name (and on star-import blindness).
# Everything else pyflakes reports (unused imports, shadowing, f-strings) is NOT
# part of this contract - the sweep recorded them as pre-existing cosmetics.
fatal = [line for line in messages
         if "undefined name" in line or "unable to detect undefined names" in line]

if fatal:
    print("pyflakes findings of the FATAL class in Test.py:")
    for line in fatal:
        print("  " + line)
    raise AssertionError(
        f"{len(fatal)} undefined-name finding(s) in Test.py - a name is used outside "
        f"its import scope (the exact C31 bug class). Import it in EVERY function "
        f"that uses it (the file's own lazy-import style).")

print(f"OK: 0 undefined names in {TEST_PY.name} "
      f"({len(messages)} non-fatal pyflakes note(s), all outside the contract)")
sys.exit(0)
