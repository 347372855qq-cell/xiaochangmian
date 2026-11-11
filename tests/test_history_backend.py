"""T05 — interview history and score-trend backend contract tests.

Self-contained and offline: a temp ``MIRROR_DATA_DIR`` (never ``data/``), TTS
disabled, a deterministic SQLite fixture set, and real uvicorn subprocesses on
free ports.  No LLM, no network, no API key.

Run from the project root:
    python tests/test_history_backend.py

Exit code 0 = every required contract passed.
"""
from __future__ import annotations

import gc
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Must be set before app.db / app.server are imported: both resolve their data
# paths at import time (same convention as tests/regression.py).
_DATA_DIR = Path(tempfile.mkdtemp(prefix="mirror-t05-"))
os.environ["MIRROR_DATA_DIR"] = str(_DATA_DIR)
os.environ.setdefault("MIRROR_TTS", "off")

from app import db  # noqa: E402

MAIN_DB = _DATA_DIR / "mirror.db"
RESULTS: list[tuple[str, bool, str]] = []
TEMP_DIRS: list[Path] = [_DATA_DIR]


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))


def section(name: str) -> None:
    print(f"\n== {name} ==")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
BLOCK_WEIGHTS = (("got_it", "答对没", 0.45), ("said_it_clearly", "说清没", 0.40), ("held_up", "说住没", 0.15))
NEEDS_PRACTICE = {"key": "needs_practice", "label": "需重练", "lo": 55, "hi": 64}
TRAINED_ANSWERS = [{"role": "agent", "text": "问"}, {"role": "user", "text": "答"}]


def v2_report(
    score: int,
    got_it: int,
    said_it_clearly: int,
    held_up: int,
    *,
    difficulty: int | None = 4,
    training_line: int = 74,
    source: str = "llm",
) -> dict:
    blocks = [
        {
            "key": key,
            "name": name,
            "score": value,
            "weight": weight,
            "one_liner": "示例",
            "dims": [],
        }
        for (key, name, weight), value in zip(BLOCK_WEIGHTS, (got_it, said_it_clearly, held_up))
    ]
    return {
        "schema_version": 2,
        "scoring_version": "2.0",
        "insufficient": False,
        "score": score,
        "score_band": dict(NEEDS_PRACTICE),
        "blocks": blocks,
        "baseline": {
            "difficulty": difficulty,
            "difficulty_scale": 5,
            "difficulty_source": "computed" if difficulty is not None else "unknown",
            "training_line": training_line,
            "training_line_source": "computed" if difficulty is not None else "default",
            "personal": {"median": 60, "samples": 2, "window": 5, "sufficient": True, "note": None},
            "delta_vs_personal": 2,
            "delta_vs_training_line": -12,
        },
        "source": source,
        "duration_sec": 700.0,
        "end_reason": "completed",
        "summary": "示例复盘：结论先行。",
        "per_question": [{"index": 1, "question": "问", "score": score}],
        "qa": [{"index": 1, "question": "问", "answer": "答"}],
        "transcript": list(TRAINED_ANSWERS),
        "disclaimer": "本报告为训练辅助，不构成任何录用判断。",
    }


def insufficient_report() -> dict:
    return {
        "schema_version": 2,
        "scoring_version": "2.0",
        "insufficient": True,
        "reason": "有效信息不足",
        "score": None,
        "score_band": None,
        "blocks": [],
        "baseline": {
            "difficulty": None,
            "difficulty_source": "unknown",
            "training_line": 70,
            "training_line_source": "default",
            "personal": {"median": None, "samples": 0, "window": 5, "sufficient": False, "note": "本场未建立基线"},
            "delta_vs_personal": None,
            "delta_vs_training_line": None,
        },
        "source": "none",
        "duration_sec": 95.0,
        "end_reason": "hangup",
        "summary": "样本不足，本次不评分。",
        "qa": [],
        "transcript": list(TRAINED_ANSWERS),
        "events": [],
    }


def legacy_report(score: int = 58) -> dict:
    """Pre-v2 report shape: dimensions, no schema_version, no blocks."""
    return {
        "insufficient": False,
        "score": score,
        "dimensions": [
            {"name": "内容", "score": score + 2, "comment": "旧版维度"},
            {"name": "结构", "score": score, "comment": "旧版维度"},
            {"name": "流畅", "score": score - 3, "comment": "旧版维度"},
        ],
        "expression": {"scored": False, "note": "参考"},
        "source": "rules",
        "duration_sec": 603.4,
        "end_reason": "abrupt",
        "summary": "旧版复盘。",
        "qa": [{"index": 1, "question": "问", "answer": "答"}],
        "transcript": list(TRAINED_ANSWERS),
        "events": [],
    }


