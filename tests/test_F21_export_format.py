# tests/test_F21_export_format.py
# CORE_FEATURE: F21
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 240
# CORE_TITLE: DOCX Table Grid + bold/repeating header, MCQ options one per line (A./B./C.), RTL markup for Arabic, readable UTC date, 1200 questions export whole, hostile content escaped
"""C32 (D9) SST proof on a scratch database - no server. PROBE-proven gaps on the
OLD code (probe_c32_f21.py): (X1) the DOCX table carried NO w:tblStyle - Word renders
it borderless - and the header row was neither bold nor repeating; (X2) the MCQ
options were glued into the question cell as 'question  A  B  C' double-spaced
(the HTML export has a separate Options column; the DOCX two-column contract
Question/Answer stays); (X3) the HTML export was always <html lang="en"> without a
dir attribute and the DOCX never carried w:bidi/w:rtl - an Arabic question rendered
left-to-right with scrambled punctuation; (X4) the header Date line was a raw ISO
stamp. The fixes: Table Grid style + bold + repeating header row + sane column
widths; one option per paragraph lettered A./B./C. INSIDE the question cell (display
only - the DB and the HTML column stay untouched); dir/lang for Arabic runs and
w:bidi + w:rtl on Arabic-bearing paragraphs (an English run is byte-for-byte
unchanged in shape); the date as YYYY-MM-DD HH:MM UTC. Guards keep the no-LIMIT
export (a 1200-question run exports all 1200 rows) and the hostile-content escaping.
PROBE-labeled runs only: the official result is the owner's Test.py run."""
import io
import json
import os
import re
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f21_export.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import documents as documents_queries  # noqa: E402
from database.queries import questions as questions_queries  # noqa: E402
from database.queries import runs as runs_queries  # noqa: E402
from services import export_service  # noqa: E402

DOC = documents_queries.documents_insert("f21.txt", ".txt", 3, "sha-f21",
                                         "/tmp/f21.txt", "en")
RUN = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq", "essay"], 1, "en", 3)
runs_queries.runs_update_status(RUN, "done")
questions_queries.questions_insert(RUN, "sec_1", "T", "mcq", "What is 2+2?",
                                   ["4", "5", "6"], "4", None, None)   # pipeline shape: a list
questions_queries.questions_insert(RUN, "sec_1", "T2", "essay", "explain gravity",
                                   None, "a force", None, None)

RUN_AR = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "ar", 1)
runs_queries.runs_update_status(RUN_AR, "done")
questions_queries.questions_insert(RUN_AR, "sec_1", "T", "mcq", "ما هي عاصمة مصر؟",
                                   ["القاهرة", "إسكندرية"], "القاهرة", None, None)


def _docx_xml(content: bytes) -> str:
    return zipfile.ZipFile(io.BytesIO(content)).read("word/document.xml").decode("utf-8")


def _docx_tables(content: bytes):
    from docx import Document
    return Document(io.BytesIO(content)).tables


# 1) D9-أ: the DOCX table is a REAL table in Word (style) with a bold repeating header
content, _, _ = export_service.export_run(RUN, "docx")
xml = _docx_xml(content)
assert "w:tblStyle" in xml and 'w:val="TableGrid"' in xml, \
    "D9-أ: the table must carry the Table Grid style (borders in Word)"
assert "w:tblHeader" in xml, "D9-أ: the header row must repeat across pages"
tables = _docx_tables(content)
header_cells = tables[0].rows[0].cells
assert all(cell.paragraphs[0].runs and cell.paragraphs[0].runs[0].font.bold
           for cell in header_cells), "D9-أ: the header row must be bold"
assert header_cells[0].text == "Question" and header_cells[1].text == "Answer", \
    "the Question/Answer column names are untouched"

# 2) D9-ب: MCQ options are one per paragraph, lettered, INSIDE the question cell
cell = tables[0].rows[1].cells[0]
lines = [p.text for p in cell.paragraphs if p.text]
assert lines == ["What is 2+2?", "A. 4", "B. 5", "C. 6"], \
    f"D9-ب: each option gets its own lettered line under the question, got {lines!r}"
assert len(tables[0].rows) == 3, "the two-column Question/Answer shape is untouched"

# 3) D9-ج: an AR run exports RTL markup; an EN run stays unchanged
content_ar, _, _ = export_service.export_run(RUN_AR, "docx")
xml_ar = _docx_xml(content_ar)
assert "w:bidi" in xml_ar and "w:rtl" in xml_ar, \
    "D9-ج: Arabic paragraphs carry w:bidi + w:rtl in the DOCX"
