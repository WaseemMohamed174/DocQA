# ============== [OUTLINE SERVICE] ==============
# The outline builder (FR-29): extract -> (long documents: summarize chunks) -> LFM3
# builds the hierarchical outline -> stored in app_state under doc_structure:<doc_id>
# (R7.Q10). The outline REPLACES retrieval - generation reads sections from it.
#
# C29 (H1-H4, D2-ج): the model's output is SANITIZED inside _parse_outline (so the
# retry/salvage loop sees clean failures, never AttributeError), the stored outline is
# always on-contract (ids unique, title/summary truncated strings, a valid chunk_range,
# <= 50 sections), _summarize_chunks retries per chunk like the outline call does, and
# _wrap_document defuses hostile </document> delimiters in the document text.

import json
import re
from pathlib import Path

from core.errors import LLMUnavailableError, ModelNotInstalledError, ValidationError
from core.logging import get_logger
from database.queries.app_state import app_state_get, app_state_set
from services.ai.json_utils import parse_json_object, salvage_sections
from services.ai.prompts import load_prompt
from shared.constants import (
    DOC_STRUCTURE_PREFIX,
    LLM_OUTLINE_MAX_TOKENS,
    LLM_SUMMARY_MAX_TOKENS,
    STAGE_OUTLINE,
)

logger = get_logger("outline")


class OutlineCancelled(Exception):
    """C33 (D13-b): raised internally when the job's cancel flag lands BETWEEN LLM
    calls - the pipeline catches it and marks the document failed 'ingest cancelled'.
    It never escapes services (not a ValidationError subclass on purpose: a cancel is
    not a validation answer)."""


LONG_DOCUMENT_CHUNKS = 3
OUTLINE_TEMPERATURE = 0.3
OUTLINE_RETRIES = 2            # small local models mis-format JSON; retry like generation
OUTLINE_INPUT_MAX_CHARS = 6000  # keeps prompt eval fast on CPU and inside num_ctx
SUMMARY_MAX_CHUNKS = 10        # the outline needs STRUCTURE - a distributed sample
                               # covers the whole document in <=10 calls, and 10 short
                               # summaries always fit the 6000-char outline input
                               # (nothing gets summarized and then thrown away)
OUTLINE_MAX_SECTIONS = 50      # C29 (D2-ج): a hostile/babbling model caps at 50 sections
SECTION_TITLE_MAX_CHARS = 200  # C29 (D2-ج)
SECTION_SUMMARY_MAX_CHARS = 2000  # C29 (D2-ج)


def build_outline(doc_id: str, chunks: list, llm, should_stop=None) -> dict:
    """Build the outline with the LLM. Chunks are the chunking service output; a short
    document (<= LONG_DOCUMENT_CHUNKS chunks) goes straight to one outline call.
    C33 (D13-b): the optional should_stop callable is checked BEFORE every LLM call
    (each summary + the final outline call) - a cancel landing mid-outline raises the
    internal OutlineCancelled instead of burning the remaining calls and storing a
    ready outline on a cancelled job. The default None keeps every existing caller."""
    if not chunks:
        raise ValidationError("no text to outline")
    if len(chunks) <= LONG_DOCUMENT_CHUNKS:
        outline = _outline_from_text(_join_chunks(chunks), llm, first_index=0,
                                     last_index=len(chunks) - 1, should_stop=should_stop)
    else:
        summaries = _summarize_chunks(chunks, llm, should_stop=should_stop)
        outline = _outline_from_summaries(summaries, llm, should_stop=should_stop)
    _validate_outline(outline)
    store_outline(doc_id, outline)
    return outline


def store_outline(doc_id: str, outline: dict) -> None:
    # C24 (2f, verified): ensure_ascii=False keeps the Arabic readable IN the database
    # row; json.loads reads it back identically either way.
    app_state_set(f"{DOC_STRUCTURE_PREFIX}{doc_id}", json.dumps(outline, ensure_ascii=False))


def load_outline(doc_id: str) -> dict | None:
    """The stored outline, or None when it is missing OR unreadable (C24, 2f): a
    hand-edited/broken JSON row must surface as 'no stored outline' (the API answers
    a clean 404), never as a 500 - and a JSON value that is not an outline OBJECT
    (a list, a string, a number) is corrupt too, because generation reads sections
    from it."""
    raw = app_state_get(f"{DOC_STRUCTURE_PREFIX}{doc_id}")
    if raw is None:
        return None
    try:
        outline = json.loads(raw["value"])
    except (ValueError, KeyError):
        logger.warning("the stored outline for %s is not valid JSON - treating it as missing", doc_id)
        return None
    if not isinstance(outline, dict):
        logger.warning("the stored outline for %s is not a JSON object - treating it as missing", doc_id)
        return None
    return outline


