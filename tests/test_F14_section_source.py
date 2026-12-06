# tests/test_F14_section_source.py
# CORE_FEATURE: F14
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: generation reads the REAL chunk text (summary only as fallback) + a three-slice window covers the section tail
"""C30 (P2 + P3) SST proof with a SpyLLM: a section whose outline summary is a ONE-LINE
model sentence still generates from the section's REAL chunks (PROBE-proven gap: the old
_attach_section_text skipped any section carrying a summary, so every question was built
from 1-2 summary sentences); and a section longer than SECTION_TEXT_MAX_CHARS reaches the
prompt as a head + middle + tail three-slice joined with '[...]' (PROBE-proven gap: the
old code head-cut at 8000 then 4000 chars, so the section tail was never asked about).
No extra LLM calls: the slice is a string operation. PROBE-labeled runs only: the
official result is the owner's Test.py run."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/f14_source.db"

from database.init_db import initialize  # noqa: E402

initialize()

from database.queries import chunks as chunks_queries  # noqa: E402
from database.queries import documents as documents_queries  # noqa: E402
from services import pipeline  # noqa: E402
from services.ai import generation_service  # noqa: E402
from services.ai.clients import MockClient  # noqa: E402
from services.ai.generation_service import SECTION_TEXT_MAX_CHARS, section_text_of  # noqa: E402


class SpyLLM(MockClient):
    def __init__(self, scripted: str | None = None):
        super().__init__(scripted=scripted)
        self.calls: list[str] = []

    def ask_json(self, system_prompt, user_prompt, max_tokens, temperature, json_mode=True):
        self.calls.append(user_prompt)
        return super().ask_json(system_prompt, user_prompt, max_tokens, temperature, json_mode)


DOC = "f14-src"
documents_queries.documents_insert("f14-src.txt", ".txt", 10, "sha-f14-src", "/tmp/f14-src",
                                   "en", DOC)
chunks_queries.chunks_replace_for_document(DOC, [
    {"seq": i, "text": text, "section_title": "Photosynthesis", "page": 1}
    for i, text in enumerate([
        "MARKER-START chloroplasts sit inside the leaf cells.",
        "MARKER-MID-1 light hits the thylakoid membranes first.",
        "MARKER-MID-2 water molecules are split there.",
        "MARKER-MID-3 oxygen leaves as a by-product.",
        "MARKER-MID-4 sugars are built in the stroma.",
        "MARKER-END carbon dioxide enters through the stomata.",
    ])
])
ONE_LINE_SUMMARY = "Plants convert light energy into chemical energy."
section = {"id": "sec_1", "title": "Photosynthesis", "summary": ONE_LINE_SUMMARY,
           "chunk_range": [0, 5]}

# (P2) the real chunk text becomes the section source; the summary is only a fallback
pipeline._attach_section_text(DOC, [section])
source_text = section_text_of(section)
assert "MARKER-START" in source_text and "MARKER-END" in source_text, \
    "P2: _attach_section_text must materialize the chunk text, not keep the one-line summary"
spy = SpyLLM(scripted='{"questions": []}')
generation_service.set_request_type(section, "mcq")
generation_service.generate_section_questions(section, "mcq", 1, spy, 0.7, 256, 1, "en")
prompt = spy.calls[0]
assert "MARKER-START" in prompt, "P2: the prompt must carry the FIRST chunk sentence"
assert "MARKER-MID-3" in prompt, "P2: the prompt must carry a MIDDLE chunk sentence"
assert "MARKER-END" in prompt, "P2: the prompt must carry the LAST chunk sentence"
print("PASS generation_reads_real_chunk_text")

# (P2 fallback) a section on a chunkless document keeps its model summary
EMPTY_DOC = "f14-nochunks"
documents_queries.documents_insert("f14-nochunks.txt", ".txt", 10, "sha-f14-nc",
                                   "/tmp/f14-nc", "en", EMPTY_DOC)
summary_only = {"id": "sec_2", "title": "T", "summary": "SUMMARY-FALLBACK sentence.",
                "chunk_range": [0, 0]}
pipeline._attach_section_text(EMPTY_DOC, [summary_only])
assert section_text_of(summary_only) == "SUMMARY-FALLBACK sentence.", \
    "P2: the summary stays the fallback when no chunks cover the section"
print("PASS generation_summary_fallback_when_no_chunks")

# (P3) a > SECTION_TEXT_MAX_CHARS section reaches the prompt as head + [...] + tail
long_text = " ".join(f"SENT{i} padding words about biology." for i in range(1200))
long_section = {"id": "sec_3", "title": "Long", "summary": "", "text": long_text,
                "chunk_range": [0, 0]}
spy3 = SpyLLM(scripted='{"questions": []}')
generation_service.set_request_type(long_section, "mcq")
generation_service.generate_section_questions(long_section, "mcq", 1, spy3, 0.7, 256, 0, "en")
prompt3 = spy3.calls[0]
assert "SENT0" in prompt3, "P3: the prompt must carry the section HEAD"
assert "SENT1199" in prompt3, \
    "P3: the prompt must carry the section TAIL (the old code head-cut at 4000 chars)"
assert "[...]" in prompt3, "P3: the three-slice must be marked with [...]"
body = prompt3.split("<section>", 1)[1].split("</section>", 1)[0] if "</section>" in prompt3 \
    else prompt3
assert "SENT600" in prompt3, "P3: a MIDDLE sample stays visible in the window"
assert len(prompt3) < 6000, "P3: the window stays small on CPU (no whole-document prompt)"
print("PASS generation_three_slice_covers_tail")

# no extra calls: the slice is pure string work - ONE call per (section, type) here
assert len(spy3.calls) == 1, "P3: the slice must not add LLM calls"
print("PASS generation_uses_real_chunk_text")
