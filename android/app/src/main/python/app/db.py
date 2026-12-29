"""SQLite storage for 有谱 YOUPU.

Tables:
  sessions  - one row per interview
  turns     - every utterance (agent/candidate)
  events    - pressure / unexpected events (with timestamps)
  questions - self-building question bank
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import statistics
import time
from pathlib import Path
from typing import Any

from . import scoring

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("YOUPU_DATA_DIR") or os.environ.get("MIRROR_DATA_DIR") or ROOT / "data")
DATA.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA / "youpu.db"
LEGACY_DB_PATH = DATA / "mirror.db"


def _migrate_legacy_db() -> None:
    """Copy a pre-rename mirror.db into youpu.db once; never delete history."""
    if DB_PATH.exists() or not LEGACY_DB_PATH.exists():
        return
    try:
        src = sqlite3.connect(LEGACY_DB_PATH)
        try:
            dst = sqlite3.connect(DB_PATH)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    except Exception:  # noqa: BLE001 - a failed copy must not crash startup
        pass


_WAL_READY: set[Path] = set()


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=10000")
    if DB_PATH not in _WAL_READY:
        conn.execute("PRAGMA journal_mode=WAL")
        _WAL_READY.add(DB_PATH)
    return conn


def init() -> None:
    _migrate_legacy_db()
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
            CREATE TABLE IF NOT EXISTS question_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER,
                question_index INTEGER,
                question_text TEXT NOT NULL,
                tag TEXT NOT NULL,
                created_at REAL NOT NULL,
                UNIQUE(session_id, question_index, tag)
            );
            CREATE TABLE IF NOT EXISTS calibration_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at REAL NOT NULL,
                finished_at REAL,
                role TEXT NOT NULL,
                background TEXT,
                jd TEXT,
                item_count INTEGER DEFAULT 0,
                summary TEXT,
                upload_state TEXT DEFAULT 'local'
            );
            CREATE TABLE IF NOT EXISTS calibration_real_questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                text TEXT NOT NULL,
                recency TEXT,
                created_at REAL NOT NULL,
                source TEXT DEFAULT 'user_submitted',
                review_status TEXT DEFAULT 'pending'
            );
            CREATE TABLE IF NOT EXISTS calibration_items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id INTEGER NOT NULL,
                idx INTEGER NOT NULL,
                question TEXT NOT NULL,
                tags TEXT,
                note TEXT,
                created_at REAL NOT NULL,
                UNIQUE(run_id, idx)
            );
            CREATE TABLE IF NOT EXISTS review_state (
        session_id INTEGER NOT NULL,
        question_index INTEGER NOT NULL,
        question_text TEXT NOT NULL,
        original_score INTEGER,
        status TEXT DEFAULT 'unreviewed',
        reviewed_at REAL,
        updated_at REAL NOT NULL,
        PRIMARY KEY(session_id, question_index)
    );
    CREATE TABLE IF NOT EXISTS review_attempts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        session_id INTEGER NOT NULL,
        question_index INTEGER NOT NULL,
        answer TEXT NOT NULL,
        score INTEGER,
        feedback TEXT,
        created_at REAL NOT NULL
    );
    CREATE TABLE IF NOT EXISTS telemetry_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        props TEXT,
        created_at REAL NOT NULL,
        uploaded INTEGER DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS feedback_entries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kind TEXT NOT NULL,
                text TEXT NOT NULL,
                page TEXT,
                app_version TEXT,
                created_at REAL NOT NULL,
                upload_state TEXT DEFAULT 'local'
            );
            CREATE INDEX IF NOT EXISTS idx_turns_session ON turns(session_id);
            CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
            CREATE INDEX IF NOT EXISTS idx_questions_role ON questions(role);
            CREATE INDEX IF NOT EXISTS idx_feedback_question ON question_feedback(session_id, question_index);
            CREATE INDEX IF NOT EXISTS idx_feedback_entries_created ON feedback_entries(created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_sessions_created ON sessions(created_at DESC, id DESC);
            """
        )
        cols = [r["name"] for r in c.execute("PRAGMA table_info(telemetry_events)").fetchall()]
        if cols and "uploaded" not in cols:
            c.execute("ALTER TABLE telemetry_events ADD COLUMN uploaded INTEGER DEFAULT 0")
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


FEEDBACK_TAGS = {
    "realistic": "真实",
    "generic": "太泛",
    "duplicate": "重复",
    "hard": "太难",
    "other": "其他",
}


def toggle_question_feedback(
    session_id: int | None,
    question_index: int | None,
    question_text: str,
    tag: str,
) -> list[str]:
    if tag not in FEEDBACK_TAGS:
        raise ValueError("unknown feedback tag")
    text = (question_text or "").strip()
    if not text:
        raise ValueError("question text required")
    with connect() as c:
        row = c.execute(
            "SELECT id FROM question_feedback WHERE session_id=? AND question_index=? AND tag=?",
            (session_id, question_index, tag),
        ).fetchone()
        if row:
            c.execute("DELETE FROM question_feedback WHERE id=?", (row["id"],))
        else:
            c.execute(
                "INSERT OR IGNORE INTO question_feedback (session_id, question_index, question_text, tag, created_at) VALUES (?,?,?,?,?)",
                (session_id, question_index, text, tag, time.time()),
            )
        rows = c.execute(
            "SELECT tag FROM question_feedback WHERE session_id=? AND question_index=? ORDER BY id",
            (session_id, question_index),
        ).fetchall()
        return [r["tag"] for r in rows]


def question_feedback_tags(session_id: int | None, question_index: int | None) -> list[str]:
    with connect() as c:
        rows = c.execute(
            "SELECT tag FROM question_feedback WHERE session_id=? AND question_index=? ORDER BY id",
            (session_id, question_index),
        ).fetchall()
        return [r["tag"] for r in rows]


