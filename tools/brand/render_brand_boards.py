"""Render the T03 brand boards, concept cards, and comparison page to PNG with headless Edge.

Usage (from the repository root):

    python tools/brand/render_brand_boards.py            # build PNGs
    python tools/brand/render_brand_boards.py --check    # verify PNGs only

The renderer respects an `EDGE` environment variable, then the default Edge path.
It never writes outside `docs/brand/options/` and the OS temp directory.
"""
from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
BASE = ROOT / "docs" / "brand" / "options"
DEFAULT_EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

PAGES = [
    # html, width, height, png, crop (crop only the tall comparison page)
    ("boards/diqi.html", 1600, 1000, "boards/diqi.png", False),
    ("boards/xiao-chang-mian.html", 1600, 1000, "boards/xiao-chang-mian.png", False),
    ("boards/shi-yin.html", 1600, 1000, "boards/shi-yin.png", False),
    ("concept-cards/hua-da-zi.html", 1600, 620, "concept-cards/hua-da-zi.png", False),
    ("concept-cards/you-pu.html", 1600, 620, "concept-cards/you-pu.png", False),
    ("comparison.html", 1600, 3300, "comparison.png", True),
]


def png_size(path: Path) -> tuple[int, int] | None:
    """Read width/height from a PNG header without third-party libraries."""
    try:
        with path.open("rb") as fh:
            head = fh.read(24)
    except OSError:
        return None
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n" or head[12:16] != b"IHDR":
        return None
    width, height = struct.unpack(">II", head[16:24])
    return width, height


def edge_path() -> str:
    env = os.environ.get("EDGE")
    if env and Path(env).exists():
        return env
    return DEFAULT_EDGE


def render(src: Path, dst: Path, width: int, height: int, profile: Path) -> bool:
    cmd = [
        edge_path(),
        "--headless=new",
        "--disable-gpu",
        "--hide-scrollbars",
        "--no-first-run",
        "--force-device-scale-factor=1",
        f"--user-data-dir={profile}",
        f"--window-size={width},{height}",
        "--virtual-time-budget=2500",
        f"--screenshot={dst}",
        src.as_uri(),
    ]
    subprocess.run(cmd, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dst.exists() and dst.stat().st_size > 10_000


def crop_bottom(path: Path, pad: int = 40, dark: int = 225) -> tuple[int, int]:
    """Trim the paper-coloured tail of a tall page render. Returns the final size."""
    try:
        from PIL import Image
    except ImportError:  # pragma: no cover - Pillow is optional
        return png_size(path) or (0, 0)
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        px = rgb.load()
        last = 0
        step = 2
        for y in range(h - 1, 0, -step):
            hits = 0
            for x in range(0, w, 6):
                r, g, b = px[x, y]
                if (r + g + b) / 3 < dark:
                    hits += 1
                    if hits >= 3:
                        break
            if hits >= 3:
                last = y
                break
        bottom = min(h, max(1000, last + pad))
        if bottom < h:
            rgb.crop((0, 0, w, bottom)).save(path)
        return png_size(path) or (w, bottom)


def check() -> int:
    problems = 0
    for html_rel, width, height, png_rel, _ in PAGES:
        html_path = BASE / html_rel
        png_path = BASE / png_rel
        if not html_path.exists():
            print(f"MISSING HTML  {html_rel}")
            problems += 1
            continue
        size = png_size(png_path)
        if size is None:
            print(f"MISSING PNG   {png_rel}")
            problems += 1
            continue
        if size[0] < 1600 or size[1] < min(1000, height):
            print(f"BAD SIZE      {png_rel} = {size[0]}x{size[1]}")
            problems += 1
            continue
        print(f"OK            {png_rel} = {size[0]}x{size[1]} ({png_path.stat().st_size} bytes)")
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    if "--check" in argv:
        return check()
    if not Path(edge_path()).exists():
        print(f"Edge not found at {edge_path()!r}; set the EDGE environment variable.")
        return 2
    profile = Path(tempfile.mkdtemp(prefix="t03-brand-edge-"))
    failures = 0
    for html_rel, width, height, png_rel, do_crop in PAGES:
        src = BASE / html_rel
        dst = BASE / png_rel
        if not src.exists():
            print(f"skip (missing HTML): {html_rel}")
            failures += 1
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        ok = render(src, dst, width, height, profile)
        if not ok:
            print(f"FAIL {png_rel}")
            failures += 1
            continue
        if do_crop:
            size = crop_bottom(dst)
        else:
            size = png_size(dst) or (0, 0)
        print(f"ok {png_rel} {size[0]}x{size[1]} {dst.stat().st_size} bytes")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