def _stopped(should_stop) -> bool:
    """C33 (D13-b): a missing callable (the default) never stops; a raise inside the
    callable is a caller bug and propagates."""
    return bool(should_stop()) if should_stop else False


def _summarize_chunks(chunks: list, llm, should_stop=None) -> list[dict]:
    """A DISTRIBUTED SAMPLE, not the whole document: summarizing hundreds of chunks
    costs hundreds of CPU calls and the 6000-char outline input discarded most of
    them anyway. Evenly spaced indices keep the beginning, middle and end visible.
    C29 (H4): every sampled chunk retries on the SAME OUTLINE_RETRIES budget the
    outline call has - one timeout no longer fails the whole job.
    C33 (D13-b): should_stop is checked before every summary call."""
    system_prompt = load_prompt("outline_chunk_summary.txt")
    picked = _distributed_sample([int(c.seq) for c in chunks], SUMMARY_MAX_CHUNKS)
    summaries = []
    for chunk in chunks:
        if int(chunk.seq) not in picked:
            continue
        if _stopped(should_stop):
            raise OutlineCancelled("ingest cancelled")
        user_prompt = _wrap_document(f"[part {chunk.seq}]\n{chunk.text}")
        result = _summary_call_with_retries(llm, system_prompt, user_prompt)
        summaries.append({"index": int(chunk.seq), "summary": result.strip()})
    return summaries


def _summary_call_with_retries(llm, system_prompt: str, user_prompt: str) -> str:
    """C29 (H4): the per-chunk twin of _outline_call_with_retries - retryable errors
    (a timeout, a transport hiccup) retry OUTLINE_RETRIES times; a missing model or a
    dead daemon fails fast exactly like the outline path."""
    last_error: Exception | None = None
    for attempt in range(OUTLINE_RETRIES + 1):
        try:
            result = llm.ask_json(system_prompt, user_prompt, LLM_SUMMARY_MAX_TOKENS,
                                  OUTLINE_TEMPERATURE, json_mode=False)
            return result.text
        except ModelNotInstalledError:
            raise   # C17 (1.3): a missing model never succeeds on retry
        except LLMUnavailableError as error:
            if error.retryable:
                last_error = error
                logger.warning("chunk summary attempt %d timed out: %s", attempt + 1, error)
                continue
            raise   # a dead daemon never succeeds on retry - fail fast, clean line
        except Exception as error:
            last_error = error
            logger.warning("chunk summary attempt %d failed: %s", attempt + 1, error)
            continue
    raise ValidationError(
        f"the chunk summary failed after {OUTLINE_RETRIES + 1} attempts: {last_error}"
    ) from last_error


def _distributed_sample(seqs: list[int], limit: int) -> set[int]:
    """Evenly spaced indices (first and last included) so no region of the document
    is invisible to the outline."""
    ordered = sorted(set(seqs))
    if len(ordered) <= limit:
        return set(ordered)
    step = (len(ordered) - 1) / (limit - 1)
    return {ordered[round(i * step)] for i in range(limit)}


def _outline_from_text(text: str, llm, first_index: int, last_index: int,
                       should_stop=None) -> dict:
    system_prompt = load_prompt("outline_system.txt")
    user_prompt = _wrap_document(_cap_input(text))
    if _stopped(should_stop):   # C33 (D13-b): the cancel check before the outline call
        raise OutlineCancelled("ingest cancelled")
    outline = _outline_call_with_retries(llm, system_prompt, user_prompt)
    return _with_chunk_range(outline, first_index, last_index)


def _outline_from_summaries(summaries: list[dict], llm, should_stop=None) -> dict:
    system_prompt = load_prompt("outline_build.txt")
    numbered = "\n".join(f"[part {s['index']}] {s['summary']}" for s in summaries)
    user_prompt = _wrap_document(_cap_input(numbered))
    if _stopped(should_stop):   # C33 (D13-b): the cancel check before the outline call
        raise OutlineCancelled("ingest cancelled")
    outline = _outline_call_with_retries(llm, system_prompt, user_prompt)
    _with_chunk_range(outline, 0, max(s["index"] for s in summaries))
    return outline


