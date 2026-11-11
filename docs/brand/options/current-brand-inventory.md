# Current Brand Inventory — T03

**Purpose:** every live brand surface and visual token that a future rename (T08) must know about, with `file:line` evidence from the execution baseline `4c8a1bd`.
**Status:** inventory only. Nothing in this file was changed by T03.
**Date:** 2026-11-12

---

## 1. Live brand strings

| Surface | File:line | Current value |
|---|---|---|
| Page title (setup) | `web/index.html:6` | `面镜 · 语音模拟面试` |
| Header mark | `web/index.html:28` | black circle with `面` |
| Header name | `web/index.html:29` | `面镜` |
| Masthead kicker | `web/index.html:40` | `MIRROR INTERVIEW · 语音模拟面试` |
| Hero headline | `web/index.html:41` | `语音模拟面试` |
| End-card headline | `web/index.html:162` | `这场面完了。` |
| End-card footer | `web/index.html:168` | `训练参考，不是能力判定` |
| Share page title | `web/share.html:6` | `面镜 · 面试复盘` |
| Share masthead kicker | `web/share.html:16` | `MIRROR INTERVIEW · 面试复盘` |
| Share footer | `web/share.html:23` | `面镜 Mirror Interview` |
| Markdown export title | `web/app.js:1155` | `# 面镜复盘` |
| Report sheet header | `web/app.js:1247`, `web/app.js:1280` | `面镜 · 面试复盘` |
| Share JS masthead | `web/share.js:79` | `` `MIRROR INTERVIEW · 面试复盘 · ${date}` `` |
| Share JS file comment | `web/share.js:1` | `面镜 · 面试复盘分享页（自有实现，MIT）` |
| Front-end file comment | `web/app.js:1` | `Mirror Interview — front-end controller.` |
| Internal API title | `app/server.py:73` | `FastAPI(title="Mirror Interview")` |
| Launcher names | repo root | `启动面镜.bat`, `停止面镜.bat` |
| Stop echo | `停止面镜.bat` | `正在停止面镜本地服务...` |
| Test harness echo | `run_tests.bat:4,8` | `Mirror Interview regression suite` |
| Regression assertion | `tests/regression.py:257` | `assert "面镜" in html` |
| E2E assertions | `tests/e2e.py:159`, `tests/e2e.py:228` | title contains `面镜`; reads `启动面镜.bat` |
| Favicon / icons | `web/favicon.ico`, `web/icon-192.png`, `web/icon-512.png` | `面` mark |

**History, not rewrite targets:** `docs/design/**`, `docs/ui-concepts/**`, `docs/user-testing/**`, `docs/qa/**` mention the old name and document the old brand. They stay as history.

---

## 2. Visual tokens (keep — the brand layer must not redesign these)

From `web/style.css:2-20`:

| Token | Value | Use |
|---|---|---|
| `--paper` | `#f3efe7` | page paper |
| `--paper-2` | `#ece5d9` | secondary paper |
| `--paper-3` | `#fbf8f2` | card / field paper |
| `--ink` | `#181512` | text, rules, dark buttons |
| `--muted` | `#6f675c` | secondary text |
| `--faint` | `#a49a8b` | tertiary text, placeholders |
| `--rule` | `#d8ccba` | hairlines |
| `--rule-2` | `#bfb3a0` | stronger hairlines |
| `--accent` | `#a33f2f` | terracotta accent |
| `--accent-deep` | `#7f2f23` | deep terracotta |
| `--accent-soft` | `#f0e2d7` | accent wash |
| `--green` | `#5f7a5b` | status / secondary accent |
| serif | `"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif` | mastheads, body |
| sans | `"Inter","Segoe UI","Microsoft YaHei",sans-serif` | form labels, UI |
| mono | `"IBM Plex Mono","Cascadia Code",Consolas,monospace` | kickers, metadata, numbers |

**Typography behaviour:** serif masthead + mono kicker in uppercase with wide letter-spacing + numbered sections (`01`, `02` …) + thin rules + restrained motion (`--ease:cubic-bezier(.2,.7,.2,1)`). The setup screen is a centred masthead over a 01/02 form; the call screen is a two-column interviewer/caption spread; the report is a paper sheet with a huge serif score, a reference band, and 下一遍怎么改 (`docs/shots/setup.png`, `docs/shots/call.png`, `docs/shots/report.png`).

