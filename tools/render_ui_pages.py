"""Render local HTML design boards to PNG with headless Edge."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "docs" / "ui-concepts"

PAGES = [
    ("references.html", 2400, 1900, "references.png"),
    ("concept-a.html", 2480, 1120, "concept-a.png"),
    ("concept-b.html", 2480, 1120, "concept-b.png"),
    ("concept-c.html", 2480, 1120, "concept-c.png"),
    ("concept-d.html", 2480, 1120, "concept-d.png"),
    ("concept-e.html", 2480, 1120, "concept-e.png"),
    ("concept-f.html", 2480, 1120, "concept-f.png"),
]


def main() -> int:
    if not Path(EDGE).exists():
        print("Edge not found")
        return 1
    for html, w, h, out in PAGES:
        src = BASE / html
        dst = BASE / out
        if not src.exists():
            print("skip (missing):", src)
            continue
        profile = ROOT / ".tmp-edge-ui"
        subprocess.run(
            [
                EDGE,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--no-first-run",
                f"--user-data-dir={profile}",
                f"--window-size={w},{h}",
                "--virtual-time-budget=2500",
                f"--screenshot={dst}",
                src.as_uri(),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print(f"{out}: {'ok' if dst.exists() else 'FAIL'} ({dst.stat().st_size if dst.exists() else 0} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
