# Copy Matrix — current string → proposed string

**For:** T08 (rename implementation), after the user's choice is recorded in `decisions.md`.
**Status:** proposals only. **No string below has been changed in the repository.**
**Date:** 2026-11-12

The three columns on the right are the three boarded directions. If the user chooses a concept card (话搭子 / 有谱), use the “card” column at the end and ask the Lead to confirm the surface list.

| # | Surface | File:line (baseline) | Current string | Owner | 小场面 | 底气 | 试音 |
|---|---|---|---|---|---|---|---|
| 1 | Page title | `web/index.html:6` | `面镜 · 语音模拟面试` | T08 | `小场面 · AI 语音模拟面试` | `底气 · AI 语音模拟面试` | `试音 · AI 语音模拟面试` |
| 2 | Header mark glyph | `web/index.html:28` | `面` in a black circle | T08 | `场` (tiny stage) | `底` (seal) | `音` or level bars |
| 3 | Header name | `web/index.html:29` | `面镜` | T08 | `小场面` | `底气` | `试音` |
| 4 | Masthead kicker | `web/index.html:40` | `MIRROR INTERVIEW · 语音模拟面试` | T08 | `NO BIG DEAL · 语音模拟面试` | `POISE · 语音模拟面试` | `SHIYIN · 语音模拟面试` |
| 5 | Hero headline | `web/index.html:41` | `语音模拟面试` | T08 | keep | keep | keep |
| 6 | End-card headline | `web/index.html:162` | `这场面完了。` | T08 | `这场，小场面。` | `这场练完了。` | `试音结束。听听刚才的自己。` |
| 7 | End-card footer | `web/index.html:168` | `训练参考，不是能力判定` | T08 | keep | keep | keep |
| 8 | Share page title | `web/share.html:6` | `面镜 · 面试复盘` | T08 | `小场面 · 面试复盘` | `底气 · 面试复盘` | `试音 · 面试复盘` |
| 9 | Share masthead | `web/share.html:16` | `MIRROR INTERVIEW · 面试复盘` | T08 | `NO BIG DEAL · 面试复盘` | `POISE · 面试复盘` | `SHIYIN · 面试复盘` |
| 10 | Share footer | `web/share.html:23` | `面镜 Mirror Interview` | T08 | `小场面 · AI 语音模拟面试` | `底气 · AI 语音模拟面试` | `试音 · AI 语音模拟面试` |
| 11 | Markdown export title | `web/app.js:1155` | `# 面镜复盘` | T08 (D-10) | `# 小场面复盘` | `# 底气复盘` | `# 试音复盘` |
| 12 | Report sheet header | `web/app.js:1247` | `面镜 · 面试复盘` | T08 (D-10) | `小场面 · 面试复盘` | `底气 · 面试复盘` | `试音 · 面试复盘` |
| 13 | Report sheet header (2nd) | `web/app.js:1280` | `面镜 · 面试复盘` | T08 (D-10) | `小场面 · 面试复盘` | `底气 · 面试复盘` | `试音 · 面试复盘` |
| 14 | Share JS masthead | `web/share.js:79` | `MIRROR INTERVIEW · 面试复盘 · ${date}` | T08 (D-10) | `NO BIG DEAL · 面试复盘 · ${date}` | `POISE · 面试复盘 · ${date}` | `SHIYIN · 面试复盘 · ${date}` |
| 15 | JS file comments | `web/app.js:1`, `web/share.js:1` | `Mirror Interview …` | T08 (optional) | update comment | update comment | update comment |
| 16 | Icons / favicon | `web/favicon.ico`, `web/icon-192.png`, `web/icon-512.png` | `面` mark | T08 | regenerate | regenerate | regenerate |
| 17 | README | `README.md` | old name throughout | T08 (D-18) | update | update | update |
| 18 | Launcher filenames | `启动面镜.bat`, `停止面镜.bat` | old name + stop echo | T08 (D-18) | rename + echo | rename + echo | rename + echo |
| 19 | API title | `app/server.py:73` | `Mirror Interview` | T02/T05 (internal) | optional | optional | optional |
| 20 | Test harness echo | `run_tests.bat:4,8` | `Mirror Interview regression suite` | Lead | low priority | low priority | low priority |
| 21 | Regression assertion | `tests/regression.py:257` | `assert "面镜" in html` | **Lead (D-11)** | must assert new name | must assert new name | must assert new name |
| 22 | E2E assertion | `tests/e2e.py:159` | title contains `面镜` | **Lead (D-11)** | update | update | update |
| 23 | E2E launcher path | `tests/e2e.py:228` | reads `启动面镜.bat` | **Lead (D-11)** | update filename | update filename | update filename |

## Concept-card strings (if chosen)

| Surface | 话搭子 | 有谱 |
|---|---|---|
| Title | `话搭子 · AI 语音模拟面试` | `有谱 · AI 语音模拟面试` |
| Kicker | `TALK MATE · 语音模拟面试` | `YOUPU · 语音模拟面试` |
| End card | `今天聊完了。` | `这一场，记在谱上了。` |
| Share footer | `话搭子 · 面试陪练` | `有谱 · 面试复盘` |
| Mark glyph | two speech bubbles | staff + note |

## Unowned / cross-owner surfaces — flagged

- **`tests/regression.py:257`, `tests/e2e.py:159,228`** — Lead-owned per D-11. T08 must not edit them; without the Lead's patch the suite stays red after a rename.
- **`app/server.py:73`** — internal title, owned by T02/T05; optional and not user-visible.
- **`run_tests.bat`** — unowned; low priority.

## Do not rewrite

- `docs/design/**`, `docs/ui-concepts/**`, `docs/user-testing/**`, `docs/qa/**` — historical records of the old brand.
- Any existing session/report data.
- `LICENSE` (MIT) and the repository metadata.

## Copy rules for all surfaces

1. The canonical Chinese name is the only name; pinyin may appear in the mono kicker; no invented English brand.
2. Keep the descriptor `AI 语音模拟面试` on the first screen and the share footer.
3. Keep `训练参考，不是能力判定` on the end card and share page.
4. Never rewrite a truthful privacy sentence into a stronger one. Use `packaging/privacy-angle.md`.
5. No “guarantee”, no pass rate, no “best/first”, no hiring judgement.
