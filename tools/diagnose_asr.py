"""One-command ASR diagnosis for the latest interview.

Usage (from the project root):
    python tools/diagnose_asr.py
    python tools/diagnose_asr.py --session 35

It reads:
  * latest session / turns / events / report metadata from data/youpu.db
  * ASR health from the running local server
  * recent ASR/client lines from data/logs/server.log

It writes a compact Markdown report under data/diagnostics/ and prints a
short summary. No API key, audio or transcript body is printed.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import time
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
DB = DATA / "youpu.db"
LOG = DATA / "logs" / "server.log"
OUT_DIR = DATA / "diagnostics"


def _get_json(url: str) -> dict | None:
    try:
        with urllib.request.urlopen(url, timeout=4) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"_error": f"{type(exc).__name__}: {exc}"}


def _latest_session(conn: sqlite3.Connection, session_id: int | None) -> dict | None:
    if session_id is not None:
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM sessions ORDER BY id DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def _report_summary(report_text: str | None) -> dict:
    try:
        report = json.loads(report_text or "{}")
    except Exception:  # noqa: BLE001
        return {}
    return {
        "insufficient": report.get("insufficient"),
        "score": report.get("score"),
        "reason": report.get("reason"),
        "questions_asked": report.get("questions_asked"),
        "answers": report.get("answers"),
        "total_chars": report.get("total_chars"),
        "source": report.get("source"),
    }


def _log_lines_for_session(session: dict | None) -> list[str]:
    if not LOG.exists():
        return []
    lines = LOG.read_text(encoding="utf-8", errors="replace").splitlines()
    if not session:
        return lines[-200:]
    started = float(session.get("created_at") or 0)
    start_local = datetime.fromtimestamp(started).strftime("%Y-%m-%d %H:%M:%S") if started else ""
    out: list[str] = []
    for line in lines:
        if start_local and line[:19] >= start_local:
            out.append(line)
    return out[-500:]


def _filter(lines: list[str]) -> list[str]:
    keys = ("ASR", "asr", "client:", "session", "ws ", "WebSocket")
    return [line for line in lines if any(key in line for key in keys)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--session", type=int, default=None)
    args = parser.parse_args()

    if not DB.exists():
        print("找不到 data/youpu.db")
        return 1
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    session = _latest_session(conn, args.session)
    if not session:
        print("找不到会话")
        return 1
    sid = session["id"]
    turns = [dict(r) for r in conn.execute("SELECT * FROM turns WHERE session_id=? ORDER BY idx", (sid,))]
    events = [dict(r) for r in conn.execute("SELECT * FROM events WHERE session_id=? ORDER BY id", (sid,))]
    health = _get_json("http://127.0.0.1:8765/api/health")
    asr_health = _get_json("http://127.0.0.1:8765/api/asr/health")
    report = _report_summary(session.get("report"))
    raw_logs = _log_lines_for_session(session)
    logs = _filter(raw_logs)

    user_turns = [t for t in turns if t.get("role") == "user"]
    asr_finals = [line for line in raw_logs if "ASR ws final" in line]
    asr_closes = [line for line in raw_logs if "ASR ws closed" in line or "ASR ws disconnect" in line]
    client_errors = [line for line in raw_logs if "client:" in line and ("ERROR" in line or "error" in line.lower())]
    clipping = [line for line in raw_logs if "clipping" in line.lower()]

    lines = [
        f"# ASR 诊断 · session {sid}",
        "",
        f"- 时间：{datetime.fromtimestamp(float(session.get('created_at') or 0)).strftime('%Y-%m-%d %H:%M:%S')}",
        f"- 时长：{session.get('duration_sec')}s；结束：{session.get('end_reason')}",
        f"- 报告：{json.dumps(report, ensure_ascii=False)}",
        f"- turns：{len(turns)}（user={len(user_turns)}）",
        f"- events：{json.dumps(events, ensure_ascii=False)[:600]}",
        "",
        "## 运行状态",
        "",
        f"- health：{json.dumps(health, ensure_ascii=False)}",
        f"- ASR：{json.dumps(asr_health, ensure_ascii=False)}",
        "",
        "## ASR 证据",
        "",
        f"- final 数：{len(asr_finals)}",
        *[f"- final：{line}" for line in asr_finals[-5:]],
        f"- close 数：{len(asr_closes)}",
        *[f"- close：{line}" for line in asr_closes[-5:]],
        f"- client error 数：{len(client_errors)}",
        *[f"- client：{line}" for line in client_errors[-10:]],
        f"- clipping 数：{len(clipping)}",
        *[f"- clipping：{line}" for line in clipping[-5:]],
        "",
        "## 最近 ASR/client 日志",
        "",
        "```text",
        *logs[-120:],
        "```",
    ]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out = OUT_DIR / f"asr-session-{sid}-{time.strftime('%Y%m%d-%H%M%S')}.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"session={sid} duration={session.get('duration_sec')}s report={report.get('insufficient')}/{report.get('score')}")
    print(f"asr={((asr_health or {}).get('status'))} model={((asr_health or {}).get('model') or {}).get('name')}")
    print(f"user_turns={len(user_turns)} asr_finals={len(asr_finals)} asr_closes={len(asr_closes)} clipping={len(clipping)}")
    print(f"report: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
