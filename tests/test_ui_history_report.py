"""T07 — history, score trend, and scoring-v2 report UI (CDP).

Starts the mock LLM and an isolated server (``tests/regression.py`` classes),
seeds a deterministic SQLite fixture set into that server's temp data dir, then
drives the real ``web/`` pages in headless Edge at 1920x1080:

  * setup top-bar 「面试记录」 entry + dedicated history screen + back
  * history list fields, legacy / unscored / missing markers, 加载更多
  * overall trend SVG (one dot per scored session, median/training lines,
    labelled y-axis), block sparklines, details data table, reduced motion
  * tiered empty / legacy-only / one-session / two-session trend states
  * report drawer: v2 score/band/blocks/next action/six diagnosis badges/
    first-vs-retry/anchor, copy feedback, share button
  * share page: v2 blocks/cards/badges/attempts/anchor/next card, print media
  * legacy drawer + share (labelled old dimensions, no v2 fields)
  * insufficient / unreadable / missing reports render gracefully
  * zero JavaScript errors on every page

No real microphone, LLM, TTS, or API key is used. Fixtures are T04 v2 report
JSON plus one v1 report, written straight into the temp DB (no re-scoring).

Run from the project root:

    python tests/test_ui_history_report.py

Exit code 0 = every check passed.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

from cdp import Browser  # noqa: E402
from mock_llm import MockLLM  # noqa: E402
from regression import Server, VALID_CFG  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))
    return bool(cond)


# ---------------------------------------------------------------------------
# Fixtures — deterministic rows; created_at fixes both order and the date text
# ---------------------------------------------------------------------------
BASE_TS = 1762900000.0  # fixed session timestamp; the date label is the local date
BLOCKS = (("got_it", "答对没", 0.45), ("said_it_clearly", "说清没", 0.40), ("held_up", "说住没", 0.15))
BANDS = (
    (85, "strong", "表现突出", 85, 100),
    (75, "solid", "基本达标", 75, 84),
    (65, "approaching", "接近要求", 65, 74),
    (55, "needs_practice", "需重练", 55, 64),
    (0, "not_ready", "还没到线", 0, 54),
)


def band_for(score: int) -> dict:
    for floor, key, label, lo, hi in BANDS:
        if score >= floor:
            return {"key": key, "label": label, "lo": lo, "hi": hi}
    return {"key": "not_ready", "label": "还没到线", "lo": 0, "hi": 54}


def v2_report(score: int, block_scores: tuple[int, int, int], *, training_line: int = 74, median: int | None = 61) -> dict:
    blocks = [
        {"key": key, "name": name, "score": value, "weight": weight, "one_liner": f"{name}的一个说明。"}
        for (key, name, weight), value in zip(BLOCKS, block_scores)
    ]
    return {
        "schema_version": 2,
        "scoring_version": "2.0",
        "insufficient": False,
        "score": score,
        "score_band": band_for(score),
        "duration_sec": 720.0,
        "end_reason": "completed",
        "questions_asked": 3,
        "answers": 3,
        "total_chars": 800,
        "source": "rules",
        "summary": f"这一场拿到 {score} 分。",
        "blocks": blocks,
        "baseline": {
            "difficulty": 4,
            "difficulty_scale": 5,
            "difficulty_source": "computed",
            "difficulty_note": "示例难度",
            "target": None,
            "training_line": training_line,
            "training_line_source": "computed",
            "personal": {"median": median, "samples": 4, "window": 5, "sufficient": median is not None, "note": None},
            "delta_vs_personal": (score - median) if median is not None else None,
            "delta_vs_training_line": score - training_line,
        },
        "per_question": [],
        "fact_consistency": {"status": "ok", "contradictions": []},
        "events": [{"kind": "probe", "detail": "追问了一次"}],
        "transcript": [{"role": "agent", "text": "开始。"}, {"role": "user", "text": "好的。"}],
        "expression": None,
        "next_focus": {"title": "先回答问题，再展开", "why": "切题最弱。", "drill": "练 3 题：第一句先给结论。", "evidence": ["Q1"]},
        "dimensions": [{"name": b[1], "score": b[2], "comment": "旧版投影"} for b in BLOCKS],
        "qa": [{"question": "示例问题", "answer": "示例回答"}],
        "disclaimer": "训练辅助，不构成录用判断。",
    }


def rich_v2_report() -> dict:
    """Newest scored session: all six diagnosis badges + anchor + retry."""
    report = v2_report(72, (65, 80, 70), training_line=74, median=65)
    report["summary"] = "3 题里 1 题答偏、1 题漏线索。下一场先练「先回答问题，再展开」。"
    report["per_question"] = [
        {
            "index": 1,
            "question": "需求边界怎么定、怎么验收？",
            "question_type": "project",
            "duration_s": 118.0,
            "time_budget_s": 75,
            "timed_out": True,
            "score": 52,
            "problems": ["答的不是题目问的那件事", "超时"],
            "evaluation": {
                "relevance": {
                    "value": "off_topic",
                    "label": "偏题",
                    "what_asked": "边界怎么定 / 谁来验收",
                    "what_answered": "我抓了一个 bug",
                    "missing": ["边界怎么定", "谁来验收"],
                },
                "first_sentence": {"verdict": "hedged", "text": "这个问题我觉得可以先看一下背景。"},
                "duration": {"seconds": 118.0, "budget_s": 75, "over_budget": True, "timed_out": True},
                "correction": {"verdict": "partial", "premise": "你是不是只会执行？"},
            },
            "anchor": {
                "text": "更好的回答：第一句先回答「边界怎么定」，再用一个数字收住。",
                "must_cover": ["边界怎么定", "谁来验收"],
                "avoid": ["超过 75 秒还在铺垫"],
            },
            "attempts": [
                {"attempt": 1, "kind": "first", "answer": "这个问题我觉得可以先看一下背景，当时情况比较特殊……", "duration_s": 118.0, "score": 52, "problems": ["超时"]},
                {"attempt": 2, "kind": "retry", "answer": "边界我先用一句话定：只做付费链路的支付失败重试，验收看我拉三个指标。", "duration_s": 68.0, "score": 71, "problems": [], "delta": 19},
            ],
            "advice": "先复述题目问的那件事，再展开。",
        },
        {
            "index": 2,
            "question": "先简单介绍一下你自己。",
            "question_type": "self_intro",
            "duration_s": 96.0,
            "time_budget_s": 75,
            "timed_out": False,
            "score": 64,
            "problems": ["超过建议时长"],
            "evaluation": {
                "relevance": {"value": "partial", "label": "部分偏题", "what_asked": "会员增长 / 转化率", "what_answered": "三年经验", "missing": ["转化率"]},
                "first_sentence": {"verdict": "direct", "text": "我做过三年 SaaS 产品。"},
                "duration": {"seconds": 96.0, "budget_s": 75, "over_budget": True, "timed_out": False},
                "correction": {"verdict": "not_applicable"},
            },
            "anchor": {"text": "更好的回答：先说会员增长，再给一个数字。", "must_cover": ["会员增长"], "avoid": []},
            "attempts": [
                {"attempt": 1, "kind": "first", "answer": "我做过三年 SaaS 产品。", "duration_s": 96.0, "score": 64, "problems": []}
            ],
            "advice": "说到 75 秒就自己收住。",
        },
        {
            "index": 3,
            "question": "你和研发意见不一致的时候，一般怎么处理？",
            "question_type": "collaboration",
            "duration_s": 70.0,
            "time_budget_s": 75,
            "timed_out": False,
            "score": 70,
            "problems": [],
            "evaluation": {
                "relevance": {"value": "missed_clue", "label": "漏了题目线索", "what_asked": "双方立场 / 你的动作", "what_answered": "先说双方立场", "missing": []},
                "first_sentence": {"verdict": "direct", "text": "我先说双方立场。"},
                "duration": {"seconds": 70.0, "budget_s": 75, "over_budget": False, "timed_out": False},
                "correction": {"verdict": "corrected", "premise": "你是不是只会执行？"},
            },
            "anchor": {"text": "更好的回答：第一句先给结论，再用一个具体冲突收住。", "must_cover": ["双方立场"], "avoid": ["结尾拖成「然后」"]},
            "attempts": [
                {"attempt": 1, "kind": "first", "answer": "我先说双方立场：他要稳定，我要速度。", "duration_s": 70.0, "score": 70, "problems": []}
            ],
            "advice": "结论出现得太晚，前两句先说结论。",
        },
    ]
    report["fact_consistency"] = {
        "status": "major",
        "contradictions": [
            {"topic": "工作年限", "unit": "年", "first": {"question": 1, "text": "3 年"}, "later": {"question": 2, "text": "5 年"}, "severity": "major", "source": "rules"}
        ],
    }
    report["expression"] = {
        "reference_only": True,
        "scored": False,
        "weight": 0,
        "score": 68,
        "speed_cpm": 246,
        "long_pause_per_min": 1.8,
        "f0_std_st": 2.2,
        "rms_cv": 0.34,
        "answers_used": 3,
        "note": "仅参考，不计分。",
    }
    report["next_focus"] = {
        "title": "先回答问题，再展开",
        "why": "「答对没」是当前最弱的一块（65 分）。",
        "drill": "练 3 题：每题第一句必须是「我认为……因为……」，说完再看计时器。",
        "evidence": ["Q1", "Q2"],
    }
    report["dimensions"] = [
        {"name": "答对没", "score": 65, "comment": "旧版投影"},
        {"name": "说清没", "score": 80, "comment": "旧版投影"},
        {"name": "说住没", "score": 70, "comment": "旧版投影"},
    ]
    return report


def legacy_report(score: int = 61) -> dict:
    return {
        "insufficient": False,
        "score": score,
        "dimensions": [
            {"name": "内容", "score": score + 2, "comment": "旧版维度：内容"},
            {"name": "结构", "score": score, "comment": "旧版维度：结构"},
            {"name": "流畅", "score": score - 4, "comment": "旧版维度：流畅"},
            {"name": "表达", "score": 71, "comment": "参考", "reference_only": True},
        ],
        "expression": {"scored": False, "speed_cpm": 240, "long_pause_per_min": 1.5},
        "source": "rules",
        "duration_sec": 603.4,
        "end_reason": "abrupt",
        "summary": "旧版复盘：先给结论，再讲过程。",
        "qa": [{"question": "介绍一下你自己。", "answer": "我有三年 SaaS 产品经验。"}],
        "transcript": [{"role": "agent", "text": "介绍一下你自己。"}, {"role": "user", "text": "我有三年 SaaS 产品经验。"}],
        "events": [{"kind": "end", "detail": ""}],
        "disclaimer": "训练辅助，不构成录用判断。",
    }


def insufficient_report() -> dict:
    return {
        "schema_version": 2,
        "scoring_version": "2.0",
        "insufficient": True,
        "reason": "通话仅 95 秒；只完整回答了 1 个问题",
        "score": None,
        "score_band": None,
        "blocks": [],
        "baseline": {
            "difficulty": None,
            "training_line": 70,
            "training_line_source": "default",
            "personal": {"median": None, "samples": 0, "window": 5, "sufficient": False, "note": "本场未建立基线"},
            "delta_vs_personal": None,
            "delta_vs_training_line": None,
        },
        "per_question": [
            {
                "index": 1,
                "question": "先简单介绍一下你自己。",
                "score": None,
                "anchor": {"text": "先用一句话说清「会员增长」，再补一个具体例子。", "must_cover": ["会员增长"], "avoid": []},
                "attempts": [],
            }
        ],
        "qa": [{"question": "先简单介绍一下你自己。", "answer": ""}],
        "transcript": [{"role": "agent", "text": "先简单介绍一下你自己。"}],
        "events": [],
        "summary": "样本不足，本次不评分。",
        "disclaimer": "训练辅助，不构成录用判断。",
    }


# (id, kind, score)
FIXTURE_ROWS = [
    (100, "legacy", 58),
    (101, "v2", 55),
    (102, "v2", 58),
    (103, "v2", 60),
    (104, "v2", 59),
    (105, "v2", 63),
    (106, "v2", 65),
    (107, "v2", 67),
    (108, "legacy", 61),
    (109, "insufficient", None),
    (110, "unreadable", None),
    (111, "missing", None),
    (112, "v2", 70),
    (113, "rich", 72),
]
V2_BLOCK_SCORES = {
    101: (50, 58, 60),
    102: (52, 60, 62),
    103: (54, 62, 64),
    104: (53, 61, 63),
    105: (56, 66, 68),
    106: (58, 68, 70),
    107: (60, 70, 72),
    112: (64, 78, 72),
}
FILLER_IDS = list(range(120, 130))  # older sessions without a report: 24 rows total
RICH_ID = 113
LEGACY_ID = 108
INSUFFICIENT_ID = 109
UNREADABLE_ID = 110
MISSING_ID = 111
SCORED_IDS = [101, 102, 103, 104, 105, 106, 107, 112, RICH_ID]


def insert_session(
    db_path: Path,
    session_id: int,
    created_at: float,
    *,
    report: dict | None = None,
    raw_report: str | None = None,
    report_version: int | None = None,
    duration_sec: float = 720.0,
    role: str = "产品经理",
) -> None:
    text = raw_report if raw_report is not None else (json.dumps(report, ensure_ascii=False) if report is not None else None)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            "INSERT INTO sessions (id, created_at, role, background, jd, params, voice, duration_sec, end_reason, report, report_version) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (session_id, created_at, role, "", "", "{}", None, duration_sec, "completed", text, report_version),
        )
        conn.commit()
    finally:
        conn.close()


def seed(db_path: Path) -> None:
    for index, session_id in enumerate(FILLER_IDS):
        insert_session(db_path, session_id, BASE_TS - 100000.0 - index * 3600.0, duration_sec=120.0)
    for session_id, kind, score in FIXTURE_ROWS:
        created = BASE_TS + (session_id - 100) * 3600.0
        if kind == "legacy":
            insert_session(db_path, session_id, created, report=legacy_report(score or 58), report_version=None, duration_sec=603.4)
        elif kind == "v2":
            insert_session(db_path, session_id, created, report=v2_report(score, V2_BLOCK_SCORES[session_id]), report_version=2)
        elif kind == "rich":
            insert_session(db_path, session_id, created, report=rich_v2_report(), report_version=2)
        elif kind == "insufficient":
            insert_session(db_path, session_id, created, report=insufficient_report(), report_version=2, duration_sec=95.0)
        elif kind == "unreadable":
            insert_session(db_path, session_id, created, raw_report="{broken json", duration_sec=120.0)
        elif kind == "missing":
            insert_session(db_path, session_id, created, duration_sec=95.0)


# ---------------------------------------------------------------------------
# HTTP + browser helpers
# ---------------------------------------------------------------------------
def http(server: Server, method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(server.base + path, data=data, headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"raw": body}


async def wait_for(browser: Browser, expression: str, expected, timeout: float = 8.0):
    deadline = time.time() + timeout
    value = None
    while time.time() < deadline:
        value = await browser.evaluate(expression)
        if value == expected:
            return value
        await asyncio.sleep(0.15)
    return value


async def goto_app(browser: Browser, url: str, wait: float = 2.2) -> None:
    """Navigate to the app page and wait until its DOM is actually ready."""
    await browser.navigate(url, wait=wait)
    await wait_for(browser, "!!document.getElementById('btn-history') && document.readyState === 'complete'", True, timeout=10)


async def goto_share(browser: Browser, url: str, wait: float = 2.2) -> None:
    """Navigate to the share page and wait until the renderer filled #content."""
    await browser.navigate(url, wait=wait)
    await wait_for(browser, "document.querySelectorAll('#content .section').length > 0", True, timeout=10)
    await asyncio.sleep(1.1)  # let the one-shot score count-up finish