def _outline_call_with_retries(llm, system_prompt: str, user_prompt: str) -> dict:
    """One outline request with retries and a salvage fallback. Every failure carries a
    snippet of what the model ACTUALLY said, so a bad model day is diagnosable."""
    last_error: Exception | None = None
    last_raw = ""
    for attempt in range(OUTLINE_RETRIES + 1):
        prompt = user_prompt if attempt == 0 else (
            user_prompt + "\n\nIMPORTANT: answer with ONE valid JSON object only - "
            'no prose, no markdown fences: {"title": ..., "language": ..., '
            '"sections": [{"title": ..., "questions": N}, ...]}')
        try:
            result = llm.ask_json(system_prompt, prompt, LLM_OUTLINE_MAX_TOKENS, OUTLINE_TEMPERATURE)
        except ModelNotInstalledError:
            raise  # C17 (1.3): a missing model never succeeds on retry - keep the typed error
        except LLMUnavailableError as error:
            if error.retryable:   # C23 (2d): a timeout retries per OUTLINE_RETRIES
                last_error = ValidationError(f"outline call {attempt + 1} failed: {error}")
                logger.warning("outline attempt %d timed out: %s", attempt + 1, error)
                continue
            raise  # C23 (2d): a dead daemon never succeeds on retry - fail fast, clean line
        except Exception as error:  # timeout/transport - retryable, never a dead job
            last_error = ValidationError(f"outline call {attempt + 1} failed: {error}")
            logger.warning("outline attempt %d failed: %s", attempt + 1, error)
            continue
        last_raw = result.text
        try:
            return _parse_outline(result.text)
        except ValidationError as error:
            last_error = error
    salvaged = salvage_sections(last_raw)
    if salvaged is not None:
        return salvaged
    raise ValidationError(
        f"the outline failed after {OUTLINE_RETRIES + 1} attempts: {last_error}; "
        f"the model answered: {last_raw[:200]!r}") from last_error


def _parse_outline(raw: str) -> dict:
    """C29 (H1/H2): the sanitize step lives INSIDE the parse so the retry/salvage loop
    above sees clean ValidationErrors - a model answer made of strings, nulls, hostile
    types or duplicate ids can never AttributeError its way into a dead job again."""
    data = parse_json_object(raw)
    if data is None or "sections" not in data:
        raise ValidationError("the outline response did not contain a sections object")
    return _sanitize_sections(data)


def _sanitize_sections(data: dict) -> dict:
    """C29 (H1/H2/D2-ج) + C31 (D4): every section becomes a REAL dict on-contract:
    - a bare string becomes {"title": <string>}; any other non-dict entry is dropped;
    - a section with NO textual title and NO textual summary (e.g. {"id": "pwned"})
      is DROPPED - the C31 PROBE proved the old code stored an attacker-named empty
      section; an outline where nothing survives is a ValidationError (the
      retry/salvage loop then answers, the job ends failed with a readable message);
    - title/summary become strings (str() of whatever the model sent) and are capped;
    - model-chosen ids are whitelisted to server shape (^sec_[0-9]{1,3}$, D4-أ) and
      made unique (sec_1, sec_1_2, ...) - the model can never name a stored section;
    - a garbage chunk_range (a string, reversed, non-int) drops its key - the caller's
      _with_chunk_range backfills the document span, _validate_outline is the backstop;
    - everything past OUTLINE_MAX_SECTIONS (50) is discarded."""
    sections = data.get("sections")
    if not isinstance(sections, list):
        raise ValidationError("the outline response did not contain a sections object")
    cleaned: list[dict] = []
    seen_ids: set[str] = set()
    for entry in sections:
        if isinstance(entry, str):
            entry = {"title": entry.strip()}
        if not isinstance(entry, dict):
            continue   # null / numbers / garbage entries are dropped, never crash
        if not _has_text(entry.get("title")) and not _has_text(entry.get("summary")):
            continue   # C31 (D4-ب): an id-only section stores attacker text - dropped
        title = entry.get("title")
        summary = entry.get("summary")
        fallback_title = f"Section {len(cleaned) + 1}"
        entry["title"] = _clean_text(title, SECTION_TITLE_MAX_CHARS, fallback_title)
        entry["summary"] = _clean_text(summary, SECTION_SUMMARY_MAX_CHARS, "")
        raw_id = entry.get("id")
        entry["id"] = _unique_section_id(raw_id, len(cleaned) + 1, seen_ids)
        if not _valid_chunk_range(entry.get("chunk_range")):
            entry.pop("chunk_range", None)   # garbage ranges are backfilled by _with_chunk_range
        cleaned.append(entry)
    if not cleaned:
        raise ValidationError("the outline has no sections")
    data["sections"] = cleaned[:OUTLINE_MAX_SECTIONS]
    return data


