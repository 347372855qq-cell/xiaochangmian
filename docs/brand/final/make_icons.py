"""Generate the 有谱 YOUPU app icons and favicon from one geometric master.

Design-time script, not a runtime dependency. Pillow only.

    python docs\\brand\\final\\make_icons.py

Writes (relative to the repository root):

    web/icon-512.png     512x512 app icon
    web/icon-192.png     192x192 app icon (true size, not a renamed 256)
    web/favicon.ico      multi-size 16/32/64/128/256 favicon
    docs/brand/final/icon-preview.png   review strip (not shipped to the browser)

Construction (see brand-spec.md §5): a paper rounded tile with an ink border.
The app icon carries the terracotta disc and a paper 谱; the favicon drops the
disc and sets the glyph in ink so 谱 stays as legible as a CJK glyph can at
16 px. Every size is rendered at its final resolution from the same geometry
(supersampled 4x) so nothing is upscaled from a smaller bitmap.

Deterministic: no randomness, no timestamps, no network.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FINAL_DIR = Path(__file__).resolve().parent
ROOT = FINAL_DIR.parents[2]
WEB_DIR = ROOT / "web"

GLYPH = "谱"
PAPER = (243, 239, 231, 255)
INK = (24, 21, 18, 255)
ACCENT = (163, 63, 47, 255)

TILE_INSET = 0.039  # transparent margin around the app-icon tile
FAVICON_INSET = 0.022  # tighter margin: every pixel counts at 16 px
TILE_RADIUS = 0.11  # corner radius, fraction of the side
TILE_BORDER = 0.02  # ink border width, fraction of the side
DISC_DIAMETER = 0.656
APP_GLYPH_WIDTH = 0.46  # glyph ink width, fraction of the side
FAVICON_GLYPH_WIDTH = 0.74

SUPERSAMPLE = 4
ICO_SIZES = (16, 32, 64, 128, 256)
PNG_SIZES = (192, 512)

FONT_CANDIDATES = (
    Path(r"C:\Windows\Fonts\msyhbd.ttc"),  # Microsoft YaHei Bold
    Path(r"C:\Windows\Fonts\msyh.ttc"),
    Path(r"C:\Windows\Fonts\simhei.ttf"),
    Path(r"C:\Windows\Fonts\simsun.ttc"),
)


def _font_path() -> Path:
    for candidate in FONT_CANDIDATES:
        if candidate.exists():
            return candidate
    raise SystemExit(
        "No CJK font found. Expected one of: "
        + ", ".join(str(p) for p in FONT_CANDIDATES)
    )


def _font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size, index=0)


def _draw_glyph(draw: ImageDraw.ImageDraw, side: int, fill: tuple[int, ...], width_ratio: float, font_path: Path) -> None:
    """Centre the glyph's ink box on the tile at a fixed ink width."""
    probe = max(8, round(side * 0.6))
    probe_font = _font(font_path, probe)
    box = probe_font.getbbox(GLYPH)
    ink_width = box[2] - box[0]
    if ink_width <= 0:
        raise SystemExit("glyph has no ink")
    font = _font(font_path, max(8, round(probe * (side * width_ratio) / ink_width)))
    box = draw.textbbox((0, 0), GLYPH, font=font)
    ink_w, ink_h = box[2] - box[0], box[3] - box[1]
    x = (side - ink_w) / 2 - box[0]
    y = (side - ink_h) / 2 - box[1]
    draw.text((x, y), GLYPH, font=font, fill=fill)


def _tile(side: int, inset_ratio: float = TILE_INSET) -> Image.Image:
    """Paper rounded tile with an ink border, transparent outside the corners."""
    img = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    inset = round(side * inset_ratio)
    radius = round(side * TILE_RADIUS)
    border = max(1, round(side * TILE_BORDER))
    draw.rounded_rectangle(
        (inset, inset, side - inset - 1, side - inset - 1),
        radius=radius,
        fill=PAPER,
        outline=INK,
        width=border,
    )
    return img


