"""Compatibility entry point for the 小场面 brand asset build.

Canonical builder: tools/build_brand_assets.py.
This shim keeps the old T08 command working without duplicating geometry.
"""
from __future__ import annotations

import runpy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
runpy.run_path(str(ROOT / "tools" / "build_brand_assets.py"), run_name="__main__")
