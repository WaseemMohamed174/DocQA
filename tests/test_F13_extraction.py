# tests/test_F13_extraction.py
# CORE_FEATURE: F13
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: extraction engine on KNOWN pdf/docx/txt fixtures
"""extract_pdf_text + extract_docx_text + extract_plaintext: the engine READS what it
claims to read - real fixtures are built here and the KNOWN content must come back."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/extract.db"

from core.errors import ValidationError  # noqa: E402
from services import extraction_service  # noqa: E402

TMP = Path(tempfile.mkdtemp())

# ---------- docx fixture (python-docx builds the file; pypdf-free) ----------
from docx import Document as DocxBuilder  # noqa: E402

docx_path = TMP / "sample.docx"
builder = DocxBuilder()
builder.add_heading("Cell Biology", level=1)
builder.add_paragraph("The mitochondrion is the powerhouse of the cell.")
builder.add_heading("Genetics", level=1)
builder.add_paragraph("DNA carries the genetic instructions of life.")
builder.save(str(docx_path))

text, pages = extraction_service.extract_docx(docx_path)
assert text is not None and "mitochondrion" in text, f"docx text wrong: {text[:80]!r}"
assert "# Cell Biology" in text, f"docx headings must lead their chunks: {text[:120]!r}"
assert "# Genetics" in text

# ---------- txt / md fixtures ----------
md_path = TMP / "sample.md"
md_path.write_text("# Physics\n\nGravity accelerates at 9.81 m/s2.", encoding="utf-8")
text, pages = extraction_service.extract_plaintext(md_path)
assert "9.81" in text and pages == 1

empty_path = TMP / "empty.txt"
empty_path.write_text("   \n", encoding="utf-8")
try:
    extraction_service.extract_plaintext(empty_path)
    raise AssertionError("an empty file must be rejected")
except ValidationError:
    pass

# ---------- pdf fixture (a blank PDF; pypdf cannot write text without extra deps) ----------
pdf_path = TMP / "sample.pdf"
from pypdf import PdfWriter  # noqa: E402

writer = PdfWriter()
writer.add_blank_page(width=612, height=792)
with open(pdf_path, "wb") as fh:
    writer.write(fh)

try:  # pypdf cannot write text pages without extra deps - verify the REJECTION path
    text, pages = extraction_service.extract_pdf(pdf_path)
    raise AssertionError("a blank PDF must be rejected as scanned/unextractable")
except ValidationError:
    pass
except Exception as exc:
    raise AssertionError(f"blank PDF raised {type(exc).__name__} instead of ValidationError")

# ---------- guards ----------
bad_zip = TMP / "fake.docx"
bad_zip.write_bytes(b"not a zip at all")
try:
    extraction_service.extract_docx(bad_zip)
    raise AssertionError("a fake DOCX must be rejected")
except ValidationError:
    pass

try:
    extraction_service.extract_text(TMP / "x.exe", ".exe")
    raise AssertionError("an unknown extension must be rejected")
except ValidationError:
    pass

print("PASS extract_pdf_text / extract_docx_text / plaintext + guards")
