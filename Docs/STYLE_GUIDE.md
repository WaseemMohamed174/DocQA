# STYLE_GUIDE: DocQA v2.0.0

> The single source of every visual value. Token names stay English. All decisions come from R6 (the owner's style round) and R7 (Stats tab addition) - see section 12.

## 1. Style Source
- Type: **Client Style (verbatim directives)** - R5.Q11 + R6.Q1 to R6.Q10 + R7.Q19 (5 tabs).
- Project fingerprint: local utility tool - exam-question generation - professional, calm, tech-savvy tone - medium density - desktop first (mobile supported) - bilingual AR/EN, default EN.
- Chosen theme: **"Charcoal Cyan Depth"** (dark, default) + **"Warm Paper"** (light) - both themes confirmed by the owner (R6.Q4), overriding R3.Q1 (dark-only).
- Why this theme fits THIS idea: a local, terminal-branded engineering tool wants a deep, quiet surface where a single cyan accent carries state and focus; the diagonal gradient plus the scattered wordmark give the branded "designed" feel the owner asked for without stealing attention from documents.
- User decision: R6.Q1, R6.Q2, R6.Q3, R6.Q4 (governing), R6.Q5, R6.Q6, R6.Q7, R6.Q8, R6.Q9, R6.Q10, R7.Q19 (5th tab).

## 2. Design Tokens (the single source of values)
| Token | Light ("Warm Paper") | Dark ("Charcoal Cyan Depth", default) |
|---|---|---|
| --bg-gradient | `linear-gradient(135deg, #faf7f2, #f0e9df)` | `linear-gradient(135deg, #0b1220, #16233b)` |
| --bg-halo | rgba(14,116,144,0.06) top corner | rgba(34,211,238,0.08) top corner |
| --color-surface (card) | #ffffff | #1e293b |
| --color-text | #1f2937 | #e2e8f0 |
| --color-muted | #575f6b | #94a3b8 |
| --color-primary | #0e7490 | #22d3ee |
| --color-primary-strong (text-level accent) | #0e7490 | #22d3ee |
| --color-primary-decor (decorative glow/halo) | #22d3ee at 12% alpha or less | #22d3ee at 8% alpha |
| --color-border | #e7e0d6 (1px) | #334155 (1px) |
| --color-success | #047857 | #34d399 |
| --color-warning | #b45309 | #fbbf24 |
| --color-danger | #dc2626 | #f87171 |
| --glow-primary | 0 0 12px rgba(14,116,144,0.35) | 0 0 12px rgba(34,211,238,0.30) |
| --radius-sm / md / lg | 8px / 12px / 16px | 8px / 12px / 16px |
| --shadow-sm | 0 1px 2px rgba(31,41,55,0.06) | 0 1px 2px rgba(0,0,0,0.25) |
| --shadow-md | 0 4px 14px rgba(31,41,55,0.10) | 0 4px 14px rgba(0,0,0,0.35) |
| --font-sans (Arabic + Latin) | "Cairo", system fallbacks | same |
| --font-heading | "Cairo" 600/800 | same |
| --font-mono | "JetBrains Mono", monospace | same |
| --space scale | 4/8/12/16/24/32/48/64 px | same |
| --text sizes | xs 12 - sm 13 - base 14.5 - lg 16 - xl 18 - 2xl 24 - 3xl 30 px | same |
| --duration | 150-200ms ease | same |
| Numerals | Western digits (with JetBrains Mono) in both languages | same |

Contrast (computed with the WCAG relative-luminance formula; recompute after ANY token change):
- Dark: text/card **11.87:1** - text on the lighter gradient stop **12.73:1** - text on the darker stop **15.19:1** - muted/card **5.71:1** - muted on the lighter stop **6.12:1** - accent-as-text/card **8.09:1** - button text-on-primary **10.36:1** - focus ring vs the lighter stop **8.69:1** - success **7.61:1** - warning **8.76:1** - danger **5.29:1** (all on card). All pass 4.5:1.
- Light: text/card **14.68:1** - text on the darker stop **12.18:1** - muted/card **6.45:1** - muted on the darker stop **5.35:1** - accent-as-text/card **5.36:1** - button text-on-primary **5.36:1** - focus ring vs the lighter stop **5.01:1** (3:1 needed for non-text) - success **5.48:1** - warning **5.02:1** - danger **4.83:1** (all on card). All pass on card.
- **Binding rule from the computation**: in the light theme, accent, success, warning and danger TEXT must sit on a card surface (#ffffff) and never directly on the darker gradient stop (accent on that stop is 4.45:1, warning 4.17:1, danger 4.01:1, which fail 4.5:1). Text placed directly on the page gradient uses `--color-text` or `--color-muted` only. This applies to toasts, banners, status chips and Stats counters.

## 3. Libraries
| Role | Library | Version (at reading time) | Docs link | Review date | Install command |
|---|---|---|---|---|---|
| Primary design system | none - vanilla CSS custom properties (single-file UI, no build step) | not applicable | MDN CSS Reference (developer.mozilla.org) | 2026-12-01 | none |
| Charts (specialist) | none (no data charts in v3.0, section 7) | not applicable | not applicable | 2026-12-01 | none |
| Icons (specialist) | inline SVG (one color, currentColor) | not applicable | not applicable | 2026-12-01 | none |
| Fonts | Cairo woff2 (about 120KB) + JetBrains Mono woff2 (about 90KB), bundled in `static/fonts/` | vendored files | Google Fonts / JetBrains | 2026-12-01 | vendored files |
| Real-time | native WebSocket API (browser) + FastAPI WebSocket (server) | follows the pinned FastAPI version | MDN WebSocket / FastAPI docs | 2026-12-01 | FastAPI dependency already present |

Rule: one system only (vanilla); no framework, no CDN, no runtime fetch - matches the light/fast success criterion and offline operation. Library versions are pinned in `requirements.txt` at F00 from the official docs of that day.

## 4. Component Map
| Page/section | Component | Library | Docs link | Why chosen |
|---|---|---|---|---|
| Header | brand mark + LFM3 model badge (tag + reachability dot) + theme/language controls | vanilla | MDN | single-file constraint |
| Tabs (5) | Generate / Question bank / Stats / Settings / History; active = cyan + glow underline | vanilla | MDN ARIA tabs pattern | R3.Q2, R6.Q5, R7.Q19 |
| Generate | upload card (dropzone, about 640px), run form, run progress bar | vanilla | MDN | R6.Q10 |
| Scatter watermark | absolutely-positioned "DocQA" x12-18, opacity 3-6%, sizes 28-120px, rotations -30deg to 30deg, aria-hidden | vanilla | MDN | R6.Q3 |
| Stats | live FPS counter + tokens/sec + counts (total/done/remaining/elapsed) in JetBrains Mono; historical table from run_stats | vanilla + WebSocket | MDN WebSocket | R7.Q17-Q21 |
| Bank | filter bar (type + free text + document) + responsive grid (table to cards) | vanilla | MDN | R4.Q4, R7.Q22 |
| Settings | group cards + field rows (label, control, "Default: X" hint, reset) + save/reload progress | vanilla | MDN | R3.Q5-Q7 |
| History | run cards + confirm dialog (includes avg tokens/sec) | vanilla | MDN dialog | R4.Q3, R5.Q4 |
| Toasts / banners | inline, top-end | vanilla | MDN | minimal motion |
| Terminal | ASCII banner + ANSI color helpers | Python stdlib | Python docs | R6.Q1, R6.Q8 |

## 5. Layout Templates per page
| Page | Template | Notes |
|---|---|---|
| Generate (home) | centered single column, card max-width 640px, watermark layer behind | first thing seen = upload |
| Bank | filter bar on top + grid below (2-3 columns desktop, 1 mobile) | no evidence badge |
| Stats | top row: 4 live stat cards (FPS, tokens/sec, done/total, elapsed); below: historical runs table | monospace numbers |
| Settings | 2-column group grid desktop, stacked mobile | groups: Generation / Chunking / Retrieval / Evidence / Model |
| History | card list 2 columns desktop, 1 mobile | each card: document, model, date, status, duration, count, avg tokens/sec, actions |
| Header | brand at the start (RTL-aware), tabs in the center, controls at the end | LFM3 badge inline with controls |

## 6. Display Modes per data type
| Data | Mode | Mobile transformation |
|---|---|---|
| Questions | table (desktop) to cards (mobile) | metadata collapses under the question text |
| Runs history | cards | single column |
| Stats (live) | 4-card row | 2x2 grid |
| Stats (historical) | table | horizontal scroll inside its own container |
| Settings | grouped forms | stacked rows |
| Documents | upload card + inline list | full width |
| Charts | none (section 7) | not applicable |

(A new display mode requested later is recorded here + in the PRD change log, with one DataView component over the same data and a test.)

## 7. Charts and Graphs Contract (binding)
- Graphics percentage (D7): about 15% of the surface - decorative only (gradient, halo, watermark, glow).
- Chart types (D8): **none** - DocQA v2.0.0 ships zero data charts; counts appear as text (JetBrains Mono) inside cards, badges and the Stats tab.
- Chart quantity/percentage (D9): **0%**.
- Placement map (D10): not applicable - no dashboard exists; the Stats tab is counters, not charts.
- Chart library + wrapper components: none.
- If the owner requests charts later: new display mode, PRD change log, this section, one DataView component and a test (no duplicate fetching); each chart then needs four states, tokens only, responsive legend, RTL, a text summary and a data-testid.
- Review result per stage: the gallery is checked against this contract at F29 and F30 (expected: no chart anywhere).

## 8. Motion - Icons - Images
- Motion (D6): light 150-200ms - hover lift/border-color on cards, 150ms fade on tab switch, subtle entrance on card lists; **no skeleton loaders, no confetti, no parallax** (R6.Q9).
- Reduced-motion fallback: `@media (prefers-reduced-motion: reduce)` turns all transitions and animations off; the FPS counter **keeps updating** (it is data, not decoration).
- Glow (R6.Q5): soft `--glow-primary` on primary buttons, progress bar fill, model badge, active tab underline. Glow is decorative - state never relies on glow alone.
- Icons: inline SVG 16/20/24px, stroke 1.5, currentColor - upload, trash, reset, download, chevron, close, check, activity (Stats tab).
- Images: none. The watermark is text; the background is CSS.

## 9. Size Behavior (breakpoints) and RTL
- Breakpoints: mobile under 640px - tablet 640-1024px - desktop 1024px and up.
- Transformations: bank grid 3 to 2 to 1; settings groups 2 to 1; stats cards 4 to 2 to 1 (2x2 on mobile); header controls collapse into a second row under 640px; the upload card becomes fluid; **tabs scroll horizontally on mobile** (5 tabs need scroll at 375px).
- RTL: `dir="rtl"` on `<html>` in Arabic; **logical properties only**; icons that imply direction mirror automatically; numerals stay Western; Arabic line-height 1.8 (Cairo), Latin 1.6.
- Mixed text: user content and model names are wrapped in `<bdi>`; code and model strings use JetBrains Mono with LTR isolation.
- `@font-face` for Cairo (400/600/800) + JetBrains Mono (400/700), `font-display: swap`, files vendored under `static/fonts/` - zero network requests (FR-24).

## 10. Accessibility and Contrast
- All text pairs at least 4.5:1 in both themes under the placement rule of section 2; non-text UI (focus ring, state borders) at least 3:1.
- Keyboard: tabs arrow-navigable, all actions reachable, focus visible (2px `--color-primary` ring + 2px offset), the confirm dialog traps focus, Esc cancels.
- Labels: every input has a label; the "Default: X" hint is linked with `aria-describedby`; the reset button has `aria-label="Reset to default"`.
- The scatter watermark is `aria-hidden="true"` and `pointer-events: none`.
- Status is never conveyed by color alone: job status carries text (queued/running/done/failed/cancelled); the Stats tab carries numeric labels beside the FPS and tokens/sec values.
- **Live stats** use `aria-live="polite"` on the Stats counters (announced at most once per second).

## 11. Terminal Interface (project-specific surface)
- Banner (R6.Q1): block-letter ASCII "DocQA" (figlet `banner3`, width 49) printed in ANSI cyan, kept as a constant string in `Launcher.py` - zero libraries, zero network.
- Line under it: `DocQA v2.0.0 - LFM3 Engine` (bold cyan) + `Local documents to exam questions - offline-first` (dim).
- Narrow fallback: terminal width under 60 uses the "big" font variant (36 cols); under 40 uses plain bold `DocQA v2.0.0`.
- ANSI palette (R6.Q8): headings cyan - success green with a check mark - warning yellow - error red with a cross mark - menu numbers bold - hints dim slate. Menus stay numbered `1. 2. 3.` with `Enter = recommended`. No spinner (rejected in R6.Q8).
- Respect `NO_COLOR` and non-TTY output.

## 13. The No-Touch Rule (binding, added 2026-12-03)
- **No element may be glued to another element or to its container/viewport edge.**
- Siblings (buttons, chips, inputs, cards, tabs, table rows/cards, toasts, badges) keep at
  least one spacing token between them (`>= var(--space-2)`, 8 px).
- Text keeps padding from its own border; nothing is flush with the screen edge; no
  zero-gap flex/grid.
- Applies to all 3 viewports, both themes, EN (LTR) and AR (RTL), plus open dialogs and
  toasts.
- The ONLY exceptions are explicit, documented, and marked in the HTML with
  `data-touch-ok="reason"`. Current exception (one):
  - `.q-table` (bank + stats history): a **collapsed table grid** - the cells and rows of
    ONE table share borders by design (`border-collapse: collapse`, R4.Q4/R7 style lock).
    On mobile the table becomes card rows; the stacked fields of one card row carry a
    visible `1px dashed` separator so they read as separated, not glued.
- Guard: `ui_no_touching_elements` (F15) audits all 5 tabs x 2 themes x EN/AR on every
  viewport plus an open dialog and a live toast, and fails on any overlap, on any gap
  below 4 px between siblings, on flush edges, or on text without padding. The audit
  itself is negative-control-tested (a glued page fails, a spaced page passes).

## 12. Style Change Log
| Date | Change | Requested by | Affected sections |
|---|---|---|---|
| 2026-11-29 | R3.Q1: dark-only charcoal + cyan | owner | 1, 2 |
| 2026-11-30 | R5.Q11: owner style directives (terminal big name, diagonal gradient, scattered wordmark, front-end focus) | owner (governing) | 1, 7, 11 |
| 2026-11-30 | R6: full style lock - both themes (governing), gradient stops, watermark spec, glow, cards, fonts, ANSI, motion, home layout | owner | all |
| 2026-12-01 | R7: 5th tab (Stats); live FPS + tokens/sec + counts + elapsed; WebSocket-driven; run_stats history table; evidence badge removed from Bank | owner | 4, 5, 6, 10 |
| 2026-12-02 | Contrast recomputed: light-theme accent/warning/danger text must sit on card surfaces, not on the darker gradient stop (placement rule added); light muted/card corrected to 6.45:1; full terminal banner art left to the code constant | docs reconciliation | 2, 10, 11 |
| 2026-12-03 | Section 13 added: the No-Touch Rule (no element glued to another element or to an edge; one spacing token between siblings) with the collapsed-table exception marked data-touch-ok; enforced by ui_no_touching_elements | owner fix-round directive (item 5) | 13 (new), 4, 5 |

## Changelog

### v2.0.0
- Launcher: ASCII banner + plain "Welcome to DocQA" shown once; "Keep this selection" starts immediately with zero prompts; quiet console (no access/INFO logs, uvicorn `--no-access-log`).
- Backend: monotonic weighted progress (`services/progress.py`), live thinking stream (`think=True` with per-host/model fallback), nullable `questions.thinking` column with a safe migration, `live.thinking` / `current_question_index` in `/api/jobs/{id}`.
- UI: no page scroll on any tab (lists scroll inside containers); redesigned Generate (one setup card + Generated questions card with progress, timer, tok/s, Cancel); model-loading banner that blocks Generate until ready; live "Thinking" card and "Show thinking" toggle; centered values, capitalized English labels, start-aligned search bars; one-screen Settings (card grid, sticky action bar, tooltips instead of raw keys); responsive Desktop / Tablet / Phone.
- Version strings changed to 2.0.0 everywhere user-facing (the SQLite `schema.version` marker is internal and unchanged).
