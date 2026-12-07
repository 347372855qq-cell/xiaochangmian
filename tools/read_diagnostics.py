#!/usr/bin/env python3
"""Read the newest 小场面 diagnostics bundle without asking the user to paste it.

Usage:
  python tools/read_diagnostics.py                 # newest zip on Desktop/Downloads
  python tools/read_diagnostics.py path\\to\\zip
  python tools/read_diagnostics.py --errors-only
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import zipfile
from pathlib import Path

PATTERN = "xiaochangmian-diagnostics*.zip"
INTERESTING = re.compile(
    r"ERROR|WARNING|Recorded finish|ASR|TTS|audio|speech|empty transcript|disconnect",
    re.IGNORECASE,
)


def newest_bundle() -> Path | None:
    home = Path.home()
    roots = [home / "Desktop", home / "Downloads", Path.cwd(), home]
    found: list[Path] = []
    for root in roots:
        if root.exists():
            found.extend(root.glob(PATTERN))
    if not found:
        return None
    return max(found, key=lambda p: p.stat().st_mtime)


def summarize(zip_path: Path, tail: int, errors_only: bool) -> int:
    print(f"bundle: {zip_path}")
    print(f"size:   {zip_path.stat().st_size} bytes")
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        print("error: not a valid zip", file=sys.stderr)
        return 2

    names = zf.namelist()
    print(f"files:  {', '.join(names)}")
    if "diagnostics.json" in names:
        data = json.loads(zf.read("diagnostics.json").decode("utf-8", "replace"))
        print("\n--- diagnostics.json ---")
        print(json.dumps(data, ensure_ascii=False, indent=2))
    if "README.txt" in names and not errors_only:
        print("\n--- README.txt ---")
        print(zf.read("README.txt").decode("utf-8", "replace").strip())

    log_name = next((n for n in names if n.endswith(".txt") and n != "README.txt"), None)
    if log_name:
        lines = zf.read(log_name).decode("utf-8", "replace").splitlines()
        picked = [line for line in lines if INTERESTING.search(line)]
        if not errors_only:
            picked = lines[-tail:] if tail else lines
        print(f"\n--- {log_name} ({len(lines)} lines, showing {len(picked)}) ---")
        for line in picked:
            print(line)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("zip", nargs="?", help="path to diagnostics zip; default newest")
    parser.add_argument("--tail", type=int, default=120, help="log lines to show normally")
    parser.add_argument("--errors-only", action="store_true")
    args = parser.parse_args()
    path = Path(args.zip) if args.zip else newest_bundle()
    if path is None:
        print(f"no diagnostics bundle found (searched Desktop/Downloads/cwd for {PATTERN})", file=sys.stderr)
        return 1
    if not path.exists():
        print(f"not found: {path}", file=sys.stderr)
        return 1
    return summarize(path, args.tail, args.errors_only)


if __name__ == "__main__":
    raise SystemExit(main())