def submit_question_feedback(session_id: int | None, question_index: int | None, question_text: str, tags: list[str], note: str = "") -> list[str]:
    text = (question_text or "").strip()
    clean_tags = [t for t in (tags or []) if t in FEEDBACK_TAGS]
    if not text or not clean_tags:
        raise ValueError("question text and tags required")
    with connect() as c:
        c.execute("DELETE FROM question_feedback WHERE session_id=? AND question_index=?", (session_id, question_index))
        for tag in clean_tags:
            c.execute(
                "INSERT OR IGNORE INTO question_feedback (session_id, question_index, question_text, tag, created_at) VALUES (?,?,?,?,?)",
                (session_id, question_index, text, tag, time.time()),
            )
    labels = {k: v for k, v in FEEDBACK_TAGS.items()}
    entry_text = "题目：" + text + "\n标签：" + "、".join(labels.get(t, t) for t in clean_tags)
    if note.strip():
        entry_text += "\n补充：" + note.strip()[:500]
    page = f"question-feedback:{session_id}:{question_index}"
    with connect() as c:
        c.execute("DELETE FROM feedback_entries WHERE page=? AND upload_state='local'", (page,))
    add_feedback_entry("content", entry_text[:1000], page, "local")
    return question_feedback_tags(session_id, question_index)


def _review_canonical(text: str) -> str:
    import re
    t = str(text or "").strip()
    t = re.sub(r"这次|本次|你觉得|你认为", "", t)
    t = re.sub(r"没有通过|没通过|没过|未通过|失败了|失败", "未通过", t)
    t = re.sub(r"最主要|最可能|主要|可能", "主要", t)
    t = re.sub(r"会是什么|是什么", "是什么", t)
    return "".join(ch for ch in t if ch.isalnum())


def _review_similar(a: str, b: str) -> float:
    from difflib import SequenceMatcher
    return SequenceMatcher(None, a, b).ratio()


def review_items() -> list[dict]:
    """Derive wrong-question entries from recent reports + local review state."""
    raw: list[dict] = []
    for row in recent_report_rows(40):
        rep = row.get("report") or {}
        per = rep.get("per_question") or []
        by_index = {q.get("index"): q for q in per if isinstance(q, dict) and q.get("index") is not None}
        prev_question = ""
        for q in per:
            if not isinstance(q, dict):
                continue
            question = str(q.get("question") or "").strip()
            score = q.get("score")
            unanswered = not (q.get("attempts") or [])
            low = isinstance(score, (int, float)) and not isinstance(score, bool) and score < 60
            if not question or not (unanswered or low):
                continue
            if q.get("question_type") in ("reverse", "closing"):
                continue
            parent = by_index.get(q.get("parent_index"))
            context = str((parent or {}).get("question") or "").strip()
            layer = int(q.get("layer") or 0)
            import re as _re
            context_dependent = bool(_re.search(r"^(我感觉你的回答|你刚才|你提到|这个功能|那如果|换个角度|如果这次|具体说说|举个例子|有哪些是|为什么这么|继续说说)", question))
            if context_dependent and not context:
                # Do not guess from an unrelated previous question; drop the
                # fragment unless a real parent question exists.
                continue
            original = ""
            attempts = q.get("attempts") or []
            if attempts:
                original = str((attempts[0] or {}).get("answer") or "")
            if question:
                prev_question = question
            raw.append({
                "session_id": row.get("id"),
                "question_index": q.get("index"),
                "question_text": question,
                "question_context": context,
                "question_type": q.get("question_type") or "unknown",
                "ask_points": list(q.get("ask_points") or []),
                "clues": list(q.get("clues") or []),
                "original_score": score if isinstance(score, (int, float)) else None,
                "original_answer": original,
                "anchor": (q.get("anchor") or {}).get("text") or "",
                "problems": q.get("problems") or [],
                "tags": [{"self_intro": "自我介绍", "project": "项目", "stress": "压力", "scenario": "场景", "motivation": "动机", "collaboration": "协作", "trap": "陷阱", "technical": "技术", "behavioral": "行为"}.get(str(q.get("question_type") or ""), "综合")],
                "coach": (lambda ev: {
                    "why_wrong": "；".join(dict.fromkeys([
                        *[str(x) for x in (q.get("problems") or []) if str(x).strip()],
                        *[str(x) for x in (((ev.get("relevance") or {}).get("missing")) or []) if str(x).strip()],
                        str((ev.get("relevance") or {}).get("evidence") or "").strip(),
                    ])) or "原回答没有覆盖这道题要求的具体判断依据和结果。",
                    "how_to_answer": "；".join(dict.fromkeys([
                        *[str(x) for x in (((q.get("anchor") or {}).get("must_cover")) or []) if str(x).strip()],
                        *[str(x) for x in (q.get("ask_points") or []) if str(x).strip()],
                    ])) or "先给结论，再补判断依据和一个具体场景。",
                    "reference": ((q.get("anchor") or {}).get("text") or ""),
                })(q.get("evaluation") or {}) if (q.get("problems") or q.get("evaluation") or (q.get("anchor") or {}).get("text")) else None,
            })
    # Strict semantic clustering: same type + canonical near-identical only.
    out: list[dict] = []
    for item in raw:
        canon = _review_canonical(item["question_text"])
        duplicate = False
        for kept in out:
            if kept["question_type"] != item["question_type"]:
                continue
            if canon == _review_canonical(kept["question_text"]) or _review_similar(canon, _review_canonical(kept["question_text"])) >= 0.90:
                duplicate = True
                break
        if duplicate:
            continue
        out.append(item)
    with connect() as c:
        states = { (r["session_id"], r["question_index"]): dict(r) for r in c.execute("SELECT * FROM review_state").fetchall() }
    final = []
    for item in out:
        st = states.get((item["session_id"], item["question_index"]))
        status = (st or {}).get("status", "unreviewed")
        if status == "dismissed":
            continue
        item["status"] = status
        item["reviewed_at"] = (st or {}).get("reviewed_at")
        final.append(item)
    final.sort(key=lambda x: (x["status"] != "unreviewed", -(x.get("original_score") or 0)))
    return final


