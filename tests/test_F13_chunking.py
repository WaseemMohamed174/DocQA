# tests/test_F13_chunking.py
# CORE_FEATURE: F13
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 120
# CORE_TITLE: structure-aware chunking keeps headings with their content
"""chunking_preserves_sections: headings open new chunks carrying the title, paragraphs
stay whole, and the small-tail merge never drops content."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/chunking.db"

from database.init_db import initialize  # noqa: E402

initialize()

from services.chunking_service import chunk_text  # noqa: E402

TEXT = (
    "# Photosynthesis\n\n"
    "Photosynthesis converts light energy into chemical energy. "
    "Chloroplasts absorb light with chlorophyll pigments and turn it into glucose. "
    "The process runs inside the leaf cells of nearly every green plant on earth.\n\n"
    "# Cellular respiration\n\n"
    "Respiration releases the energy stored in glucose. "
    "Mitochondria carry out the reactions step by step through the day. "
    "ATP is the energy currency that every cell spends to do its work.\n\n"
    "# Genetics\n\n"
    "DNA encodes hereditary information for every living organism on the planet. "
    "Genes are read and translated into proteins that build and repair the body. "
    "The code is shared across almost all forms of life we know of today."
)

chunks = chunk_text(TEXT)
assert len(chunks) >= 3, f"three headings must produce >= 3 chunks, got {len(chunks)}"
titles = [c.section_title for c in chunks]
assert "Photosynthesis" in titles and "Cellular respiration" in titles and "Genetics" in titles, \
    f"headings must carry section titles, got {titles}"
assert chunks[0].seq == 0 and chunks[-1].seq == len(chunks) - 1, "seq must be contiguous"

# every word of the source survives the split (content never drops)
joined = " ".join(c.text for c in chunks)
for word in ("chlorophyll", "ATP", "hereditary"):
    assert word in joined, f"content lost during chunking: {word}"

# a long document with no headings still chunks by size, and never raises
long_text = "\n\n".join(f"Paragraph {i} with some filler content about biology topics." * 6
                        for i in range(60))
big_chunks = chunk_text(long_text)
assert len(big_chunks) > 1, "a long document must split into multiple chunks"
assert all(len(c.text) <= 4000 for c in big_chunks), "chunks must respect the size bound"

# an empty document yields no chunks (and no crash)
assert chunk_text("") == []
print(f"PASS chunking_preserves_sections ({len(chunks)} heading chunks, {len(big_chunks)} size chunks)")