# (id, created_at, score, (got_it, said_it_clearly, held_up), kind, duration, end_reason)
TREND_FIXTURES = [
    (31, 1762833600.0, 58, None, "legacy", 603.4, "abrupt"),
    (33, 1762840800.0, 60, (55, 62, 60), "v2", 701.0, "completed"),
    (34, 1762844400.0, 62, (58, 64, 61), "v2", 688.0, "completed"),
    (36, 1762851600.0, 61, (56, 63, 62), "v2", 720.0, "completed"),
    (38, 1762855200.0, 64, (59, 67, 63), "v2", 733.0, "completed"),
    (40, 1762858800.0, 63, (58, 65, 63), "v2", 655.0, "hangup"),
    (42, 1762862400.0, 62, (55, 68, 61), "v2", 742.5, "completed"),
    (43, 1762863000.0, None, None, "insufficient", 95.0, "hangup"),
]
FILLER_IDS = list(range(101, 116))  # 15 sessions with no report: 25 rows in total
UNREADABLE_ID, UNREADABLE_AT = 60, 1762820000.0
MISSING_ID, MISSING_AT = 61, 1762825000.0
HISTORY_IDS = [43, 42, 40, 38, 36, 34, 33, 31, MISSING_ID, UNREADABLE_ID]


def query(db_path: Path, sql: str, params: tuple = ()) -> list[tuple]:
    """Read-only query that always closes its connection (Windows file locks)."""
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def insert_session(
    db_path: Path,
    session_id: int,
    created_at: float,
    *,
    report: dict | None = None,
    raw_report: str | None = None,
    report_version: int | None = None,
    duration_sec: float | None = None,
    end_reason: str | None = None,
    role: str = "产品经理",
) -> None:
    """Insert one session row directly so ids/created_at/report text are exact."""
    if raw_report is not None:
        text: str | None = raw_report
    else:
        text = json.dumps(report, ensure_ascii=False) if report is not None else None
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO sessions "
            "(id, created_at, role, background, jd, params, voice, duration_sec, end_reason, report, report_version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (session_id, created_at, role, "", "", "{}", None, duration_sec, end_reason, text, report_version),
        )
        conn.commit()
    finally:
        conn.close()


def seed_main_fixtures() -> None:
    db.init()  # creates the schema (and the T04 report_version column) in the temp dir
    for session_id in FILLER_IDS:
        insert_session(MAIN_DB, session_id, 1762800000.0 + (session_id - 100))
    insert_session(
        MAIN_DB,
        UNREADABLE_ID,
        UNREADABLE_AT,
        raw_report="{broken json",
        duration_sec=120.0,
        end_reason="hangup",
    )
    insert_session(MAIN_DB, MISSING_ID, MISSING_AT, duration_sec=95.0, end_reason="disconnect")
    for session_id, created_at, score, blocks, kind, duration, end_reason in TREND_FIXTURES:
        if kind == "legacy":
            report = legacy_report(score or 58)
            version = None
        elif kind == "insufficient":
            report = insufficient_report()
            version = 2
        else:
            assert blocks is not None and score is not None
            report = v2_report(score, *blocks)
            version = 2
        insert_session(
            MAIN_DB,
            session_id,
            created_at,
            report=report,
            report_version=version,
            duration_sec=duration,
            end_reason=end_reason,
        )