def save_review_attempt(session_id: int, question_index: int, question_text: str, answer: str, score: int, feedback: str, passed: bool, original_score: int | None = None) -> None:
    now = time.time()
    with connect() as c:
        c.execute("INSERT INTO review_attempts (session_id, question_index, answer, score, feedback, created_at) VALUES (?,?,?,?,?,?)", (session_id, question_index, answer, score, feedback, now))
        c.execute(
            "INSERT INTO review_state (session_id, question_index, question_text, original_score, status, reviewed_at, updated_at) VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT(session_id, question_index) DO UPDATE SET status=excluded.status, reviewed_at=excluded.reviewed_at, updated_at=excluded.updated_at",
            (session_id, question_index, question_text, original_score, "reviewed" if passed else "unreviewed", now if passed else None, now),
        )


def dismiss_review_item(session_id: int, question_index: int, question_text: str) -> None:
    now = time.time()
    with connect() as c:
        c.execute(
            "INSERT INTO review_state (session_id, question_index, question_text, original_score, status, reviewed_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(session_id, question_index) DO UPDATE SET status='dismissed', updated_at=excluded.updated_at",
            (session_id, question_index, question_text, None, "dismissed", None, now),
        )


def restore_review_item(session_id: int, question_index: int, question_text: str) -> None:
    """Move a reviewed item back to the unreviewed queue without deleting history."""
    now = time.time()
    with connect() as c:
        c.execute(
            "INSERT INTO review_state (session_id, question_index, question_text, original_score, status, reviewed_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?) ON CONFLICT(session_id, question_index) DO UPDATE SET status='unreviewed', reviewed_at=NULL, updated_at=excluded.updated_at",
            (session_id, question_index, question_text, None, "unreviewed", None, now),
        )


def recent_quality_context(limit: int = 6) -> str:
    """Local-only context for the next plan.

    Only tags and notes explicitly marked apply=1 are eligible; full transcripts
    and raw answers are never included.
    """
    with connect() as c:
        tag_rows = c.execute(
            "SELECT tag, COUNT(*) AS n FROM question_feedback "
            "WHERE tag IN ('generic','duplicate','hard','other') "
            "GROUP BY tag ORDER BY n DESC LIMIT 4",
        ).fetchall()
        note_rows = c.execute(
            "SELECT text FROM feedback_entries "
            "WHERE kind='content' AND page LIKE 'question-feedback:%apply=1%' "
            "ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    parts: list[str] = []
    if tag_rows:
        labels = {"generic": "太泛", "duplicate": "重复", "hard": "太难", "other": "其他"}
        parts.append("最近负向题目标签：" + "；".join(f"{labels.get(r['tag'], r['tag'])}×{r['n']}" for r in tag_rows))
    for row in note_rows:
        text = str(row["text"] or "").strip()[:200]
        if text:
            parts.append("用户明确要求：" + text)
    return "\n".join(parts)


CALIBRATION_TAGS = {
    "realistic": "真实",
    "generic": "太泛",
    "duplicate": "重复",
    "hard": "太难",
    "irrelevant": "与岗位无关",
    "other": "其他",
}


def create_calibration_run(role: str, background: str, jd: str) -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO calibration_runs (created_at, role, background, jd) VALUES (?,?,?,?)",
            (time.time(), role.strip(), background.strip(), jd.strip()),
        )
        return int(cur.lastrowid)


def add_calibration_item(run_id: int, idx: int, question: str, tags: list[str], note: str = "") -> None:
    clean = [t for t in tags if t in CALIBRATION_TAGS]
    with connect() as c:
        c.execute(
            "INSERT OR REPLACE INTO calibration_items (run_id, idx, question, tags, note, created_at) VALUES (?,?,?,?,?,?)",
            (run_id, idx, question.strip(), ",".join(clean), note.strip()[:200], time.time()),
        )
        c.execute(
            "UPDATE calibration_runs SET item_count = (SELECT COUNT(*) FROM calibration_items WHERE run_id=?) WHERE id=?",
            (run_id, run_id),
        )


def calibration_items(run_id: int) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT idx, question, tags, note FROM calibration_items WHERE run_id=? ORDER BY idx",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def calibration_run(run_id: int) -> dict | None:
    with connect() as c:
        row = c.execute("SELECT * FROM calibration_runs WHERE id=?", (run_id,)).fetchone()
        if not row:
            return None
        data = dict(row)
        data["items"] = calibration_items(run_id)
        return data


def add_calibration_real_question(run_id: int, text: str, recency: str = "unknown") -> bool:
    clean = " ".join(str(text or "").split())[:300]
    if len(clean) < 6:
        return False
    allowed = {"week", "month", "quarter", "older", "unknown"}
    rec = recency if recency in allowed else "unknown"
    with connect() as c:
        exists = c.execute(
            "SELECT id FROM calibration_real_questions WHERE run_id=? AND text=?",
            (run_id, clean),
        ).fetchone()
        if exists:
            return False
        c.execute(
            "INSERT INTO calibration_real_questions (run_id, text, recency, created_at, review_status) "
            "VALUES (?,?,?,?,'pending')",
            (run_id, clean, rec, time.time()),
        )
    return True


