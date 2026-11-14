# 有谱 YOUPU — Final Brand Spec (locked)

**Status:** locked implementation contract. Every user-visible brand string in the product is a
copy of a slot in this file. Do not paraphrase, re-punctuate, or "improve" any value here.
**Chosen by:** the user, recorded as **D-32** in `delivery-bundles/feedback-round/decisions.md`
(2026-11-12). This file is the implementation copy required by **D-33**.
**Consumed from:** T03 `docs/brand/options/` — concept card
[`you-pu.md`](../options/concept-cards/you-pu.md), the approved wording in
[`packaging/privacy-angle.md`](../options/packaging/privacy-angle.md), packaging route
[`route-a-tool.md`](../options/packaging/route-a-tool.md), and
[`handoff/brand-tokens.md`](../options/handoff/brand-tokens.md).
**Implemented by:** T08, branch `feedback-round/T08-brand-implementation`, base
`c98e495ad159a40fb4948c202df66015e5ba6381` (T01–T07 integration).

---

## 1. The decision

| Field | Locked value | Note |
|---|---|---|
| Chinese primary name | `有谱` | Displayed in serif as the primary name. |
| English kicker | `YOUPU` | Mono, uppercase, letterspaced. **A kicker, not a co-name**: it never replaces the Chinese name and is never translated. |
| Slogan | `心里有谱，上场不慌。` | Full-width comma, closing `。` included. One line. |
| Descriptor | `有谱·语音面试` | The product category, not the brand name; shown as the page h1/title/meta category. |
| Lockup order | Chinese primary + small English kicker | Kicker sits in the mono metadata slot (kicker line, footer), never inline with the serif name. |
| Packaging route | **A — functional tool** | Free local app + bring-your-own key. No payment, checkout, paywall, pricing page, trial timer, or licence check in this round. |
| Direction class | D2 (Chinese + English kicker) from the T08 plan matrix | Mark = supplied 3D loop logo, not a glyph; title = `{BRAND_ZH} · {descriptor}`. |

### Trademark caveat (pre-launch gate, not a code gate)

`有谱` has a class-42 registration and a known music/tablature app (`有谱么`). A formal
trademark search is required **before public launch**; the fallback name is `小场面`.
This repository contains **no claim of trademark clearance** and no copy may imply one.
Do not add "™", "®", or "已注册" anywhere.

## 2. Slot map (canonical strings)

`${date}` and `${role}` below are the existing runtime interpolations of the share page; the
surrounding text is literal. Every other slot is a fixed string.

| Slot | Value (exact) | Where it is used |
|---|---|---|
| `S1 BRAND_ZH` | `有谱` | `.brand-text b` (setup + history), `<title>`s, footer, report strings, brand page `<h1>` |
| `S2 BRAND_EN` | `YOUPU` | Mono kickers, footer lockup, icon/alt metadata |
| `S3 SLOGAN` | `心里有谱，上场不慌。` | Setup `.mast-dek`, brand-page hero `.dek`; never inside `META_DESC` |
| `S4 LOGO_MARK` | `/assets/brand/logo-96.webp` | Header locks, share masthead, brand-page hero; source is `docs/brand/final/source/youpu-logo.png` |
| `S5 POSITIONING` | `一场真实的模拟面试，加一份能改的复盘。` | Brand-page hero paragraph (route-A promise, verbatim) |
| `S6 INDEX_TITLE` | `有谱·语音面试` | `web/index.html` `<title>` and `og:title` |
| `S7 INDEX_KICKER` | `YOUPU · 语音面试` | Setup `.mast-kicker` |
| `S7b HISTORY_KICKER` | `YOUPU · 面试记录` | `#screen-history` `.mast-kicker` |
| `S8 META_DESC` | `有谱：跑在你自己电脑上的语音模拟面试练习器。面试官会追问、打断、施压，练完有复盘和历史趋势。不用注册，记录和 Key 只在本机。` | `index.html` / `share.html` / `brand.html` meta + `og:description` |
| `S9 SHARE_TITLE` | `有谱 · 面试复盘` | `web/share.html` `<title>` initial value |
| `S10 SHARE_KICKER` | `YOUPU · 面试复盘 · ${date}` | `#mast-kicker` literal in `web/share.js` |
| `S11 SHARE_TAB` | `有谱 · ${role} · 面试复盘` | `document.title` literal in `web/share.js` |
| `S12 FOOTER_LOCKUP` | `有谱 YOUPU` | `share.html` footer, `brand.html` footer |
| `S13 REPORT_HEADER` | `# 有谱复盘` | Copied-Markdown header in `web/app.js` (both v1 and v2 paths) |
| `S14 SHEET_TOP` | `有谱 · 面试复盘` | Printed report sheet top in `web/app.js` |
| `S15 DISCLAIMER` | `结果仅作参考` | Report/share/brand-page disclaimer; do not add a hiring judgment. |
| `S16 LEGACY_POLICY` | Clean cut | No HTTP redirect, no alias route, no "（原面镜）" suffix. Old name survives only in history docs, archive, FastAPI title, and the two Lead-owned test assertions. |
| `S17 END_CARD` | `这一场，记在谱上了。` | End-of-interview tape card headline (`#screen-ended h2`). T03 concept-card copy for 有谱; the old line was a 面 pun that no longer lands. |
| `S18 ABOUT_LINK` | `关于有谱` | Setup hero link to `/brand.html` |

