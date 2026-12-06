# tests/test_F22_generation_limits.py
# CORE_FEATURE: F22
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: FR-14 limits follow the SETTINGS at call time (with the constants as absolute caps), empty sections cap to the outline, duplicates dedupe, no requirement numbers in user messages
"""C32 (D10) SST proof on a scratch database - no server. PROBE-proven gaps on the
OLD code (probe_c32_f22.py): (L3) validate_limits read the MAX_SECTIONS/MAX_PER_SECTION
CONSTANTS - a user who set generation.max_sections=3 could still send 5 explicit
sections and per_section=3, and a request without per_section got the
DEFAULT_PER_SECTION constant instead of the generation.per_section_default SETTING;
(L2) sections=[] expanded to EVERY stored outline section (a 40-section outline
produced total_planned=40 - FR-14's UI promise never reached the engine); (L4)
duplicate sections/types survived and multiplied total_planned (3x2 planned units
for 2 real sections); (L5) the user-facing messages carried the internal '(FR-14)'
tag and quoted the CONSTANTS, not the user's own settings. The fixes (D10): limits
read from settings_service at CALL time with the constants as absolute caps; the
empty-sections contract caps to the first min(len(outline), max_sections) sections
(the e2e contract stays an accepted request) and the truncation lands in the job's
own message; duplicates dedupe in order before total_planned; every user message
names the REAL settings number and carries no requirement tag.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f22_limits.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import documents as documents_queries  # noqa: E402
from database.queries import jobs as jobs_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from schemas.requests import GenerateRequest, effective_per_section  # noqa: E402
from services import settings_service  # noqa: E402
from services.ai import outline_service  # noqa: E402

DOC = documents_queries.documents_insert("f22.txt", ".txt", 3, "sha-f22",
                                         "/tmp/f22.txt", "en")
outline_service.store_outline(DOC, {"sections": [
    {"id": f"sec_{i}", "title": f"S{i}", "summary": ""} for i in range(40)]})


def _post(payload: dict) -> tuple[str, str]:
    """POST through the real route function (the worker spawn is captured and the
    job is closed right away: the probe is about the LIMITS math, not about a real
    LLM, and the one-job worker must be free for the next post)."""
    import services.jobs_service as jobs_service  # noqa: E402
    from api.generate import generate  # noqa: E402
    from database.connection import tx  # noqa: E402
    captured = {}
    original = jobs_service.spawn
    jobs_service.spawn = lambda job_id, fn: captured.setdefault("job", job_id)
    try:
        request = GenerateRequest(**payload)
        envelope = generate(DOC, request)
    finally:
        jobs_service.spawn = original
        if captured:
            with tx() as conn:
                conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?",
                             (captured["job"],))
    run = runs_queries.runs_get_by_id(envelope["data"]["run_id"])
    return run, envelope


# 1) D10-ج: the limits follow the SETTINGS at call time (the constants stay the cap)
settings_service.update("generation.max_sections", 3)
settings_service.update("generation.max_per_section", 2)
try:
    GenerateRequest(sections=[f"sec_{i}" for i in range(5)], types=["mcq"],
                    per_section=1, language="en").validate_limits()
    raise AssertionError("D10-ج: 5 explicit sections must fail when the setting says 3")
except ValueError:
    pass
GenerateRequest(sections=["sec_0", "sec_1", "sec_2"], types=["mcq"],
                per_section=1, language="en").validate_limits()   # == the setting passes
try:
    GenerateRequest(sections=["sec_0"], types=["mcq"], per_section=3,
                    language="en").validate_limits()
    raise AssertionError("D10-ج: per_section=3 must fail when the setting says 2")
except ValueError:
    pass
settings_service.reset_one("generation.max_sections")
settings_service.reset_one("generation.max_per_section")
big = GenerateRequest(sections=[f"sec_{i}" for i in range(10)], types=["mcq"],
                      per_section=5, language="en")
big.validate_limits()   # the CONSTANTS (10 / 5) pass at their absolute ceiling

# 2) D10-ب: empty sections cap to the first min(len(outline), max_sections) sections
run, _ = _post({"sections": [], "types": ["mcq"], "per_section": 1, "language": "en"})
assert len(json_sections := __import__("json").loads(run["sections"])) == 10, \
    f"D10-ب: 40 outline sections must cap to max_sections=10, got {len(json_sections)}"
assert json_sections == [f"sec_{i}" for i in range(10)], \
    "D10-ب: the cap keeps the FIRST sections in outline order"
assert run["total_planned"] == 10, \
    f"D10-ب: total_planned = capped sections x types x per_section, got {run['total_planned']}"
# the truncation is RECORDED in the job's own message (the existing error column)
job = jobs_queries.jobs_recent(limit=5)[0]   # the newest job = the run just posted
assert job["error"] and "first" in job["error"] and "10" in job["error"], \
    f"D10-ب: the truncation must be recorded in the job message, got {job['error']!r}"

# 3) D10-د: duplicate sections/types dedupe IN ORDER - no multiplied totals
run_dup, _ = _post({"sections": ["sec_0", "sec_0", "sec_1"], "types": ["mcq", "mcq"],
                    "per_section": 1, "language": "en"})
assert __import__("json").loads(run_dup["sections"]) == ["sec_0", "sec_1"], \
    "D10-د: duplicate sections dedupe preserving order"
assert __import__("json").loads(run_dup["types"]) == ["mcq"], \
    "D10-د: duplicate types dedupe preserving order"
assert run_dup["total_planned"] == 2, \
    f"D10-د: total_planned = 2 unique sections x 1 type x 1, got {run_dup['total_planned']}"

# 4) D10-ج: per_section defaults to the SETTING, not the constant
settings_service.update("generation.per_section_default", 2)
assert effective_per_section(None) == 2, \
    "D10-ج: an absent per_section resolves to the per_section_default SETTING"
assert effective_per_section(3) == 3, "an explicit per_section passes through"
assert effective_per_section(99) == 99, \
    "an explicit value passes through UNCHANGED - the range check rejects it by name"
try:
    GenerateRequest(sections=["sec_0"], types=["mcq"], per_section=99,
                    language="en").validate_limits()
    raise AssertionError("an explicit per_section beyond the limit must be rejected")
except ValueError as exc:
    assert "5" in str(exc), f"the rejection names the REAL limit: {exc}"
run_per, _ = _post({"sections": ["sec_0"], "types": ["mcq"], "language": "en"})
assert run_per["per_section"] == 2, \
    f"D10-ج: the run row stores the setting default (2), got {run_per['per_section']}"
settings_service.reset_one("generation.per_section_default")

# 5) D10-هـ: NO requirement number reaches a user message; the REAL limit is named
messages = []
request = GenerateRequest(sections=[f"sec_{i}" for i in range(11)], types=["mcq"],
                          per_section=1, language="en")
try:
    request.validate_limits()
except ValueError as exc:
    messages.append(str(exc.user_message if hasattr(exc, "user_message") else exc))
try:
    GenerateRequest(sections=[], types=["mcq"], per_section=9, language="en").validate_limits()
except ValueError as exc:
    messages.append(str(exc.user_message if hasattr(exc, "user_message") else exc))
try:
    GenerateRequest(sections=[], types=["nope"], per_section=1, language="en").validate_limits()
except ValueError as exc:
    messages.append(str(exc.user_message if hasattr(exc, "user_message") else exc))
try:
    GenerateRequest(sections=[], types=["mcq"], per_section=1, language="klingon").validate_limits()
except ValueError as exc:
    messages.append(str(exc.user_message if hasattr(exc, "user_message") else exc))
try:
    GenerateRequest(sections=[], types=[], per_section=1, language="en").validate_limits()
except ValueError as exc:
    messages.append(str(exc.user_message if hasattr(exc, "user_message") else exc))
assert len(messages) == 5, f"every broken limit must raise a readable message, got {messages}"
for message in messages:
    assert "FR-" not in message, f"D10-هـ: no requirement tag in user messages: {message!r}"
sections_message = messages[0]
assert "10" in sections_message, \
    f"D10-هـ: the message names the REAL effective limit: {sections_message!r}"
per_message = messages[1]
assert "5" in per_message, \
    f"D10-هـ: the per-section message names the REAL limit: {per_message!r}"

print("OK: test_F22_generation_limits - settings-driven limits + capped empty "
      "sections + dedupe + per_section_default + clean messages all proven")
