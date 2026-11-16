"""One-shot bank quality prune.

Audits current rows, drops one-off/over-specific/tricky questions, dedupes by
text, and rebuilds the bank from the curated seed set. A timestamped backup is
created before any write. Default is dry-run.

Usage:
    python tools/prune_question_bank.py
    python tools/prune_question_bank.py --apply
"""
from __future__ import annotations

import argparse
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
DB = ROOT / "data" / "youpu.db"
BACKUP_DIR = ROOT / "data" / "backups"


def normalize(text: str) -> str:
    return re.sub(r"\s+", "", (text or "")).lower()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    from app import question_seed

    if not DB.exists():
        print("data/youpu.db 不存在")
        return 1
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = [dict(r) for r in conn.execute("SELECT id, text, role, source, created_at FROM questions ORDER BY id")]

    kept: list[dict] = []
    dropped: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        text = (row.get("text") or "").strip()
        key = normalize(text)
        audit = question_seed.audit_bank_question(text, source=str(row.get("source") or ""))
        if not key or not audit["keep"] or key in seen:
            dropped.append({**row, "reasons": audit.get("reasons") or ["duplicate"]})
            continue
        seen.add(key)
        kept.append(row)

    # Rebuild from curated seeds that survive the audit, so the bank has a
    # known, reusable baseline instead of accumulated LLM output.
    curated: list[dict] = []
    for seed in question_seed.SEED_QUESTIONS:
        audit = question_seed.audit_bank_question(seed.text, source=seed.source)
        if not audit["keep"]:
            continue
        key = normalize(seed.text)
        if key in seen:
            continue
        seen.add(key)
        curated.append({"text": seed.text, "competency": seed.competency, "kind": "normal", "source": "seed"})

    print(f"total={len(rows)} kept={len(kept)} dropped={len(dropped)} curated_add={len(curated)}")
    for row in dropped[:15]:
        print(f"  drop {row.get('id')} [{row.get('source')}] {str(row.get('text'))[:46]} :: {row.get('reasons')}")
    if len(dropped) > 15:
        print(f"  ... {len(dropped) - 15} more")
    if not args.apply:
        print("dry-run; add --apply to rebuild after backup")
        return 0

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIR / f"youpu-before-bank-prune-{time.strftime('%Y%m%d-%H%M%S')}.db"
    with sqlite3.connect(DB) as src, sqlite3.connect(backup) as dst:
        src.backup(dst)
    print(f"backup={backup}")

    now = time.time()
    with conn:
        conn.execute("DELETE FROM questions")
        for row in kept:
            conn.execute(
                "INSERT INTO questions (text, competency, role, kind, source, created_at) VALUES (?,?,?,?,?,?)",
                (row.get("text"), row.get("competency", ""), row.get("role", "general"),
                 row.get("kind", "normal"), row.get("source", "starter"), now),
            )
        for row in curated:
            conn.execute(
                "INSERT INTO questions (text, competency, role, kind, source, created_at) VALUES (?,?,?,?,?,?)",
                (row["text"], row["competency"], "general", "normal", "seed", now),
            )
    remaining = conn.execute("SELECT COUNT(*) FROM questions").fetchone()[0]
    print(f"remaining={remaining}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
