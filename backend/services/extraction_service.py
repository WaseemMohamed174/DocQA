# ============== [EXTRACTION SERVICE] ==============
# Text extraction for pdf / docx / txt / md (F13). Every engine piece here is
# SST-tested in tests/test_F13_extraction.py against a KNOWN input.
#
# C29 (G5/G6/G7): a password-protected PDF answers a clean ValidationError (the old
# code 500'd on upload from a FileNotDecryptedError raised OUTSIDE the try); DOCX
# table text joins the stream in DOCUMENT order (rows = tab-joined cells); a BOM is
# stripped and an Arabic cp1256 file decodes before the silent-replace last resort.

import zipfile
from pathlib import Path

from core.errors import ValidationError
from core.logging import get_logger

logger = get_logger("extract")

# No page cap and no silent text truncation: a document is read in full. The zip guard
# only stops a DOCX/ODT that declares an absurd uncompressed size (decompression bomb).
ZIP_BOMB_MAX_UNCOMPRESSED = 4 * 1024 * 1024 * 1024
PLAINTEXT_EXTENSIONS = (".txt", ".md", ".markdown", ".text", ".rst")
HTML_EXTENSIONS = (".html", ".htm")
# C29 (D2-ب): utf-8(-sig) first (the BOM strip is free), Arabic cp1256 second, and the
# documented errors="replace" ONLY as the last resort (a wrong decode beats a 500).
PLAINTEXT_ENCODINGS = ("utf-8-sig", "cp1256")


def extract_text(stored_path: Path | str, ext: str) -> tuple[str, int]:
    """Returns (text, pages). Raises ValidationError for malformed input."""
    stored_path = Path(stored_path)
    if ext == ".pdf":
        return extract_pdf(stored_path)
    if ext == ".docx":
        return extract_docx(stored_path)
    if ext in PLAINTEXT_EXTENSIONS:
        return extract_plaintext(stored_path)
    if ext in HTML_EXTENSIONS:
        return extract_html(stored_path)
    if ext == ".odt":
        return extract_odt(stored_path)
    raise ValidationError(f"unsupported extension: {ext}")


def extract_pdf(path: Path) -> tuple[str, int]:
    from pypdf import PdfReader
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            # C29 (G5): an empty owner password is common (editing-only protection) -
            # unlock silently; a REAL password is a clean validation answer, never a 500.
            unlocked = False
            try:
                unlocked = bool(reader.decrypt(""))
            except Exception:
                unlocked = False
            if not unlocked:
                raise ValidationError(
                    "the PDF is password-protected - remove the password first")
        pages = len(reader.pages)   # no page limit
        logger.info("the PDF has %d pages - extracting all of them", pages)
    except ValidationError:
        raise
    except Exception:
        raise ValidationError(
            "the PDF could not be read - the file looks damaged or incomplete")
    parts = []
    for page in reader.pages:
        try:
            parts.append(page.extract_text() or "")
        except Exception:
            parts.append("")
    text = "\n".join(parts).strip()
    if not text:
        raise ValidationError("no extractable text (the PDF may be a scanned file)")
    return _clamp(text), pages


def extract_docx(path: Path) -> tuple[str, int]:
    _guard_zip(path)
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    try:
        document = Document(str(path))
    except Exception:
        raise ValidationError(
            "the DOCX could not be read - the file looks damaged or incomplete")
    parts = []
    for child in document.element.body.iterchildren():
        # C29 (G6/D2-أ): walk the BODY in document order - paragraphs AND tables; the
        # old document.paragraphs walk silently dropped every table cell.
        if child.tag.endswith("}p"):
            paragraph = Paragraph(child, document)
            style = (paragraph.style.name or "").lower() if paragraph.style is not None else ""
            text = paragraph.text.strip()
            if not text:
                continue
            parts.append(f"# {text}" if style.startswith("heading") else text)
        elif child.tag.endswith("}tbl"):
            table = Table(child, document)
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if any(cells):
                    parts.append("\t".join(cells))   # one line per row, cells tab-joined
    text = "\n".join(parts).strip()
    if not text:
        raise ValidationError("the DOCX contains no readable paragraphs")
    return _clamp(text), 1


def extract_plaintext(path: Path) -> tuple[str, int]:
    try:
        raw = path.read_bytes()
    except OSError:
        raise ValidationError("the file could not be read from storage")
    text = None
    for encoding in PLAINTEXT_ENCODINGS:   # C29 (D2-ب): utf-8-sig, then cp1256
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")   # the documented last resort
    if not text.strip():
        raise ValidationError("the file is empty")
    return _clamp(text), 1


def _guard_zip(path: Path) -> None:
    """DOCX/ODT is a zip: bound the uncompressed size before any library reads it."""
    try:
        with zipfile.ZipFile(path) as archive:
            total = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile:
        raise ValidationError(
            "the DOCX container is invalid - it is not a valid .docx package")
    if total > ZIP_BOMB_MAX_UNCOMPRESSED:
        raise ValidationError("the DOCX decompresses to an unreasonably large size")


def _clamp(text: str) -> str:
    """Kept as the single exit point; it no longer truncates (no hidden size limit)."""
    return text


def extract_html(path: Path) -> tuple[str, int]:
    """HTML/HTM via the stdlib parser: visible text only (script/style dropped)."""
    from html.parser import HTMLParser

    class _Text(HTMLParser):
        BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6",
                 "section", "article", "table", "ul", "ol", "pre", "blockquote"}

        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []
            self._skip = 0

        def handle_starttag(self, tag, attrs):
            if tag in ("script", "style"):
                self._skip += 1
            elif tag in self.BLOCK:
                self.parts.append("\n")

        def handle_endtag(self, tag):
            if tag in ("script", "style") and self._skip:
                self._skip -= 1
            elif tag in self.BLOCK:
                self.parts.append("\n")

        def handle_data(self, data):
            if not self._skip:
                self.parts.append(data)

    raw_text, _ = extract_plaintext(path)
    parser = _Text()
    try:
        parser.feed(raw_text)
        parser.close()
    except Exception:
        raise ValidationError("the HTML could not be read - the file looks damaged")
    lines = [ln.strip() for ln in "".join(parser.parts).splitlines()]
    text = "\n".join(ln for ln in lines if ln).strip()
    if not text:
        raise ValidationError("the HTML contains no readable text")
    return _clamp(text), 1


def extract_odt(path: Path) -> tuple[str, int]:
    """ODT is a zip; the text lives in content.xml (paragraphs text:p, headings text:h)."""
    _guard_zip(path)
    import xml.etree.ElementTree as ET
    ns = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    try:
        with zipfile.ZipFile(path) as archive:
            root = ET.fromstring(archive.read("content.xml"))
    except (KeyError, ET.ParseError, zipfile.BadZipFile):
        raise ValidationError(
            "the ODT could not be read - the file looks damaged or incomplete")
    parts = []
    for node in root.iter():
        if node.tag in (f"{ns}p", f"{ns}h"):
            text = "".join(node.itertext()).strip()
            if text:
                parts.append(f"# {text}" if node.tag == f"{ns}h" else text)
    text = "\n".join(parts).strip()
    if not text:
        raise ValidationError("the ODT contains no readable paragraphs")
    return _clamp(text), 1
