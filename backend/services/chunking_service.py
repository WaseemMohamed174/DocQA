# ============== [CHUNKING SERVICE] ==============
# Semantic, structure-aware chunking (R7.Q9): paragraphs stay whole, headings open a
# new chunk and carry their title, and only the outline build of LONG documents uses
# the chunks (FR-29). Used ONLY for building the outline - there is no retrieval.
#
# C29 (G1/G2/G4/G7): the extractors' REAL shapes must survive chunking - a PDF-like
# wall of single-newline lines, a DOCX stream whose headings never get a blank line,
# a leading BOM, a no-space monster line, and hostile stored settings all stay safe.

import re
from dataclasses import dataclass, field

from database.queries.app_state import app_state_get
from shared.constants import SETTINGS_PREFIX


@dataclass
class Chunk:
    seq: int
    text: str
    section_title: str | None = None
    page: int | None = None
    meta: dict = field(default_factory=dict)


HEADING_PATTERN = re.compile(r"^#{1,6}\s+(.+)$", re.MULTILINE)
# a heading LINE anywhere in the stream: isolated with a blank line before AND after
# so a single-newline (pypdf / python-docx shaped) wall cannot glue it to its body
HEADING_LINE_ISOLATE = re.compile(r"(?m)^[ \t]*(#{1,6}\s+.*)$")
# sentence boundaries: a latin dot/question/exclamation or the Arabic ؟ followed by space
SENTENCE_SPLIT = re.compile(r"(?<=[.!؟?])\s+")


def chunk_settings() -> dict:
    def _int(key: str, fallback: int) -> int:
        raw = app_state_get(SETTINGS_PREFIX + key)
        if raw is None:
            return fallback
        try:
            return int(raw["value"])
        except (KeyError, ValueError, TypeError):   # C29 (G4): None/bytes raise TypeError too
            return fallback

    settings = {
        "chunk_size": _int("chunking.chunk_size", 1200),
        "chunk_overlap": _int("chunking.chunk_overlap", 150),
        "min_chunk_chars": _int("chunking.min_chunk_chars", 200),
    }
    # C29 (G4): hostile stored values never reach the engine - a non-positive size,
    # an overlap that eats the whole chunk, or a negative floor all fall back safe.
    if settings["chunk_size"] <= 0:
        settings["chunk_size"] = 1200
    if not 0 <= settings["chunk_overlap"] < settings["chunk_size"]:
        settings["chunk_overlap"] = min(150, settings["chunk_size"] - 1)
    if settings["min_chunk_chars"] <= 0:
        settings["min_chunk_chars"] = 200
    return settings


def chunk_text(text: str) -> list[Chunk]:
    """Split into structure-aware chunks: headings start new chunks; paragraphs stay
    whole; the target size and overlap come from the settings registry. C29: a
    paragraph longer than the size still splits (line boundaries, then sentence
    boundaries, then a hard cut) - a single-newline wall no longer becomes one chunk."""
    limits = chunk_settings()
    text = text.lstrip("\ufeff")   # C29 (G7a): a BOM must not hide the first heading
    text = HEADING_LINE_ISOLATE.sub(r"\n\n\1\n\n", text)   # C29 (G2): every heading line stands alone
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    chunks: list[Chunk] = []
    current_title: str | None = None
    buffer: list[str] = []
    buffer_len = 0

    def flush() -> None:
        nonlocal buffer, buffer_len
        if buffer:
            chunks.append(Chunk(
                seq=len(chunks),
                text="\n\n".join(buffer),
                section_title=current_title,
            ))
            buffer = []
            buffer_len = 0

    for paragraph in paragraphs:
        heading = HEADING_PATTERN.match(paragraph)
        if heading:
            flush()
            current_title = heading.group(1).strip()
        for piece in _split_long(paragraph, limits["chunk_size"]):   # C29 (G1): walls split
            # C29: the budget counts the JOIN separators too - buffer_len is the exact
            # "\n\n".join(buffer) length, so a chunk never exceeds chunk_size.
            if buffer and buffer_len + 2 + len(piece) > limits["chunk_size"]:
                overlap = buffer[-1][-limits["chunk_overlap"]:] if limits["chunk_overlap"] else ""
                flush()
                # the overlap only survives when it fits WITH the piece it precedes
                if overlap and len(overlap) + len(piece) <= limits["chunk_size"]:
                    buffer.append(overlap)
                    buffer_len = len(overlap)
            buffer.append(piece)
            buffer_len = len(piece) + (buffer_len + 2 if len(buffer) > 1 else 0)
    flush()

    if len(chunks) >= 2 and len(chunks[-1].text) < limits["min_chunk_chars"]:
        tail = chunks.pop()
        chunks[-1].text = f"{chunks[-1].text}\n\n{tail.text}"
    return chunks


def _split_long(paragraph: str, cap: int) -> list[str]:
    """C29 (G1): a paragraph longer than the cap splits at LINE boundaries first (the
    pypdf shape), each oversized line at SENTENCE boundaries (.!؟?), and a sentence
    that still exceeds the cap gets hard cuts - the last resort (G1 د)."""
    if len(paragraph) <= cap:
        return [paragraph]
    pieces: list[str] = []
    for line in paragraph.split("\n"):
        if len(line) <= cap:
            pieces.append(line)
            continue
        current = ""
        for sentence in SENTENCE_SPLIT.split(line):
            if len(sentence) > cap:
                if current:
                    pieces.append(current)
                    current = ""
                pieces.extend(sentence[i:i + cap] for i in range(0, len(sentence), cap))
                continue
            if current and len(current) + 1 + len(sentence) > cap:
                pieces.append(current)
                current = sentence
            else:
                current = f"{current} {sentence}".strip()
        if current:
            pieces.append(current)
    return [piece for piece in pieces if piece.strip()]
