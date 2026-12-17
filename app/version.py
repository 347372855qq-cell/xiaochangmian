"""Single source of truth for the application version."""
from __future__ import annotations

import sys
from pathlib import Path

_FALLBACK = "0.1.2"


def _read_version() -> str:
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass))
    here = Path(__file__).resolve().parent
    roots.extend([here.parent, here])
    for base in roots:
        p = base / "VERSION"
        if p.exists():
            val = p.read_text(encoding="utf-8").strip()
            if val:
                return val
    return _FALLBACK


APP_VERSION = _read_version()
