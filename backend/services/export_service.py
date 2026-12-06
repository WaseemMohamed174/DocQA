# ============== [EXPORT SERVICE] ==============
# HTML + DOCX export (FR-20): a header (document + model + date) and a
# question/answer table - NO evidence column (R7.T2). File names are generated
# server-side constants; the client never influences the path.
# C32 (D9): the DOCX table is a real Word table (Table Grid + bold + repeating
# header row + sane column widths); MCQ options render ONE PER LETTERED LINE inside
# the question cell (display only - the DB and the HTML Options column stay
# untouched); Arabic runs (or Arabic-bearing text) get RTL markup (html lang/dir,
# w:bidi + w:rtl per paragraph); the header date is readable (YYYY-MM-DD HH:MM UTC).

import html
import json
import re
from datetime import timezone
from pathlib import Path

from core.errors import NotFoundError
from database.queries import questions as questions_queries
from database.queries import runs as runs_queries

FORMATS = ("html", "docx")

_XML_INVALID = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ARABIC = re.compile("[\u0600-\u06FF]")

_DOCX_COLUMN_WIDTHS = (4050, 2430)   # twips: question ~2.8", answer ~1.7" (letter page)


def _clean(value) -> str:
    """NULL/legacy rows and real-model output must never crash an export: None becomes
    an empty string and XML-invalid control characters (a real LLM failure mode that
    python-docx rejects at serialization time) are stripped - visibly, not silently
    hidden: the caller still sees the original data in the bank."""
    if value is None:
        return ""
    return _XML_INVALID.sub("", str(value))


