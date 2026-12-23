"""Verify version consistency across VERSION, backend, frontend, installer, and release manifest."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.version import APP_VERSION  # noqa: E402


def main() -> int:
    expected = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    checks: list[tuple[str, str]] = [("VERSION", expected), ("app.version.APP_VERSION", APP_VERSION)]

    app_js = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    m_js = re.search(r'const\s+APP_VERSION\s*=\s*"([^"]+)"', app_js)
    checks.append(("web/app.js", m_js.group(1) if m_js else "MISSING"))

    iss = (ROOT / "packaging" / "xiaochangmian.iss").read_text(encoding="utf-8")
    m_iss = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', iss)
    checks.append(("packaging/xiaochangmian.iss", m_iss.group(1) if m_iss else "MISSING"))

    manifest = json.loads((ROOT / "docs" / "updates" / "latest.json").read_text(encoding="utf-8"))
    checks.append(("docs/updates/latest.json:version", str(manifest.get("version") or "")))
    downloads = manifest.get("downloads") or {}
    for key in ("github", "portable"):
        url = str(downloads.get(key) or "")
        ver_match = re.search(r"/v([0-9]+\.[0-9]+\.[0-9]+)/", url)
        checks.append((f"latest.json:downloads.{key}", ver_match.group(1) if ver_match else "MISSING"))

    sums_path = ROOT / "docs" / "releases" / "SHA256SUMS.txt"
    if sums_path.exists():
        for i, line in enumerate(sums_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            m_sum = re.search(r"-([0-9]+\.[0-9]+\.[0-9]+)\.(?:exe|zip)\b", line)
            checks.append((f"SHA256SUMS.txt:L{i}", m_sum.group(1) if m_sum else "MISSING"))

    failed = False
    for name, val in checks:
        ok = val == expected
        print(f"{'PASS' if ok else 'FAIL'} {name}={val} (expected {expected})")
        if not ok:
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