def expected_date(ts: float) -> str:
    return time.strftime("%Y.%m.%d", time.localtime(ts))


# ---------------------------------------------------------------------------
# DOM snapshots
# ---------------------------------------------------------------------------
HISTORY_STATE_JS = """(() => {
  const row = document.querySelector('#history-list .history-row');
  const read = (el, sel) => (el.querySelector(sel) || {}).textContent || '';
  const chart = document.querySelector('#history-trend svg');
  return {
    active: document.getElementById('screen-history').classList.contains('active'),
    bodyScreen: document.body.dataset.screen,
    rows: document.querySelectorAll('#history-list .history-row').length,
    first: row ? {
      id: row.dataset.sessionId,
      status: row.dataset.status,
      date: read(row, '.row-date'),
      role: read(row, '.row-role'),
      score: read(row, '.row-score b'),
      band: read(row, '.row-band'),
      delta: read(row, '.row-delta'),
      line: read(row, '.row-line'),
      flag: read(row, '.row-flag'),
      aria: row.getAttribute('aria-label'),
    } : null,
    legacyRows: document.querySelectorAll('#history-list .history-row .legacy-chip').length,
    legacyIds: [...document.querySelectorAll('#history-list .history-row')].filter(r => r.querySelector('.legacy-chip')).map(r => r.dataset.sessionId),
    unscoredRows: document.querySelectorAll('#history-list .history-row[data-status="insufficient"]').length,
    missingRows: document.querySelectorAll('#history-list .history-row[data-status="missing"]').length,
    unreadableRows: document.querySelectorAll('#history-list .history-row[data-status="unreadable"]').length,
    deltas: [...document.querySelectorAll('#history-list .row-delta')].map(e => e.textContent),
    trendSvg: !!chart,
    dots: document.querySelectorAll('#history-trend .trend-dot').length,
    medianLines: document.querySelectorAll('#history-trend .trend-line.median').length,
    passLines: document.querySelectorAll('#history-trend .trend-line.pass').length,
    aria: chart ? chart.getAttribute('aria-label') : '',
    caption: (document.querySelector('#history-trend .trend-caption') || {}).textContent || '',
    sparks: document.querySelectorAll('#history-trend .block-spark').length,
    sparkKeys: [...document.querySelectorAll('#history-trend .block-spark')].map(e => e.dataset.blockKey),
    sparkValues: [...document.querySelectorAll('#history-trend .spark-val')].map(e => e.textContent),
    tableRows: document.querySelectorAll('#history-trend .trend-data table tbody tr').length,
    canvases: document.querySelectorAll('#history-trend canvas').length,
    summary: (document.getElementById('history-summary') || {}).textContent || '',
    moreHidden: document.getElementById('history-more').hidden,
    errs: window.__errs.slice(),
  };
})()"""