Strings that must **not** appear on any T08 surface: `¥`, `￥`, `价格`, `定价`, `购买`,
`订阅`, `支付`, `套餐`, `收费`, `付费`, `免费试用`, `保证`, `包过`, `100%`, `完全离线`,
`绝对安全`, and any "原名 / 原面镜 / 前身" transitional suffix.

## 3. Copy surfaces

| # | Surface | File | Slot |
|---|---|---|---|
| 1 | Page title, meta description, theme colour, OG, icons | `web/index.html` head | `S6`, `S8` |
| 2 | Header mark + name (setup) | `web/index.html` `.brand-lockup` | `S4`, `S1` |
| 3 | Header mark + name (history) | `web/index.html` `#screen-history .brand-lockup` | `S4`, `S1` |
| 4 | Setup masthead | `web/index.html` `.mast-kicker` + `<h1>` + `.mast-dek` | `S7`, descriptor, `S3` |
| 5 | History masthead | `web/index.html` `#screen-history .mast-kicker` | `S7b` |
| 6 | Setup "关于有谱" link | `web/index.html` `.setup-hero` | `S18` + `/brand.html` |
| 7 | End-of-interview tape card | `web/index.html` `#screen-ended h2` | `S17` (disclaimer `S15` unchanged) |
| 8 | Share head/footer | `web/share.html` | `S9`, `S8`, `S12` |
| 9 | Share kicker (runtime) | `web/share.js` `#mast-kicker` literal | `S10` |
| 10 | Share tab title (runtime) | `web/share.js` `document.title` literals | `S11` |
| 11 | Copied Markdown header | `web/app.js` `reportMarkdownLegacy` + `reportMarkdownV2` | `S13` |
| 12 | Printed report sheet top | `web/app.js` `sheetTopHtml` | `S14` |
| 13 | Brand page | `web/brand.html` | `S1`–`S5`, `S8`, `S12`, `S15` |
| 14 | README | `README.md` | `S1`, `S2`, `S3`, descriptor, launcher names |
| 15 | Launchers | `启动有谱.bat`, `停止有谱.bat` | `S1`, `S2` echo |

The launcher **filenames** are renamed by this module (`启动面镜.bat` → `启动有谱.bat`,
`停止面镜.bat` → `停止有谱.bat`). The Lead patches the launcher path in `tests/e2e.py`
and the desktop shortcut after merge. The Edge app-window title follows the `index.html`
`<title>`, so branding follows automatically.

## 4. Visual system (reused, not invented)

No new token is introduced. These are the existing values from `web/style.css:2-20` and
`web/share.css:2-15`:

| Token | Value |
|---|---|
| Paper | `#f3efe7` (page), `#fbf8f2` (card), `#ece5d9` (secondary) |
| Ink | `#181512` |
| Muted / faint | `#6f675c` / `#a49a8b` |
| Rule | `#d8ccba` / `#bfb3a0` |
| Terracotta accent | `#a33f2f` (deep `#7f2f23`, soft `#f0e2d7`) |
| Serif | `"Noto Serif SC","Source Han Serif SC","Songti SC","STSong","SimSun",Georgia,serif` |
| Mono | `"IBM Plex Mono","Cascadia Code",Consolas,monospace` |
| Sans | `"Inter","Segoe UI","Microsoft YaHei",sans-serif` |
| Motion | `cubic-bezier(.2,.7,.2,1)`, 160–420 ms, no bounce, `prefers-reduced-motion` respected |

Rules: the brand name is always serif; `YOUPU` is always mono/uppercase/letterspaced; the
mark is the user-supplied 3D loop logo, displayed at 40 px in headers and 132 px on the
brand page; the masthead keeps kicker → name → rule → hero order.

`.brand-text b` stays 19 px: the name does not change, and the topbar row (面试记录 / 题库 /
模型设置 / 音效 / badge) is the only layout change.