def app_icon(size: int, font_path: Path) -> Image.Image:
    """Paper tile + terracotta disc + paper glyph (app icon)."""
    side = size * SUPERSAMPLE
    img = _tile(side)
    draw = ImageDraw.Draw(img)
    inset = round(side * TILE_INSET)
    usable = side - 2 * inset
    diameter = round(usable * DISC_DIAMETER)
    left = (side - diameter) // 2
    draw.ellipse((left, left, left + diameter, left + diameter), fill=ACCENT)
    _draw_glyph(draw, side, PAPER, APP_GLYPH_WIDTH, font_path)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def favicon(size: int, font_path: Path) -> Image.Image:
    """Paper tile + ink glyph, no disc: the tab-size legibility variant."""
    side = size * SUPERSAMPLE
    img = _tile(side, FAVICON_INSET)
    _draw_glyph(ImageDraw.Draw(img), side, INK, FAVICON_GLYPH_WIDTH, font_path)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def preview(font_path: Path) -> Image.Image:
    """Review strip: both constructions at their real rendered sizes."""
    pad = 30
    width, height = 860, 600
    canvas = Image.new("RGBA", (width, height), PAPER)
    draw = ImageDraw.Draw(canvas)
    title_font = _font(font_path, 22)
    label_font = _font(font_path, 13)
    muted = (111, 103, 92, 255)
    draw.text((pad, 20), "有谱 YOUPU · icon preview", font=title_font, fill=INK)
    draw.text(
        (pad, 52),
        "app icon: paper tile + terracotta disc + paper 谱    favicon: paper tile + ink 谱",
        font=label_font,
        fill=muted,
    )

    app512 = app_icon(512, font_path).resize((256, 256), Image.Resampling.LANCZOS)
    app192 = app_icon(192, font_path)
    canvas.alpha_composite(app512, (pad, 96))
    canvas.alpha_composite(app192, (pad + 300, 96))
    draw.text((pad, 362), "icon-512 (shown at 256)", font=label_font, fill=muted)
    draw.text((pad + 300, 362), "icon-192 (actual size)", font=label_font, fill=muted)

    # Tab-size strip on white so the paper tile is visible against it.
    strip_top = 404
    draw.rectangle((pad - 4, strip_top - 12, width - pad + 4, strip_top + 158), fill=(255, 255, 255, 255))
    x = pad + 8
    for size in (16, 32, 64, 128):
        icon = favicon(size, font_path)
        canvas.alpha_composite(icon, (x, strip_top))
        draw.text((x, strip_top + 136), f"{size}px", font=label_font, fill=muted)
        x += max(56, size + 26)
    big = favicon(16, font_path).resize((64, 64), Image.Resampling.NEAREST)
    canvas.alpha_composite(big, (pad + 470, strip_top))
    draw.text((pad + 470, strip_top + 136), "16px at 4x", font=label_font, fill=muted)
    return canvas


def write_ico(path: Path, images: list[tuple[int, Image.Image]]) -> None:
    """Write an ICO with a PNG-compressed entry per provided size."""
    payloads: list[tuple[int, bytes]] = []
    for size, image in sorted(images):
        assert image.size == (size, size), (size, image.size)
        buffer = _png_bytes(image)
        payloads.append((size, buffer))
    header = struct.pack("<HHH", 0, 1, len(payloads))
    offset = 6 + 16 * len(payloads)
    entries = b""
    body = b""
    for size, data in payloads:
        entries += struct.pack(
            "<BBBBHHII",
            size if size < 256 else 0,
            size if size < 256 else 0,
            0,
            0,
            1,
            32,
            len(data),
            offset,
        )
        body += data
        offset += len(data)
    path.write_bytes(header + entries + body)


def _png_bytes(image: Image.Image) -> bytes:
    from io import BytesIO

    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def main() -> int:
    font_path = _font_path()
    WEB_DIR.mkdir(parents=True, exist_ok=True)
    for size in PNG_SIZES:
        image = app_icon(size, font_path)
        image.save(WEB_DIR / f"icon-{size}.png", format="PNG", optimize=True)
        print(f"wrote web/icon-{size}.png  {image.size[0]}x{image.size[1]}")
    icons = [(size, favicon(size, font_path)) for size in ICO_SIZES]
    write_ico(WEB_DIR / "favicon.ico", icons)
    print(f"wrote web/favicon.ico  sizes={[s for s, _ in icons]}")
    shot = preview(font_path)
    shot.save(FINAL_DIR / "icon-preview.png", format="PNG", optimize=True)
    print(f"wrote docs/brand/final/icon-preview.png  {shot.size[0]}x{shot.size[1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
