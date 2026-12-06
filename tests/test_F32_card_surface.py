# tests/test_F32_card_surface.py
# CORE_FEATURE: F32
# CORE_RUNTIME: system
# CORE_TIMEOUT: 30
# CORE_TITLE: every card uses ONE translucent surface token, History cards are raised with a shadow, overlays stay opaque
"""v2 (edits 3+4), static proof on frontend/index.html:
1. one_token - --color-surface-alpha exists in BOTH themes with the SAME alpha, and .card / .upload-card /
   .q-card / the bank rows / the mobile table rows all use it (no per-card alpha literals).
2. overlays_opaque - dialog, toast, the model menu, the sticky settings bar and the sticky table header keep the
   opaque --color-surface (they must not blend with what is behind them).
3. watermark_visible - the watermark opacity is a token (>= 0.08 in both themes) and no rule applies a backdrop
   blur above 2px (a strong blur would hide the watermark).
4. history_cards_raised - .card.run-card has its own background + box-shadow tokens in both themes and a
   stronger hover shadow (not just a border)."""
import re
from pathlib import Path

html = (Path(__file__).resolve().parent.parent / "frontend" / "index.html").read_text(encoding="utf-8")


def theme_block(name):
    m = re.search(r'html\[data-theme="%s"\]\s*\{(.*?)\n\}' % name, html, re.S)
    assert m, f"theme block {name} not found"
    return m.group(1)


def token(block, tok):
    m = re.search(r"%s:\s*([^;]+);" % re.escape(tok), block)
    assert m, f"{tok} missing"
    return m.group(1).strip()


def rule(selector):
    m = re.search(r"(?m)^%s\s*\{(.*?)\}" % re.escape(selector), html, re.S)
    assert m, f"rule {selector} not found"
    return m.group(1)


dark, light = theme_block("dark"), theme_block("light")

# 1. one token, same alpha in both themes, used by every card kind
alphas = []
for blk in (dark, light):
    val = token(blk, "--color-surface-alpha")
    m = re.fullmatch(r"rgba\(\s*\d+,\s*\d+,\s*\d+,\s*([0-9.]+)\s*\)", val)
    assert m, f"surface-alpha must be an rgba(): {val}"
    alphas.append(float(m.group(1)))
assert alphas[0] == alphas[1], f"alpha must be identical per theme: {alphas}"
assert 0.5 <= alphas[0] <= 0.9, f"alpha must be slight (readable + watermark visible): {alphas[0]}"
for sel in (".card", ".upload-card", ".q-card"):
    m = re.search(r"(?m)^%s\s*\{(.*?)\}" % re.escape(sel), html, re.S)
    assert m and "var(--color-surface-alpha)" in m.group(1), f"{sel} must use --color-surface-alpha"
assert re.search(r"#bank-table tr \{[^}]*--color-surface-alpha", html, re.S), "bank rows"
assert re.search(r"\.q-table tr \{[^}]*--color-surface-alpha", html, re.S), "mobile table rows"
cards_block = re.findall(r"(?m)^(?:\.card|\.upload-card|\.q-card)\b[^{]*\{[^}]*\}", html, re.S)
assert not any("var(--color-surface)" in b for b in cards_block), "a card still uses the opaque surface"

# 2. overlays stay opaque
for sel in ("dialog", ".toast", ".model-menu", "#page-settings .settings-actions"):
    assert "var(--color-surface)" in rule(sel) and "surface-alpha" not in rule(sel), f"{sel} must stay opaque"
assert re.search(r"\.list-scroll thead th \{[^}]*var\(--color-surface\)", html), "sticky header stays opaque"

# 3. watermark stays visible
for blk in (dark, light):
    assert float(token(blk, "--watermark-opacity")) >= 0.08
assert "opacity: var(--watermark-opacity)" in rule(".watermark span")
for m in re.finditer(r"backdrop-filter:\s*blur\(\s*([0-9.]+)px", html):
    assert float(m.group(1)) <= 2, "backdrop blur must be <= 2px"

# 4. history cards are raised
for blk in (dark, light):
    for tok in ("--run-card-bg", "--run-card-shadow", "--run-card-shadow-hover"):
        assert token(blk, tok), tok
    assert "inset" in token(blk, "--run-card-shadow"), "soft inset highlight expected"
rc = rule(".card.run-card")
assert "var(--run-card-bg)" in rc and "var(--run-card-shadow)" in rc
assert "var(--run-card-shadow-hover)" in rule(".card.run-card.hoverable:hover")
print("ok: F32 card surface")
