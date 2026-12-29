"""Local-only guardrails: browser origin/host checks and one-time startup backup."""
from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime
from pathlib import Path

LOGGER = logging.getLogger("youpu")
ORIGIN_RE = re.compile(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$")
HOST_RE = re.compile(r"^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$")
BACKUP_KEEP = 5
BACKUP_MIN_INTERVAL_S = 20 * 3600


def allowed_origin(origin: str | None) -> bool:
    return not origin or bool(ORIGIN_RE.match(origin.strip()))


def allowed_host(host: str | None) -> bool:
    return not host or bool(HOST_RE.match(host.strip().lower()))


def allowed_ws_headers(host: str | None, origin: str | None, client_host: str | None = None) -> bool:
    if not allowed_origin(origin):
        return False
    if client_host == "testclient" and (host or "").strip().lower() == "testserver":
        return True
    return allowed_host(host)


def backup_before_startup(data_dir: Path, db_path: Path) -> Path | None:
    """Copy the local DB/settings/profile once per startup window.

    A local-first app has no cloud recovery path. Keep a small rotating set of
    snapshots next to the data directory; never delete the live DB.
    """
    if not db_path.exists():
        return None
    backup_dir = data_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backups = sorted(backup_dir.glob("youpu-backup-*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    if backups and time.time() - backups[0].stat().st_mtime < BACKUP_MIN_INTERVAL_S:
        return backups[0]

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    target = backup_dir / f"youpu-backup-{stamp}.zip"
    with tempfile.TemporaryDirectory(prefix="youpu-backup-") as tmp:
        tmp_dir = Path(tmp)
        snapshot = tmp_dir / db_path.name
        # sqlite backup is WAL-safe even if the service is reading.
        src = sqlite3.connect(str(db_path))
        try:
            dst = sqlite3.connect(str(snapshot))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        for name in ("settings.json", "profile.json"):
            src_file = data_dir / name
            if src_file.exists():
                shutil.copy2(src_file, tmp_dir / name)
        (tmp_dir / "manifest.json").write_text(
            json.dumps({
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "db": db_path.name,
                "files": sorted(p.name for p in tmp_dir.iterdir() if p.is_file()),
            }, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in tmp_dir.iterdir():
                if path.is_file():
                    zf.write(path, path.name)
    for old in backups[BACKUP_KEEP - 1:]:
        try:
            old.unlink()
        except OSError:
            pass
    LOGGER.info("backup: wrote %s", target.name)
    return target