T03's boards reuse exactly these tokens. One direction-specific accent variation is allowed per board; no new colour system is introduced.

---

## 3. Current packaging facts

| Fact | Evidence | Implication |
|---|---|---|
| Free MIT desktop app, no account, no cloud DB, no payment | `LICENSE`, `README.md`, `app/db.py`, `app/server.py` | the offer is invisible today; packaging is a copy/story problem before it is a pricing problem |
| Bring-your-own OpenAI-compatible key | `web/index.html:176-192` (`API Key`, Base URL, model) | the user pays the model vendor directly (~¥0.2–0.5/session, `web/index.html:190`) |
| Key stored locally | `app/server.py:31` (`data/settings.json`), `web/index.html:189` (`Key 只保存在本机。`) | a true local-first claim, safe to repeat |
| SQLite + audio cache local | `app/db.py:18-20` (`data/mirror.db`), `app/tts.py:18` (`data/audio`) | local storage is real, but see the ASR/TTS caveats below |
| ASR currently in-browser | `web/app.js:774` (`window.SpeechRecognition \|\| window.webkitSpeechRecognition`) | **audio may leave the machine today**; “录音不上传” is not yet true. T02/T06 replace this with local Whisper |
| Interviewer TTS is cloud-generated | `app/tts.py:1` (`edge-tts ... with a local audio cache`) | interviewer text is sent to Microsoft's TTS service; never claim the whole session is offline |
| No pricing page, no checkout, no paywall | repository-wide | no payment code may be added by T03/T08 |
| Cost note buried in the settings drawer | `web/index.html:190` | a packaging opportunity: make the cost per session part of the offer |

**Honesty rule for all packaging copy:** audio local is a **target state after T02/T06**; text goes to the model provider the user configured; interviewer audio is synthesised by a cloud TTS service. “100% offline” is false unless the user runs a local model. See `packaging/privacy-angle.md`.

---

## 4. Brand surfaces and owners (cross-module risk)

| Surface | File | Current owner | T08 owns? | Action |
|---|---|---|---|---|
| Setup title / lockup / masthead | `web/index.html` | T07/T08 | yes | T08 |
| End card | `web/index.html` | T07/T08 | yes | T08 |
| Share title / masthead / footer | `web/share.html` | T07/T08 | yes | T08 |
| Report sheet + Markdown export | `web/app.js` | T06/T07 | allowed by D-10 (copy-only) | T08 after T07 |
| Share JS masthead | `web/share.js` | T07 | allowed by D-10 (copy-only) | T08 after T07 |
| CSS comments | `web/style.css`, `web/share.css` | T06/T07/T08 | yes | T08 (comments only) |
| Icons / favicon | `web/favicon.ico`, `web/icon-192.png`, `web/icon-512.png` | T08 | yes | T08 |
| README | `README.md` | unowned | yes per D-18 | T08 |
| Launcher filenames / echoes | `启动面镜.bat`, `停止面镜.bat` | unowned | yes per D-18 | T08, after the user's name choice |
| Test echoes | `run_tests.bat` | unowned | no | low priority; Lead |
| Internal API title | `app/server.py:73` | T02/T05 | no | internal; optional |
| Legacy brand assertions | `tests/regression.py:257`, `tests/e2e.py:159,228` | Lead (D-11) | no | Lead patches after T08 |
| Historical docs | `docs/design/**` etc. | history | no | do not rewrite |

D-10 and D-18 already resolve the two gaps T03 was asked to flag (JS copy and launcher/README). The remaining gap is the **test assertions**, owned by the Lead per D-11. T03 does not edit any of these surfaces; it documents them in `handoff/copy-matrix.md`.

---

## 5. Why the current name underperforms (research summary)

1. **「面镜」 is not a natural Chinese word** — it reads as “face mirror” only after explanation, and `面` can also read as “noodle/face”.
2. **“Mirror Interview” is generic and crowded** — HiringMirror, 魔镜, FutureMirror, Mirror AI, 对面面试.
3. **“Second take” is occupied** — HiringMirror's core promise.
4. **No category descriptor or commercial promise** — “语音模拟面试” describes the feature, not the value.
5. **The commercial model is invisible** — users see an API-key form before they see a reason to trust or pay.
6. **The old surfaces are incomplete for a rename** — see §4.

The five new directions in `directions/` deliberately leave this territory rather than repaint the mirror.