html_ar = export_service.export_run(RUN_AR, "html")[0].decode("utf-8")
assert '<html lang="ar"' in html_ar, "D9-ج: the html lang follows the run language"
assert 'dir=' in html_ar, "D9-ج: the AR export carries a direction"
assert "القاهرة" in html_ar, "the Arabic content survives intact"
html_en = export_service.export_run(RUN, "html")[0].decode("utf-8")
assert '<html lang="en"' in html_en and "القاهرة" not in html_en, \
    "the EN export keeps lang=en with no Arabic leakage"
# an EN run whose QUESTION text carries Arabic still gets a bidi-safe cell
questions_queries.questions_insert(RUN, "sec_1", "T3", "mcq", "ما معنى gravity?",
                                   None, "الجاذبية", None, None)
content_mixed, _, _ = export_service.export_run(RUN, "docx")
xml_mixed = _docx_xml(content_mixed)
assert "w:rtl" in xml_mixed, "D9-ج: an Arabic question inside an EN run still reads RTL-safe"
html_mixed = export_service.export_run(RUN, "html")[0].decode("utf-8")
assert '<html lang="en"' in html_mixed, "the mixed run keeps its run language"

# 4) D9-د: the header date is readable (YYYY-MM-DD HH:MM UTC), not a raw ISO stamp
html_doc = export_service.export_run(RUN, "html")[0].decode("utf-8")
date_line = re.search(r"Date: ([^<\n]+)", html_doc).group(1).strip()
assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", date_line), \
    f"D9-د: the HTML date must be YYYY-MM-DD HH:MM UTC, got {date_line!r}"
docx_head = re.search(r"Date: ([^<\n]+)", _docx_xml(
    export_service.export_run(RUN, "docx")[0])).group(1).strip()
assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2} UTC", docx_head), \
    f"D9-د: the DOCX date must be readable too, got {docx_head!r}"

# 5) X5 guard: NO limit sneaks into the export - 1200 questions export whole
RUN_BULK = runs_queries.runs_insert(DOC, "lfm3:mock", ["sec_1"], ["mcq"], 1, "en", 1200)
runs_queries.runs_update_status(RUN_BULK, "done")
for i in range(1200):
    questions_queries.questions_insert(RUN_BULK, "sec_1", f"T{i}", "mcq",
                                       f"bulk question {i}", None, "a", None, None)
content_bulk, _, _ = export_service.export_run(RUN_BULK, "docx")
rows = len(_docx_tables(content_bulk)[0].rows) - 1   # minus the header row
assert rows == 1200, f"X5 guard: a 1200-question run must export 1200 rows, got {rows}"
html_bulk = export_service.export_run(RUN_BULK, "html")[0].decode("utf-8")
assert html_bulk.count("<tr>") == 1201, "X5 guard: the HTML export carries all rows too"

# 6) X5-b guard: hostile content stays escaped in HTML and control-chars cleaned in DOCX
questions_queries.questions_insert(RUN, "sec_1", "T4", "mcq", "<img src=x onerror=1>",
                                   None, "<script>alert(1)</script>", None, None)
content_hostile, _, _ = export_service.export_run(RUN, "html")
hostile_html = content_hostile.decode("utf-8")
assert "<img src=x" not in hostile_html and "&lt;img" in hostile_html, \
    "X5-b guard: the hostile question must stay escaped in the HTML export"
assert "<script>" not in hostile_html, "X5-b guard: no live script tag in the export"
content_hostile_docx, _, _ = export_service.export_run(RUN, "docx")
_docx_tables(content_hostile_docx)   # a raise here = unclean control chars
assert "\x00" not in _docx_xml(content_hostile_docx), \
    "X5-b guard: XML-invalid control characters never reach the DOCX"

# 7) the filename + media type contract is untouched
_, media, filename = export_service.export_run(RUN, "docx")
assert media == (  # the media type contract is byte-identical
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"), \
    f"the DOCX media type is unchanged, got {media}"
assert re.fullmatch(r"docqa-[A-Za-z0-9_-]+\.docx", filename), \
    f"the filename contract is unchanged, got {filename}"

print("OK: test_F21_export_format - Table Grid + bold/repeat header, one option per "
      "line, RTL markup, readable date, no-LIMIT export, hostile-content escaping")
