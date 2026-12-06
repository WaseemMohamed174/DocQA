# tests/test_F14_generation.py
# CORE_FEATURE: F14
# CORE_RUNTIME: backend
# CORE_TIMEOUT: 180
# CORE_TITLE: per-section generation: schema validation, skipped counting, progress math
"""per_section_questions_generated + question_json_schema_valid +
invalid_json_counts_skipped: for each of the 5 types a KNOWN good JSON parses into a
stored question; a KNOWN bad answer counts as skipped after the retries (FR-29)."""
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "database"))
sys.path.insert(0, str(ROOT / "backend"))

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/generation.db"

from database.init_db import initialize  # noqa: E402

initialize()

from core.errors import ValidationError  # noqa: E402
from services.ai import generation_service  # noqa: E402
from services.ai.clients import MockClient  # noqa: E402

SECTION = {"id": "sec_1", "title": "Photosynthesis",
           "summary": "Plants convert light energy into chemical energy."}

GOOD = {
    "mcq": '{"type": "mcq", "question": "What do chloroplasts absorb?",'
           ' "options": ["A) light", "B) water", "C) soil", "D) sound"],'
           ' "answer": "A) light"}',
    "true_false": '{"type": "true_false", "question": "Plants convert light to energy.",'
                  ' "options": ["True", "False"], "answer": "True"}',
    "short_answer": '{"type": "short_answer", "question": "What carries out photosynthesis?",'
                    ' "options": null, "answer": "chloroplasts"}',
    "essay": '{"type": "essay", "question": "Explain the light reactions.",'
             ' "options": null, "answer": "A rubric-based essay answer."}',
    "fill_blank": '{"type": "fill_blank", "question": "Chloroplasts absorb ____.",'
                  ' "options": null, "answer": "light"}',
}

for qtype, scripted in GOOD.items():
    llm = MockClient(scripted=scripted)
    questions, skipped, tokens, rate_sum = generation_service.generate_section_questions(
        generation_service.set_request_type(dict(SECTION), qtype),
        qtype, 1, llm, 0.7, 256, 1,
    )
    assert questions and not skipped, f"{qtype}: valid JSON must produce a question"
    parsed = questions[0]
    assert parsed["type"] == qtype and parsed["answer"], f"{qtype}: parsed question incomplete"
    assert parsed["section_id"] == "sec_1" and parsed["topic"] == "Photosynthesis"
    assert tokens > 0, f"{qtype}: token metadata must flow to the stats (FR-30)"
    # the storage-boundary validator agrees
    validated = generation_service.validate_question_payload(parsed, qtype)
    assert validated["question"] == parsed["question"]

# wrong-shape answers are schema-invalid: mcq with 3 options, tf with wrong options
BAD = [
    ('{"type": "mcq", "question": "q", "options": ["A", "B", "C"], "answer": "A"}', "mcq"),
    ('{"type": "true_false", "question": "q", "options": ["Yes", "No"], "answer": "Yes"}', "true_false"),
    ('{"type": "essay", "question": "q", "options": ["x"], "answer": "a"}', "essay"),
    ('{"type": "essay", "question": "q", "options": null, "answer": ""}', "essay"),
    ('{"type": "mcq", "question": "q", "options": ["A", "B", "C", "D"], "answer": "E"}', "mcq"),
]
for scripted, qtype in BAD:
    try:
        generation_service.validate_question_payload(json.loads(scripted), qtype)
        raise AssertionError(f"bad {qtype} payload was accepted: {scripted[:60]}")
    except ValidationError:
        pass

# invalid JSON after the retries counts as skipped and moves on (FR-29)
llm = MockClient(scripted="completely not json")
questions, skipped, tokens, rate_sum = generation_service.generate_section_questions(
    generation_service.set_request_type(dict(SECTION), "mcq"),
    "mcq", 2, llm, 0.7, 256, 1,
)
assert questions == [] and skipped == 2, f"both bad answers must count as skipped: {skipped}"

# a fence-wrapped answer still parses (models like markdown fences)
fenced = '```json\n' + GOOD["short_answer"] + '\n```'
llm = MockClient(scripted=fenced)
questions, skipped, _, _ = generation_service.generate_section_questions(
    generation_service.set_request_type(dict(SECTION), "short_answer"),
    "short_answer", 1, llm, 0.7, 256, 1,
)
assert questions and not skipped, "fenced JSON must parse"

print("PASS per_section_questions_generated / question_json_schema_valid / invalid_json_counts_skipped")
