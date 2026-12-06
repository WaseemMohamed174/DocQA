# ============== [GENERATION SERVICE] ==============
# Per-section question generation (FR-29): LFM3 generates questions per outline section,
# one type at a time; outputs are schema-validated before storage (WORKFLOW section 10 -
# prompt-injection defense), invalid JSON counts as skipped after the retries.
#
# C30 (D3, P2-P9): the section's REAL chunk text is the source (the outline summary is
# only the fallback), a long section reaches the prompt as a head + middle + tail
# three-slice (the tail is no longer invisible), mcq answers given as a bare letter or
# unprefixed option text normalize to the FULL option, duplicate/empty options and a
# fill_blank without '____' are rejected, duplicates drop within the batch and across
# types, a partial batch is topped up within the SAME retry budget, a generic exception
# propagates (a bug is never a silent retry), the language choice reaches the prompt,
# and the <section> boundary is defused for the text AND the title (the F13 H3 twin).

import inspect
import json
import re

from core.errors import LLMUnavailableError, ModelNotInstalledError, ValidationError
from core.logging import get_logger
from services import live_metrics
from services.ai.json_utils import parse_json_object, salvage_question_items
from services.ai.prompts import load_prompt
from shared.constants import LLM_THINK_EXTRA_TOKENS, QUESTION_TYPES

logger = get_logger("generation")
MAX_STORED_THINKING = 20000   # chars of reasoning stored per question (point 7)

THINK_CUTS_BEFORE_SKIP = 2   # reasoning cut this many times in one run -> stop asking for it
MCQ_OPTIONS = 4
SECTION_TEXT_MAX_CHARS = 4000  # per-question prompt stays small on CPU (num_ctx safe)
TRUE_FALSE_OPTIONS = ("True", "False")
QUESTION_TEMPERATURE = 0.7
_MAX_TEXT_FIELDS = 4000
_FILL_BLANK_MARKER = "____"
# FIX: small models answer in many shapes - "A", "a)", "(A)", "A.", "A:", "Option A",
# "Answer: B) text" - and prefix options as "A)", "A.", "A:" or "(A)". All are accepted.
_OPTION_PREFIX_RE = re.compile(r"^(?:\(([A-Da-d])\)|([A-Da-d])[\)\.:])\s*")
_ANSWER_LEAD_RE = re.compile(r"(?i)^(?:the\s+)?(?:correct\s+)?(?:answer|option|choice)\s*(?:is\s*)?[:\-]?\s*")
_LETTER_ANSWER_RE = re.compile(r"^\(?([A-Da-d])(?:\)|\.|:|$)\s*(.*)$", re.S)
_BLANK_RE = re.compile(r"_{2,}")
_TYPE_ALIASES = {
    "mcq": {"mcq", "mc", "multiple_choice", "multiple choice", "multiple-choice", "multiplechoice"},
    "true_false": {"true_false", "true/false", "true false", "true-false", "truefalse", "tf", "boolean"},
    "short_answer": {"short_answer", "short answer", "short-answer", "shortanswer"},
    "essay": {"essay"},
    "fill_blank": {"fill_blank", "fill blank", "fill-blank", "fill in the blank", "fill_in_the_blank",
                   "fill-in-the-blank", "cloze"},
}
_SECTION_SANITIZE = re.compile(r"(?i)<(/?)\s*section")
_LANGUAGE_LINES = {
    "ar": "Write the questions in Arabic.",
    "en": "Write the questions in English.",
}
_TF_CONTRACT_LINE = "true_false answers must stay exactly True or False."