def _options(raw_options) -> list[str]:
    """options is a JSON array in the schema but NULL or junk in legacy rows.
    C32: returns a LIST (the renderers own their layout - the DB stays untouched)."""
    if not raw_options:
        return []
    if isinstance(raw_options, list):
        return [_clean(o) for o in raw_options if o is not None]
    try:
        parsed = json.loads(raw_options)
    except (ValueError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [_clean(o) for o in parsed if o is not None]


def _readable_stamp(value) -> str:
    """C32 (D9-د): the header date is YYYY-MM-DD HH:MM UTC - a raw ISO stamp is not
    a human-readable date. Naive stamps read as UTC (every writer uses utc_now())."""
    raw = _clean(value)
    try:
        from datetime import datetime
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        return raw
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
    return parsed.strftime("%Y-%m-%d %H:%M UTC")


def export_run(run_id: str, fmt: str) -> tuple[bytes, str, str]:
    """Returns (content_bytes, media_type, filename)."""
    run = runs_queries.runs_get_by_id(run_id)
    if run is None:
        raise NotFoundError("run not found")
    questions = questions_queries.questions_list_for_run(run_id)["items"]
    if fmt == "docx":
        return _docx(run, questions)
    return _html(run, questions)


def _html(run, questions) -> tuple[bytes, str, str]:
    rows = []
    is_arabic_run = run["language"] == "ar"
    for q in questions:
        options = " ".join(html.escape(o) for o in _options(q["options"]))
        # D9-ج: a cell that carries Arabic (or an ar run) is dir=auto - the browser
        # picks the paragraph direction per content; a clean EN run stays untouched.
        question = _clean(q["question"])
        answer = _clean(q["answer"])
        cell_dir = ' dir="auto"' if (
            is_arabic_run or _ARABIC.search(question) or _ARABIC.search(answer)) else ""
        rows.append(
            f"<tr><td{cell_dir}>{html.escape(question)}</td>"
            f"<td{cell_dir}>{options}</td><td{cell_dir}>{html.escape(answer)}</td></tr>"
        )
    document = html.escape(_clean(_document_name(run["document_id"])))
    lang = "ar" if is_arabic_run else "en"
    dir_attr = ' dir="rtl"' if is_arabic_run else ""
    body = f"""<!doctype html>
<html lang="{lang}"{dir_attr}><head><meta charset="utf-8">
<title>DocQA export {html.escape(run['id'])}</title>
<style>body{{font-family:sans-serif;margin:2rem}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ccc;padding:.5rem;text-align:start}}header{{margin-bottom:1.5rem}}</style>
</head><body><header><h1>DocQA v2.0.0 - exam export</h1>
<p>Document: {document}<br>Model: {html.escape(run['model'])}<br>
Date: {html.escape(_readable_stamp(run['created_at']))}</p></header>
<table><thead><tr><th>Question</th><th>Options</th><th>Answer</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table></body></html>"""
    filename = _safe_filename(run["id"], "html")
    return body.encode("utf-8"), "text/html; charset=utf-8", filename


def _docx(run, questions) -> tuple[bytes, str, str]:
    import io

    from docx import Document
    document = Document()
    document.add_heading("DocQA v2.0.0 - exam export", level=1)
    document.add_paragraph(
        f"Document: {_clean(_document_name(run['document_id']))}\n"
        f"Model: {_clean(run['model'])}\nDate: {_readable_stamp(run['created_at'])}"
    )
    table = document.add_table(rows=1, cols=2)
    # C32 (D9-أ): a real Word table - borders (Table Grid), a bold header that
    # repeats across pages, and sane column widths (the old table was borderless).
    table.style = "Table Grid"
    header = table.rows[0].cells
    header[0].text = "Question"
    header[1].text = "Answer"
    for cell in header:
        for paragraph in cell.paragraphs:
            for paragraph_run in paragraph.runs:
                paragraph_run.font.bold = True
    _repeat_header_row(table.rows[0])
    for row in table.rows:
        row.cells[0].width = _DOCX_COLUMN_WIDTHS[0]
        row.cells[1].width = _DOCX_COLUMN_WIDTHS[1]
    for q in questions:
        row = table.add_row().cells
        row[0].width = _DOCX_COLUMN_WIDTHS[0]
        row[1].width = _DOCX_COLUMN_WIDTHS[1]
        # C32 (D9-ب): the question alone in its first paragraph, then each MCQ
        # option on its own lettered line (display only - the DB/HTML stay as-is).
        question_cell = row[0]
        question_cell.text = _clean(q["question"])
        for index, option in enumerate(_options(q["options"])):
            letter = chr(ord("A") + index)
            paragraph = question_cell.add_paragraph(f"{letter}. {option}")
        row[1].text = _clean(q["answer"])
    _apply_rtl(document, run["language"])
    buffer = io.BytesIO()
    document.save(buffer)
    filename = _safe_filename(run["id"], "docx")
    return buffer.getvalue(), (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    ), filename


def _repeat_header_row(row) -> None:
    """D9-أ: mark the first row as a repeating header (w:tblHeader)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    tr_pr = row._tr.get_or_add_trPr()
    tbl_header = OxmlElement("w:tblHeader")
    tbl_header.set(qn("w:val"), "true")
    tr_pr.append(tbl_header)


def _apply_rtl(document, run_language: str) -> None:
    """C32 (D9-ج): DOCX paragraphs that carry Arabic text get w:bidi + w:rtl, so an
    Arabic question lays out right-to-left with correct punctuation. An English run
    without Arabic text is left byte-for-byte unchanged."""
    for paragraph in document.paragraphs:
        if _ARABIC.search(paragraph.text or ""):
            _set_paragraph_rtl(paragraph)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    if _ARABIC.search(paragraph.text or ""):
                        _set_paragraph_rtl(paragraph)


def _set_paragraph_rtl(paragraph) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    p_pr = paragraph._p.get_or_add_pPr()
    if p_pr.find(qn("w:bidi")) is None:
        bidi = OxmlElement("w:bidi")
        bidi.set(qn("w:val"), "1")
        p_pr.append(bidi)
    for run in paragraph.runs:
        r_pr = run._r.get_or_add_rPr()
        if r_pr.find(qn("w:rtl")) is None:
            rtl = OxmlElement("w:rtl")
            rtl.set(qn("w:val"), "1")
            r_pr.append(rtl)


def _document_name(doc_id: str) -> str:
    from database.queries import documents as documents_queries
    row = documents_queries.documents_get_by_id(doc_id)
    return row["filename"] if row else doc_id


def _safe_filename(run_id: str, ext: str) -> str:
    clean = "".join(c for c in run_id if c.isalnum() or c in "-_") or "run"
    return f"docqa-{clean}.{ext}"
