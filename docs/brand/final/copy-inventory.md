# Copy inventory — old brand → 有谱 YOUPU

> **2026-11-12 update:** S4 is now the user-supplied 3D loop logo
> (`/assets/brand/logo-96.webp`), not the `谱` glyph. `.brand-mark` spans were replaced by
> `.brand-logo` images; icon/asset rows below describe the previous glyph construction and
> are superseded by `docs/brand/final/README.md` + `web/assets/brand/manifest.json`.

**Status:** implemented by T08 on branch `feedback-round/T08-brand-implementation`.
**Scope:** every brand string T08 owns, located in the **post-T07** files (base
`c98e495`), not the planning baseline. Line numbers are for navigation only; the values are
canonical and are asserted by `tests/test_ui_brand.py`.
**Canonical source:** [`brand-spec.md`](brand-spec.md) §2. Old name = `面镜` /
`MIRROR INTERVIEW` / `Mirror Interview`.

## 1. In scope — changed strings

| # | File | Location / selector | Old | New | Slot |
|---|---|---|---|---|---|
| 1 | `web/index.html` | `<title>` | `面镜 · 语音模拟面试` | `有谱·语音面试` | `S6` |
| 2 | `web/index.html` | `.brand-mark` (setup) | `面` | `谱` | `S4` |
| 3 | `web/index.html` | `.brand-text b` (setup) | `面镜` | `有谱` | `S1` |
| 4 | `web/index.html` | `.brand-mark` (`#screen-history`) | `面` | `谱` | `S4` |
| 5 | `web/index.html` | `.brand-text b` (`#screen-history`) | `面镜` | `有谱` | `S1` |
| 6 | `web/index.html` | setup `.mast-kicker` | `MIRROR INTERVIEW · 语音模拟面试` | `YOUPU · 语音面试` | `S7` |
| 7 | `web/index.html` | setup `<h1>` | `语音模拟面试` | `有谱·语音面试` | descriptor |
| 8 | `web/index.html` | setup hero, new `.mast-dek` | — (absent) | `心里有谱，上场不慌。` | `S3` |
| 9 | `web/index.html` | setup hero, new `.brand-about` link | — (absent) | `关于有谱` → `/brand.html` | `S18` |
| 10 | `web/index.html` | history `.mast-kicker` | `MIRROR INTERVIEW · 面试记录` | `YOUPU · 面试记录` | `S7b` |
| 11 | `web/index.html` | `#screen-ended h2` | `这场面完了。` | `这一场，记在谱上了。` | `S17` |
| 12 | `web/share.html` | `<title>` | `面镜 · 面试复盘` | `有谱 · 面试复盘` | `S9` |
| 13 | `web/share.html` | `#mast-kicker` initial text | `MIRROR INTERVIEW · 面试复盘` | `YOUPU · 面试复盘` | `S10` base |
| 14 | `web/share.html` | `.page-foot` first span | `面镜 Mirror Interview` | `有谱 YOUPU` | `S12` |
| 15 | `web/share.html` | `.page-foot`, new link | — (absent) | `关于有谱` → `brand.html` | `S18` |
| 16 | `web/share.js` | `#mast-kicker` literal (was line 432) | `` `MIRROR INTERVIEW · 面试复盘 · ${dateText(...)}` `` | `` `YOUPU · 面试复盘 · ${dateText(...)}` `` | `S10` |
| 17 | `web/share.js` | `document.title` literals (was lines 376, 439) | `` `${role} · 面试复盘` `` | `` `有谱 · ${role} · 面试复盘` `` | `S11` |
| 18 | `web/app.js` | `reportMarkdownLegacy` header (was line 2493) | `# 面镜复盘` | `# 有谱复盘` | `S13` |
| 19 | `web/app.js` | `reportMarkdownV2` header (was line 2518) | `# 面镜复盘` | `# 有谱复盘` | `S13` |
| 20 | `web/app.js` | `sheetTopHtml` span (was line 2656) | `面镜 · 面试复盘` | `有谱 · 面试复盘` | `S14` |
| 21 | `README.md` | `<h1>` + tagline | `# 面镜 Mirror Interview` | `# 有谱 YOUPU` + slogan/descriptor | `S1`, `S2`, `S3` |
| 22 | `README.md` | usage / stop lines | `启动面镜.bat`, `停止面镜.bat` | `启动有谱.bat`, `停止有谱.bat` | filenames |
| 23 | `启动面镜.bat` → `启动有谱.bat` | filename + new banner echo | old filename, no banner | `启动有谱.bat`, echo `有谱 YOUPU · 语音面试` | `S1`, `S2` |
| 24 | `停止面镜.bat` → `停止有谱.bat` | filename + echo | `正在停止面镜本地服务...` | `正在停止有谱本地服务...` | `S1` |
| 25 | `web/brand.html` | new page | — | `S1`–`S5`, `S8`, `S12`, `S15` | — |
| 26 | `web/favicon.ico`, `web/icon-192.png`, `web/icon-512.png` | binaries | glyph `面` | glyph `谱` | `S4` |
| 27 | `docs/brand/final/*` | new assets/spec | — | — | — |