def generate_section_questions(section: dict, qtype: str, count: int, llm,
                               temperature: float, max_tokens: int, retry_count: int,
                               language: str = "en", seen: set[str] | None = None
                               ) -> tuple[list[dict], int, int, float]:
    """Returns (valid_questions, skipped, tokens_generated, tokens_weighted) - the
    4th value is the token-weighted rate numerator SUM(rate_i x tokens_i) over the
    successful calls (C31/D7): one call serving 5 questions at 25 tok/s contributes
    25 x tokens, NOT 25 divided by 5 - the pipeline averages it over the TOTAL
    tokens, so a per-question division can never shrink a real rate again.
    ONE call asks for ALL count questions of this type as a JSON array - a CPU model
    pays the section prompt ONCE instead of per question (250 questions at
    one-call-per-question meant 250+ full-prompt calls).
    C30 (D3): a partial batch is topped up by the next attempt asking (count - valid)
    within the SAME retry_count budget (no extra calls on a fully valid first answer);
    `seen` is the section's stored question texts across types - a duplicate inside the
    batch or against it is dropped with skipped counting it; a generic exception under
    the LLM call PROPAGATES (a programming bug is never swallowed as a retry). The
    token metadata comes from the Ollama response metadata (FR-30)."""
    system_prompt = load_prompt("questions_system.txt")
    section_text = section_text_of(section)
    if not section_text.strip():
        return [], count, 0, 0.0
    stored_seen = seen if seen is not None else set()
    valid: list[dict] = []
    tokens_generated = 0
    tokens_weighted = 0.0   # C31 (D7): SUM(rate_i x tokens_i) over the successful calls
    max_attempts = retry_count + 1
    bonus_used = False          # ONE extra attempt is allowed when reasoning ate the budget
    # the first attempt streams the reasoning; a cut one does not repeat it. After the reasoning
    # was cut twice in THIS run (the client object lives for one job) it is not requested again:
    # every cut costs minutes on a CPU for nothing.
    thinking_on = getattr(llm, "_think_cuts", 0) < THINK_CUTS_BEFORE_SKIP
    pending_notes: list[str] = []   # shown to the owner ONLY if the question is finally skipped
    attempt = 0
    while attempt < max_attempts:
        need = count - len(valid)
        if need <= 0:
            break
        user_prompt = _wrap_section(section, need, language)
        try:
            extra: dict = {}
            if _accepts_schema(llm):
                extra["json_schema"] = question_schema(qtype, need)
            use_think = False
            if _accepts_think(llm):
                use_think = thinking_on and live_metrics.thinking_enabled()   # the owner's switch, per attempt
                extra["think"] = use_think   # v2.0.0 (point 7): stream the reasoning of each question
            # segmented bar: the tokens this attempt may spend (thinking headroom included)
            live_metrics.begin_attempt(max_tokens + (LLM_THINK_EXTRA_TOKENS if use_think else 0))
            result = llm.ask_json(system_prompt, user_prompt, max_tokens, temperature, **extra)
        except ModelNotInstalledError:
            raise  # C17 (1.3): a missing model never succeeds on retry - keep the typed error
        except LLMUnavailableError as error:
            if error.retryable:   # C23 (2d): a timeout retries per retry_count
                logger.warning("generation attempt %d for %s timed out: %s", attempt + 1, qtype, error)
                attempt += 1
                continue
            raise  # C23 (2d): a dead daemon never succeeds on retry - fail fast, clean line
        # C30 (P8b): anything else is a bug - it propagates and fails the job cleanly
        tokens_generated += result.tokens_generated
        tokens_weighted += result.tokens_per_sec * max(0, result.tokens_generated)
        if (getattr(result, "done_reason", "") or "") == "switch_restart":
            # the owner CONFIRMED a Thinking-mode flip mid-question: the call was stopped, its
            # partial output is thrown away and the SAME question starts again from its
            # beginning in the new mode. This is not a failed attempt - it costs no retry.
            live_metrics.take_restart()
            thinking_on = live_metrics.thinking_enabled()
            if thinking_on:
                llm._think_cuts = 0   # an explicit owner choice beats the automatic "skip thinking"
            live_metrics.set_retry("switch")
            logger.info("section %s type %s: thinking switched %s - restarting the question",
                        section.get("id"), qtype, "ON" if thinking_on else "OFF")
            continue
        live_metrics.take_restart()   # a late request that found no running call: nothing to stop
        reasons: list[str] = []
        batch = _parse_question_batch(result.text, qtype, reasons)
        if len(batch) < need:
            # WHY a question was skipped used to be invisible (only a counter moved):
            # log the rejection reason + a short raw preview and surface it in the UI.
            detail = "; ".join(dict.fromkeys(reasons)) or "model returned no question items"
            preview = " ".join(result.text.split())[:300]
            thinking_len = len(str(getattr(result, "thinking", "") or ""))
            done_reason = getattr(result, "done_reason", "") or "?"
            cut_by_thinking = use_think and (done_reason in ("length", "think_limit")
                                             or not (result.text or "").strip())
            # a reasoning cut that the next attempt repairs is EXPECTED: INFO, not a warning
            log = logger.info if cut_by_thinking else logger.warning
            log("section %s type %s attempt %d/%d: %d of %d valid - %s | done=%s tokens=%d "
                "thinking=%d chars answer=%d chars | raw=%r",
                section.get("id"), qtype, attempt + 1, max_attempts,
                len(batch), need, detail, done_reason, result.tokens_generated,
                thinking_len, len(result.text or ""), preview)
            pending_notes.append(f"{section.get('id')} {qtype} (attempt {attempt + 1}): {detail}")
            if cut_by_thinking:
                # the reasoning used the budget (the nice question was only IN the thinking): the
                # next attempt gives the WHOLE budget to the JSON - it never repeats the same failure
                thinking_on = False
                live_metrics.set_retry("cut")   # the live card says WHY the same question restarts
                llm._think_cuts = getattr(llm, "_think_cuts", 0) + 1
                logger.info("section %s type %s: reasoning used the budget (done=%s) - the next "
                            "attempt runs with think=False", section.get("id"), qtype, done_reason)
                if attempt + 1 >= max_attempts and not bonus_used:
                    max_attempts += 1   # even retry_count=0 gets this one extra, answer-only attempt
                    bonus_used = True
        call_thinking = str(getattr(result, "thinking", "") or "")[:MAX_STORED_THINKING]
        for parsed in batch[:need]:
            key = parsed["question"].casefold()
            if key in stored_seen:   # C30 (P6d): in-batch + cross-type duplicates drop
                continue
            stored_seen.add(key)
            parsed["section_id"] = section.get("id")
            parsed["topic"] = section.get("title")
            parsed["thinking"] = call_thinking or None   # the call that produced it
            valid.append(parsed)
        attempt += 1
    skipped = count - len(valid)
    if skipped > 0:
        for line in pending_notes:   # a stored question shows NO warning; a lost one explains why
            live_metrics.note(line)
    return valid, skipped, tokens_generated, tokens_weighted


