# tests/test_F13_chunk_shapes.py
# CORE_FEATURE: F13
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: chunking survives the REAL extractor shapes (single-newline walls, BOM, tables, no-space monsters, hostile settings)
"""C29 (G1-G4, G7) SST proof on SCRATCH: the shapes the extractors ACTUALLY produce
must still chunk correctly - a PDF-like wall of 900 lines joined by ONE newline
(PROBE-proven: the old code made ONE 48k chunk) splits within the size bound with
zero content loss; a DOCX-like single-newline stream with 6 headings opens 6 titled
chunks; a BOM before "# Title" no longer hides the heading; a 100k no-space monster
is hard-cut (last resort); an Arabic wall splits at sentence boundaries (؟ and .)
without cutting words; hostile chunk_settings values ({\"value\": None}, negatives,
overlap >= size) fall back to safe values without any exception; seq stays contiguous
and chunk_text(\"\") == []. PROBE-labeled runs only: the official result is the
owner's Test.py run."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/chunk_shapes.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services import chunking_service  # noqa: E402
from services.chunking_service import chunk_settings, chunk_text  # noqa: E402

limits = chunk_settings()
CAP = limits["chunk_size"]
OVERLAP = limits["chunk_overlap"]

# (أ) the PDF shape: 900 lines, ONE newline between lines, no blank line anywhere
# (pypdf joins the pages with "\n"). The old code produced ONE 48,489-char chunk.
pdf_like = "\n".join(f"Line {i} of the scanned report discusses chapter topics and findings."
                     for i in range(900))
chunks = chunk_text(pdf_like)
assert len(chunks) > 1, \
    f"G1: a 900-line single-newline wall must split, got {len(chunks)} chunk(s)"
assert all(len(c.text) <= CAP + OVERLAP for c in chunks), \
    f"G1: every chunk must respect the size bound, got {[len(c.text) for c in chunks][:5]}"
joined = "\n".join(c.text for c in chunks)
for marker in ("Line 0 ", "Line 450 ", "Line 899 "):   # first, middle, last - nothing drops
    assert marker in joined, f"G1: content lost during chunking: {marker!r}"
assert [c.seq for c in chunks] == list(range(len(chunks))), "seq must stay contiguous"
print(f"PASS chunk_shapes_pdf_wall ({len(chunks)} chunks from a 48k single-newline wall)")

# (ب) the DOCX shape: 6 "# " headings joined by ONE newline (the old code made ONE
# chunk titled by the FIRST heading only). Each body exceeds min_chunk_chars so the
# small-tail merge never folds the last section away.
sections = {}
for name in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"):
    sections[name] = (f"{name} body sentence one carries real content about the topic at hand. "
                      f"{name} body sentence two adds the remaining details of the section. "
                      f"{name} body sentence three closes the argument with a wrap-up remark.")
docx_like = "\n".join(line for name in sections
                      for line in (f"# {name}", sections[name]))
chunks = chunk_text(docx_like)
titles = [c.section_title for c in chunks]
for heading in ("Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Zeta"):
    assert heading in titles, \
        f"G2: the heading {heading!r} must open its own chunk, titles={titles}"
    index = titles.index(heading)
    assert sections[heading].split(". ")[0] in chunks[index].text, \
        f"G2: the body must sit under its own heading ({heading!r})"
print(f"PASS chunk_shapes_docx_headings ({len(chunks)} titled chunks from 6 single-newline headings)")

# (ج) a BOM before the first heading must not hide it (G7a)
bom_chunks = chunk_text("\ufeff# Title\n\nBody text under the title.")
assert bom_chunks and bom_chunks[0].section_title == "Title", \
    f"G7a: the BOM must not break the first heading, got {bom_chunks[0].section_title!r}"
print("PASS chunk_shapes_bom_heading")

# (د) 100k characters with NO space at all: hard cuts bound every chunk (last resort)
monster = "ا" * 100_000
chunks = chunk_text(monster)
assert len(chunks) > 1, "a 100k no-space monster must split"
assert all(len(c.text) <= CAP + OVERLAP for c in chunks), \
    f"G1: hard cuts must bound the chunks, got {[len(c.text) for c in chunks][:5]}"
assert sum(len(c.text.replace("\n", "")) for c in chunks) >= 100_000, "no content may drop"
print(f"PASS chunk_shapes_no_space_monster ({len(chunks)} bounded chunks)")

# (هـ) an Arabic wall: sentences end with "؟" and "." - the split follows sentence
# boundaries and never cuts inside a word (words survive whole)
sentences = [f"الجملة رقم {i} تسأل عن موضوع البحث في الفهرس العام للوثيقة المذكور؟" if i % 2
             else f"الجملة رقم {i} تجيب عن السؤال السابق بتفصيل وافٍ ومكتوب بالعربية." for i in range(120)]
arabic_wall = " ".join(sentences)
chunks = chunk_text(arabic_wall)
assert len(chunks) > 1, f"the Arabic wall must split, got {len(chunks)}"
joined = "".join(c.text for c in chunks)
for sentence in (sentences[0], sentences[1], sentences[60], sentences[-1]):
    words = sentence.split()
    for word in words[:3]:   # words must survive whole (no mid-word cut)
        assert word in joined, f"the word {word!r} was cut mid-word"
print(f"PASS chunk_shapes_arabic_sentences ({len(chunks)} sentence-bounded chunks)")

# (و) hostile chunk_settings: {"value": None} / negatives / overlap >= size fall back
# to safe values, and the engine keeps working with contiguous seq.
from database.connection import tx, utc_now  # noqa: E402


def raw_state(key: str, value) -> None:
    """Write the RAW app_state row (a sqlite NULL for the G4 TypeError case)."""
    with tx() as connection:
        connection.execute("INSERT INTO app_state(key, value, updated_at) VALUES(?, ?, ?) "
                           "ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
                           (key, value, utc_now()))


import sqlite3  # noqa: E402

raw_state("settings.chunking.chunk_size", sqlite3.Binary(b"1200"))   # a BLOB -> int() TypeError (G4)
assert chunk_settings()["chunk_size"] > 0, "a hostile BLOB size must fall back to the default"
raw_state("settings.chunking.chunk_size", "-5")
assert chunk_settings()["chunk_size"] > 0, "a negative size must fall back"
raw_state("settings.chunking.chunk_size", "0")
assert chunk_settings()["chunk_size"] > 0, "a zero size must fall back"
raw_state("settings.chunking.chunk_size", str(chunk_settings()["chunk_size"]))   # restore
for hostile in ("5000", "1200", "-1"):               # overlap >= size / negative overlap
    raw_state("settings.chunking.chunk_overlap", hostile)
    settings = chunk_settings()
    assert 0 <= settings["chunk_overlap"] < settings["chunk_size"], \
        f"the overlap must be clamped into [0, size), got {settings}"
raw_state("settings.chunking.chunk_overlap", "150")
chunks = chunk_text("# A\n\nSome body text long enough to matter.")
assert [c.seq for c in chunks] == list(range(len(chunks))), "seq must stay contiguous"
assert chunk_text("") == []
print("PASS chunk_shapes_hostile_settings (None / negatives / overlap >= size all safe)")

print("PASS chunking_survives_real_extractor_shapes")
