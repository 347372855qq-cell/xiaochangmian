# T08 Brief — Rename Implementation (not started)

**Status:** blocked. **Do not start T08 from this file.** T08 starts only when the user's choice is recorded in `decisions.md` and `docs/brand/final/brand-spec.md` (D-15), and the Lead confirms the surface ownership below.
**Prepared by:** T03
**Date:** 2026-11-12

---

## 1. Inputs T08 will consume

| Input | Path | Use |
|---|---|---|
| Chosen direction brief | `docs/brand/options/directions/0X-*.md` | name, slogan, positioning, tone, UI copy |
| Chosen board (if boarded) | `docs/brand/options/boards/*.png` + `.html` | visual target |
| Concept card (if chosen) | `docs/brand/options/concept-cards/*.png` + `.md` | visual target |
| Copy matrix | `docs/brand/options/handoff/copy-matrix.md` | every surface, current → proposed |
| Brand tokens | `docs/brand/options/handoff/brand-tokens.md` | palette, type, mark, icons |
| Privacy claims | `docs/brand/options/packaging/privacy-angle.md` | approved wording only |
| User decision | `decisions.md` + `docs/brand/final/brand-spec.md` | the only source of the canonical name |

**If any of these is missing, stop and ask the Lead.** Do not invent a name, a slogan, or a privacy line.

## 2. What T08 may change

Copy-only edits, after T07 is finished:

- `web/index.html` — title, header lockup, mark glyph, masthead kicker, end-card headline (keep the end-card disclaimer).
- `web/share.html` — title, masthead kicker, footer.
- `web/app.js` — **copy literals only** (Markdown title, report sheet header ×2) per D-10. No logic, no selectors, no report schema.
- `web/share.js` — **copy literals only** (masthead line) per D-10.
- `web/favicon.ico`, `web/icon-192.png`, `web/icon-512.png` — regenerate with the chosen glyph.
- `README.md` — brand name, screenshots if needed, the same promise and privacy wording.
- `启动面镜.bat` / `停止面镜.bat` — rename + echo, only after the Lead confirms the test path update (D-18 / D-11).
- CSS comments in `web/style.css`, `web/share.css` — comments only; no layout changes.

## 3. What T08 must not change

- Layout, spacing, grid, type scale, palette, motion — the magazine language is fixed.
- Scoring, report schema, prompts, scoring bands, history/trend logic.
- `tests/regression.py`, `tests/e2e.py` — Lead-owned (D-11).
- `app/server.py` API title — internal, owned by T02/T05.
- Any payment, checkout, paywall, licence check, or pricing page.
- Historical docs (`docs/design/**`, `docs/ui-concepts/**`, `docs/user-testing/**`, `docs/qa/**`).
- Existing sessions/reports in `data/` — never rewrite user data.

## 4. Order of work

1. Read the chosen direction + copy matrix + privacy claims.
2. Write the canonical spec to `docs/brand/final/brand-spec.md` (name, pinyin, English co-name or “none”, slogan, descriptor, disclaimer, mark description, copy matrix as implemented).
3. Generate the icons from the mark spec (192/512, favicon), check them at 100% and 32 px.
4. Edit `web/index.html`, `web/share.html`; then the copy literals in `web/app.js` / `web/share.js` (after T07).
5. Update `README.md`.
6. Rename the launchers **only after** the Lead has the test path update ready.
7. Run the full verification below.
8. Hand back with the diff and a screenshot of setup + report + share.

## 5. Verification

- `python -m py_compile app\server.py app\engine.py app\llm.py app\tts.py app\db.py` (no change expected; sanity only).
- `node --check web\app.js` and `node --check web\share.js`.
- `python tests\regression.py` — must return to the 28/28 baseline after the Lead's assertion patch.
- `python tests\e2e.py` — must return to the 29/29 baseline after the Lead's assertion + launcher patch.
- No mixed names: grep for the old name in user-visible files; expected hits only in history docs and (temporarily) the Lead-owned test assertions.
- Old sessions still readable: open a pre-rename report and a pre-rename share page.
- Share page: title, masthead, footer, disclaimer.
- Icons: favicon, 192, 512, and the in-app 36 px circle.
- Copy audit: every privacy sentence matches `privacy-angle.md`; no forbidden claim.
- No `%` / `¥` price strings in product UI (pricing is not part of T08).

## 6. Ownership warnings

| Surface | Risk | Required action |
|---|---|---|
| `tests/regression.py:257`, `tests/e2e.py:159,228` | suite goes red after rename | Lead's integration patch before merge (D-11) |
| `启动面镜.bat` / `停止面镜.bat` | `tests/e2e.py:228` reads the filename | Lead updates the path in the same change as the rename |
| `app/server.py:73` | internal API title; not user-visible | optional; coordinate with T02/T05 |
| `README.md` | de facto product page | T08 per D-18 |
| `web/app.js` / `web/share.js` | owned by T06/T07 until they finish | T08 after T07, copy literals only (D-10) |

## 7. Rollback

The rename is a copy + icon change. To roll back: revert the T08 commit; no data migration is involved. Do not rename `data/` or the database.

## 8. Questions T08 must not answer alone

1. Does the user want the pinyin kicker (`NO BIG DEAL`, `POISE`, `SHIYIN`, `YOUPU`) or a plain Chinese kicker?
2. Does the user want the English co-name visible anywhere, or Chinese-only?
3. When should the launcher files be renamed — same release or a later one?
4. Is a compatibility alias needed for the old report/share URLs? (Answer: no URL contains the name; the share page is generated with the current brand.)
