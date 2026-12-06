# tests/test_F13_extraction_edges.py
# CORE_FEATURE: F13
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: extraction edges answer ValidationError or clean text - encrypted PDFs, tables, BOM, cp1256, random bytes, declared-size zip bombs
"""C29 (G5, G6, G7, D2) SST proof on SCRATCH: an owner-password PDF answers a clean
ValidationError naming the password (the old code 500'd on upload from a
FileNotDecryptedError raised OUTSIDE the try); an EMPTY-password encrypted PDF
unlocks and extracts; DOCX table text joins the stream in DOCUMENT order (the old
code read document.paragraphs only - PROBE-proven lost cells); a .md BOM disappears;
an Arabic cp1256 .txt decodes to readable Arabic (the old code produced replacement
chars silently); a utf-8 Arabic file stays byte-faithful; random bytes with a
.pdf/.docx extension answer ValidationError ONLY (never another exception type); and
a VALID zip whose DECLARED uncompressed size exceeds ZIP_BOMB_MAX_UNCOMPRESSED is
rejected by the guard BEFORE any library reads it (written streaming in 1 MB blocks -
no big block ever in memory). PROBE-labeled runs only: the official result is the
owner's Test.py run."""
import io
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/extract_edges.db"

from core.errors import ValidationError  # noqa: E402
from services import extraction_service  # noqa: E402

TMP = Path(tempfile.mkdtemp())


def expect_validation(callable_, *needles: str, label: str = "") -> None:
    """The call must raise ValidationError (and ONLY that), carrying the needles."""
    try:
        callable_()
    except ValidationError as error:
        message = str(error)
        for needle in needles:
            assert needle in message, f"{label}: the message must name {needle!r}: {message!r}"
        return
    raise AssertionError(f"{label}: a hostile input must raise ValidationError")


# ---------- (1) an owner-password PDF -> clean ValidationError naming the password (G5)
from pypdf import PdfReader, PdfWriter  # noqa: E402

locked = PdfWriter()
locked.add_blank_page(width=72, height=72)
locked.encrypt(user_password="secret123")
locked_path = TMP / "locked.pdf"
with open(locked_path, "wb") as handle:
    locked.write(handle)
expect_validation(lambda: extraction_service.extract_pdf(locked_path),
                  "password", label="owner-password PDF")
print("PASS extraction_edges_locked_pdf_names_password")

# ---------- (2) an EMPTY-password encrypted PDF unlocks and extracts (G5)
empty_locked = PdfWriter()
empty_locked.add_blank_page(width=72, height=72)
empty_locked.encrypt(user_password="")
empty_path = TMP / "empty_lock.pdf"
with open(empty_path, "wb") as handle:
    empty_locked.write(handle)
# a blank page yields no text -> the documented 'no extractable text' answer, NOT a crash
expect_validation(lambda: extraction_service.extract_pdf(empty_path),
                  "no extractable text", label="empty-password PDF")
print("PASS extraction_edges_empty_password_pdf_unlocks")

# ---------- (3) DOCX table text joins the stream in document order (G6 / D2-أ)
from docx import Document as DocxBuilder  # noqa: E402

docx_path = TMP / "with_table.docx"
builder = DocxBuilder()
builder.add_heading("Table Section", level=1)
builder.add_paragraph("Intro line before the table.")
table = builder.add_table(rows=2, cols=2)
table.cell(0, 0).text = "Header A"
table.cell(0, 1).text = "Header B"
table.cell(1, 0).text = "خلية عربية"
table.cell(1, 1).text = "Tail cell"
builder.add_paragraph("Outro line after the table.")
builder.save(str(docx_path))
text, pages = extraction_service.extract_docx(docx_path)
assert "Header A" in text and "خلية عربية" in text and "Tail cell" in text, \
    f"G6: the table cells must reach the text: {text!r}"
assert text.index("Intro line") < text.index("Header A") < text.index("Outro line"), \
    f"D2-أ: the table must sit at its DOCUMENT position: {text!r}"
row_line = [line for line in text.splitlines() if "Header A" in line][0]
assert "\t" in row_line and "Header B" in row_line, \
    f"D2-أ: a row is one line with tab-joined cells: {row_line!r}"
print("PASS extraction_edges_docx_table_in_document_order")

# ---------- (4) a .md BOM disappears (G7a / D2-ب)
md_path = TMP / "bom.md"
md_path.write_bytes("\ufeff# العنوان الأول\n\nنص عربي بعد العنوان.".encode("utf-8"))
text, _ = extraction_service.extract_plaintext(md_path)
assert "\ufeff" not in text, f"G7a: the BOM must be stripped: {text[:20]!r}"
assert text.startswith("# العنوان الأول"), f"G7a: the heading must start clean: {text[:30]!r}"
print("PASS extraction_edges_md_bom_stripped")

# ---------- (5) an Arabic cp1256 .txt decodes readable (G7b / D2-ب)
cp_path = TMP / "cp1256.txt"
cp_path.write_bytes("مرحبا بالعالم".encode("cp1256"))
text, _ = extraction_service.extract_plaintext(cp_path)
assert "مرحبا" in text, f"G7b: cp1256 Arabic must decode, got {text!r}"
print("PASS extraction_edges_cp1256_arabic_readable")

# ---------- (6) a utf-8 Arabic file stays byte-faithful (D2-ب)
utf_path = TMP / "utf8.txt"
utf_path.write_bytes("نص عربي مقروء".encode("utf-8"))
text, _ = extraction_service.extract_plaintext(utf_path)
assert text == "نص عربي مقروء", f"D2-ب: utf-8 must stay identical, got {text!r}"
print("PASS extraction_edges_utf8_arabic_unchanged")

# ---------- (7) random bytes with a .pdf/.docx extension -> ValidationError ONLY
junk = TMP / "junk.pdf"
junk.write_bytes(os.urandom(4096))
expect_validation(lambda: extraction_service.extract_pdf(junk), label="random .pdf")
junk_docx = TMP / "junk.docx"
junk_docx.write_bytes(os.urandom(4096))
expect_validation(lambda: extraction_service.extract_docx(junk_docx), label="random .docx")
print("PASS extraction_edges_random_bytes_validation_only")

# ---------- (8) a VALID zip whose DECLARED size exceeds the guard - written streaming
# (1 MB blocks; the 201 MB are DECLARED in the central directory, never held in RAM)
extraction_service.ZIP_BOMB_MAX_UNCOMPRESSED = 50 * 1024 * 1024   # real guard is 4 GB; lowered so the fixture stays small
bomb = TMP / "declared_bomb.docx"
with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
    info = zipfile.ZipInfo("word/document.xml")
    info.compress_type = zipfile.ZIP_DEFLATED   # ZipInfo carries its own compress_type
    with archive.open(info, "w") as stream:
        block = b"A" * (1024 * 1024)
        for _ in range((extraction_service.ZIP_BOMB_MAX_UNCOMPRESSED // (1024 * 1024)) + 1):
            stream.write(block)
declared = sum(info.file_size for info in zipfile.ZipFile(bomb).infolist())
assert declared > extraction_service.ZIP_BOMB_MAX_UNCOMPRESSED, \
    f"the fixture must DECLARE more than the guard: {declared}"
assert bomb.stat().st_size < 20 * 1024 * 1024, "the streaming write must stay small on disk"
expect_validation(lambda: extraction_service.extract_docx(bomb),
                  "unreasonably large", label="declared-size zip bomb")
print("PASS extraction_edges_declared_zip_bomb_rejected_by_guard")

print("PASS extraction_edges_clean_errors")