def calibration_real_questions(run_id: int) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT text, recency, review_status FROM calibration_real_questions WHERE run_id=? ORDER BY id",
            (run_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def finish_calibration(run_id: int) -> dict | None:
    items = calibration_items(run_id)
    labels = [CALIBRATION_TAGS.get(t, t) for item in items for t in str(item.get("tags") or "").split(",") if t]
    from collections import Counter
    counts = Counter(labels)
    lines = [f"{label}×{n}" for label, n in counts.most_common()]
    notes = [str(i.get("note") or "").strip() for i in items if str(i.get("note") or "").strip()]
    summary = "；".join(lines) if lines else "用户完成了题库校准，但没有选择标签"
    if notes:
        summary += "。用户意见：" + "；".join(notes[:5])
    with connect() as c:
        c.execute(
            "UPDATE calibration_runs SET finished_at=?, summary=?, item_count=? WHERE id=?",
            (time.time(), summary, len(items), run_id),
        )
    return {
        "id": run_id,
        "summary": summary,
        "items": items,
        "real_questions": calibration_real_questions(run_id),
        "item_count": len(items),
    }


def latest_calibration_context() -> str:
    """Turn local calibration feedback into explicit planning instructions.

    Local tags/notes always apply to this user's next plan. Real interview
    questions are local-only references, annotated with recency; cloud copies
    are collected separately for review and never written into the bank here.
    """
    with connect() as c:
        run = c.execute(
            "SELECT id FROM calibration_runs WHERE finished_at IS NOT NULL ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not run:
            return ""
        rid = int(run["id"])
        items = c.execute(
            "SELECT question, tags, note FROM calibration_items WHERE run_id=? ORDER BY idx", (rid,)
        ).fetchall()
        real = c.execute(
            "SELECT text, recency FROM calibration_real_questions WHERE run_id=? ORDER BY id LIMIT 8", (rid,)
        ).fetchall()
    if not items and not real:
        return ""
    tag_counts: dict[str, int] = {}
    notes: list[str] = []
    for item in items:
        for tag in str(item["tags"] or "").split(","):
            if tag:
                tag_counts[tag] = tag_counts.get(tag, 0) + 1
        note = str(item["note"] or "").strip()
        if note:
            notes.append(note[:160])
    rules = {
        "generic": "题目太泛：必须加入具体业务场景、约束和数字边界，不要只问抽象能力。",
        "duplicate": "题目重复：换能力维度或场景，不要重复已评价题。",
        "hard": "题目太难：降低隐含前提，先问候选人做过的具体经历。",
        "irrelevant": "与岗位无关：只问岗位/JD/背景中出现的技能或场景。",
        "realistic": "用户认为真实：保持这类业务场景和问法。",
    }
    lines = [rules[t] for t in tag_counts if t in rules]
    if notes:
        lines.append("用户具体意见：" + "；".join(dict.fromkeys(notes))[:600])
    weights = {"week": "最近 1 周", "month": "最近 1 个月", "quarter": "最近 3 个月", "older": "更久以前", "unknown": "时间未标"}
    if real:
        refs = "；".join(f"{r['text']}（{weights.get(r['recency'], '时间未标')}）" for r in real)
        lines.append("用户近期真实面试题（仅作风格和场景参考，不要照抄，越近期权重越高）：" + refs)
    return "\n".join(lines)


def add_feedback_entry(kind: str, text: str, page: str = "", app_version: str = "") -> int:
    with connect() as c:
        cur = c.execute(
            "INSERT INTO feedback_entries (kind, text, page, app_version, created_at, upload_state) VALUES (?,?,?,?,?,?)",
            (kind, text, page, app_version, time.time(), "local"),
        )
        return int(cur.lastrowid)


TELEMETRY_NAMES = {
    "app_start", "onboarding_complete", "key_configured", "mic_test_passed",
    "interview_start", "interview_complete", "answer_transcribed", "asr_failed",
    "tts_failed", "report_viewed", "review_started", "second_session", "feedback_submitted",
}


def add_telemetry_event(name: str, props: dict | None = None) -> bool:
    if name not in TELEMETRY_NAMES:
        return False
    clean = {}
    for key, value in (props or {}).items():
        if key in ("text", "answer", "transcript", "api_key", "role", "jd", "background", "email", "name"):
            continue
        if isinstance(value, (str, int, float, bool)) or value is None:
            clean[str(key)[:40]] = str(value)[:120] if not isinstance(value, (int, float, bool)) else value
    with connect() as c:
        c.execute("INSERT INTO telemetry_events (name, props, created_at) VALUES (?,?,?)", (name, json.dumps(clean, ensure_ascii=False), time.time()))
    return True


def pending_telemetry_events(limit: int = 50) -> list[dict]:
    with connect() as c:
        rows = c.execute("SELECT id, name, props, created_at FROM telemetry_events WHERE uploaded=0 ORDER BY id LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def mark_telemetry_uploaded(ids: list[int]) -> int:
    clean = [int(i) for i in ids if str(i).isdigit()][:100]
    if not clean:
        return 0
    with connect() as c:
        q = "UPDATE telemetry_events SET uploaded=1 WHERE id IN (%s)" % ",".join("?" * len(clean))
        return int(c.execute(q, clean).rowcount)


def telemetry_counts() -> dict:
    with connect() as c:
        rows = c.execute("SELECT name, COUNT(*) AS n FROM telemetry_events GROUP BY name").fetchall()
    return {r["name"]: int(r["n"]) for r in rows}


def pending_feedback_entries(limit: int = 50) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, kind, text, page, app_version, created_at FROM feedback_entries WHERE upload_state='local' ORDER BY id LIMIT ?",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def mark_feedback_entries_uploaded(ids: list[int]) -> int:
    clean = [int(i) for i in ids if str(i).isdigit()][:100]
    if not clean:
        return 0
    with connect() as c:
        q = "UPDATE feedback_entries SET upload_state='uploaded' WHERE id IN (%s)" % ",".join("?" * len(clean))
        cur = c.execute(q, clean)
        return int(cur.rowcount)


def feedback_summary() -> dict:
    with connect() as c:
        rows = c.execute("SELECT tag, COUNT(*) AS n FROM question_feedback GROUP BY tag").fetchall()
        by_tag = {r["tag"]: int(r["n"]) for r in rows}
        question_count = c.execute(
            "SELECT COUNT(*) AS n FROM (SELECT DISTINCT session_id, question_index FROM question_feedback)"
        ).fetchone()["n"]
        entry_count = c.execute("SELECT COUNT(*) AS n FROM feedback_entries").fetchone()["n"]
        return {
            "question_tags": sum(by_tag.values()),
            "questions": int(question_count),
            "entries": int(entry_count),
            "by_tag": by_tag,
            "tag_labels": FEEDBACK_TAGS,
            "local_only": False,
        }


def recent_feedback_entries(limit: int = 20) -> list[dict]:
    with connect() as c:
        rows = c.execute(
            "SELECT id, kind, text, page, app_version, created_at FROM feedback_entries ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]


def feedback_export_markdown() -> str:
    from datetime import datetime

    def fmt(ts: float) -> str:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")

    with connect() as c:
        qrows = c.execute(
            "SELECT session_id, question_index, question_text, GROUP_CONCAT(tag, ',') AS tags, MIN(created_at) AS ts "
            "FROM question_feedback GROUP BY session_id, question_index, question_text ORDER BY ts DESC"
        ).fetchall()
        erows = c.execute(
            "SELECT kind, text, page, app_version, created_at FROM feedback_entries ORDER BY id DESC"
        ).fetchall()
    lines = ["# 有谱本机反馈", "", "> 只包含本机保存的反馈；不含录音、逐字稿、回答或 API Key。", ""]
    lines.append("## 题目反馈")
    if not qrows:
        lines.append("")
        lines.append("暂无。")
    for r in qrows:
        tags = ", ".join(FEEDBACK_TAGS.get(t, t) for t in (r["tags"] or "").split(",") if t)
        lines.append("")
        lines.append(f"- 题目：{r['question_text']}")
        lines.append(f"- 标签：{tags}")
        lines.append(f"- 时间：{fmt(r['ts'])}")
    lines.append("")
    lines.append("## 自由文本")
    if not erows:
        lines.append("")
        lines.append("暂无。")
    for r in erows:
        lines.append("")
        lines.append(f"- 类型：{r['kind']}")
        lines.append(f"- 页面：{r['page'] or '-'}")
        lines.append(f"- 时间：{fmt(r['created_at'])}")
        lines.append(f"- 内容：{r['text']}")
    return "\n".join(lines) + "\n"


def add_questions(items: list[dict], role: str) -> None:
    # Audit before writing: the bank must not absorb one-off, over-specific or
    # trick-question artifacts from generated plans.
    from . import question_seed

    now = time.time()
    with connect() as c:
        for q in items:
            text = (q.get("text") or "").strip()
            if not text:
                continue
            audit = question_seed.audit_bank_question(text, source=str(q.get("source") or ""))
            if not audit["keep"]:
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


def latest_focus() -> dict | None:
    """Most recent usable ``next_focus`` plus the session it came from."""
    for row in recent_report_rows(12):
        report = row.get("report") or {}
        focus = report.get("next_focus")
        if isinstance(focus, dict) and (focus.get("title") or focus.get("drill")):
            return {
                "focus": {
                    "title": str(focus.get("title") or "")[:120],
                    "why": str(focus.get("why") or "")[:300],
                    "drill": str(focus.get("drill") or "")[:300],
                    "evidence": list(focus.get("evidence") or [])[:4],
                },
                "session": {
                    "id": row.get("id"),
                    "created_at": row.get("created_at"),
                    "role": row.get("role"),
                },
            }
    return None


def recent_question_texts(limit: int = 12) -> list[str]:
    """Recent asked question texts, for avoiding exact repeats in a new plan."""
    out: list[str] = []
    seen: set[str] = set()
    try:
        with connect() as c:
            rows = c.execute("SELECT report FROM sessions WHERE report IS NOT NULL ORDER BY id DESC LIMIT 12").fetchall()
        for row in rows:
            try:
                report = json.loads(row["report"] or "{}")
            except (TypeError, ValueError):
                continue
            for qa in report.get("per_question") or []:
                text = str((qa or {}).get("question") or "").strip()
                if text and text not in seen:
                    seen.add(text)
                    out.append(text)
                    if len(out) >= limit:
                        return out
    except Exception:  # noqa: BLE001 - planning must not fail because history is unreadable
        pass
    return out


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


# ---------------------------------------------------------------------------
# History and score trend (T05, D-24 / D-25)
# ---------------------------------------------------------------------------
# Read model consumed from :mod:`app.scoring` (T04, verified at c85a827):
#
#   * ``sessions.report_version`` INTEGER, ``NULL`` = legacy v1 report;
#     written by ``finish_session(..., report_version=2)``.
#   * ``normalize_report(report)`` -> ``{schema_version, is_legacy, score,
#     band{key,label,lo,hi}, blocks[{key,name,score,...}],
#     baseline{difficulty, training_line, training_line_source, ...},
#     source, insufficient, ...}``; idempotent and never raises, so a v1 row
#     stays readable and its band (display-only) can be dropped deliberately.
#   * ``personal_baseline(scores)`` -> ``{median, samples, window, sufficient,
#     note}`` over the last up to ``PERSONAL_WINDOW`` (5) chronological scores,
#     current session excluded.
#
# Status mapping (D-24): a v2 report with a numeric score is ``scored`` (band +
# blocks + training line); a v2 report without one is ``insufficient``
# (training line only); a v1 report is ``legacy`` and keeps its raw score but
# never gets a v2 band, blocks or baseline and stays out of every v2 median.
# ``missing`` / ``unreadable`` mean the session has no usable report.  No
# re-scoring happens here: the report JSON stays the single source of truth.
STATUS_SCORED = "scored"
STATUS_INSUFFICIENT = "insufficient"
STATUS_LEGACY = "legacy"
STATUS_MISSING = "missing"
STATUS_UNREADABLE = "unreadable"
STATUSES: tuple[str, ...] = (
    STATUS_SCORED,
    STATUS_INSUFFICIENT,
    STATUS_LEGACY,
    STATUS_MISSING,
    STATUS_UNREADABLE,
)
HISTORY_DEFAULT_LIMIT = 20
HISTORY_MAX_LIMIT = 100
BASELINE_WINDOW = scoring.PERSONAL_WINDOW
HISTORY_COLUMNS = "id, created_at, role, duration_sec, end_reason, report_version, report"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _as_int(value: Any) -> int | None:
    if not _is_number(value):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return int(round(number))


def _round1(value: Any) -> float | None:
    if not _is_number(value):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    return round(number, 1)


def _median(values: list[float]) -> float | None:
    """One-decimal median, or ``None`` for an empty list."""
    return _round1(statistics.median(values)) if values else None


def _clamp_limit(value: Any, default: int = HISTORY_DEFAULT_LIMIT, maximum: int = HISTORY_MAX_LIMIT) -> int:
    """Clamp a page size to ``1..maximum``; a non-integer falls back to ``default``."""
    if not isinstance(value, int) or isinstance(value, bool):
        return default
    return max(1, min(maximum, value))


def _clamp_offset(value: Any) -> int:
    """Clamp an offset to ``>= 0``; a non-integer falls back to ``0``."""
    if not isinstance(value, int) or isinstance(value, bool):
        return 0
    return max(0, value)


def _parse_report(raw: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Parse the stored report text: ``(None, None)`` means there is no report.

    Idempotent: an already-parsed dict (``history_rows`` output) passes through.
    """
    if raw is None:
        return None, None
    if isinstance(raw, dict):
        return raw, None
    if not isinstance(raw, str):
        return None, STATUS_UNREADABLE
    text = raw.strip()
    if not text:
        return None, None
    try:
        report = json.loads(text)
    except (TypeError, ValueError):
        return None, STATUS_UNREADABLE
    if not isinstance(report, dict):
        return None, STATUS_UNREADABLE
    return report, None


def _normalize(report: dict[str, Any] | None) -> dict[str, Any]:
    """T04's version-agnostic view; an unusable report yields ``{}``."""
    if not isinstance(report, dict):
        return {}
    view = scoring.normalize_report(report)
    return view if isinstance(view, dict) else {}


def _status(view: dict[str, Any], report_error: str | None) -> str:
    if report_error == STATUS_UNREADABLE:
        return STATUS_UNREADABLE
    if not view:
        return STATUS_MISSING
    if view.get("is_legacy"):
        return STATUS_LEGACY
    if view.get("insufficient") or _as_int(view.get("score")) is None:
        return STATUS_INSUFFICIENT
    return STATUS_SCORED


def _report_version(row: dict[str, Any], view: dict[str, Any], status: str) -> int | None:
    """API schema version: the stored DB marker when present (D-24), else the
    marker inside the report itself (hand-written / pre-column rows)."""
    if status in (STATUS_MISSING, STATUS_UNREADABLE):
        return None
    stored = row.get("report_version")
    if isinstance(stored, int) and not isinstance(stored, bool) and stored > 0:
        return stored
    schema = view.get("schema_version")
    if isinstance(schema, int) and not isinstance(schema, bool) and schema > 0:
        return schema
    return None


def _band(value: Any) -> dict[str, Any] | None:
    """Keep exactly the four display fields T04 publishes for a band."""
    if not isinstance(value, dict):
        return None
    key = value.get("key")
    label = value.get("label")
    lo = _as_int(value.get("lo"))
    hi = _as_int(value.get("hi"))
    if not isinstance(key, str) or not isinstance(label, str) or lo is None or hi is None:
        return None
    return {"key": key, "label": label, "lo": lo, "hi": hi}


def _blocks(view: dict[str, Any], status: str) -> list[dict[str, Any]]:
    """Ordered ``[{key,name,score}]`` from T04's blocks; empty unless scored."""
    if status != STATUS_SCORED:
        return []
    out: list[dict[str, Any]] = []
    for block in view.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        key = block.get("key")
        score = _as_int(block.get("score"))
        if not isinstance(key, str) or not key or score is None:
            continue
        name = block.get("name")
        out.append({"key": key, "name": name if isinstance(name, str) and name else key, "score": score})
    return out


def _line_fields(view: dict[str, Any], status: str) -> tuple[int | None, int | None]:
    """``(training_line, difficulty)`` for a v2 report; ``(None, None)`` else."""
    if status not in (STATUS_SCORED, STATUS_INSUFFICIENT):
        return None, None
    baseline = view.get("baseline")
    if not isinstance(baseline, dict):
        return None, None
    return _as_int(baseline.get("training_line")), _as_int(baseline.get("difficulty"))


def _summarize(row: dict[str, Any], view: dict[str, Any], report_error: str | None) -> dict[str, Any]:
    """One history item: the five session fields plus the normalized summary."""
    status = _status(view, report_error)
    parsed = status in (STATUS_SCORED, STATUS_INSUFFICIENT, STATUS_LEGACY)
    score = _as_int(view.get("score")) if status in (STATUS_SCORED, STATUS_LEGACY) else None
    training_line, difficulty = _line_fields(view, status)
    source = view.get("source")
    return {
        "id": row.get("id"),
        "created_at": row.get("created_at"),
        "role": str(row.get("role") or ""),
        "duration_sec": _round1(row.get("duration_sec")),
        "end_reason": row.get("end_reason"),
        "status": status,
        "report_available": parsed,
        "report_version": _report_version(row, view, status),
        "legacy": status == STATUS_LEGACY,
        "score": score,
        "score_band": _band(view.get("band")) if status == STATUS_SCORED else None,
        "blocks": _blocks(view, status),
        "training_line": training_line,
        "difficulty": difficulty,
        "source": source if isinstance(source, str) and source else None,
        "insufficient": bool(view.get("insufficient")) if parsed else False,
        "delta": None,
    }


def _delta(item: dict[str, Any], older: dict[str, Any] | None) -> int | None:
    """Score difference against the immediately older session, scored rows only."""
    if not older or item.get("status") != STATUS_SCORED or older.get("status") != STATUS_SCORED:
        return None
    score = item.get("score")
    previous = older.get("score")
    if not _is_number(score) or not _is_number(previous):
        return None
    return int(score - previous)


def _entry(row: dict[str, Any]) -> dict[str, Any]:
    """Internal row + parsed report + normalized view + public summary."""
    if "report_error" in row:  # already parsed by history_rows (keep the error)
        report, report_error = row.get("report"), row.get("report_error")
    else:
        report, report_error = _parse_report(row.get("report"))
    view = _normalize(report)
    return {
        "row": row,
        "report": report,
        "report_error": report_error,
        "view": view,
        "summary": _summarize(row, view, report_error),
    }


def _entries(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_entry(row) for row in rows]


def _attach_deltas(entries: list[dict[str, Any]]) -> None:
    """Newest-first entries: each item's delta compares it to its older neighbour."""
    for index in range(len(entries) - 1):
        entries[index]["summary"]["delta"] = _delta(entries[index]["summary"], entries[index + 1]["summary"])


def _block_defs(summaries: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Block order and names from the newest scored sessions, never hardcoded."""
    definitions: list[dict[str, str]] = []
    seen: set[str] = set()
    for summary in summaries:
        if summary.get("status") != STATUS_SCORED:
            continue
        for block in summary.get("blocks") or []:
            key = block.get("key")
            if not key or key in seen:
                continue
            seen.add(key)
            definitions.append({"key": key, "name": block.get("name") or key})
    return definitions


def _block_score(summary: dict[str, Any], key: str) -> int | None:
    for block in summary.get("blocks") or []:
        if block.get("key") == key:
            return block.get("score")
    return None


def _count_sessions() -> int:
    with connect() as c:
        row = c.execute("SELECT COUNT(*) AS n FROM sessions").fetchone()
    return int(row["n"]) if row else 0


def history_rows(limit: int = HISTORY_DEFAULT_LIMIT, offset: int = 0) -> list[dict[str, Any]]:
    """Newest-first session rows for history pages, with the parsed report.

    Returns up to ``limit + 1`` rows: the extra row is the immediate older
    neighbour of the page's last item, which is what ``delta`` needs at a page
    boundary (the caller drops it).  ``report`` is the parsed JSON (or ``None``)
    and ``report_error`` is ``"unreadable"`` when the stored text is not a JSON
    object.  A malformed blob never raises.
    """
    size = _clamp_limit(limit)
    start = _clamp_offset(offset)
    with connect() as c:
        rows = c.execute(
            f"SELECT {HISTORY_COLUMNS} FROM sessions ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
            (size + 1, start),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["report"], item["report_error"] = _parse_report(item.get("report"))
        out.append(item)
    return out


def history_page(limit: int = HISTORY_DEFAULT_LIMIT, offset: int = 0) -> dict[str, Any]:
    """Paginated history list: ``block_defs``, ``items``, ``total``, ``has_more``."""
    size = _clamp_limit(limit)
    start = _clamp_offset(offset)
    total = _count_sessions()
    entries = _entries(history_rows(size, start))
    _attach_deltas(entries)
    items = [entry["summary"] for entry in entries[:size]]
    return {
        "block_defs": _block_defs(items),
        "items": items,
        "total": total,
        "limit": size,
        "offset": start,
        "has_more": start + len(items) < total,
    }


def session_detail(session_id: int) -> dict[str, Any] | None:
    """One session for the report page: old ``session`` fields + summary + report.

    Returns ``None`` when the id does not exist.  A corrupt report yields
    ``report=None`` and ``report_error="unreadable"`` instead of raising.
    """
    with connect() as c:
        row = c.execute(f"SELECT {HISTORY_COLUMNS} FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row is None:
            return None
        older = c.execute(
            f"SELECT {HISTORY_COLUMNS} FROM sessions "
            "WHERE created_at < ? OR (created_at = ? AND id < ?) "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (row["created_at"], row["created_at"], row["id"]),
        ).fetchone()
    entry = _entry(dict(row))
    older_entry = _entry(dict(older)) if older is not None else None
    entry["summary"]["delta"] = _delta(entry["summary"], older_entry["summary"] if older_entry else None)
    return {
        "session": {key: entry["row"].get(key) for key in ("id", "created_at", "role", "duration_sec", "end_reason")},
        "summary": entry["summary"],
        "report": entry["report"],
        "report_error": entry["report_error"],
    }


def _point(summary: dict[str, Any] | None) -> dict[str, Any] | None:
    if not summary:
        return None
    return {"session_id": summary["id"], "created_at": summary["created_at"], "score": summary["score"]}


def _series(sessions: list[dict[str, Any]], definitions: list[dict[str, str]]) -> dict[str, Any]:
    """Index-aligned Series: one slot per session, ``null`` where there is no
    v2 score/block for that point (never interpolated)."""
    overall = [summary["score"] if summary["status"] == STATUS_SCORED else None for summary in sessions]
    blocks = {
        definition["key"]: [
            _block_score(summary, definition["key"]) if summary["status"] == STATUS_SCORED else None
            for summary in sessions
        ]
        for definition in definitions
    }
    return {"overall": overall, "blocks": blocks}


def _personal_baseline(scored: list[dict[str, Any]], definitions: list[dict[str, str]]) -> dict[str, Any]:
    """Prior-5 median baseline (current session excluded) from v2 scores only."""
    prior = scored[:-1]
    info = scoring.personal_baseline([summary["score"] for summary in prior])
    used = int(info.get("samples") or 0)
    window = int(info.get("window") or BASELINE_WINDOW)
    blocks: dict[str, dict[str, Any]] = {}
    for definition in definitions:
        key = definition["key"]
        values = [score for score in (_block_score(summary, key) for summary in prior[-window:]) if _is_number(score)]
        if values:
            blocks[key] = {"value": _median([float(value) for value in values]), "sessions_used": len(values)}
    return {
        "kind": "personal_median_5",
        "window": window,
        "value": _round1(info.get("median")),
        "sessions_used": used,
        "enough_data": bool(info.get("sufficient")),
        "sessions_needed": max(0, window - used),
        "provisional": 0 < used < window,
        "blocks": blocks,
    }


def _training_reference(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Training line of the newest v2 scored report, else the newest v2 report."""
    chosen: dict[str, Any] | None = None
    for entry in entries:  # newest first
        summary = entry["summary"]
        if summary.get("status") == STATUS_LEGACY:
            continue
        baseline = entry["view"].get("baseline")
        if not isinstance(baseline, dict) or _as_int(baseline.get("training_line")) is None:
            continue
        if summary.get("status") == STATUS_SCORED:
            chosen = entry
            break
        if chosen is None:
            chosen = entry
    if chosen is None:
        return None
    baseline = chosen["view"]["baseline"]
    source = baseline.get("training_line_source")
    return {
        "value": _as_int(baseline.get("training_line")),
        "difficulty": _as_int(baseline.get("difficulty")),
        "source": source if source in ("computed", "default") else "default",
        "label": "训练线",
    }


def trend(limit: int = HISTORY_DEFAULT_LIMIT) -> dict[str, Any]:
    """Chronological overall/block trend over the newest ``limit`` sessions.

    Only v2 ``scored`` sessions feed the series, the statistics and the
    baseline; legacy and insufficient rows stay in ``sessions`` (labelled, with
    ``null`` series slots) so the chart can show the gaps instead of hiding
    them.  The response is deterministic apart from ``generated_at``.
    """
    size = _clamp_limit(limit)
    total = _count_sessions()
    entries = _entries(history_rows(size, 0))  # newest first, size + 1 lookahead
    _attach_deltas(entries)
    window_entries = entries[:size]
    sessions = [entry["summary"] for entry in reversed(window_entries)]  # oldest -> newest
    definitions = _block_defs([entry["summary"] for entry in window_entries])
    scored = [summary for summary in sessions if summary["status"] == STATUS_SCORED]
    scores = [summary["score"] for summary in scored]
    counts = {status: 0 for status in STATUSES}
    for summary in sessions:
        counts[summary["status"]] = counts.get(summary["status"], 0) + 1

    latest = scored[-1] if scored else None
    previous = scored[-2] if len(scored) > 1 else None
    overall = {
        "latest": _point(latest),
        "previous": _point(previous),
        "delta": int(latest["score"] - previous["score"]) if latest and previous else None,
        "count": len(scores),
        "best": max(scores) if scores else None,
        "median": _median([float(score) for score in scores]),
        "mean": _round1(statistics.fmean(scores)) if scores else None,
    }
    baseline = _personal_baseline(scored, definitions)
    training = _training_reference(window_entries)
    latest_score = latest["score"] if latest else None
    baseline_value = baseline["value"]
    gaps: dict[str, Any] = {
        "overall": {
            "vs_baseline": _round1(latest_score - baseline_value)
            if latest_score is not None and baseline_value is not None
            else None,
            "vs_training_line": _round1(latest_score - training["value"])
            if latest_score is not None and training
            else None,
        },
        "blocks": {},
    }
    for block in (latest["blocks"] if latest else []):
        reference = baseline["blocks"].get(block["key"])
        if reference and _is_number(reference.get("value")):
            gaps["blocks"][block["key"]] = {"vs_baseline": _round1(block["score"] - reference["value"])}

    if total == 0:
        reason = "no_sessions"
    elif not scored:
        reason = "no_scored_sessions"
    elif len(scored) == 1:
        reason = "one_scored_session"
    else:
        reason = None
    return {
        "generated_at": round(time.time(), 3),
        "window": {
            "limit": size,
            "total_sessions": total,
            "returned": len(sessions),
            "scored": counts[STATUS_SCORED],
            "legacy": counts[STATUS_LEGACY],
            "insufficient": counts[STATUS_INSUFFICIENT],
            "missing": counts[STATUS_MISSING],
            "unreadable": counts[STATUS_UNREADABLE],
        },
        "minimum_data": len(scored) < 2,
        "minimum_data_reason": reason,
        "block_defs": definitions,
        "sessions": sessions,
        "series": _series(sessions, definitions),
        "overall": overall,
        "baseline": baseline,
        "training_line": training,
        "gaps": gaps,
    }