REPORT_STATE_JS = """(() => {
  const q = (sel) => document.querySelector(sel);
  const all = (sel) => [...document.querySelectorAll(sel)];
  const text = (sel) => (q(sel) || {}).textContent || '';
  return {
    open: document.getElementById('drawer-report').classList.contains('on'),
    v2: !!q('#report-body .report-v2'),
    legacy: !!q('#report-body .report-legacy'),
    insufficient: !!q('#report-body .report-insufficient'),
    unknown: !!q('#report-body .report-unknown'),
    legacyStamp: text('#report-body .legacy-stamp'),
    legacyNote: !!(q('#report-body .report-legacy .legacy-note')),
    score: text('#report-body .score-big'),
    band: text('#report-body .band-stamp'),
    refLine: text('#report-body .pass-line'),
    blocks: all('#report-body .block-row').map(b => ({ key: b.dataset.blockKey, name: (b.querySelector('.nm') || {}).textContent, score: (b.querySelector('.sc') || {}).textContent })),
    cards: all('#report-body .diag-card').length,
    badgeKinds: [...new Set(all('#report-body .diag-badge').map(b => b.dataset.kind))],
    attemptKinds: all('#report-body .attempt').map(a => a.dataset.kind),
    betterAnswers: all('#report-body .better-answer').length,
    betterText: text('#report-body .better-answer'),
    missingPoints: all('#report-body .missing-points').length,
    nextAction: text('#report-body .next-action'),
    factSectionCount: all('#report-body .fact-section').length,
    factContradictions: all('#report-body .fact-row').length,
    dimNames: all('#report-body .report-legacy .dim-row .nm').map(e => e.textContent),
    copy: !!document.getElementById('btn-copy-report'),
    copyLabel: text('#btn-copy-report'),
    share: !!document.getElementById('btn-share-report'),
    shareLabel: text('#btn-share-report'),
    title: text('#report-body .sheet-title'),
    sub: text('#report-body .sheet-sub'),
    top: text('#report-body .sheet-top'),
    bodyLength: document.getElementById('report-body').textContent.trim().length,
    bodyText: document.getElementById('report-body').textContent.replace(/\\s+/g, ' ').trim(),
    errs: window.__errs.slice(),
  };
})()"""