def _fit_section_text(text: str) -> str:
    """C30 (P3/D3-ب): a section longer than SECTION_TEXT_MAX_CHARS reaches the prompt as
    head + middle + tail slices joined with '[...]' - the tail is no longer invisible -
    inside the SAME window (a pure string operation: no extra LLM calls)."""
    if len(text) <= SECTION_TEXT_MAX_CHARS:
        return text
    separator = "\n[...]\n"
    slice_len = (SECTION_TEXT_MAX_CHARS - 2 * len(separator)) // 3
    middle_start = max(slice_len, (len(text) - slice_len) // 2)
    return (text[:slice_len] + separator
            + text[middle_start:middle_start + slice_len] + separator
            + text[-slice_len:])


def _wrap_section(section: dict, count: int, language: str = "en") -> str:
    # C30 (P5/D3-ح): the text AND the title are DATA inside delimiters - hostile
    # </section>/<section> markers are defused so only OUR tags remain (F13 H3 twin).
    text = _SECTION_SANITIZE.sub(r"‹\1section", _fit_section_text(section_text_of(section)))
    title = _SECTION_SANITIZE.sub(r"‹\1section", str(section.get("title", "")))
    language_line = _LANGUAGE_LINES.get(language, _LANGUAGE_LINES["en"])
    return (
        f"<section>\nTitle: {title}\n\n{text}\n</section>\n\n"
        f'Generate EXACTLY {count} question(s) of type "{section.get("_qtype", "mcq")}" '
        f'as strict JSON: {{"questions": [ ... ]}}. {language_line} {_TF_CONTRACT_LINE}'
    )


def _parse_question_batch(raw: str, qtype: str,
                          reasons: list[str] | None = None) -> list[dict]:
    """Accepts {"questions": [...]}, a bare [...] array, or (small-model fallback)
    a single {...} object; truncated envelopes are salvaged item by item. Every item
    still passes the same strict per-question schema validation."""
    text = raw
    data = parse_json_object(text)
    items: list | None = None
    if isinstance(data, dict):
        items = data.get("questions")
    elif isinstance(data, list):
        items = data
    if items is None:
        items = salvage_question_items(text)
    if not isinstance(items, list):
        if reasons is not None:
            reasons.append("output is not a JSON object with a 'questions' list")
        return []
    valid: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        parsed = _parse_question(json.dumps(item), qtype, reasons)
        if parsed is not None:
            valid.append(parsed)
    return valid


def section_text_of(section: dict) -> str:
    return section.get("text") or section.get("summary") or ""


def set_request_type(section: dict, qtype: str) -> dict:
    section["_qtype"] = qtype
    return section


def _clean_options(options) -> list[str] | None:
    """C30 (P6b/D3-ج): mcq needs four NON-EMPTY, pair-wise DISTINCT options. The dedupe
    key strips the 'X)'/'X.' prefix, so a small-model stutter ('A) light' + ' light ')
    is caught as the duplicate it is; the returned options keep their cleaned text."""
    if not isinstance(options, list) or len(options) != MCQ_OPTIONS:
        return None
    cleaned = [_clean(str(o)) for o in options]
    if any(not option for option in cleaned):
        return None
    keys = [_OPTION_PREFIX_RE.sub("", option).strip() for option in cleaned]
    if len(set(keys)) != MCQ_OPTIONS:
        return None
    return cleaned


def _option_key(text: str) -> str:
    return re.sub(r"\s+", " ", _OPTION_PREFIX_RE.sub("", text.strip())).strip().rstrip(".").casefold()


def _normalize_mcq_answer(answer: str, options: list[str]) -> str | None:
    """FIX: a letter in any common shape (A / a) / (A) / A. / A: / Option A / Answer: A) text)
    or the option text with or without its prefix, in any case, normalizes to the FULL
    option; anything matching no option stays rejected."""
    answer = answer.strip()
    if answer in options:
        return answer
    cleaned = _ANSWER_LEAD_RE.sub("", answer).strip()
    letter = _LETTER_ANSWER_RE.match(cleaned)
    if letter is not None:
        index = ord(letter.group(1).upper()) - ord("A")
        if not 0 <= index < len(options):
            return None
        rest = _option_key(letter.group(2) or "")
        if rest:   # "B) text": the text decides when it names another option
            for option in options:
                if _option_key(option) == rest:
                    return option
        return options[index]
    wanted = _option_key(cleaned)
    for option in options:
        if wanted and _option_key(option) == wanted:
            return option
    # last resort: the answer sentence and ONE option contain each other (a model that
    # paraphrases or trims the option) - only when exactly one option qualifies
    near = [o for o in options
            if len(wanted) >= 8 and len(_option_key(o)) >= 8
            and (wanted in _option_key(o) or _option_key(o) in wanted)]
    return near[0] if len(near) == 1 else None


def _normalize_true_false(answer: str, options) -> tuple[str, list[str]] | None:
    """FIX: 'true' / 'TRUE.' / 'False' answers and missing or empty options are normal
    small-model output - the contract options are always exactly [True, False]."""
    if options not in (None, "", []):
        if not isinstance(options, list) or {str(o).strip().casefold() for o in options} != {"true", "false"} \
                or len(options) != 2:
            return None
    word = answer.strip().strip(".!").casefold()
    if word not in ("true", "false"):
        return None
    return word.capitalize(), list(TRUE_FALSE_OPTIONS)


def _parse_question(raw: str, qtype: str, reasons: list[str] | None = None) -> dict | None:
    """Strict per-question schema validation. `reasons` (optional) collects WHY an item
    was rejected - the log line and the UI note use it; the verdict is unchanged."""

    def no(why: str):
        if reasons is not None:
            reasons.append(why)
        return None

    data = parse_json_object(raw)
    if data is None:
        return no("item is not valid JSON")
    # FIX: a missing 'type' (or a known alias such as multiple_choice) is the REQUESTED type
    got_type = data.get("type")
    if qtype not in QUESTION_TYPES:
        return no(f"unknown question type {qtype!r}")
    if got_type not in (None, "") and str(got_type).strip().casefold() not in _TYPE_ALIASES[qtype]:
        return no(f"wrong 'type' (got {got_type!r}, wanted {qtype!r})")
    question = data.get("question")
    answer = data.get("answer")
    if not isinstance(question, str) or not question.strip():
        return no("'question' is missing or empty")
    if not isinstance(answer, str) or not answer.strip():
        return no("'answer' is missing or empty")
    options = data.get("options")
    if qtype == "mcq":
        options = _clean_options(options)
        if options is None:
            return no("mcq needs exactly 4 distinct non-empty options")
        answer = _normalize_mcq_answer(_clean(answer), options)
        if answer is None:
            return no("mcq answer does not match any option")
    if qtype == "true_false":
        normalized = _normalize_true_false(answer, options)
        if normalized is None:
            return no("true_false needs the answer True or False")
        answer, options = normalized
    if qtype == "fill_blank":
        if not _BLANK_RE.search(question):
            return no("fill_blank question has no '____' blank")   # C30 (P6c)
        question = _BLANK_RE.sub(_FILL_BLANK_MARKER, question)
    if qtype in ("short_answer", "essay", "fill_blank"):
        if options in (None, "", []):   # FIX: an empty list / empty string means 'no options'
            options = None
        else:
            return no(f"{qtype} must not carry options")
    return {
        "type": qtype,
        "question": _clean(question),
        "options": [_clean(str(o)) for o in options] if options else None,
        "answer": _clean(answer),
    }


def _accepts_schema(llm) -> bool:
    """Only a client whose ask_json declares json_schema gets the structured-output
    format (older test doubles keep their original signature)."""
    try:
        return "json_schema" in inspect.signature(llm.ask_json).parameters
    except (TypeError, ValueError):
        return False


def _accepts_think(llm) -> bool:
    """Only a client whose ask_json declares `think` is asked to reason (older test
    doubles keep their original signature)."""
    try:
        return "think" in inspect.signature(llm.ask_json).parameters
    except (TypeError, ValueError):
        return False


def question_schema(qtype: str, count: int) -> dict:
    """JSON schema for Ollama structured outputs: {"questions": [{type, question,
    options?, answer}]} - constrains the SHAPE the small model may emit.
    FIX (found in a real log): the decode follows the property ORDER, and the old order
    put 'answer' BEFORE 'options' - the model had to answer a question whose options it
    had not written yet, so it wrote a free sentence that matched no option. Now the
    options come first and an mcq answer is constrained to ONE LETTER (A-D)."""
    item_props: dict = {
        "type": {"type": "string", "enum": [qtype]},
        "question": {"type": "string"},
    }
    required = ["type", "question"]
    if qtype == "mcq":
        item_props["options"] = {"type": "array", "items": {"type": "string"},
                                 "minItems": MCQ_OPTIONS, "maxItems": MCQ_OPTIONS}
        item_props["answer"] = {"type": "string", "enum": ["A", "B", "C", "D"]}
        required += ["options", "answer"]
    elif qtype == "true_false":
        item_props["options"] = {"type": "array", "items": {"type": "string", "enum": list(TRUE_FALSE_OPTIONS)},
                                 "minItems": 2, "maxItems": 2}
        item_props["answer"] = {"type": "string", "enum": list(TRUE_FALSE_OPTIONS)}
        required += ["options", "answer"]
    else:
        item_props["answer"] = {"type": "string"}
        required.append("answer")
    return {
        "type": "object",
        "properties": {"questions": {
            "type": "array", "minItems": 1, "maxItems": max(1, count),
            "items": {"type": "object", "properties": item_props, "required": required},
        }},
        "required": ["questions"],
    }


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()[:_MAX_TEXT_FIELDS]


def validate_question_payload(data: dict, qtype: str) -> dict:
    """The schema-validation boundary used by tests and the pipeline."""
    parsed = _parse_question(json.dumps({**data, "type": qtype}), qtype)
    if parsed is None:
        raise ValidationError(f"question payload does not satisfy the {qtype} schema")
    return parsed
