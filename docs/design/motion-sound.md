# 有谱 — Motion & Sound Plan

Updated: 2026-11-12
Status: implemented. Scope: desktop app/setup/call/report/share/brand page.

## Principles

- Motion explains state or hierarchy; it never delays reading or input.
- One-shot entrances only. No looping decoration, parallax, or scroll hijacking.
- Every animation uses transform/opacity; nothing that forces layout during the animation.
- `prefers-reduced-motion` disables entrances and chart drawing; content is visible immediately.
- Sound is optional, low-volume, synthesized locally, and never replaces interview audio.
- No sound asset downloads; one tiny module, one mute preference.

## Motion inventory

| Moment | Effect | Timing | Notes |
|---|---|---|---|
| Brand logo (setup/history/share/brand page) | fade + 4px rise + 2° settle, 0.92→1 scale | 650–700 ms, `cubic-bezier(.2,.7,.2,1)` | one-shot on page load; no loop |
| Screen changes | 8px rise + fade | 420 ms | existing `screenIn` |
| Setup masthead | kicker → title → rule stagger | 700 ms, 50/130/220 ms delays | existing |
| Setup panels/start card | 12px rise + fade | 600 ms, 300/420/380 ms delays | existing |
| Logo hover | none | — | avoid distracting the primary action |
| Interviewer avatar ring | slow opacity/scale breath | 4.2 s loop | only while in call; existing |
| Listening wave | 2px bars, 22px peaks | 950 ms loop | only while `wave.on` |
| Captions | 6px rise + fade | 300 ms | per new caption only |
| Slide-in drawers | translateX(105%) → 0 | 320 ms | no bounce |
| Report sheet | 8px rise + fade | 420 ms | per open |
| Score | count-up 0→score | 900 ms, cubic ease-out | existing in app/share |
| Report dimension bars | width grow | 800 ms + stagger | existing |
| Report diagnosis cards | 8px rise + fade | 500 ms, 60 ms stagger, max 5 | added |
| History trend line | stroke draw | 1.1 s, 150 ms delay | data-sourced path; reduced motion static |
| Brand page sections | 14px rise + fade on scroll | 650 ms, 12% threshold | added; one-shot |
| Buttons | press translate 1px, color transition | 100–180 ms | existing |

Not used: looping logo rotation, floating particles, auto-carousels, typewriter text, hover-only
information, scroll-jacking, count-up on every number.

## Sound inventory (Web Audio, no files)

| Cue | When | Sound | Volume |
|---|---|---|---|
| `start` | click 开始面试 | C5→G5 soft two-note | 0.075 / 0.055 |
| `listen` | fresh answer capture starts | short triangle 440 Hz tick | 0.028 |
| `submit` | answer submitted (manual/VAD) | 392→523 Hz soft tick | 0.04 / 0.035 |
| `report` | interview end screen | C5-E5-G5 soft chime | 0.04 each |
| `error` | error banner | 185→120 Hz low thud | 0.045 |
| `toggle` | sound enabled again | short square tick | 0.025 |

- Master gain 0.16; each cue is at most 0.2 s; same cue rate-limited to 180 ms.
- AudioContext is created/resumed only after a user gesture. No autoplay exceptions.
- Mute preference: `localStorage.mi_sfx_enabled` (`0` = off). Default on.
- Two toggles share state: setup topbar `#btn-sound` and call header `#btn-call-sound`.
- Sound never replaces the interviewer TTS; if TTS is unavailable the app stays silent and
  shows a caption/notice (never a system voice).
- The share page and brand page are silent.

## Resource management

| Resource | Size | Loading |
|---|---:|---|
| `docs/brand/final/source/youpu-logo.png` | ~2.0 MB | design source only; never served |
| `web/assets/brand/logo-40.webp` | 2.2 KB | header 1× |
| `web/assets/brand/logo-96.webp` | 6.4 KB | header 2× / share |
| `web/assets/brand/logo-192.webp` | 13.4 KB | brand hero |
| `web/assets/brand/logo-512.webp` | 39.7 KB | large/export only |
| `web/icon-192.png` / `icon-512.png` | 22.5 KB / 109.8 KB | favicon/app icon |
| `web/favicon.ico` | 63.5 KB | tab/taskbar |
| `web/favicon-20261112.ico` | 63.5 KB | versioned window/tab icon |
| `web/youpu-app-icon.ico` | 96.5 KB | Windows shortcut (copied to `%LOCALAPPDATA%\Youpu\app-icon.ico`) |
| `web/sfx.js` | ~4 KB | one script, no audio downloads |
| `web/brand.js` | ~1 KB | brand page only |

Asset build: `python tools/build_brand_assets.py` → deterministic outputs + `manifest.json`
(source SHA-256, dimensions, bytes). Generated binaries and source are committed.

## Verification

- `python tests/test_ui_brand.py` — 165 checks: logo markup/assets/HTTP, icon sizes, sound
  toggle API + localStorage, reduced-motion CSS, brand page 1920/1280, no JS errors.
- `python tests/regression.py` 28/28, `python tests/e2e.py` 29/29.
- Manual: actual audio audible at low volume; close/reopen Edge window to refresh favicon.
