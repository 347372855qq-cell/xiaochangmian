"""Build an optional contact sheet of the three boards (needs Pillow).

    python tools/brand/make_contact_sheet.py

Writes docs/brand/options/assets/contact-sheet.png. If Pillow is missing, prints a
clear skip and exits 0 so the rest of the package is unaffected.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
BASE = ROOT / "docs" / "brand" / "options"
BOARDS = [
    ("02 小场面 · NO BIG DEAL · 4.15", "boards/xiao-chang-mian.png"),
    ("01 底气 · POISE · 4.05", "boards/diqi.png"),
    ("03 试音 · SHIYIN · 3.95", "boards/shi-yin.png"),
]
PANEL_W = 512
PAD = 26
TITLE_H = 64
CAP_H = 34


def font(size: int):
    from PIL import ImageFont
    for name in ("msyh.ttc", "simhei.ttf", "NotoSerifSC-VF.ttf"):
        path = Path(r"C:\Windows\Fonts") / name
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size)
            except OSError:
                continue
    return ImageFont.load_default()


def main() -> int:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("skip: Pillow is not installed (contact sheet is optional)")
        return 0

    panels = []
    for caption, rel in BOARDS:
        path = BASE / rel
        if not path.exists():
            print(f"skip: missing {rel}; run render_brand_boards.py first")
            return 0
        with Image.open(path) as im:
            ratio = PANEL_W / im.width
            panels.append((caption, im.convert("RGB").resize((PANEL_W, int(im.height * ratio)))))

    panel_h = max(p.height for _, p in panels)
    width = PAD * 2 + PANEL_W * len(panels) + PAD * (len(panels) - 1)
    height = TITLE_H + panel_h + CAP_H + PAD * 2
    sheet = Image.new("RGB", (width, height), (243, 239, 231))
    draw = ImageDraw.Draw(sheet)
    draw.text((PAD, 20), "T03 · 三张整版 · 2026-11-12 · options only, not the final name",
              fill=(24, 21, 18), font=font(22))
    x = PAD
    for caption, panel in panels:
        sheet.paste(panel, (x, TITLE_H))
        draw.rectangle([x, TITLE_H, x + panel.width - 1, TITLE_H + panel.height - 1], outline=(191, 179, 160))
        draw.text((x, TITLE_H + panel.height + 8), caption, fill=(111, 103, 92), font=font(16))
        x += PANEL_W + PAD
    out = BASE / "assets" / "contact-sheet.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)
    print(f"ok {out.relative_to(ROOT)} {sheet.width}x{sheet.height} {out.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
