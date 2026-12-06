# ============== [JSON UTILS] ==============
# One place for the strict-JSON extraction both the outline builder and the question
# generator rely on (models like markdown fences; the answer is ALWAYS schema-checked
# afterwards - the extraction never validates by itself).

import json
import re


def strip_fences(raw: str) -> str:
    """Pull the JSON object out of a (possibly fence-wrapped) model answer."""
    text = raw.strip()
    match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if match:
        return match.group(1)
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        return text[start:end + 1]
    return text


def parse_json_object(raw: str) -> dict | None:
    """Parse a model answer into a dict, or None when it is not JSON at all."""
    try:
        data = json.loads(strip_fences(raw))
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def salvage_question_items(raw: str) -> list[dict]:
    """Same last-resort idea as salvage_sections for generation: pull every COMPLETE
    {...} object that carries a "question" field out of truncated/messy output."""
    text = strip_fences(raw)
    items: list[dict] = []
    for match in re.finditer(r"\{[^{}]*\}", text):
        try:
            candidate = json.loads(match.group(0))
        except ValueError:
            continue
        if isinstance(candidate, dict) and isinstance(candidate.get("question"), str):
            items.append(candidate)
    return items


def salvage_sections(raw: str) -> dict | None:
    """Last-resort recovery for SMALL LOCAL MODELS: when the JSON is truncated
    (num_predict cut it mid-array) or slightly malformed, pull every COMPLETE
    {"title": ...} section object out of the text and rebuild the outline. A salvaged
    outline is still schema-validated afterwards - this only rescues the shape."""
    text = strip_fences(raw)
    sections: list[dict] = []
    for match in re.finditer(r"\{[^{}]*\}", text):
        try:
            candidate = json.loads(match.group(0))
        except ValueError:
            continue
        if isinstance(candidate, dict) and isinstance(candidate.get("title"), str):
            candidate.pop("sections", None)
            if isinstance(candidate.get("questions"), (int, float)) or "questions" not in candidate:
                candidate.setdefault("questions", 1)
                sections.append(candidate)
    if not sections:
        return None
    return {"title": "Recovered outline", "language": "auto", "sections": sections}