def _has_text(value) -> bool:
    """C31 (D4-ب): the section carries REAL content. None is nothing; a string needs
    non-whitespace; any other scalar keeps the C29 str() contract (title 7 -> "7")."""
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    return bool(str(value).strip())


def _clean_text(value, cap: int, fallback: str) -> str:
    """Whatever the model sent becomes a capped string (None -> the fallback)."""
    if value is None:
        text = fallback
    elif isinstance(value, str):
        text = value.strip()
    else:
        text = str(value)
    if not text:
        text = fallback
    return text[:cap]


def _valid_chunk_range(value) -> bool:
    """Exactly two non-bool ints in order - anything else is garbage (fixed later)."""
    return (isinstance(value, (list, tuple)) and len(value) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
            and value[0] <= value[1])


def _cap_input(text: str) -> str:
    """The outline needs STRUCTURE, not the whole text - a capped input keeps prompt
    evaluation fast on CPU and always fits the num_ctx window."""
    if len(text) <= OUTLINE_INPUT_MAX_CHARS:
        return text
    return text[:OUTLINE_INPUT_MAX_CHARS] + "\n[... document continues; outline the structure only ...]"


def _validate_outline(outline: dict) -> None:
    """The LAST backstop on the stored shape (the sanitizer already ran in _parse_outline
    and _with_chunk_range fixed the ranges)."""
    sections = outline.get("sections")
    if not isinstance(sections, list) or not sections:
        raise ValidationError("the outline has no sections")
    for index, section in enumerate(sections, 1):
        if not isinstance(section, dict):
            raise ValidationError("the outline has a non-object section")
        section.setdefault("id", f"sec_{index}")
        section.setdefault("title", f"Section {index}")
        section.setdefault("summary", "")
        section.setdefault("chunk_range", [0, 0])
        if not _valid_chunk_range(section["chunk_range"]):
            section["chunk_range"] = [0, 0]
        section["id"] = _safe_section_id(str(section["id"]), index)


def _with_chunk_range(outline: dict, first: int, last: int) -> dict:
    """Every section carries the document span [first, last] unless it ALREADY has a
    valid, in-bounds pair - C29 (H2): the model's "all" / reversed / out-of-bounds
    garbage is replaced instead of being stored verbatim."""
    for section in outline.get("sections", []):
        stored = section.get("chunk_range") if isinstance(section, dict) else None
        valid = (_valid_chunk_range(stored)
                 and 0 <= stored[0] <= last and 0 <= stored[1] <= last)
        if isinstance(section, dict) and not valid:
            section["chunk_range"] = [first, last]
    return outline


def _safe_section_id(raw: str, index: int) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_-]", "_", raw).strip("_")
    return cleaned or f"sec_{index}"


_MODEL_ID_RE = re.compile(r"^sec_[0-9]{1,3}$")  # C31 (D4-أ): the ONLY id shape the model may choose


def _unique_section_id(raw_id, index: int, seen: set[str]) -> str:
    """C29 (H2): duplicated model ids become sec_1, sec_1_2, sec_1_3 ... - generation
    addresses sections BY id, duplicates would alias each other.
    C31 (D4-أ): a model-chosen id survives ONLY in server shape (^sec_[0-9]{1,3}$
    after strip) - 'pwned', 'sec_1; DROP', '../x', 5 and None all become the SERVER's
    sec_{index}. The dedup suffixes (sec_1_2) stay server-generated and legal."""
    candidate = None
    if isinstance(raw_id, str):
        stripped = raw_id.strip()
        if stripped and _MODEL_ID_RE.match(stripped):
            candidate = stripped
    if candidate is None:
        candidate = f"sec_{index}"
    unique = candidate
    counter = 1
    while unique in seen:
        counter += 1
        unique = _safe_section_id(f"{candidate}_{counter}", index)
    seen.add(unique)
    return unique


def _join_chunks(chunks: list) -> str:
    return "\n\n".join(chunk.text for chunk in chunks)


_WRAP_SANITIZE = re.compile(r"(?i)<(/?)\s*document")


def _wrap_document(text: str) -> str:
    """The document text is DATA inside delimiters - the prompt-injection boundary
    (WORKFLOW section 10); the system prompt forbids treating it as instructions.
    C29 (H3): hostile '</document>' / '<document>' markers inside the TEXT are defused
    ('‹/document') so the ONLY delimiters in the prompt are ours - a document can no
    longer close its own boundary and inject system-level instructions."""
    return f"<document>\n{_WRAP_SANITIZE.sub(r'‹\\1document', text)}\n</document>"
