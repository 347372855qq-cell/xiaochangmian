"""Build 有谱 brand assets from the single source logo.

Source: docs/brand/final/source/youpu-logo.png
Outputs:
  web/assets/brand/logo-{40,96,192,512}.webp  transparent header/hero marks
  web/icon-{192,512}.png                     rounded paper app icons
  web/favicon.ico                            16/32/64/128/256 favicon
  docs/brand/final/icon-preview.png          contact sheet for review
  web/assets/brand/manifest.json             sizes, bytes, sha256

Run from the repo root:
  python tools/build_brand_assets.py
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "brand" / "final" / "source" / "youpu-logo.png"
OUT = ROOT / "web" / "assets" / "brand"
WEB = ROOT / "web"
FINAL = ROOT / "docs" / "brand" / "final"
PAPER = (243, 239, 231, 255)
INK = (24, 21, 18, 255)


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def square_logo(size: int) -> Image.Image:
    im = Image.open(SOURCE).convert("RGBA")
    bbox = im.getbbox() or (0, 0, im.width, im.height)
    im = im.crop(bbox)
    side = max(im.width, im.height)
    pad = max(1, round(side * 0.055))
    canvas = Image.new("RGBA", (side + pad * 2, side + pad * 2), (0, 0, 0, 0))
    canvas.paste(im, ((canvas.width - im.width) // 2, (canvas.height - im.height) // 2), im)
    return canvas.resize((size, size), Image.LANCZOS)


def app_icon(size: int) -> Image.Image:
    canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    m = max(1, round(size * 0.025))
    draw.rounded_rectangle(
        (m, m, size - m, size - m),
        radius=round(size * 0.22),
        fill=PAPER,
        outline=INK,
        width=max(1, round(size * 0.012)),
    )
    logo = square_logo(round(size * 0.76))
    canvas.alpha_composite(logo, ((size - logo.width) // 2, (size - logo.height) // 2))
    return canvas


def main() -> None:
    if not SOURCE.exists():
        raise SystemExit(f"missing source logo: {SOURCE}")
    OUT.mkdir(parents=True, exist_ok=True)
    FINAL.mkdir(parents=True, exist_ok=True)

    entries = []
    for size in (40, 96, 192, 512):
        img = square_logo(size)
        path = OUT / f"logo-{size}.webp"
        img.save(path, "WEBP", quality=92, method=6)
        entries.append({"file": str(path.relative_to(ROOT)).replace("\\", "/"), "width": size, "height": size, "bytes": path.stat().st_size, "purpose": "transparent logo mark"})

    # True-size app icons use the paper tile; keep the source logo transparent.
    for size in (192, 512):
        img = app_icon(size)
        path = WEB / f"icon-{size}.png"
        img.save(path, "PNG", optimize=True)
        entries.append({"file": str(path.relative_to(ROOT)).replace("\\", "/"), "width": size, "height": size, "bytes": path.stat().st_size, "purpose": "app icon"})

    sizes = (16, 32, 64, 128, 256)
    ico = app_icon(256)
    ico.save(WEB / "favicon.ico", format="ICO", sizes=[(s, s) for s in sizes])
    # Versioned copy for Chromium/Edge's aggressive favicon cache; the app
    # window title icon uses the page favicon.
    ico.save(WEB / "favicon-20261112.ico", format="ICO", sizes=[(s, s) for s in sizes])
    entries.append({"file": "web/favicon.ico", "width": 256, "height": 256, "bytes": (WEB / "favicon.ico").stat().st_size, "purpose": "multi-size favicon"})
    entries.append({"file": "web/favicon-20261112.ico", "width": 256, "height": 256, "bytes": (WEB / "favicon-20261112.ico").stat().st_size, "purpose": "versioned favicon for window/tab cache"})

    # Windows shell shortcuts prefer conventional BMP frames. Build this from
    # the already-rendered 192px tile (simpler directory than the full icon
    # pipeline) so Explorer accepts the custom shortcut icon. A stable, unique
    # filename avoids the Windows icon-cache keyed to a previous bad path.
    app_sizes = (16, 32, 48, 64, 128)
    app_ico = Image.open(WEB / "icon-192.png").convert("RGBA").resize((128, 128), Image.LANCZOS)
    app_ico.save(WEB / "youpu-app-icon.ico", format="ICO", sizes=[(s, s) for s in app_sizes], bitmap_format="bmp")
    entries.append({"file": "web/youpu-app-icon.ico", "width": 128, "height": 128, "bytes": (WEB / "youpu-app-icon.ico").stat().st_size, "purpose": "Windows shortcut/app icon (BMP frames)"})

    # Review sheet: source logo + app tile + 16/32/64 favicon renders.
    sheet = Image.new("RGBA", (1200, 520), PAPER)
    draw = ImageDraw.Draw(sheet)
    draw.text((40, 28), "有谱 YOUPU / brand assets", fill=INK)
    sheet.alpha_composite(square_logo(260), (40, 100))
    sheet.alpha_composite(app_icon(180), (350, 130))
    x = 600
    for s in (16, 32, 64, 128, 256):
        icon = app_icon(s)
        sheet.alpha_composite(icon, (x, 160 + (256 - s) // 2))
        draw.text((x, 440), f"{s}px", fill=INK)
        x += s + 28
    sheet.save(FINAL / "icon-preview.png", "PNG", optimize=True)

    manifest = {
        "brand": "有谱 YOUPU",
        "source": str(SOURCE.relative_to(ROOT)).replace("\\", "/"),
        "source_sha256": sha(SOURCE),
        "source_bytes": SOURCE.stat().st_size,
        "builder": "tools/build_brand_assets.py",
        "entries": entries,
        "favicon_sizes": list(sizes),
        "app_ico_sizes": list(app_sizes),
        "app_ico_encoding": "bmp",
    }
    manifest_path = OUT / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
