"""SQLite storage for Mirror Interview.

Tables:
  sessions  - one row per interview
  turns     - every utterance (agent/candidate)
  events    - pressure / unexpected events (with timestamps)
  questions - self-building question bank
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("MIRROR_DATA_DIR", ROOT / "data"))
DATA.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "mirror.db"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init() -> None:
    with connect() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                role TEXT,
                background TEXT,
                jd TEXT,
                params TEXT,
                voice TEXT,
                duration_sec REAL,
                end_reason TEXT,
                report TEXT
            );
            CREATE TABLE IF NOT EXISTS turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                idx INTEGER NOT NULL,
                role TEXT NOT NULL,
                text TEXT,
                started_at REAL,
                duration_ms INTEGER,
                created_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                ts REAL NOT NULL,
                kind TEXT NOT NULL,
                detail TEXT
            );
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                competency TEXT,
                role TEXT,
                kind TEXT DEFAULT 'normal',
                source TEXT DEFAULT 'generated',
                created_at REAL NOT NULL,
                UNIQUE(text, role)
            );
            CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id);
            CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
            CREATE INDEX IF NOT EXISTS idx_questions_role ON questions(role);
            """
        )
        # additive migration: per-turn prosody metrics (JSON)
        cols = [r["name"] for r in c.execute("PRAGMA table_info(turns)").fetchall()]
        if "metrics" not in cols:
            c.execute("ALTER TABLE turns ADD COLUMN metrics TEXT")
        # additive migration: report schema version (NULL = legacy v1 report)
        session_cols = [r["name"] for r in c.execute("PRAGMA table_info(sessions)").fetchall()]
        if "report_version" not in session_cols:
            c.execute("ALTER TABLE sessions ADD COLUMN report_version INTEGER")


def create_session(role: str, background: str, jd: str, params: dict, voice: str) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO sessions (created_at, role, background, jd, params, voice) VALUES (?,?,?,?,?,?)",
            (time.time(), role, background, jd, json.dumps(params, ensure_ascii=False), voice),
        )
        return int(cur.lastrowid)


def finish_session(
    session_id: int,
    duration_sec: float,
    end_reason: str,
    report: dict | None,
    report_version: int | None = None,
) -> None:
    """Store the final report.  ``report_version`` is additive: ``None`` keeps
    the row readable as a legacy report (D-24), so the 4-arg call site in
    ``app/server.py`` keeps working unchanged."""
    with connect() as c:
        c.execute(
            "UPDATE sessions SET duration_sec=?, end_reason=?, report=?, report_version=? WHERE id=?",
            (
                duration_sec,
                end_reason,
                json.dumps(report, ensure_ascii=False) if report else None,
                report_version,
                session_id,
            ),
        )


def add_turn(
    session_id: int,
    idx: int,
    role: str,
    text: str,
    started_at: float,
    duration_ms: int,
    metrics: dict | None = None,
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO turns (session_id, idx, role, text, started_at, duration_ms, created_at, metrics) VALUES (?,?,?,?,?,?,?,?)",
            (session_id, idx, role, text, started_at, duration_ms, time.time(), json.dumps(metrics, ensure_ascii=False) if metrics else None),
        )


def add_event(session_id: int, kind: str, detail: str = "", ts: float | None = None) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO events (session_id, ts, kind, detail) VALUES (?,?,?,?)",
            (session_id, ts or time.time(), kind, detail),
        )


def add_questions(items: list[dict], role: str) -> None:
    now = time.time()
    with connect() as c:
        for q in items:
            text = (q.get("text") or "").strip()
            if not text:
                continue
            try:
                c.execute(
                    "INSERT OR IGNORE INTO questions (text, competency, role, kind, source, created_at) VALUES (?,?,?,?,?,?)",
                    (
                        text,
                        q.get("competency", ""),
                        role,
                        q.get("kind", "normal"),
                        q.get("source", "generated"),
                        now,
                    ),
                )
            except sqlite3.Error:
                pass


def bank_count(role: str | None = None) -> int:
    with connect() as c:
        if role:
            row = c.execute("SELECT COUNT(*) AS n FROM questions WHERE role LIKE ?", (f"%{role}%",)).fetchone()
        else:
            row = c.execute("SELECT COUNT(*) AS n FROM questions").fetchone()
        return int(row["n"]) if row else 0


def bank_questions(role: str | None = None, limit: int = 40) -> list[dict]:
    with connect() as c:
        if role:
            rows = c.execute(
                "SELECT * FROM questions WHERE role LIKE ? ORDER BY RANDOM() LIMIT ?",
                (f"%{role}%", limit),
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM questions ORDER BY RANDOM() LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def list_questions(role: str | None = None, limit: int = 200) -> list[dict]:
    with connect() as c:
        if role:
            rows = c.execute(
                "SELECT * FROM questions WHERE role LIKE ? ORDER BY id DESC LIMIT ?",
                (f"%{role}%", limit),
            ).fetchall()
        else:
            rows = c.execute("SELECT * FROM questions ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]


def delete_question(qid: int) -> None:
    with connect() as c:
        c.execute("DELETE FROM questions WHERE id=?", (qid,))


def get_session(session_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        return dict(row) if row else None


def session_turns(session_id: int) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM turns WHERE session_id=? ORDER BY idx", (session_id,)).fetchall()
        return [dict(r) for r in rows]


def session_events(session_id: int) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT * FROM events WHERE session_id=? ORDER BY ts", (session_id,)).fetchall()
        return [dict(r) for r in rows]


def recent_sessions(limit: int = 20) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, created_at, role, duration_sec, end_reason FROM sessions ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def recent_report_rows(limit: int = 20) -> list[dict]:
    """Recent sessions with their parsed report (newest first).

    Read-only helper for the scoring baseline and T05's trend: it never
    rewrites old rows and tolerates a malformed ``report`` blob by returning
    ``report=None`` instead of raising.
    """
    with connect() as c:
        rows = c.execute(
            "SELECT id, created_at, role, duration_sec, end_reason, report_version, report "
            "FROM sessions WHERE report IS NOT NULL ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out: list[dict] = []
    for row in rows:
        item = dict(row)
        raw = item.get("report")
        try:
            item["report"] = json.loads(raw) if raw else None
        except (TypeError, ValueError):
            item["report"] = None
        out.append(item)
    return out
