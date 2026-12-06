# ============== [PROMPTS LOADER] ==============
# Prompts live in separate files (Backend/00 section 6) - never buried as strings
# inside functions.

from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent


def load_prompt(filename: str) -> str:
    return (PROMPTS_DIR / filename).read_text(encoding="utf-8")
