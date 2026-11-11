# T08 Handoff — Brand Tokens

**Purpose:** the design tokens and mark concepts a rename must reuse. **No implementation here.**
**Date:** 2026-11-12

---

## 1. Core tokens (from `web/style.css:2-20`, unchanged)

| Token | Value | Use |
|---|---|---|
| `--paper` | `#f3efe7` | page paper |
| `--paper-2` | `#ece5d9` | secondary paper |
| `--paper-3` | `#fbf8f2` | card / field paper |
| `--ink` | `#181512` | text, rules, buttons |
| `--muted` | `#6f675c` | secondary text |
| `--faint` | `#a49a8b` | tertiary text |
| `--rule` | `#d8ccba` | hairline |
| `--rule-2` | `#bfb3a0` | stronger hairline |
| `--accent` | `#a33f2f` | terracotta accent |
| `--accent-deep` | `#7f2f23` | deep terracotta |
| `--accent-soft` | `#f0e2d7` | accent wash |
| `--green` | `#5f7a5b` | status / secondary accent |

## 2. Type

| Role | Stack | Size / notes |
|---|---|---|
| Brand name | `"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif` | 500 weight, letter-spacing .02–.04em; masthead 48–56 px in-app, 120+ px on boards |
| Kicker / metadata | `"IBM Plex Mono","Cascadia Code",Consolas,monospace` | 9–10 px in-app, uppercase, letter-spacing .22–.24em |
| UI labels | `"Inter","Segoe UI","Microsoft YaHei",sans-serif` | 13–15 px |
| Body | serif stack | 16 px / 1.8 |

**Rule:** the brand name is always serif; the pinyin/English kicker is always mono; never set the Chinese name in the sans stack.

## 3. Spacing and rules (in-app)

- Page padding: 38–56 px (`web/style.css:49`).
- Section numbers: `01`, `02` in mono, accent colour, 3 px raised.
- Hairline rules: 1 px `--rule`; a 2 px `--ink` rule under the masthead.
- Radii: 2 px on fields and chips; the brand mark is a circle.
- Motion: `cubic-bezier(.2,.7,.2,1)`, 160–420 ms, no bounce.

## 4. Mark concepts per direction

| Direction | Mark | Construction | Glyph for a 36 px circle |
|---|---|---|---|
| 小场面 | tiny stage | two curtain blocks + spotlight cone + one dot | `场` or a 3-rectangle stage |
| 底气 | seal | square ink block, `底` reversed out, notch bottom-right | `底` |
| 试音 | level meter | VU arc + needle at 0 + 3 sound arcs | `音` or three bars |
| 话搭子 (card) | two bubbles | large bubble + small bubble overlapping | `话` or two bubbles |
| 有谱 (card) | staff | 5 hairlines + one note, lines fold to a check | `谱` or a note |

**Implementation note for T08:** the glyph must be drawable as a single-colour path on `--ink` paper and reversed on `--ink`; the 192/512 icons are the same glyph with 18% padding. No external image assets, no AGPL artwork.

## 5. Board-specific accents (one variation per board, allowed)

| Board | Accent behaviour |
|---|---|
| 小场面 | `--accent` + `--accent-soft` spotlight wash |
| 底气 | `--accent-deep` seal; `--ink` rules |
| 试音 | `--green` meter bars + `--accent` needle |

These are brand-layer variations, not a new palette. T08 should implement only the chosen direction's variation.

## 6. Required strings (every direction)

- Descriptor: `AI 语音模拟面试` (first screen + share footer).
- Disclaimer: `训练参考，不是能力判定` (end card + share page).
- Privacy line (only where true): see `../packaging/privacy-angle.md`; until T02/T06 lands, use “记录存在本机” and “Key 只保存在本机”, not “录音不上传”.
- Footer format for boards: `Direction 0X / 05 · Options only — not the final name · T03 · 2026-11-12 · Approximate trademark screen, not legal clearance.`

## 7. Icon sizes

| Asset | Size | Notes |
|---|---|---|
| favicon | 32×32 + `.ico` multi-size | glyph only |
| app icon | 192×192, 512×512 | paper background, ink glyph, 18% padding |
| share card mark | 28–36 px circle | same glyph |

## 8. What must not drift

- The palette and type stacks above.
- The masthead structure: kicker → name → rule → hero.
- The disclaimer and descriptor strings.
- The report's big serif score and the reference band.