## 5. Logo and icon system

The user supplied a single source: `docs/brand/final/source/youpu-logo.png`
(1967×1870 RGBA). All web marks and icons are generated from it by
[`tools/build_brand_assets.py`](../../../tools/build_brand_assets.py); the
[`make_icons.py`](make_icons.py) file is a compatibility wrapper for the old T08 command.

| Property | Value |
|---|---|
| Transparent marks | `web/assets/brand/logo-{40,96,192,512}.webp` (WebP, alpha, padded 5.5%) |
| App icons | `web/icon-192.png` (exactly 192), `web/icon-512.png` (exactly 512) |
| Favicon | `web/favicon.ico` (16/32/64/128/256) + versioned `web/favicon-20261112.ico` for the window/tab cache |
| Shortcut icon | `web/youpu-app-icon.ico` (16/32/48/64/128 BMP); copied to `%LOCALAPPDATA%\Youpu\app-icon.ico` by `tools/install_desktop_shortcut.ps1` |
| Source preview | [`icon-preview.png`](icon-preview.png) — transparent mark, tile, 16–256 strip |
| Manifest | `web/assets/brand/manifest.json` — source SHA-256, output sizes, bytes |
| Display sizes | header 40 px; share masthead 40 px; brand hero 132 px |
| Palette | paper/ink tile; logo keeps its own orange/blue gradient; terracotta stays the UI accent |

Regeneration: `python tools/build_brand_assets.py` from the project root. The builder is
deterministic; it does not download anything. Pillow is a design-time dependency only.
At 16 px the detailed loop is a recognisable coloured mark rather than a crisp glyph; the
paper tile is what keeps it visible in a taskbar/tab strip.

## 6. Local-first claims (must match T03's matrix)

Checked against the shipped code at `c98e495` — T02 `app/asr.py` (local faster-whisper, audio
decoded in memory, never written to disk, no cloud fallback) and T06 `web/app.js` ASR client.
The brand page must not strengthen any line.

| Claim (exact wording on `brand.html`) | True because |
|---|---|
| `录音只在本机转写，不上传。` | `app/asr.py` local Whisper; no cloud ASR route. |
| `录音只在内存里转写，不落盘。` | `app/asr.py` module contract: bytes decoded in memory, discarded. |
| `不用注册，也没有云端账号。` | No auth, no cloud DB. |
| `面试记录、题库和复盘存在本机 SQLite。` | `app/db.py`, `data/` is gitignored. |
| `Key 用 Windows DPAPI 加密，只保存在本机。` | `app/server.py` settings file, DPAPI-encrypted. |
| `回答文字会发给你自己配置的模型服务，用来追问和评分。` | The configured OpenAI-compatible LLM receives answer text. **Must be disclosed.** |
| `面试官语音由在线语音服务合成，合成结果缓存在本机。` | `app/tts.py` (edge-tts cloud service + local cache). **Must be disclosed.** |
| `本机 Whisper 模型没装时会明确提示，不会悄悄切到云端。` | Health/`runtime_missing`/`model_missing` states in `app/asr.py` + `web/app.js`. |

Forbidden on the brand page and all other T08 surfaces: `100% 离线`, `完全离线`,
`录音绝不上传`, `没有任何人能看到你的数据`, `绝对安全`, `云端同步`, `自动备份`.
The honest summary is: **audio local; LLM text may leave; the interviewer's voice is a
cloud TTS render; the app itself runs on your machine.**

## 7. Training disclaimer

`S15 结果仅作参考` is canonical. The report backend says the same thing in its own sentence. The brand page adds one sentence
that makes the scope explicit: scores are a training reference, not a hiring decision or an
ability verdict. No pass-rate, guarantee, ranking, user-count, testimonial, or customer-logo
claim is allowed anywhere.

## 8. Legacy policy (S16)

- Clean cut: the old name is removed from every visible T08-owned surface in one commit.
- No redirect: the product name is display copy, not a route. `app/server.py` is untouched.
- Old-name occurrences that remain are enumerated in
  [`copy-inventory.md`](copy-inventory.md): history docs, `docs/shots/`, `docs/brand/options/`,
  the FastAPI OpenAPI title, the two Lead-owned test assertions, and (if any) internal
  comments/identifiers.
- `tests/regression.py` (`assert "面镜" in html`) and `tests/e2e.py` (title contains `面镜`,
  launcher path `启动面镜.bat`) are **Lead-owned** (D-11). T08 does not edit them; they stay
  red until the Lead's integration patch, and that is recorded in the T08 change scope.
