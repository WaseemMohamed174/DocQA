# tests/test_F13_extraction_types.py
# CORE_FEATURE: F13
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: extra text types (html, odt, rst, markdown, text) extract, and no page/char limit applies
"""New siblings of pdf/docx/txt/md extract to clean text; ALLOWED_EXTENSIONS lists them;
the upload cap is 500 MB; a text far past the old 2M-char clamp comes back whole."""
import os
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))
os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/types.db"

from services import extraction_service as ex  # noqa: E402
from shared.constants import ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES  # noqa: E402

TMP = Path(tempfile.mkdtemp())
assert MAX_UPLOAD_BYTES == 500 * 1024 * 1024
for ext in (".pdf", ".docx", ".txt", ".md", ".markdown", ".text", ".rst", ".html", ".htm", ".odt"):
    assert ext in ALLOWED_EXTENSIONS, ext

html = TMP / "a.html"
html.write_text("<html><style>x{}</style><body><h1>Title</h1><p>Hello <b>world</b></p>"
                "<script>bad()</script><p>مرحبا</p></body></html>", encoding="utf-8")
text, _ = ex.extract_text(html, ".html")
assert "Title" in text and "Hello world" in text and "مرحبا" in text and "bad()" not in text, text

odt = TMP / "a.odt"
content = ('<?xml version="1.0"?><office:document-content '
           'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
           'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text>'
           '<text:h>Heading</text:h><text:p>Body <text:span>span</text:span></text:p>'
           '</office:text></office:body></office:document-content>')
with zipfile.ZipFile(odt, "w") as z:
    z.writestr("content.xml", content)
text, _ = ex.extract_text(odt, ".odt")
assert "# Heading" in text and "Body span" in text, text

for name, ext in (("a.rst", ".rst"), ("a.markdown", ".markdown"), ("a.text", ".text")):
    f = TMP / name
    f.write_text("content line", encoding="utf-8")
    assert ex.extract_text(f, ext)[0] == "content line"

big = TMP / "big.txt"
big.write_text("x" * 3_000_000, encoding="utf-8")
assert len(ex.extract_text(big, ".txt")[0]) == 3_000_000, "text must not be clamped"
print("PASS extraction_types_and_no_limits")