SHARE_STATE_JS = """(() => {
  const q = (sel) => document.querySelector(sel);
  const all = (sel) => [...document.querySelectorAll(sel)];
  const text = (sel) => (q(sel) || {}).textContent || '';
  return {
    title: document.title,
    mast: text('#mast-kicker'),
    score: text('.score-big'),
    band: text('.score-band'),
    refLine: text('.ref-line'),
    blocks: all('.block-row').map(b => b.dataset.blockKey),
    blockNames: all('.block-row .dim-name').map(e => e.textContent),
    cards: all('.qa-card').length,
    badgeKinds: [...new Set(all('.diag-badge').map(b => b.dataset.kind))],
    attemptKinds: all('.attempt').map(a => a.dataset.kind),
    betterAnswers: all('.better-answer').length,
    betterText: text('.better-answer'),
    next: text('.next-card'),
    legacyStamp: text('.legacy-stamp'),
    legacyNote: !!q('.legacy-note'),
    legacyDims: all('.dim-name').map(e => e.textContent),
    factBlockCount: all('.fact-block').length,
    factRows: all('.fact-row').length,
    progressDisplay: getComputedStyle(document.getElementById('reading-progress')).display,
    cardOpacity: q('.qa-card') ? getComputedStyle(q('.qa-card')).opacity : '',
    badgeBorder: q('.diag-badge') ? getComputedStyle(q('.diag-badge')).borderTopWidth : '',
    errs: window.__errs.slice(),
  };
})()"""


async def open_history(browser: Browser) -> None:
    await browser.evaluate("document.getElementById('btn-history').click()")
    await wait_for(browser, "document.querySelectorAll('#history-list .history-row').length", 20)


async def close_drawer(browser: Browser) -> None:
    await browser.evaluate("document.querySelector('#drawer-report [data-close]').click()")
    await asyncio.sleep(0.25)


