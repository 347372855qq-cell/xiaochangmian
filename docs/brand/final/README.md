# Brand assets — 有谱 YOUPU

Final brand package for the T08 rename. The canonical strings live in
[`brand-spec.md`](brand-spec.md); the old → new surface map lives in
[`copy-inventory.md`](copy-inventory.md). Do not edit a string in a page without updating the
spec first — `tests/test_ui_brand.py` asserts both against each other.

| File | What it is |
|---|---|
| `brand-spec.md` | Locked slot map (`S1`–`S18`), visual tokens, icon geometry, privacy claims, legacy policy, trademark caveat |
| `copy-inventory.md` | Every changed surface (file + selector + old/new), plus the explicit out-of-scope list |
| `make_icons.py` | Design-time Pillow generator for the three shipped icon binaries |
| `icon-preview.png` | Review strip: app icons + the 16/32/64/128 favicon on white + a 4× view of 16 px |
| `brand-page.png` | Full-page screenshot of `/brand.html` at 1440 px wide (magazine-page evidence) |

Shipped browser assets (committed, served from `/` by the existing `StaticFiles` mount):

| Asset | Size | Construction |
|---|---|---|
| `web/icon-512.png` | 512×512 | paper rounded tile + ink border + terracotta disc + paper `谱` |
| `web/icon-192.png` | **exactly 192×192** (the old file was a 256×256 PNG under a 192 name) | same construction |
| `web/favicon.ico` | 16/32/64/128/256 | paper tile + ink `谱` (no disc, for 16 px legibility); every entry rendered natively |

## Regenerating the icons

Prerequisites: Python 3.11 with **Pillow** (12.x is what generated these) and a CJK font.
The generator probes `C:\Windows\Fonts` in this order:

1. `msyhbd.ttc` — Microsoft YaHei Bold (used for the committed assets)
2. `msyh.ttc` — Microsoft YaHei
3. `simhei.ttf` — SimHei
4. `simsun.ttc` — SimSun

```powershell
# from the repository root
python docs\brand\final\make_icons.py
```

It rewrites `web/icon-512.png`, `web/icon-192.png`, `web/favicon.ico` and
`docs/brand/final/icon-preview.png`. Output is deterministic: no randomness, no timestamps,
no network. Pillow is **not** a runtime or test dependency and is not added to
`requirements.txt`; the committed binaries are the source of truth for the app.

## Notes

- The favicon deliberately differs from the app icon: at 16 px the terracotta disc eats the
  pixels `谱` needs, so the tab icon is ink-on-paper. Same glyph, tile, border and palette.
- The in-app `.brand-mark` stays a 36 px ink circle with a paper `谱` (`web/style.css`), which
  is the third rendering of the same glyph. No image asset is used in the app chrome.
- Edge caches favicons aggressively; a hard reload (or a fresh app window) may be needed to see
  the new icon. No cache-busting query is added because `tests/e2e.py` asserts the exact
  `link[rel="icon"][href="/favicon.ico"]` value.
- Trademark: `有谱` has a class-42 registration and a known music app. A formal search is a
  **pre-launch gate**; this repository claims no clearance. Fallback name: `小场面`.
