"""Non-destructive deploy verification.

Compares source vs installed app.js, checks critical production markers, and
queries the local health endpoint. Does not stop/restart/copy anything.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "web" / "app.js"
INSTALLED = Path(r"D:\小场面\_internal\web\app.js")
HEALTH = "http://127.0.0.1:8765/api/health"
MARKERS = (
    "async function finishRecordedAnswer",
    "RECORD_TRANSCRIBE_ONLY",
    "deepseekTranscribe(wav || blob)",
    "refineCaption",
)


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def main() -> int:
    failed = False
    if not SOURCE.exists() or not INSTALLED.exists():
        print("FAIL source/install not found")
        return 1
    source_hash = digest(SOURCE)
    installed_hash = digest(INSTALLED)
    print(f"source={source_hash[:16]} installed={installed_hash[:16]}")
    if source_hash != installed_hash:
        print("FAIL installed app.js differs from source")
        failed = True
    text = INSTALLED.read_text("utf-8")
    for marker in MARKERS:
        ok = marker in text
        print(("PASS " if ok else "FAIL ") + marker)
        if not ok:
            failed = True
    try:
        with urllib.request.urlopen(HEALTH, timeout=4) as r:
            data = json.loads(r.read())
        ok = bool(data.get("ok"))
        print(("PASS " if ok else "FAIL ") + "health")
        failed = failed or not ok
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL health: {type(exc).__name__}")
        failed = True
    print("FAIL" if failed else "PASS")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
