# ============== [TEXT NORMALIZATION] ==============
# C24 (F05, FR-28): ONE canonical search form for Arabic text. The unicode61
# tokenizer never unifies alef variants (أ إ آ vs ا), alef maqsura (ى) vs yeh (ي)
# or tatweel (ـ), and harakat split tokens on some SQLite builds - so the
# normalization happens in PYTHON before indexing (document_chunks.text_norm)
# and before matching (the _quote_fts query terms). The STORED text keeps the
# original characters: display and evidence are never rewritten.

import re

# U+064B-U+0652 harakat (tanwin/fatha/damma/sukun/shadda), U+0670 superscript
# alef, U+0640 tatweel - all stripped. U+0621 hamza and U+0629 teh marbuta are
# REAL letters with distinct meanings: they stay exactly as written (R7 scope).
_AR_STRIP_RE = re.compile("[\u064B-\u0652\u0670\u0640]")

# أ إ آ -> ا (alef variants unify) and ى -> ي (alef maqsura unifies with yeh).
_ALEF_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي"})


def normalize_arabic(text: str) -> str:
    """The search form of an Arabic string: harakat/tatweel stripped, alef
    variants and alef maqsura unified. Empty/None-safe (returns ''). Idempotent:
    normalizing an already-normalized string returns it unchanged."""
    if not text:
        return ""
    return _AR_STRIP_RE.sub("", text).translate(_ALEF_MAP)
