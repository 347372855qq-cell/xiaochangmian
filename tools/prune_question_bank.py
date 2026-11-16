"""Audit / prune the local question bank.

The bank used to grow because every LLM plan was appended. This tool is
dry-run by default; pass --apply to delete duplicate/retired rows after making
a timestamped backup.

Usage:
    python tools/prune_question_bank.py
    python tools/prune_question_bank.py --apply --max-per-role 60
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB = ROOT / "data" / "youpu.db"
BACKUP_DIR = ROOT / "data" / "backups"


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--max-per-role", type=int, default=60)
    args = parser.parse_args()

    if not DB.exists():
        print("data/youpu.db 不存在")
        return 1
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT id, text, role, source, created_at FROM questions ORDER BY id")]
    print(f"total={len(rows)} roles={len({r.get('role') for r in rows})}")

    by_text: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_text[normalize(row.get("text"))].append(row)
    duplicate_groups = {k: v for k, v in by_text.items() if len(v) > 1 and k}
    duplicate_rows = sum(len(v) - 1 for v in duplicate_groups.values())
    print(f"duplicate_groups={len(duplicate_groups)} duplicate_extra_rows={duplicate_rows}")

    keep_ids: set[int] = set()
    deleted: list[dict] = []
    for key, group in by_text.items():
        if not key:
            deleted.extend(group)
            continue
        # Keep starter/seed rows first, then the oldest row in a duplicate group.
        ordered = sorted(
            group,
            key=lambda r: (0 if str(r.get("source")) in ("starter", "seed") else 1, r.get("id") or 0),
        )
        keep_ids.add(int(ordered[0]["id"]))
        deleted.extend(ordered[1:])

    # Cap each role by keeping starter/seed rows first, then the most recent.
    by_role: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if int(row["id"]) in keep_ids:
            by_role[str(row.get("role") or "")].append(row)
    for role, group in by_role.items():
        if len(group) <= args.max_per_role:
            continue
        ordered = sorted(
            group,
            key=lambda r: (0 if str(r.get("source")) in ("starter", "seed") else 1, -(r.get("id") or 0)),
        )
        overflow = ordered[args.max_per_role:]
        for row in overflow:
            keep_ids.discard(int(row["id"]))
            deleted.append(row)

    print(f"keep={len(keep_ids)} delete={len(deleted)}")
    for row in deleted[:20]:
        print(f"  - {row.get('id')} [{row.get('source')}] {str(row.get('text'))[:48]}")
    if len(deleted) > 20:
        print(f"  ... and {len(deleted) - 20} more")

    if not args.apply:
        print("dry-run; add --apply to modify after backup")
        return 0
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIR / f"youpu-before-bank-prune-{time.strftime('%Y%m%d-%H%M%S')}.db"
    shutil.copy2(DB, backup)
    with conn:
        conn.executemany("DELETE FROM questions WHERE id=?", [(int(r["id"]),) for r in deleted])
    print(f"backup={backup}")
    print(f"remaining={len(keep_ids)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
