# Brand Options — T03

**Status: options only. No name has been chosen.** The product is not renamed, no product code was touched, and T08 is blocked until the user's choice is recorded in `decisions.md`.

Five fresh directions under D-23: names may be longer than 2–3 characters, do not have to mention “interview”, and may be warm or cute. The old shortlist (彩排间 / 私面 / 校样 / 第二遍 / 对练) is superseded.

---

## Start here (5 minutes)

| Order | Open | Why |
|---|---|---|
| 1 | [`comparison.html`](comparison.html) · [`comparison.png`](comparison.png) | one page: the five names, the three boards, the two cards, the routes, and what to decide |
| 2 | [`boards/xiao-chang-mian.png`](boards/xiao-chang-mian.png) | 小场面 — the playful, mass-market direction |
| 3 | [`boards/diqi.png`](boards/diqi.png) | 底气 — the mature, premium direction |
| 4 | [`boards/shi-yin.png`](boards/shi-yin.png) | 试音 — the voice-native, professional direction |
| 5 | [`concept-cards/hua-da-zi.png`](concept-cards/hua-da-zi.png) · [`you-pu.png`](concept-cards/you-pu.png) | the two card-only directions |
| 6 | [`shortlist/recommendation.md`](shortlist/recommendation.md) | why these three are boards, and what “none of these” means |
| 7 | [`comparison.md`](comparison.md) | the readable long form, in Chinese |

## The five directions

| # | Name | English / pinyin | Slogan | Route | Format |
|---|---|---|---|---|---|
| 01 | 底气 | Poise | 底气，是练出来的。 | B — coach / premium | board |
| 02 | 小场面 | No Big Deal | 练过了，都是小场面。 | A — tool | board |
| 03 | 试音 | Soundcheck | 先试个音，再上场。 | A — tool / pro | board |
| 04 | 话搭子 | Talk Mate | 找个话搭子，把面试聊顺。 | B — coach / community | card |
| 05 | 有谱 | Youpu | 心里有谱，上场不慌。 | C — archive | card |

Scores, gates, and rationale: [`naming-criteria.md`](naming-criteria.md).

## Everything in this folder

| Path | What it is |
|---|---|
| `comparison.html` / `comparison.png` / `comparison.md` | the decision page (Chinese, user-facing) |
| `naming-criteria.md` | gates, 9 weighted criteria, scoring matrix, decision rule |
| `trademark-notes.md` | dated approximate association screen; **not legal clearance** |
| `current-brand-inventory.md` | every live brand string (`file:line`), visual tokens, packaging facts, surface owners |
| `directions/01-diqi.md` … `05-you-pu.md` | full briefs (name, slogan, positioning, target, tone, why, risks, route, icon, UI copy) |
| `concept-cards/*.md` / `.html` / `.png` | compact cards for 话搭子 and 有谱 |
| `boards/*.html` / `.png` | the three full boards, 1600×1000 |
| `packaging/route-a-tool.md` | Route A — functional tool |
| `packaging/route-b-coach.md` | Route B — coach / companion |
| `packaging/route-c-archive.md` | Route C — archive / reflection |
| `packaging/privacy-angle.md` | local-first claims matrix: what is true now, what is target, what is false |
| `packaging/commercial-model.md` | free core + paid service layers; no payment code |
| `shortlist/recommendation.md` | the recommendation set (3 boards + 2 cards), not a winner |
| `handoff/copy-matrix.md` | current string → proposed string per surface, with owners |
| `handoff/brand-tokens.md` | palette, type, spacing, mark concepts, required strings |
| `handoff/t08-brief.md` | what T08 may change, what needs an owner, verification |
| `assets/brand-board.css` | the shared board stylesheet (source of truth for the generated HTML) |
| `assets/contact-sheet.png` | optional three-board contact sheet |

## What this package is not

- **Not a rename.** No file in `web/`, `app/`, `tests/`, `README.md`, or the launchers was changed.
- **Not a name decision.** The user chooses; T03 records no winner.
- **Not legal clearance.** The trademark screen is approximate and dated; domain checks are inconclusive in this sandbox (synthetic DNS).
- **Not a pricing page.** Price bands are labelled hypotheses; there is no checkout, paywall, licence check, or feature gate.
- **Not a redesign.** The magazine visual language (paper / ink / terracotta, serif + mono) is reused, not replaced.

## How the boards are built

The HTML pages are generated from one template so the three boards and two cards cannot drift apart:

```powershell
python tools\brand\build_brand_pages.py     # writes boards/*.html, concept-cards/*.html, comparison.html
python tools\brand\render_brand_boards.py   # renders the PNGs with headless Edge
python tools\brand\check_brand_options.py   # validates files, fields, scores, disclaimers, claims, links, scope
python tools\brand\check_brand_options.py --self-test
python tools\brand\make_contact_sheet.py    # optional; needs Pillow
```

`assets/brand-board.css` is the source of truth for the board styling; it is inlined into each generated HTML so every board is self-contained.

## What T08 will do after the user chooses

- Read the chosen direction, the copy matrix, and the tokens.
- Write `docs/brand/final/brand-spec.md` and rename the user-visible surfaces (after T07/Lead coordination).
- Regenerate the icons.
- Verify regression/E2E and old sessions.
- **Not** change layout, scoring, schema, tests, payment, or historical docs.

T08 must not start from this package alone — see [`handoff/t08-brief.md`](handoff/t08-brief.md) §1.