# ---------------------------------------------------------------------------
# Isolated server
# ---------------------------------------------------------------------------
class Server:
    def __init__(self, data_dir: Path) -> None:
        self.port = self._free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.data_dir = data_dir
        self.proc: subprocess.Popen | None = None
        self.log_path = data_dir / "server.out"
        self._log = None

    @staticmethod
    def _free_port() -> int:
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        return port

    def start(self) -> None:
        env = os.environ.copy()
        env["MIRROR_DATA_DIR"] = str(self.data_dir)
        env["MIRROR_TTS"] = "off"
        env["PYTHONIOENCODING"] = "utf-8"
        self._log = open(self.log_path, "wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.server:app", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(ROOT),
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 40
        while time.time() < deadline:
            try:
                status, _ = http_get(self, "/api/health")
                if status == 200:
                    return
            except Exception:  # noqa: BLE001 - server not up yet
                pass
            time.sleep(0.25)
        raise RuntimeError(
            "server did not start; log:\n" + self.log_path.read_text("utf-8", errors="replace")[-3000:]
        )

    def stop(self) -> None:
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        if self._log is not None:
            try:
                self._log.close()
            except Exception:  # noqa: BLE001
                pass
            self._log = None


def http(server: Server, method: str, path: str) -> tuple[int, dict]:
    url = server.base + path
    req = urllib.request.Request(url, headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"raw": body}


def http_get(server: Server, path: str) -> tuple[int, dict]:
    return http(server, "GET", path)


def http_text(server: Server, path: str) -> tuple[int, str]:
    try:
        with urllib.request.urlopen(server.base + path, timeout=20) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 1. History contract: statuses, ordering, pagination, delta, payload, detail
# ---------------------------------------------------------------------------
def test_history_contract(server: Server) -> None:
    section("history: five statuses, ordering and fields")
    status, page = http_get(server, "/api/sessions")
    check("history/ok", status == 200 and page.get("ok") is True, f"status={status}")
    check("history/envelope", set(page) == {"ok", "block_defs", "items", "total", "limit", "offset", "has_more"}, str(sorted(page)))
    check("history/defaults", page["limit"] == 20 and page["offset"] == 0, f"limit={page['limit']} offset={page['offset']}")
    check("history/total", page["total"] == 25, str(page["total"]))
    check("history/page-size", len(page["items"]) == 20, str(len(page["items"])))
    check("history/has-more", page["has_more"] is True)
    check("history/block-defs", [d["key"] for d in page["block_defs"]] == ["got_it", "said_it_clearly", "held_up"], str(page["block_defs"]))
    check("history/block-defs-names", [d["name"] for d in page["block_defs"]] == ["答对没", "说清没", "说住没"])
    check("history/order", [item["id"] for item in page["items"][:10]] == HISTORY_IDS, str([i["id"] for i in page["items"][:10]]))

    items = {item["id"]: item for item in page["items"]}
    summary_keys = {
        "id",
        "created_at",
        "role",
        "duration_sec",
        "end_reason",
        "status",
        "report_available",
        "report_version",
        "legacy",
        "score",
        "score_band",
        "blocks",
        "training_line",
        "difficulty",
        "source",
        "insufficient",
        "delta",
    }
    check("history/item-keys", set(items[42]) == summary_keys, str(sorted(set(items[42]) ^ summary_keys)))
    check("history/old-fields-kept", all(set(item) >= {"id", "created_at", "role", "duration_sec", "end_reason"} for item in page["items"]))

    scored = items[42]
    check("history/scored-status", scored["status"] == "scored", scored["status"])
    check("history/scored-report-available", scored["report_available"] is True and scored["legacy"] is False)
    check("history/scored-version", scored["report_version"] == 2, str(scored["report_version"]))
    check("history/scored-score", scored["score"] == 62, str(scored["score"]))
    check("history/scored-band", scored["score_band"] == NEEDS_PRACTICE, str(scored["score_band"]))
    check(
        "history/scored-blocks",
        scored["blocks"]
        == [
            {"key": "got_it", "name": "答对没", "score": 55},
            {"key": "said_it_clearly", "name": "说清没", "score": 68},
            {"key": "held_up", "name": "说住没", "score": 61},
        ],
        str(scored["blocks"]),
    )
    check("history/scored-line", scored["training_line"] == 74 and scored["difficulty"] == 4, f"{scored['training_line']}/{scored['difficulty']}")
    check("history/scored-source", scored["source"] == "llm" and scored["insufficient"] is False)
    check("history/scored-role", scored["role"] == "产品经理", scored["role"])
    check("history/scored-duration", scored["duration_sec"] == 742.5, str(scored["duration_sec"]))
    check("history/scored-end-reason", scored["end_reason"] == "completed", str(scored["end_reason"]))
    check("history/scored-delta", scored["delta"] == -1, str(scored["delta"]))

    legacy = items[31]
    check("history/legacy-status", legacy["status"] == "legacy" and legacy["legacy"] is True and legacy["report_available"] is True)
    check("history/legacy-score", legacy["score"] == 58, str(legacy["score"]))
    check("history/legacy-no-v2-math", legacy["score_band"] is None and legacy["blocks"] == [], str(legacy["score_band"]))
    check("history/legacy-version", legacy["report_version"] == 1, str(legacy["report_version"]))
    check("history/legacy-line", legacy["training_line"] is None and legacy["difficulty"] is None)
    check("history/legacy-source", legacy["source"] == "rules", str(legacy["source"]))
    check("history/legacy-delta", legacy["delta"] is None, str(legacy["delta"]))

    insufficient = items[43]
    check("history/insufficient-status", insufficient["status"] == "insufficient" and insufficient["insufficient"] is True)
    check("history/insufficient-score", insufficient["score"] is None and insufficient["score_band"] is None and insufficient["blocks"] == [])
    check("history/insufficient-line", insufficient["training_line"] == 70 and insufficient["difficulty"] is None, f"{insufficient['training_line']}/{insufficient['difficulty']}")
    check("history/insufficient-version", insufficient["report_version"] == 2, str(insufficient["report_version"]))
    check("history/insufficient-delta", insufficient["delta"] is None, str(insufficient["delta"]))

    missing = items[MISSING_ID]
    check("history/missing-status", missing["status"] == "missing" and missing["report_available"] is False)
    check("history/missing-empty", missing["report_version"] is None and missing["score"] is None and missing["blocks"] == [])
    check("history/missing-fields", missing["duration_sec"] == 95.0 and missing["end_reason"] == "disconnect")

    unreadable = items[UNREADABLE_ID]
    check("history/unreadable-status", unreadable["status"] == "unreadable" and unreadable["report_available"] is False)
    check("history/unreadable-empty", unreadable["report_version"] is None and unreadable["score"] is None)

    section("history: pagination and delta chain")
    status, page2 = http_get(server, f"/api/sessions?limit=10&offset=10")
    check("history/page2-status", status == 200 and len(page2["items"]) == 10, str(len(page2.get("items", []))))
    check("history/page2-order", [item["id"] for item in page2["items"]] == list(range(115, 105, -1)), str([item["id"] for item in page2["items"]]))
    check("history/page2-window", page2["limit"] == 10 and page2["offset"] == 10 and page2["total"] == 25 and page2["has_more"] is True)
    status, page3 = http_get(server, "/api/sessions?limit=10&offset=20")
    check("history/last-page", status == 200 and len(page3["items"]) == 5 and page3["has_more"] is False, str(len(page3.get("items", []))))
    status, page_mid = http_get(server, "/api/sessions?limit=25&offset=0")
    check("history/full-page", status == 200 and len(page_mid["items"]) == 25 and page_mid["has_more"] is False, str(len(page_mid.get("items", []))))
    deltas = {item["id"]: item["delta"] for item in page_mid["items"]}
    check(
        "history/delta-chain",
        [deltas[session_id] for session_id in (43, 42, 40, 38, 36, 34, 33, 31, MISSING_ID, UNREADABLE_ID)]
        == [None, -1, -1, 3, -1, 2, None, None, None, None],
        str([deltas[session_id] for session_id in (43, 42, 40, 38, 36, 34, 33, 31, MISSING_ID, UNREADABLE_ID)]),
    )

    section("history: payload safety")
    raw = json.dumps(page, ensure_ascii=False)
    check("history/no-transcript", "transcript" not in raw and '"qa"' not in raw, f"bytes={len(raw)}")
    check("history/compact", len(raw) < 40_000, f"bytes={len(raw)}")

    section("detail endpoint")
    status, detail = http_get(server, "/api/sessions/42/report")
    check("detail/status", status == 200 and detail.get("ok") is True, f"status={status}")
    check("detail/keys", set(detail) == {"ok", "session", "summary", "report", "report_error"}, str(sorted(detail)))
    check(
        "detail/session-fields",
        detail["session"]
        == {"id": 42, "created_at": 1762862400.0, "role": "产品经理", "duration_sec": 742.5, "end_reason": "completed"},
        str(detail["session"]),
    )
    check("detail/summary-matches-history", detail["summary"] == items[42], "summary differs from the list item")
    check("detail/report-parsed", isinstance(detail["report"], dict) and detail["report"].get("schema_version") == 2)
    check("detail/report-error-null", detail["report_error"] is None, str(detail["report_error"]))

    status, legacy_detail = http_get(server, "/api/sessions/31/report")
    check(
        "detail/legacy-readable",
        status == 200
        and legacy_detail["summary"]["status"] == "legacy"
        and legacy_detail["summary"]["score"] == 58
        and len(legacy_detail["report"].get("dimensions") or []) == 3,
        f"status={status}",
    )
    status, broken = http_get(server, f"/api/sessions/{UNREADABLE_ID}/report")
    check(
        "detail/unreadable",
        status == 200
        and broken["report"] is None
        and broken["report_error"] == "unreadable"
        and broken["summary"]["status"] == "unreadable",
        f"status={status} report_error={broken.get('report_error')}",
    )
    status, missing_detail = http_get(server, f"/api/sessions/{MISSING_ID}/report")
    check(
        "detail/missing",
        status == 200 and missing_detail["report"] is None and missing_detail["report_error"] is None
        and missing_detail["summary"]["status"] == "missing",
        f"status={status}",
    )
    status, not_found = http_get(server, "/api/sessions/999999/report")
    check(
        "detail/404",
        status == 404 and not_found == {"ok": False, "message": "not found"},
        f"status={status} body={not_found}",
    )


# ---------------------------------------------------------------------------
# 2. Trend contract and math
# ---------------------------------------------------------------------------
def test_trend_contract(server: Server) -> None:
    section("trend: window, series and statuses")
    status, trend = http_get(server, "/api/trend?limit=8")
    check("trend/ok", status == 200 and trend.get("ok") is True, f"status={status}")
    check(
        "trend/keys",
        set(trend)
        == {
            "ok",
            "generated_at",
            "window",
            "minimum_data",
            "minimum_data_reason",
            "block_defs",
            "sessions",
            "series",
            "overall",
            "baseline",
            "training_line",
            "gaps",
        },
        str(sorted(trend)),
    )
    check(
        "trend/window",
        trend["window"]
        == {
            "limit": 8,
            "total_sessions": 25,
            "returned": 8,
            "scored": 6,
            "legacy": 1,
            "insufficient": 1,
            "missing": 0,
            "unreadable": 0,
        },
        str(trend["window"]),
    )
    counts = trend["window"]
    check(
        "trend/window-sums",
        counts["returned"] == counts["scored"] + counts["legacy"] + counts["insufficient"] + counts["missing"] + counts["unreadable"],
    )
    sessions = trend["sessions"]
    check("trend/chronological", [s["id"] for s in sessions] == [31, 33, 34, 36, 38, 40, 42, 43], str([s["id"] for s in sessions]))
    check("trend/session-deltas", [s["delta"] for s in sessions] == [None, None, 2, -1, 3, -1, -1, None], str([s["delta"] for s in sessions]))
    check("trend/block-defs", [d["key"] for d in trend["block_defs"]] == ["got_it", "said_it_clearly", "held_up"], str(trend["block_defs"]))
    check("trend/minimum-data", trend["minimum_data"] is False and trend["minimum_data_reason"] is None)

    section("trend: series alignment")
    overall_series = trend["series"]["overall"]
    check("trend/series-overall", overall_series == [None, 60, 62, 61, 64, 63, 62, None], str(overall_series))
    check("trend/series-block-keys", set(trend["series"]["blocks"]) == {"got_it", "said_it_clearly", "held_up"})
    check(
        "trend/series-blocks",
        trend["series"]["blocks"]
        == {
            "got_it": [None, 55, 58, 56, 59, 58, 55, None],
            "said_it_clearly": [None, 62, 64, 63, 67, 65, 68, None],
            "held_up": [None, 60, 61, 62, 63, 63, 61, None],
        },
        str(trend["series"]["blocks"]),
    )
    lengths = {len(overall_series)} | {len(values) for values in trend["series"]["blocks"].values()}
    check("trend/series-lengths", lengths == {len(sessions)}, str(lengths))

    section("trend: overall statistics")
    check(
        "trend/overall",
        trend["overall"]
        == {
            "latest": {"session_id": 42, "created_at": 1762862400.0, "score": 62},
            "previous": {"session_id": 40, "created_at": 1762858800.0, "score": 63},
            "delta": -1,
            "count": 6,
            "best": 64,
            "median": 62.0,
            "mean": 62.0,
        },
        str(trend["overall"]),
    )

    section("trend: prior-5 baseline and training line")
    check(
        "trend/baseline",
        trend["baseline"]
        == {
            "kind": "personal_median_5",
            "window": 5,
            "value": 62.0,
            "sessions_used": 5,
            "enough_data": True,
            "sessions_needed": 0,
            "provisional": False,
            "blocks": {
                "got_it": {"value": 58.0, "sessions_used": 5},
                "said_it_clearly": {"value": 64.0, "sessions_used": 5},
                "held_up": {"value": 62.0, "sessions_used": 5},
            },
        },
        str(trend["baseline"]),
    )
    check(
        "trend/training-line",
        trend["training_line"] == {"value": 74, "difficulty": 4, "source": "computed", "label": "训练线"},
        str(trend["training_line"]),
    )
    check(
        "trend/gaps",
        trend["gaps"]
        == {
            "overall": {"vs_baseline": 0.0, "vs_training_line": -12.0},
            "blocks": {
                "got_it": {"vs_baseline": -3.0},
                "said_it_clearly": {"vs_baseline": 4.0},
                "held_up": {"vs_baseline": -1.0},
            },
        },
        str(trend["gaps"]),
    )
    check("trend/generated-at", isinstance(trend["generated_at"], float) and trend["generated_at"] > 0)

    section("trend: full window with every status")
    status, full = http_get(server, "/api/trend?limit=25")
    check("trend/full-window", status == 200 and full["window"]["returned"] == 25, str(full["window"]["returned"]))
    check(
        "trend/full-counts",
        full["window"]["scored"] == 6
        and full["window"]["legacy"] == 1
        and full["window"]["insufficient"] == 1
        and full["window"]["missing"] == 16
        and full["window"]["unreadable"] == 1,
        str(full["window"]),
    )
    check("trend/full-alignment", len(full["series"]["overall"]) == 25 and all(len(v) == 25 for v in full["series"]["blocks"].values()))
    check("trend/full-latest", full["overall"]["latest"]["session_id"] == 42, str(full["overall"]["latest"]))
    raw = json.dumps(full, ensure_ascii=False)
    check("trend/no-transcript", "transcript" not in raw and '"qa"' not in raw, f"bytes={len(raw)}")


# ---------------------------------------------------------------------------
# 3. Empty and one-session states (fresh DB, grown one row at a time)
# ---------------------------------------------------------------------------
def test_empty_and_minimum_states(server: Server, data_dir: Path) -> None:
    section("trend/history: empty DB")
    status, empty = http_get(server, "/api/trend")
    check("empty/status", status == 200 and empty["ok"] is True, f"status={status}")
    check(
        "empty/window",
        empty["window"]
        == {"limit": 20, "total_sessions": 0, "returned": 0, "scored": 0, "legacy": 0, "insufficient": 0, "missing": 0, "unreadable": 0},
        str(empty["window"]),
    )
    check("empty/flags", empty["minimum_data"] is True and empty["minimum_data_reason"] == "no_sessions")
    check("empty/shape", empty["block_defs"] == [] and empty["sessions"] == [] and empty["series"] == {"overall": [], "blocks": {}})
    check(
        "empty/overall",
        empty["overall"]
        == {"latest": None, "previous": None, "delta": None, "count": 0, "best": None, "median": None, "mean": None},
        str(empty["overall"]),
    )
    check(
        "empty/baseline",
        empty["baseline"]
        == {
            "kind": "personal_median_5",
            "window": 5,
            "value": None,
            "sessions_used": 0,
            "enough_data": False,
            "sessions_needed": 5,
            "provisional": False,
            "blocks": {},
        },
        str(empty["baseline"]),
    )
    check("empty/references", empty["training_line"] is None and empty["gaps"] == {"overall": {"vs_baseline": None, "vs_training_line": None}, "blocks": {}})
    status, empty_page = http_get(server, "/api/sessions")
    check(
        "empty/history",
        status == 200
        and empty_page
        == {"ok": True, "block_defs": [], "items": [], "total": 0, "limit": 20, "offset": 0, "has_more": False},
        str(empty_page),
    )

    section("trend: legacy-only history")
    insert_session(data_dir / "mirror.db", 1, 1762700000.0, report=legacy_report(55), duration_sec=400.0, end_reason="completed")
    status, legacy_only = http_get(server, "/api/trend")
    check("legacy-only/reason", legacy_only["minimum_data"] is True and legacy_only["minimum_data_reason"] == "no_scored_sessions", str(legacy_only["minimum_data_reason"]))
    check("legacy-only/window", legacy_only["window"]["returned"] == 1 and legacy_only["window"]["legacy"] == 1)
    check("legacy-only/series", legacy_only["series"] == {"overall": [None], "blocks": {}}, str(legacy_only["series"]))
    check("legacy-only/overall", legacy_only["overall"]["count"] == 0 and legacy_only["overall"]["latest"] is None)
    check("legacy-only/baseline", legacy_only["baseline"]["value"] is None and legacy_only["baseline"]["sessions_used"] == 0 and legacy_only["baseline"]["sessions_needed"] == 5)
    check("legacy-only/line", legacy_only["training_line"] is None and legacy_only["sessions"][0]["status"] == "legacy")

    section("trend: one scored session")
    insert_session(
        data_dir / "mirror.db",
        2,
        1762710000.0,
        report=v2_report(58, 52, 60, 55),
        report_version=2,
        duration_sec=600.0,
        end_reason="completed",
    )
    status, one = http_get(server, "/api/trend")
    check("one/reason", one["minimum_data"] is True and one["minimum_data_reason"] == "one_scored_session", str(one["minimum_data_reason"]))
    check("one/series", one["series"]["overall"] == [None, 58], str(one["series"]["overall"]))
    check("one/overall", one["overall"]["latest"]["session_id"] == 2 and one["overall"]["previous"] is None and one["overall"]["delta"] is None)
    check("one/count", one["overall"]["count"] == 1 and one["overall"]["best"] == 58 and one["overall"]["median"] == 58.0 and one["overall"]["mean"] == 58.0)
    check(
        "one/baseline",
        one["baseline"]["value"] is None
        and one["baseline"]["sessions_used"] == 0
        and one["baseline"]["sessions_needed"] == 5
        and one["baseline"]["enough_data"] is False
        and one["baseline"]["provisional"] is False,
        str(one["baseline"]),
    )
    check("one/blocks", all(values[0] is None and values[1] is not None for values in one["series"]["blocks"].values()), str(one["series"]["blocks"]))
    check("one/gaps", one["gaps"]["overall"] == {"vs_baseline": None, "vs_training_line": -16.0}, str(one["gaps"]))

    section("trend: two scored sessions (one prior sample)")
    insert_session(
        data_dir / "mirror.db",
        3,
        1762720000.0,
        report=v2_report(60, 55, 62, 58),
        report_version=2,
        duration_sec=620.0,
        end_reason="completed",
    )
    status, two = http_get(server, "/api/trend")
    check("two/minimum-data", two["minimum_data"] is False and two["minimum_data_reason"] is None, str(two["minimum_data_reason"]))
    check("two/overall", two["overall"]["delta"] == 2 and two["overall"]["latest"]["score"] == 60 and two["overall"]["previous"]["score"] == 58)
    check(
        "two/baseline",
        two["baseline"]["value"] == 58.0
        and two["baseline"]["sessions_used"] == 1
        and two["baseline"]["enough_data"] is True
        and two["baseline"]["sessions_needed"] == 4
        and two["baseline"]["provisional"] is True,
        str(two["baseline"]),
    )
    check(
        "two/block-baseline",
        two["baseline"]["blocks"] == {"got_it": {"value": 52.0, "sessions_used": 1}, "said_it_clearly": {"value": 60.0, "sessions_used": 1}, "held_up": {"value": 55.0, "sessions_used": 1}},
        str(two["baseline"]["blocks"]),
    )
    check("two/gaps", two["gaps"]["overall"] == {"vs_baseline": 2.0, "vs_training_line": -14.0}, str(two["gaps"]))
    check("two/block-gaps", two["gaps"]["blocks"]["got_it"] == {"vs_baseline": 3.0}, str(two["gaps"]["blocks"]))


# ---------------------------------------------------------------------------
# 4. Limits, clamping and static routing
# ---------------------------------------------------------------------------
def test_limits(server: Server) -> None:
    section("limits and parameter handling")
    status, page = http_get(server, "/api/sessions?limit=0")
    check("limits/zero", status == 200 and page["limit"] == 1 and len(page["items"]) == 1, f"limit={page.get('limit')}")
    status, page = http_get(server, "/api/sessions?limit=-5")
    check("limits/negative", status == 200 and page["limit"] == 1, f"limit={page.get('limit')}")
    status, page = http_get(server, "/api/sessions?limit=101")
    check("limits/over-max", status == 200 and page["limit"] == 100, f"limit={page.get('limit')}")
    status, page = http_get(server, "/api/sessions?offset=-3")
    check("limits/offset-negative", status == 200 and page["offset"] == 0, f"offset={page.get('offset')}")
    status, body = http_get(server, "/api/sessions?limit=abc")
    check("limits/non-int", status == 422 and "detail" in body, f"status={status}")
    status, trend = http_get(server, "/api/trend?limit=0")
    check("limits/trend-zero", status == 200 and trend["window"]["limit"] == 1 and len(trend["sessions"]) == 1, str(trend.get("window")))
    status, trend = http_get(server, "/api/trend?limit=101")
    check("limits/trend-max", status == 200 and trend["window"]["limit"] == 100, str(trend.get("window")))
    status, body = http_get(server, "/api/trend?limit=abc")
    check("limits/trend-non-int", status == 422 and "detail" in body, f"status={status}")
    status, text = http_text(server, "/")
    check("limits/static-mount", status == 200 and "<html" in text.lower(), f"status={status} bytes={len(text)}")


# ---------------------------------------------------------------------------
# 5. Legacy DB compatibility (pre-T04 schema, then db.init on startup)
# ---------------------------------------------------------------------------
def make_legacy_db(data_dir: Path) -> Path:
    path = data_dir / "mirror.db"
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE sessions (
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
            """
        )
        conn.execute(
            "INSERT INTO sessions (id, created_at, role, background, jd, params, voice, duration_sec, end_reason, report) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (7, 1762700000.0, "旧岗位", "旧背景", "旧职位描述", "{}", None, 500.0, "completed", json.dumps(legacy_report(61), ensure_ascii=False)),
        )
        conn.commit()
    finally:
        conn.close()
    return path


def test_legacy_db_compatibility() -> None:
    section("legacy DB: pre-T04 schema, old report rows")
    data_dir = Path(tempfile.mkdtemp(prefix="mirror-t05-legacy-"))
    TEMP_DIRS.append(data_dir)
    made = make_legacy_db(data_dir)
    columns_before = [row[1] for row in sqlite3.connect(made).execute("PRAGMA table_info(sessions)").fetchall()]
    check("legacy-db/pre-column", "report_version" not in columns_before, str(columns_before))
    server = Server(data_dir)
    try:
        server.start()
        columns_after = [row[1] for row in query(made, "PRAGMA table_info(sessions)")]
        check("legacy-db/migrated-column", "report_version" in columns_after, str(columns_after))
        indexes = [row[1] for row in query(made, "PRAGMA index_list(sessions)")]
        check("legacy-db/created-index", "idx_sessions_created" in indexes, str(indexes))
        status, page = http_get(server, "/api/sessions")
        check("legacy-db/listed", status == 200 and page["total"] == 1 and [item["id"] for item in page["items"]] == [7], str(page.get("items")))
        item = page["items"][0]
        check("legacy-db/labelled", item["status"] == "legacy" and item["legacy"] is True and item["report_version"] == 1, str(item["status"]))
        check("legacy-db/score-preserved", item["score"] == 61 and item["score_band"] is None and item["blocks"] == [], str(item["score"]))
        status, detail = http_get(server, "/api/sessions/7/report")
        check(
            "legacy-db/report-readable",
            status == 200 and detail["report"]["score"] == 61 and len(detail["report"]["dimensions"]) == 3 and detail["summary"]["status"] == "legacy",
            f"status={status}",
        )
        status, trend = http_get(server, "/api/trend")
        check(
            "legacy-db/math-excluded",
            status == 200
            and trend["minimum_data_reason"] == "no_scored_sessions"
            and trend["series"]["overall"] == [None]
            and trend["baseline"]["value"] is None
            and trend["overall"]["count"] == 0,
            str(trend["minimum_data_reason"]),
        )
    finally:
        server.stop()
    remaining = query(made, "SELECT report_version, report FROM sessions WHERE id=7")[0]
    check("legacy-db/row-untouched", remaining[0] is None and json.loads(remaining[1])["score"] == 61, str(remaining[0]))
    db.init()  # second run on an already-migrated DB: must not duplicate anything
    main_columns = [row[1] for row in query(MAIN_DB, "PRAGMA table_info(sessions)")]
    main_indexes = [row[1] for row in query(MAIN_DB, "PRAGMA index_list(sessions)")]
    check(
        "legacy-db/idempotent-init",
        main_columns.count("report_version") == 1 and main_indexes.count("idx_sessions_created") == 1,
        f"columns={main_columns} indexes={main_indexes}",
    )
    check("legacy-db/server-stopped", server.proc is None, "subprocess terminated")


# ---------------------------------------------------------------------------
# 6. Block-count independence (unit level, guards T04 OQ-01)
# ---------------------------------------------------------------------------
def synthetic_summary(session_id: int, score: int, block_scores: dict[str, int]) -> dict:
    return {
        "id": session_id,
        "created_at": float(session_id),
        "role": "",
        "duration_sec": None,
        "end_reason": None,
        "status": "scored",
        "report_available": True,
        "report_version": 2,
        "legacy": False,
        "score": score,
        "score_band": None,
        "blocks": [{"key": key, "name": f"块{key}", "score": value} for key, value in block_scores.items()],
        "training_line": None,
        "difficulty": None,
        "source": "rules",
        "insufficient": False,
        "delta": None,
    }


def test_block_count_independence() -> None:
    section("four-block independence (no hardcoded block keys/count)")
    keys = ("alpha", "beta", "gamma", "delta")
    sessions = [
        synthetic_summary(1, 50, {"alpha": 50, "beta": 60, "gamma": 70, "delta": 80}),
        synthetic_summary(2, 52, {"alpha": 52, "beta": 62, "gamma": 72, "delta": 82}),
        synthetic_summary(3, 54, {"alpha": 54, "beta": 64, "gamma": 74, "delta": 84}),
    ]
    definitions = db._block_defs(list(reversed(sessions)))
    check("blocks4/defs", [definition["key"] for definition in definitions] == list(keys), str(definitions))
    check("blocks4/names", [definition["name"] for definition in definitions] == [f"块{key}" for key in keys], str(definitions))
    series = db._series(sessions, definitions)
    check("blocks4/series", set(series["blocks"]) == set(keys) and all(len(values) == 3 for values in series["blocks"].values()), str(series))
    baseline = db._personal_baseline(sessions, definitions)
    check(
        "blocks4/baseline",
        baseline["value"] == 51.0
        and baseline["sessions_used"] == 2
        and set(baseline["blocks"]) == set(keys)
        and baseline["blocks"]["delta"] == {"value": 81.0, "sessions_used": 2},
        str(baseline),
    )


# ---------------------------------------------------------------------------
# 7. Performance and payload size with 100 reports
# ---------------------------------------------------------------------------
def test_performance(server: Server) -> None:
    section("performance: 100 synthetic reports")
    rows = 100
    for index in range(rows):
        difficulty = (index % 5) + 1
        insert_session(
            MAIN_DB,
            300 + index,
            1762900000.0 + index,
            report=v2_report(
                50 + (index % 30),
                50 + (index % 20),
                55 + (index % 15),
                60 + (index % 10),
                difficulty=difficulty,
                training_line={1: 62, 2: 66, 3: 70, 4: 74, 5: 78}[difficulty],
            ),
            report_version=2,
            duration_sec=600.0 + index,
            end_reason="completed",
        )
    started = time.perf_counter()
    status, page = http_get(server, f"/api/sessions?limit={rows}")
    history_elapsed = time.perf_counter() - started
    check("perf/history-status", status == 200 and len(page["items"]) == rows, f"status={status} items={len(page.get('items', []))}")
    check("perf/history-time", history_elapsed < 2.0, f"{history_elapsed:.3f}s")
    history_bytes = len(json.dumps(page, ensure_ascii=False).encode("utf-8"))
    check("perf/history-payload", history_bytes < 250_000 and "transcript" not in json.dumps(page), f"{history_bytes} bytes")

    started = time.perf_counter()
    status, trend = http_get(server, f"/api/trend?limit={rows}")
    trend_elapsed = time.perf_counter() - started
    check("perf/trend-status", status == 200 and trend["window"]["returned"] == rows, f"status={status} returned={trend.get('window', {}).get('returned')}")
    check("perf/trend-time", trend_elapsed < 2.0, f"{trend_elapsed:.3f}s")
    check(
        "perf/trend-alignment",
        len(trend["series"]["overall"]) == rows and all(len(values) == rows for values in trend["series"]["blocks"].values()),
    )
    check("perf/trend-payload", "transcript" not in json.dumps(trend), "no transcript in the trend payload")


# ---------------------------------------------------------------------------
def main() -> int:
    started = time.perf_counter()
    check("isolation/data-dir", str(db.DB_PATH).startswith(str(_DATA_DIR)) and "mirror-t05-" in str(db.DB_PATH), str(db.DB_PATH))
    seed_main_fixtures()

    server = Server(_DATA_DIR)
    try:
        server.start()
        check("isolation/server", server.proc is not None and server.proc.poll() is None, f"port={server.port}")
        test_history_contract(server)
        test_trend_contract(server)
        test_limits(server)
        test_performance(server)
    finally:
        server.stop()
    check("isolation/server-stopped", server.proc is None, "subprocess terminated")

    fresh_dir = Path(tempfile.mkdtemp(prefix="mirror-t05-fresh-"))
    TEMP_DIRS.append(fresh_dir)
    fresh = Server(fresh_dir)
    try:
        fresh.start()
        test_empty_and_minimum_states(fresh, fresh_dir)
    finally:
        fresh.stop()
    check("isolation/fresh-stopped", fresh.proc is None, "subprocess terminated")

    test_legacy_db_compatibility()
    check("scripts/main-db-untouched-by-legacy-test", db.DB_PATH == MAIN_DB, str(db.DB_PATH))
    test_block_count_independence()

    cleanup_errors: list[str] = []
    gc.collect()  # ``with connect()`` keeps the handle until GC (pre-existing pattern)
    for directory in TEMP_DIRS:
        try:
            shutil.rmtree(directory)
        except OSError as exc:
            cleanup_errors.append(f"{directory.name}: {exc}")
    check(
        "isolation/cleanup",
        not cleanup_errors and not any(directory.exists() for directory in TEMP_DIRS),
        "; ".join(cleanup_errors) or "all temp dirs removed",
    )

    elapsed = time.perf_counter() - started
    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [(name, detail) for name, ok, detail in RESULTS if not ok]
    print(f"\n{passed}/{len(RESULTS)} checks passed in {elapsed:.2f}s")
    for name, detail in failed:
        print(f"  [FAIL] {name} — {detail}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