async def open_row(browser: Browser, session_id: int) -> bool:
    await browser.evaluate(
        f"(() => {{ const r = document.querySelector('.history-row[data-session-id=\"{session_id}\"]'); if (r) r.click(); }})()"
    )
    await asyncio.sleep(0.8)
    return bool(await browser.evaluate("document.getElementById('drawer-report').classList.contains('on')"))


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def main() -> int:
    mock = MockLLM()
    mock.start()
    server = Server()
    server.start()
    browser = Browser(width=1920, height=1080)
    try:
        http(server, "POST", "/api/settings", {
            "llm": {"provider": "custom", "base_url": mock.url, "model": "mock-model", "api_key": "sk-" + "a" * 40},
            "tts": {"voice": "yunyang"},
        })
        http(server, "POST", "/api/profile", {
            "role": VALID_CFG["role"], "background": VALID_CFG["background"], "jd": VALID_CFG["jd"],
            "end_silence_ms": 3500, "params": VALID_CFG["params"],
        })
        seed(server.data_dir / "youpu.db")

        status, page = http(server, "GET", "/api/sessions?limit=20")
        check("seed/history-page", status == 200 and page.get("total") == 24 and len(page.get("items") or []) == 20, f"total={page.get('total')} items={len(page.get('items') or [])}")
        check("seed/has-more", page.get("has_more") is True)
        status, trend = http(server, "GET", "/api/trend?limit=20")
        check("seed/trend-scored", status == 200 and trend["window"]["scored"] == 9 and trend["baseline"]["value"] == 65.0 and trend["training_line"]["value"] == 74, f"scored={trend['window']['scored']} median={trend['baseline']['value']} line={(trend.get('training_line') or {}).get('value')}")
        status, detail = http(server, "GET", f"/api/sessions/{RICH_ID}/report")
        check("seed/rich-report", status == 200 and detail["report"]["schema_version"] == 2 and detail["summary"]["score"] == 72, f"status={status}")

        await browser.start()
        await browser.add_init_script(
            "window.__errs=[];addEventListener('error',e=>window.__errs.push(String(e.message||e.error)));"
            "addEventListener('unhandledrejection',e=>window.__errs.push('promise:'+String(e.reason)));"
        )
        await goto_app(browser, server.base + "/", wait=2.4)

        # 1. setup entry + count
        entry = await browser.evaluate("""(() => ({
          chip: !!document.getElementById('btn-history'),
          label: (document.getElementById('btn-history') || {}).textContent || '',
          setup: document.getElementById('screen-setup').classList.contains('active'),
          errs: window.__errs.slice(),
        }))()""") or {}
        await wait_for(browser, "document.getElementById('history-count').textContent", "24")
        entry_count = await browser.evaluate("""(() => ({
          text: document.getElementById('history-count').textContent,
          hidden: document.getElementById('history-count').hidden,
        }))()""") or {}
        check("entry/chip", entry.get("chip") is True and "面试记录" in entry.get("label", ""), str(entry.get("label", "")).strip())
        check("entry/count", entry_count.get("text") == "24" and entry_count.get("hidden") is False, str(entry_count))
        check("entry/setup-active", entry.get("setup") is True)
        check("entry/no-js-errors", not entry.get("errs"), repr(entry.get("errs")))

        # 2. history screen + list + trend
        await open_history(browser)
        state = await browser.evaluate(HISTORY_STATE_JS) or {}
        check("history/opens", state.get("active") and state.get("bodyScreen") == "history", f'screen={state.get("bodyScreen")}')
        check("history/rows", state.get("rows") == 20, str(state.get("rows")))
        first = state.get("first") or {}
        check("history/first-row", first.get("id") == str(RICH_ID), str(first.get("id")))
        check("history/date", first.get("date") == expected_date(BASE_TS + 13 * 3600.0), f'{first.get("date")}')
        check("history/role", "产品经理" in (first.get("role") or ""), first.get("role"))
        check("history/score-band", first.get("score") == "72" and first.get("band") == "接近要求", f'{first.get("score")}/{first.get("band")}')
        check("history/delta", first.get("delta") == "+2", str(first.get("delta")))
        check("history/training-line", "训练线 74" in (first.get("line") or ""), first.get("line"))
        check("history/aria", "查看复盘" in (first.get("aria") or ""), first.get("aria"))
        check("history/legacy-marked", state.get("legacyRows", 0) >= 2 and str(LEGACY_ID) in (state.get("legacyIds") or []), str(state.get("legacyIds")))
        minus = "\u2212"
        check(
            "history/delta-chain",
            state.get("deltas") == ["+2", "+2", "+2", "+4", minus + "1", "+2", "+3"],
            str(state.get("deltas")),
        )
        check("history/unscored-marked", state.get("unscoredRows") == 1 and state.get("missingRows", 0) >= 1 and state.get("unreadableRows") == 1, f'{state.get("unscoredRows")}/{state.get("missingRows")}/{state.get("unreadableRows")}')
        check("history/summary-strip", "个人中位" in (state.get("summary") or "") and "65" in (state.get("summary") or "") and "训练线" in (state.get("summary") or "") and "74" in (state.get("summary") or ""), state.get("summary"))
        check("trend/svg", state.get("trendSvg") and state.get("canvases") == 0, f'svg={state.get("trendSvg")} canvas={state.get("canvases")}')
        check("trend/dots", state.get("dots") == 9, str(state.get("dots")))
        check("trend/reference-lines", state.get("medianLines") == 1 and state.get("passLines") == 1, f'median={state.get("medianLines")} pass={state.get("passLines")}')
        check("trend/aria", "分数趋势" in (state.get("aria") or "") and "个人中位 65" in (state.get("aria") or "") and "训练线 74" in (state.get("aria") or ""), state.get("aria"))
        check("trend/axis-caption", "纵轴从" in (state.get("caption") or ""), state.get("caption"))
        check("trend/block-sparks", state.get("sparks") == 3 and state.get("sparkKeys") == ["got_it", "said_it_clearly", "held_up"], str(state.get("sparkKeys")))
        check("trend/spark-latest", state.get("sparkValues") == ["65", "80", "70"], str(state.get("sparkValues")))
        check("trend/data-table", state.get("tableRows") == 20, str(state.get("tableRows")))
        check("history/no-js-errors", not state.get("errs"), repr(state.get("errs")))

        # 3. load more
        await browser.evaluate("document.getElementById('btn-history-more').click()")
        await wait_for(browser, "document.querySelectorAll('#history-list .history-row').length", 24)
        more = await browser.evaluate("""(() => ({
          rows: document.querySelectorAll('#history-list .history-row').length,
          hidden: document.getElementById('history-more').hidden,
        }))()""") or {}
        check("history/load-more", more.get("rows") == 24 and more.get("hidden") is True, f'rows={more.get("rows")} hidden={more.get("hidden")}')

        # 4. back to setup
        await browser.evaluate("document.getElementById('btn-history-back').click()")
        await asyncio.sleep(0.4)
        back = await browser.evaluate("({setup: document.getElementById('screen-setup').classList.contains('active'), screen: document.body.dataset.screen})") or {}
        check("history/back", back.get("setup") is True and back.get("screen") == "setup", str(back))

        # 5. reduced motion
        await browser.cmd("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-reduced-motion", "value": "reduce"}]}, session=browser.session)
        await goto_app(browser, server.base + "/")
        await open_history(browser)
        reduced = await browser.evaluate("""(() => ({
          matches: window.matchMedia('(prefers-reduced-motion: reduce)').matches,
          visible: (() => { const svg = document.querySelector('#history-trend svg'); if (!svg) return false; const r = svg.getBoundingClientRect(); return r.width > 0 && r.height > 0; })(),
          opacity: getComputedStyle(document.getElementById('screen-history')).opacity,
          dots: document.querySelectorAll('#history-trend .trend-dot').length,
          errs: window.__errs.slice(),
        }))()""") or {}
        check("reduced-motion/emulated", reduced.get("matches") is True)
        check("reduced-motion/readable", reduced.get("visible") is True and reduced.get("opacity") == "1" and reduced.get("dots") == 9, str(reduced))
        check("reduced-motion/no-js-errors", not reduced.get("errs"), repr(reduced.get("errs")))
        await browser.cmd("Emulation.setEmulatedMedia", {"media": "", "features": []}, session=browser.session)

        # 6. report v2 drawer
        await goto_app(browser, server.base + "/")
        await open_history(browser)
        opened = await open_row(browser, RICH_ID)
        report = await browser.evaluate(REPORT_STATE_JS) or {}
        check("report/opens", opened and report.get("open") and report.get("v2"), f'open={report.get("open")} v2={report.get("v2")}')
        check("report/title", report.get("title") == "面试复盘", report.get("title"))
        check("report/sub", "产品经理" in (report.get("sub") or ""), report.get("sub"))
        check("report/date", expected_date(BASE_TS + 13 * 3600.0) in (report.get("top") or ""), report.get("top"))
        check("report/score", report.get("score") == "72", report.get("score"))
        check("report/band", report.get("band") == "接近要求", report.get("band"))
        check("report/reference-line", "训练线 74" in (report.get("refLine") or "") and "个人中位 65" in (report.get("refLine") or "") and "+7" in (report.get("refLine") or ""), report.get("refLine"))
        check("report/blocks", [b["key"] for b in report.get("blocks") or []] == ["got_it", "said_it_clearly", "held_up"], str(report.get("blocks")))
        check("report/block-names", [b["name"] for b in report.get("blocks") or []] == ["答对没", "说清没", "说住没"], str([b["name"] for b in report.get("blocks") or []]))
        check("report/block-scores", [b["score"] for b in report.get("blocks") or []] == ["65", "80", "70"], str([b["score"] for b in report.get("blocks") or []]))
        check("report/questions", report.get("cards") == 3, str(report.get("cards")))
        # User decision 2026-12-18: fact consistency removed from user-visible UI.
        for kind in ("relevance", "duration", "first", "correction", "retry"):
            check(f"report/badge-{kind}", kind in (report.get("badgeKinds") or []), str(report.get("badgeKinds")))
        check("report/no-fact-badge", "fact" not in (report.get("badgeKinds") or []), str(report.get("badgeKinds")))
        check("report/attempts", report.get("attemptKinds") == ["first", "retry", "first", "first"], str(report.get("attemptKinds")))
        check("report/better-answer", report.get("betterAnswers") == 3 and "更好的回答" in (report.get("betterText") or ""), f'count={report.get("betterAnswers")}')
        check("report/missing-points", report.get("missingPoints", 0) >= 1, str(report.get("missingPoints")))
        check("report/next-action", "下一场只练一件事" in (report.get("nextAction") or "") and "先回答问题" in (report.get("nextAction") or ""), report.get("nextAction"))
        check(
            "report/fact-section-removed",
            report.get("factSectionCount", 0) == 0 and report.get("factContradictions", 0) == 0,
            f"sections={report.get('factSectionCount')} rows={report.get('factContradictions')}",
        )
        check("report/actions", report.get("copy") and report.get("share") and report.get("shareLabel") == "分享版", f'copy={report.get("copy")} share={report.get("share")}')
        check("report/no-js-errors", not report.get("errs"), repr(report.get("errs")))

        await browser.evaluate("document.getElementById('btn-copy-report').click()")
        await asyncio.sleep(0.35)
        copied = await browser.evaluate("document.getElementById('btn-copy-report').textContent")
        check("report/copy-feedback", copied == "已复制", copied)
        await close_drawer(browser)

        # 7. legacy drawer
        opened = await open_row(browser, LEGACY_ID)
        legacy = await browser.evaluate(REPORT_STATE_JS) or {}
        check("legacy/opens", opened and legacy.get("legacy"), f'open={legacy.get("open")} legacy={legacy.get("legacy")}')
        check("legacy/stamp", "旧版复盘" in (legacy.get("legacyStamp") or "") and legacy.get("legacyNote"), legacy.get("legacyStamp"))
        check("legacy/dimensions", legacy.get("dimNames") == ["内容", "结构", "流畅", "表达"], str(legacy.get("dimNames")))
        check("legacy/score", legacy.get("score") == "61", legacy.get("score"))
        check("legacy/no-v2-fields", not legacy.get("v2") and not legacy.get("badgeKinds") and legacy.get("cards") == 0, f'badges={legacy.get("badgeKinds")}')
        check("legacy/actions", legacy.get("copy") and legacy.get("share"), f'copy={legacy.get("copy")} share={legacy.get("share")}')
        check("legacy/no-js-errors", not legacy.get("errs"), repr(legacy.get("errs")))
        await close_drawer(browser)

        # 8. insufficient / unreadable / missing
        opened = await open_row(browser, INSUFFICIENT_ID)
        insufficient = await browser.evaluate(REPORT_STATE_JS) or {}
        check("insufficient/opens", opened and insufficient.get("insufficient"), f'open={insufficient.get("open")} insufficient={insufficient.get("insufficient")}')
        check("insufficient/no-score", insufficient.get("score") == "—", insufficient.get("score"))
        check("insufficient/message", "样本不足" in (insufficient.get("bodyText") or "") and insufficient.get("bodyLength", 0) > 40, str(insufficient.get("bodyLength")))
        check("insufficient/no-js-errors", not insufficient.get("errs"), repr(insufficient.get("errs")))
        await close_drawer(browser)

        for session_id, label in ((UNREADABLE_ID, "unreadable"), (MISSING_ID, "missing")):
            opened = await open_row(browser, session_id)
            broken = await browser.evaluate(REPORT_STATE_JS) or {}
            check(f"{label}/opens", opened and broken.get("unknown"), f'open={broken.get("open")} unknown={broken.get("unknown")}')
            check(f"{label}/readable-fallback", "无法读取" in (broken.get("bodyText") or "") and broken.get("bodyLength", 0) > 30, str(broken.get("bodyLength")))
            check(f"{label}/no-js-errors", not broken.get("errs"), repr(broken.get("errs")))
            await close_drawer(browser)

        # 9. share page v2
        await goto_share(browser, f"{server.base}/share.html?session={RICH_ID}")
        share = await browser.evaluate(SHARE_STATE_JS) or {}
        check("share/title", "产品经理" in (share.get("title") or "") and "面试复盘" in (share.get("title") or ""), share.get("title"))
        check("share/score", share.get("score") == "72", share.get("score"))
        check("share/band", share.get("band") == "接近要求", share.get("band"))
        check("share/reference-line", "训练线 74" in (share.get("refLine") or ""), share.get("refLine"))
        check("share/blocks", share.get("blocks") == ["got_it", "said_it_clearly", "held_up"] and share.get("blockNames") == ["答对没", "说清没", "说住没"], str(share.get("blockNames")))
        check("share/cards", share.get("cards") == 3, str(share.get("cards")))
        # User decision 2026-12-18: fact consistency removed from user-visible UI.
        for kind in ("relevance", "duration", "first", "correction", "retry"):
            check(f"share/badge-{kind}", kind in (share.get("badgeKinds") or []), str(share.get("badgeKinds")))
        check("share/no-fact-badge", "fact" not in (share.get("badgeKinds") or []), str(share.get("badgeKinds")))
        check("share/attempts", share.get("attemptKinds") == ["first", "retry", "first", "first"], str(share.get("attemptKinds")))
        check("share/better-answer", share.get("betterAnswers") == 3 and "更好的回答" in (share.get("betterText") or ""), str(share.get("betterAnswers")))
        check("share/next-card", "下一场只练一件事" in (share.get("next") or ""), share.get("next"))
        check(
            "share/fact-section-removed",
            share.get("factBlockCount", 0) == 0 and share.get("factRows", 0) == 0,
            f"blocks={share.get('factBlockCount')} rows={share.get('factRows')}",
        )
        check("share/no-js-errors", not share.get("errs"), repr(share.get("errs")))

        # 10. print media
        await browser.cmd("Emulation.setEmulatedMedia", {"media": "print"}, session=browser.session)
        await asyncio.sleep(0.3)
        printable = await browser.evaluate(SHARE_STATE_JS) or {}
        check("share/print-progress-hidden", printable.get("progressDisplay") == "none", printable.get("progressDisplay"))
        check("share/print-cards-visible", printable.get("cardOpacity") == "1", printable.get("cardOpacity"))
        check("share/print-badge-border", printable.get("badgeBorder") not in ("", "0px"), printable.get("badgeBorder"))
        await browser.cmd("Emulation.setEmulatedMedia", {"media": "", "features": []}, session=browser.session)

        # 11. legacy share
        await goto_share(browser, f"{server.base}/share.html?session={LEGACY_ID}")
        legacy_share = await browser.evaluate(SHARE_STATE_JS) or {}
        check("share-legacy/stamp", "旧版复盘" in (legacy_share.get("legacyStamp") or "") and legacy_share.get("legacyNote"), legacy_share.get("legacyStamp"))
        check("share-legacy/dimensions", legacy_share.get("legacyDims") == ["内容", "结构", "流畅", "表达"], str(legacy_share.get("legacyDims")))
        check("share-legacy/no-v2-badges", not legacy_share.get("badgeKinds"), str(legacy_share.get("badgeKinds")))
        check("share-legacy/score", legacy_share.get("score") == "61", legacy_share.get("score"))
        check("share-legacy/no-js-errors", not legacy_share.get("errs"), repr(legacy_share.get("errs")))

        # 12. share page without a session still shows the v2 demo
        await goto_share(browser, f"{server.base}/share.html?demo=1")
        demo = await browser.evaluate(SHARE_STATE_JS) or {}
        check("share-demo/v2", demo.get("cards") == 3 and demo.get("blocks") == ["got_it", "said_it_clearly", "held_up"] and demo.get("score") == "63", f'cards={demo.get("cards")} score={demo.get("score")}')
        check("share-demo/no-js-errors", not demo.get("errs"), repr(demo.get("errs")))

        # 12b. a missing session must not silently fall back to demo data.
        await goto_share(browser, f"{server.base}/share.html?session=999999")
        missing = await browser.evaluate("(() => ({text:document.body.textContent||'', cards:document.querySelectorAll('.score-big').length, errs:window.__errs||[]}))()") or {}
        check("share-missing/no-demo", "不在这台电脑上" in missing.get("text", "") and missing.get("cards") == 0, str(missing.get("text", "")[:100]))
        check("share-missing/no-js-errors", not missing.get("errs"), repr(missing.get("errs")))

        # 13. report preview fixture (the demo v2 report) stays E2E-compatible
        await browser.navigate(server.base + "/#preview-report", wait=0.6)
        await browser.cmd("Page.reload", {"ignoreCache": True}, session=browser.session)
        await wait_for(browser, "!!document.querySelector('#report-body .report-sheet')", True, timeout=10)
        await asyncio.sleep(1.0)
        preview = await browser.evaluate(REPORT_STATE_JS) or {}
        check("preview/opens", preview.get("open") and preview.get("v2"), f'open={preview.get("open")} v2={preview.get("v2")}')
        check("preview/score", preview.get("score") == "63", preview.get("score"))
        check("preview/copy", preview.get("copy"), str(preview.get("copy")))
        check("preview/no-js-errors", not preview.get("errs"), repr(preview.get("errs")))

        # 14. tiered empty / legacy-only / one-session / two-session states
        fresh = Server()
        fresh.start()
        try:
            await goto_app(browser, fresh.base + "/")
            await browser.evaluate("document.getElementById('btn-history').click()")
            await asyncio.sleep(1.2)
            empty = await browser.evaluate("""(() => ({
              emptyHidden: document.getElementById('history-empty').hidden,
              emptyText: document.getElementById('history-empty').textContent.trim(),
              rows: document.querySelectorAll('#history-list .history-row').length,
              trendText: document.getElementById('history-trend').textContent.trim(),
              countHidden: document.getElementById('history-count').hidden,
              errs: window.__errs.slice(),
            }))()""") or {}
            check("empty/state", empty.get("emptyHidden") is False and "还没有面试记录" in (empty.get("emptyText") or ""), (empty.get("emptyText") or "")[:40])
            check("empty/no-chart", empty.get("rows") == 0 and empty.get("trendText") == "" and empty.get("countHidden") is True, str(empty))
            check("empty/no-js-errors", not empty.get("errs"), repr(empty.get("errs")))

            insert_session(fresh.data_dir / "youpu.db", 500, BASE_TS - 7200.0, report=legacy_report(58), duration_sec=500.0)
            await goto_app(browser, fresh.base + "/")
            await browser.evaluate("document.getElementById('btn-history').click()")
            await asyncio.sleep(1.2)
            legacy_only = await browser.evaluate("""(() => ({
              rows: document.querySelectorAll('#history-list .history-row').length,
              legacyChips: document.querySelectorAll('#history-list .legacy-chip').length,
              dots: document.querySelectorAll('#history-trend .trend-dot').length,
              lines: document.querySelectorAll('#history-trend .trend-line').length,
              emptyText: (document.querySelector('#history-trend .trend-empty') || {}).textContent || '',
              tableRows: document.querySelectorAll('#history-trend .trend-data table tbody tr').length,
              errs: window.__errs.slice(),
            }))()""") or {}
            check("legacy-only/list", legacy_only.get("rows") == 1 and legacy_only.get("legacyChips") == 1, str(legacy_only.get("rows")))
            check("legacy-only/trend-labelled", legacy_only.get("dots") == 0 and legacy_only.get("lines") == 0 and "旧版" in (legacy_only.get("emptyText") or ""), (legacy_only.get("emptyText") or "")[:60])
            check("legacy-only/table", legacy_only.get("tableRows") == 1, str(legacy_only.get("tableRows")))
            check("legacy-only/no-js-errors", not legacy_only.get("errs"), repr(legacy_only.get("errs")))

            insert_session(fresh.data_dir / "youpu.db", 501, BASE_TS - 3600.0, report=v2_report(58, (52, 60, 55)), report_version=2)
            await goto_app(browser, fresh.base + "/")
            await browser.evaluate("document.getElementById('btn-history').click()")
            await asyncio.sleep(1.2)
            one = await browser.evaluate("""(() => ({
              dots: document.querySelectorAll('#history-trend .trend-dot').length,
              overall: document.querySelectorAll('#history-trend .trend-line.overall').length,
              median: document.querySelectorAll('#history-trend .trend-line.median').length,
              pass: document.querySelectorAll('#history-trend .trend-line.pass').length,
              note: (document.querySelector('#history-trend .trend-note') || {}).textContent || '',
              errs: window.__errs.slice(),
            }))()""") or {}
            check("one-session/dot", one.get("dots") == 1 and one.get("overall") == 0, f'dots={one.get("dots")} overall={one.get("overall")}')
            check("one-session/data-lines", one.get("median") == 0 and one.get("pass") == 1, f'median={one.get("median")} pass={one.get("pass")}')
            check("one-session/note", "再跑一场" in (one.get("note") or ""), one.get("note"))
            check("one-session/no-js-errors", not one.get("errs"), repr(one.get("errs")))

            insert_session(fresh.data_dir / "youpu.db", 502, BASE_TS, report=v2_report(62, (56, 64, 60)), report_version=2)
            await goto_app(browser, fresh.base + "/")
            await browser.evaluate("document.getElementById('btn-history').click()")
            await asyncio.sleep(1.2)
            two = await browser.evaluate("""(() => ({
              dots: document.querySelectorAll('#history-trend .trend-dot').length,
              overall: document.querySelectorAll('#history-trend .trend-line.overall').length,
              median: document.querySelectorAll('#history-trend .trend-line.median').length,
              summary: document.getElementById('history-summary').textContent,
              errs: window.__errs.slice(),
            }))()""") or {}
            check("two-sessions/line", two.get("dots") == 2 and two.get("overall") == 1 and two.get("median") == 1, f'dots={two.get("dots")} overall={two.get("overall")} median={two.get("median")}')
            check("two-sessions/summary", "个人中位" in (two.get("summary") or "") and "58" in (two.get("summary") or ""), two.get("summary"))
            check("two-sessions/no-js-errors", not two.get("errs"), repr(two.get("errs")))
        finally:
            fresh.stop()

    finally:
        await browser.close()
        server.stop()
        mock.stop()

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [(name, detail) for name, ok, detail in RESULTS if not ok]
    print(f"\n{passed}/{len(RESULTS)} checks passed")
    for name, detail in failed:
        print(f"  [FAIL] {name} — {detail}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
