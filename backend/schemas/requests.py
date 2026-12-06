# ============== [SCHEMAS] ==============
# Input validation at the boundary (Backend/02 section 2): the service receives data
# it can trust. Every endpoint input is a schema.
# C32 (D10): FR-14 limits are SETTINGS, not constants - they are read from
# settings_service at CALL time (with the constants as absolute caps: the setting
# registry itself maxes at the constants, so the cap only guards a corrupt row);
# per_section defaults to the generation.per_section_default SETTING when the client
# does not send it; and NO internal requirement tag ever reaches a user message.

from pydantic import BaseModel, Field

from shared.constants import (
    LANGUAGE_AUTO,
    MAX_PER_SECTION,
    MAX_SECTIONS,
    QUESTION_TYPES,
    RUN_LANGUAGES,
)


def _setting_cap(key: str, absolute: int, fallback: int) -> int:
    """D10-ج: read a generation limit from the settings at call time, clamped into
    [1, absolute] (the registry already clamps - this guards a corrupt stored row)."""
    from services import settings_service
    try:
        value = int(settings_service.get_value(key))
    except Exception:
        value = fallback
    return max(1, min(value, absolute))


def effective_max_sections() -> int:
    return _setting_cap("generation.max_sections", MAX_SECTIONS, MAX_SECTIONS)


def effective_max_per_section() -> int:
    return _setting_cap("generation.max_per_section", MAX_PER_SECTION, MAX_PER_SECTION)


def effective_per_section(per_section: int | None) -> int:
    """D10-ج: an ABSENT per_section resolves to the per_section_default SETTING
    (the constant stays the absolute cap for the derived default); an EXPLICIT value
    passes through UNCHANGED so the range check below can reject it by name."""
    if per_section is None:
        from services import settings_service
        try:
            resolved = int(settings_service.get_value("generation.per_section_default"))
        except Exception:
            resolved = 1
        return max(1, min(resolved, MAX_PER_SECTION))
    return int(per_section)


class GenerateRequest(BaseModel):
    # ranges are validated in validate_limits so the API answers the unified
    # 400 envelope (LIMIT_EXCEEDED) instead of a bare pydantic 422
    sections: list[str] = Field(default_factory=list)
    types: list[str] = Field(default_factory=list)
    # D10-ج: None (absent) = the per_section_default SETTING; an explicit value passes
    # through (still clamped + range-checked)
    per_section: int | None = None
    language: str = LANGUAGE_AUTO
    # F31: the outline is now built LAZILY inside the generation job (the upload no
    # longer calls the LLM), so a first run cannot name section ids yet. The form's
    # 'Sections' number travels as section_count: the run covers the FIRST N sections
    # of the outline once it exists. None = the settings limit (the old empty-list rule).
    section_count: int | None = None
    # the "Thinking mode" switch of the Generated-questions card (on by default)
    thinking: bool = True

    def validate_limits(self) -> None:
        if not self.types:
            raise ValueError("pick at least one question type")
        # D10-ب: an EXPLICIT sections list over the limit is rejected here; an EMPTY
        # list is capped to the stored outline by the route (the e2e contract).
        if self.sections and len(self.sections) > effective_max_sections():
            raise ValueError(
                f"at most {effective_max_sections()} sections per run")
        if self.section_count is not None and not (
                1 <= self.section_count <= effective_max_sections()):
            raise ValueError(f"section_count must be 1..{effective_max_sections()}")
        per_section = effective_per_section(self.per_section)
        if per_section < 1 or per_section > effective_max_per_section():
            raise ValueError(
                f"questions per section must be 1..{effective_max_per_section()}")
        unknown = [t for t in self.types if t not in QUESTION_TYPES]
        if unknown:
            raise ValueError(f"unknown question types: {', '.join(unknown)}")
        if self.language not in RUN_LANGUAGES:
            raise ValueError(f"language must be one of: {', '.join(RUN_LANGUAGES)}")


class SettingsUpdate(BaseModel):
    key: str = Field(min_length=1, max_length=120)
    value: int | float | bool | str


class SettingsReset(BaseModel):
    key: str | None = None
    all: bool = False


class ModelSelectRequest(BaseModel):
    # NO min_length: an empty string must reach validate_lfm3_tag and come back as the
    # unified 400 envelope (ModelRejectedError), not a raw pydantic 422
    model: str = Field(max_length=64)