`S15 结果仅作参考` is **not** in this table on purpose: it is owned by the report/share layer and applies wherever a score or disclaimer is shown.
by the report wording.

## 2. Deliberately unchanged

| Surface | Why |
|---|---|
| `web/index.html` call-screen `.avatar` glyph `面` | It is the interviewer's avatar (面试官), not the brand mark. Putting the brand glyph on the interviewer's face would be wrong. |
| `web/app.js` line 1 banner comment, `web/share.js` line 1 banner comment, `web/style.css:1`, `web/share.css:1` | Internal comments, not user-visible. The plan explicitly says not to spend diff on them. |
| `MIRROR_*` environment variables, `mirror-pcm-tap` worklet, `MirrorPcmTap` class | Internal identifiers/config protocol; renaming them would break T02/T06 contracts and user settings. |
| `docs/brand/options/**` (T03) | Historical options record; must not be rewritten. |
| `docs/shots/**` screenshots | Outside ownership; refreshed separately if the Lead asks. |
| `docs/design/**`, `docs/ui-concepts/**`, `docs/user-testing/**`, `docs/qa/**` | Historical records of the old brand. |

## 3. Out of scope — old name remains (flag to Lead)

| File | Occurrence | Owner / reason |
|---|---|---|
| `tests/regression.py:257` | `assert "面镜" in html, "index missing brand"` | **Lead**, per D-11. Will fail until patched to `有谱`. |
| `tests/e2e.py:159` | `"面镜" in setup["title"]` | **Lead**, per D-11. |
| `tests/e2e.py:228` | `ROOT / "启动面镜.bat"` | **Lead**, patches the launcher path to `启动有谱.bat` after merge. Until then the E2E run aborts at this line (file missing). |
| `app/server.py` | FastAPI title `Mirror Interview` | Internal API title, not user-visible; owned by T02/T05 per the plan. |
| `run_server.py:3` | docstring says "Launched by 启动面镜.bat" | Not owned by T08; one-line docstring follow-up for the Lead after the rename. |
| `run_tests.bat:4,8` | echo `Mirror Interview regression/e2e suite` | Unowned test launcher; T03 marked low priority. |
| `.gitignore:1`, `LICENSE:3`, `requirements-asr.txt:1` | "Mirror Interview" in comments/copyright | Repository metadata/comments; the MIT copyright line is not a rename target. |
| `app/asr.py`, `app/db.py`, `app/engine.py`, `app/__init__.py` | module docstrings/comments | Backend, not owned by T08. |
| `tools/brand/**`, `docs/brand/options/**` | generator comments / option material | T03-owned history. |

## 4. Residual audit

A grep-based audit after implementation is in the T08 `change-scope.md` §Out of scope. The
rule: **zero old-name occurrences in T08-owned user-visible strings**; every remaining
occurrence is in the table above.
