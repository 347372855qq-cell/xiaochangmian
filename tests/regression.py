"""小场面 — regression suite.

Runs the whole stack in isolation:
  * a temp data dir (MIRROR_DATA_DIR)
  * TTS disabled (MIRROR_TTS=off) so tests never depend on the network
  * a local mock OpenAI-compatible LLM (tests/mock_llm.py)
  * a uvicorn subprocess on a free port

Run from the project root:
    python tests/regression.py

Exit code 0 = all required tests passed.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from mock_llm import MockLLM  # noqa: E402
from cdp import Browser  # noqa: E402

VALID_CFG = {
    "role": "产品经理",
    "background": "三年 SaaS 产品经验，负责会员增长，做过 0-1 项目。",
    "jd": "负责商业化产品规划与落地，主导定价与打包策略。",
    "voice": "yunyang",
    "params": {
        "interrupt_probability": 0.1,
        "harshness": 3,
        "stress_test_probability": 0.1,
        "event_frequency": 0.1,
        "silence_probability": 0,
    },
    # hidden timing knobs (only used by tests / advanced config)
    "min_minutes": 0.1,
    "max_minutes": 0.3,
    "min_report_seconds": 1,
    "min_report_answers": 2,
    "min_report_chars": 20,
}
SHORT_ANSWERS = [
    "我做过三年 SaaS 产品，主要负责会员增长。去年我把试用期从 7 天改成 14 天，并重做了付费墙，会员转化率从 8% 提到 12%。",
    "当时研发资源不够，我先把需求拆成两个阶段：第一阶段只保付费链路，第二阶段再补增长功能，最后按期上线。",
    "如果重来一次，我会更早做数据埋点，因为当时的转化归因不够准；这件事让我后来养成了先定义指标再动手的习惯。",
]

RESULTS: list[tuple[str, bool, str]] = []


def ok(name: str, detail: str = "") -> None:
    RESULTS.append((name, True, detail))
    print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))


def fail(name: str, detail: str) -> None:
    RESULTS.append((name, False, detail))
    print(f"[FAIL] {name} — {detail}")


def skip(name: str, detail: str) -> None:
    RESULTS.append((name, True, "SKIP: " + detail))
    print(f"[SKIP] {name} — {detail}")


class Server:
    def __init__(self) -> None:
        self.port = self._free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.ws = f"ws://127.0.0.1:{self.port}/ws/interview"
        self.data_dir = Path(tempfile.mkdtemp(prefix="mirror-reg-"))
        self.proc: subprocess.Popen | None = None
        self.log_path = self.data_dir / "server.out"

    @staticmethod
    def _free_port() -> int:
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        return port

    def start(self) -> None:
        env = os.environ.copy()
        env["MIRROR_DATA_DIR"] = str(self.data_dir)
        env["MIRROR_TTS"] = "off"
        # UI tests need the setup ASR gate to behave as ready without shipping a
        # 464MB model into every temp data dir. The production launcher never
        # sets this hook.
        env["MIRROR_ASR_TEST_READY"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        self._log = open(self.log_path, "wb")
        self.proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.server:app", "--host", "127.0.0.1", "--port", str(self.port)],
            cwd=str(ROOT),
            env=env,
            stdout=self._log,
            stderr=subprocess.STDOUT,
        )
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                status, _ = http_get(self.base + "/api/health")
                if status == 200:
                    return
            except Exception:
                pass
            time.sleep(0.3)
        raise RuntimeError("server did not start; log:\n" + self.log_path.read_text("utf-8", errors="replace")[-3000:])

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        try:
            self._log.close()
        except Exception:
            pass


SERVER: Server | None = None


def http(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    url = path if path.startswith("http") else (SERVER.base if SERVER else "") + path
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=40) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(body)
        except json.JSONDecodeError:
            return exc.code, {"raw": body}


def http_get(path: str) -> tuple[int, dict]:
    return http("GET", path)


def http_text(path: str) -> str:
    with urllib.request.urlopen(SERVER.base + path, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


# --------------------------------------------------------------------------
# WebSocket helpers
# --------------------------------------------------------------------------
async def ws_expect_error(cfg: dict, contains: str, timeout: float = 40) -> str:
    async with websockets.connect(SERVER.ws, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
            if msg.get("type") == "error":
                assert contains in msg.get("message", ""), f"expected '{contains}' in: {msg}"
                return msg["message"]
            # The fast start sends greeting/opening before a background plan
            # failure is reported; these are not errors.
            if msg.get("type") in ("session_started", "preparing", "line", "listen", "filler"):
                continue
        raise TimeoutError("no error message")


async def ws_expect_fallback(cfg: dict, timeout: float = 40) -> str:
    """A plan/auth failure must fall back to the seed plan, not dead-end."""
    async with websockets.connect(SERVER.ws, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        deadline = time.time() + timeout
        asked = False
        while time.time() < deadline:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
            if msg.get("type") == "error":
                raise AssertionError("plan failure surfaced as fatal error: " + str(msg))
            if msg.get("type") == "listen" and msg.get("on") and msg.get("awaiting") in ("answer", "repeat"):
                if not asked:
                    asked = True
                    await ws.send(json.dumps({"type": "user_utterance", "text": "我先介绍一下自己的项目经历。"}, ensure_ascii=False))
                    continue
            if asked and msg.get("type") in ("line", "listen"):
                return str(msg.get("text") or msg.get("awaiting") or "continued")
        raise TimeoutError("no seed-plan continuation after plan failure")


async def ws_full_session(mock: MockLLM, cfg: dict | None = None, send_metrics: bool = True) -> dict:
    cfg = dict(cfg or VALID_CFG)
    lines: list[dict] = []
    progress: list[dict] = []
    answers = 0
    report: dict | None = None
    metrics = {
        "speech_ms": 8000,
        "pause_count": 2,
        "long_pause_count": 1,
        "longest_pause_ms": 1400,
        "rms_mean": 0.05,
        "rms_cv": 0.35,
        "f0_mean_hz": 190,
        "f0_std_st": 2.4,
        "f0_range_st": 9.0,
        "latency_ms": 900,
    }
    async with websockets.connect(SERVER.ws, ping_interval=None, max_size=2**22) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        deadline = time.time() + 90
        while time.time() < deadline:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=90))
            t = msg.get("type")
            if t == "line":
                lines.append(msg)
            elif t == "listen" and msg.get("on") and msg.get("awaiting") in ("answer", "repeat", "closing"):
                if msg.get("awaiting") == "closing":
                    await ws.send(json.dumps({"type": "hangup"}))
                elif answers < len(SHORT_ANSWERS):
                    await asyncio.sleep(0.4)
                    payload = {"type": "user_utterance", "text": SHORT_ANSWERS[answers]}
                    if send_metrics:
                        payload["metrics"] = metrics
                        payload["tone"] = {"label": "犹豫", "confidence": 0.7}
                    await ws.send(json.dumps(payload, ensure_ascii=False))
                    answers += 1
                else:
                    await ws.send(json.dumps({"type": "hangup"}))
            elif t == "ended":
                await ws.send(json.dumps({"type": "request_report"}))
            elif t == "report_progress":
                progress.append(msg)
            elif t == "report":
                report = msg["report"]
                break
            elif t == "error":
                raise AssertionError("session error: " + msg.get("message", ""))
    assert report is not None, "no report"
    return {"report": report, "lines": lines, "answers": answers, "progress": progress}


async def ws_hangup_insufficient(cfg: dict) -> dict:
    async with websockets.connect(SERVER.ws, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
            if msg.get("type") == "session_started":
                break
            if msg.get("type") == "error":
                raise AssertionError("unexpected start error: " + msg.get("message", ""))
        await ws.send(json.dumps({"type": "hangup"}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
            if msg.get("type") == "ended":
                await ws.send(json.dumps({"type": "request_report"}))
                continue
            if msg.get("type") == "report":
                return msg["report"]


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------
async def test_static(mock: MockLLM) -> None:
    html = http_text("/")
    assert "小场面" in html, "index missing brand"
    assert 'id="btn-start"' in html and 'id="error-banner"' in html
    js = http_text("/app.js")
    assert "updateReady" in js and 'addEventListener("input"' in js
    assert "endLocally" in js and "stopAllAudio" in js, "disconnect cleanup missing"
    assert "finishAnswer" in js and "estimateF0" in js, "long-answer/prosody wiring missing"
    html = html + http_text("/")
    assert 'id="btn-finish"' in html and 'id="f-endsilence"' in html, "answer-end controls missing"
    css = http_text("/style.css")
    assert "error-banner" in css
    ok("static/index·js·css", "page + wiring + disconnect cleanup + prosody present")


async def test_share_page(mock: MockLLM) -> None:
    html = http_text("/share.html")
    assert "share.css" in html and "share.js" in html
    css = http_text("/share.css")
    js = http_text("/share.js")
    assert "prefers-reduced-motion" in css
    assert "IntersectionObserver" in js
    ok("static/share-page", "magazine share page served")


async def test_default_settings(mock: MockLLM) -> None:
    status, data = http_get("/api/settings")
    assert status == 200
    assert data["llm"]["has_key"] is False
    assert data["llm"]["model"] == "deepseek-flash"
    ok("settings/default", "no key by default, model=deepseek-flash")


async def test_ws_missing_fields(mock: MockLLM) -> None:
    cfg = {"role": "产品经理", "background": "", "jd": "", "test_mode": True}
    msg = await ws_expect_error(cfg, "请先填写")
    ok("ws/missing-fields-rejected", msg[:40])


async def test_ws_no_key(mock: MockLLM) -> None:
    msg = await ws_expect_error(VALID_CFG, "API Key")
    ok("ws/no-key-rejected", msg[:40])


async def test_non_ascii_key_rejected(mock: MockLLM) -> None:
    status, data = http("POST", "/api/settings", {"llm": {"api_key": "职位：负责商业化产品"}})
    assert status == 400 and "中文" in data.get("message", ""), (status, data)
    ok("settings/non-ascii-key-rejected", data["message"])


async def test_settings_test_no_key(mock: MockLLM) -> None:
    status, data = http("POST", "/api/settings/test", {})
    assert data["ok"] is False and "API Key" in data["message"], data
    ok("settings/test-no-key", data["message"])


async def test_ui_key_guide_no_key(mock: MockLLM) -> None:
    """No-key path must expose the tutorial callout and keep a fallback link."""
    browser = Browser()
    await browser.start()
    try:
        await browser.navigate(SERVER.base + "/")
        await asyncio.sleep(0.8)
        await browser.evaluate("document.getElementById('btn-settings').click()")
        await asyncio.sleep(0.4)
        first = await browser.evaluate(
            """(() => ({
              calloutHidden: document.getElementById('key-guide-callout').hidden,
              fallbackHidden: document.getElementById('key-guide-fallback').hidden,
              link: document.querySelector('#key-guide-fallback a')?.getAttribute('href') || '',
              calloutLink: document.querySelector('#key-guide-callout a')?.getAttribute('href') || '',
            }))()"""
        )
        assert first["calloutHidden"] is False, first
        assert first["fallbackHidden"] is True, first
        assert first["link"] == "/guide-api-key.html", first
        assert first["calloutLink"] == "/guide-api-key.html", first
        await browser.evaluate("document.getElementById('key-guide-close').click()")
        second = await browser.evaluate(
            """(() => ({
              calloutHidden: document.getElementById('key-guide-callout').hidden,
              fallbackHidden: document.getElementById('key-guide-fallback').hidden,
            }))()"""
        )
        assert second["calloutHidden"] is True and second["fallbackHidden"] is False, second
    finally:
        await browser.close()
    ok("ui/key-guide-no-key", "callout visible, close leaves fallback link")


async def test_feedback_api(mock: MockLLM) -> None:
    status, data = http(
        "POST",
        "/api/feedback/question",
        {"session_id": 1, "question_index": 2, "question_text": "讲一个你最有成就感的项目。", "tag": "generic"},
    )
    assert status == 200 and data["tags"] == ["generic"], data
    status, data = http(
        "POST",
        "/api/feedback/question",
        {"session_id": 1, "question_index": 2, "question_text": "讲一个你最有成就感的项目。", "tag": "hard"},
    )
    assert status == 200 and data["tags"] == ["generic", "hard"], data
    status, data = http_get("/api/feedback/question?session_id=1&question_index=2")
    assert status == 200 and data["tags"] == ["generic", "hard"], data
    status, data = http(
        "POST",
        "/api/feedback/question",
        {"session_id": 1, "question_index": 2, "question_text": "讲一个你最有成就感的项目。", "tag": "generic"},
    )
    assert status == 200 and data["tags"] == ["hard"], data
    status, data = http(
        "POST",
        "/api/feedback/entry",
        {"kind": "idea", "text": "希望增加按公司筛选历史记录。", "page": "test"},
    )
    assert status == 200 and data["ok"] is True, data
    status, summary = http_get("/api/feedback/summary")
    assert status == 200 and summary["questions"] == 1 and summary["entries"] >= 1, summary
    md = http_text("/api/feedback/export")
    assert "太泛" not in md and "太难" in md and "按公司筛选" in md, md[:500]
    ok("feedback/api", f"tags + entries + export ({len(md)} chars)")


async def test_feedback_ui(mock: MockLLM) -> None:
    browser = Browser()
    await browser.start()
    try:
        await browser.navigate(SERVER.base + "/feedback.html")
        await asyncio.sleep(0.6)
        await browser.evaluate(
            """(() => {
              document.getElementById('fb-text').value = '题目有点重复，希望换一批。';
              document.getElementById('btn-feedback-records').click();
              document.getElementById('fb-save').click();
            })()"""
        )
        await asyncio.sleep(0.8)
        state = await browser.evaluate(
            """(() => ({
              status: document.getElementById('fb-status').textContent,
              summary: document.getElementById('fb-summary').textContent,
              recent: document.querySelectorAll('#fb-recent li').length,
              recordsVisible: !document.getElementById('recent').hidden,
              errs: window.__errs || [],
            }))()"""
        )
        assert ("已提交" in state["status"] or "已保存在本机" in state["status"]), state
        assert state["recordsVisible"] and state["recent"] >= 1, state
        assert not state["errs"], state
    finally:
        await browser.close()
    ok("feedback/ui", "save local text + recent list")


async def test_configure_mock(mock: MockLLM) -> None:
    mock.mode = "normal"
    status, data = http(
        "POST",
        "/api/settings",
        {"llm": {"provider": "custom", "base_url": mock.url, "model": "mock-model", "api_key": "sk-" + "a" * 40}},
    )
    assert status == 200 and data["llm"]["has_key"] is True, data
    status, data = http("POST", "/api/settings/test", {})
    assert data["ok"] is True, data
    assert "mock-model" in data.get("models", []), data
    ok("settings/mock-llm-connected", data["message"])
    ok("settings/models-discovered", ", ".join(data.get("models", [])))


async def test_prewarm_plan(mock: MockLLM) -> None:
    status, data = http(
        "POST",
        "/api/prewarm",
        {"role": "预热回归岗位", "background": "用于预热回归测试的背景信息，内容足够长。", "jd": "用于预热回归测试的岗位描述，内容足够长。"},
    )
    assert status == 200 and data.get("ok") is True, (status, data)
    ok("api/prewarm", "question plan warmed before start")


async def test_ws_tick_interrupt(mock: MockLLM) -> None:
    """Standard mode must actually interrupt a long answer (tick path)."""
    mock.mode = "normal"
    cfg = dict(VALID_CFG, role="打断回归岗位", params={"interrupt_probability": 0.15, "harshness": 3, "stress_test_probability": 0.15, "event_frequency": 0})
    async with websockets.connect(SERVER.ws, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        started = False
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
            if msg.get("type") == "error":
                raise AssertionError("start failed: " + msg.get("message", ""))
            if msg.get("type") == "session_started":
                started = True
            if started and msg.get("type") == "listen" and msg.get("on"):
                break
        await ws.send(json.dumps({"type": "tick", "elapsed_ms": 65000}))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
            if msg.get("type") == "error":
                raise AssertionError("tick failed: " + msg.get("message", ""))
            if msg.get("type") == "line" and msg.get("kind") == "interrupt":
                break
    ok("ws/tick-interrupt", "long answer gets interrupted in standard mode")


async def test_full_session_thinking_disabled(mock: MockLLM) -> None:
    """Regression: DeepSeek thinking mode must be disabled, else empty content."""
    mock.calls.clear()
    mock.mode = "thinking_default"
    result = await ws_full_session(mock)
    report = result["report"]
    assert report.get("insufficient") is False, report
    assert report.get("score") is not None, report
    assert len(report.get("dimensions", [])) >= 3, report
    assert report.get("source") == "llm", report
    assert result["progress"], "report progress event missing"
    names = [d.get("name") for d in report.get("dimensions", [])]
    assert "表达" in names, f"expression dimension missing: {names}"
    expr = report.get("expression") or {}
    assert expr.get("speed_cpm", 0) > 0, expr
    # the client must have sent thinking disabled on every request
    assert mock.calls, "mock llm not called"
    for call in mock.calls:
        assert (call.get("thinking") or {}).get("type") == "disabled", "thinking not disabled in request"
    plan_calls = [c for c in mock.calls if "问题计划" in json.dumps(c, ensure_ascii=False)]
    assert plan_calls, "no plan call"
    assert plan_calls[0].get("response_format") == {"type": "json_object"}, "plan call missing json response_format"
    assert any("声音线索" in json.dumps(c, ensure_ascii=False) for c in mock.calls), "tone hint not injected into interviewer prompt"
    mock.mode = "normal"
    ok("ws/full-session-thinking-disabled", f"score={report['score']}, lines={len(result['lines'])}")


async def test_expression_absent_without_metrics(mock: MockLLM) -> None:
    mock.mode = "normal"
    result = await ws_full_session(mock, send_metrics=False)
    report = result["report"]
    names = [d.get("name") for d in report.get("dimensions", [])]
    assert "表达" not in names, f"expression should be absent without metrics: {names}"
    assert report.get("unscored_note"), "missing unscored note"
    ok("ws/expression-absent-without-audio", "no 表达 dim, note shown")


async def test_insufficient_report(mock: MockLLM) -> None:
    mock.mode = "normal"
    report = await ws_hangup_insufficient(dict(VALID_CFG, min_report_seconds=90, min_report_answers=2, min_report_chars=80))
    assert report.get("insufficient") is True, report
    assert report.get("score") is None, report
    ok("ws/insufficient-no-score", report.get("reason", "")[:50])


async def test_empty_response_error(mock: MockLLM) -> None:
    mock.mode = "empty"
    # unique profile so the plan cache cannot hide the LLM error
    cfg = dict(VALID_CFG, role="空回复测试岗位")
    msg = await ws_expect_fallback(cfg)
    mock.mode = "normal"
    ok("ws/empty-response-seed-fallback", msg[:60])


async def test_auth_error(mock: MockLLM) -> None:
    mock.mode = "auth401"
    cfg = dict(VALID_CFG, role="鉴权测试岗位")
    msg = await ws_expect_fallback(cfg)
    mock.mode = "normal"
    ok("ws/auth-error-seed-fallback", msg[:60])


async def test_profile_roundtrip(mock: MockLLM) -> None:
    profile = {"role": "数据分析师", "background": "两年数据分析经验，做过 A/B 实验。", "jd": "负责指标体系与实验分析。", "params": {"harshness": 2}}
    status, data = http("POST", "/api/profile", profile)
    assert status == 200
    status, data = http_get("/api/profile")
    assert data["profile"]["role"] == "数据分析师"
    assert data["profile"]["params"]["harshness"] == 2
    ok("profile/cache-roundtrip", "saved and loaded")


async def test_bank_growth(mock: MockLLM) -> None:
    status, data = http_get("/api/bank")
    # Generated plans no longer append to the bank; the endpoint must stay
    # readable even when the curated bank is empty in a fresh data dir.
    assert status == 200 and "total" in data and "items" in data, data
    ok("bank/readable", f"total={data['total']}")


async def test_ping(mock: MockLLM) -> None:
    async with websockets.connect(SERVER.ws, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "ping"}))
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
        assert msg.get("type") == "pong", msg
    ok("ws/ping-pong", "heartbeat ok")


async def test_ws_double_start(mock: MockLLM) -> None:
    cfg = dict(VALID_CFG, test_mode=True)
    async with websockets.connect(SERVER.ws, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
            if msg.get("type") == "session_started":
                break
            if msg.get("type") == "error":
                raise AssertionError("start failed: " + msg.get("message", ""))
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=20))
            if msg.get("type") == "error":
                assert "会话正在进行中" in msg.get("message", ""), msg
                break
    ok("ws/double-start-rejected", "already-running guard works")


async def test_ws_disconnect_finalized(mock: MockLLM) -> None:
    cfg = dict(VALID_CFG, test_mode=True)
    ws = await websockets.connect(SERVER.ws, ping_interval=None)
    try:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=40))
            if msg.get("type") == "session_started":
                break
            if msg.get("type") == "error":
                raise AssertionError("start failed: " + msg.get("message", ""))
    finally:
        await ws.close()
    await asyncio.sleep(0.8)
    status, data = http_get("/api/sessions")
    assert status == 200 and data["items"], data
    latest = data["items"][0]
    assert latest["end_reason"] == "disconnect", latest
    ok("ws/disconnect-finalized", f"session {latest['id']} marked disconnect")


async def test_logs_endpoint(mock: MockLLM) -> None:
    status, data = http_get("/api/logs?lines=10")
    assert status == 200 and isinstance(data.get("lines"), list), data
    ok("logs/endpoint", f"{len(data['lines'])} lines")


async def test_profile_backup(mock: MockLLM) -> None:
    # two saves: the second one must keep the first as .bak
    http("POST", "/api/profile", {"role": "备份测试", "background": "第一版背景信息，内容足够长。", "jd": "第一版岗位描述，内容足够长。"})
    http("POST", "/api/profile", {"role": "备份测试2", "background": "第二版背景信息，内容足够长。", "jd": "第二版岗位描述，内容足够长。"})
    bak = SERVER.data_dir / "profile.json.bak"
    assert bak.exists(), "profile backup missing"
    assert bak.read_text("utf-8").strip(), "profile backup empty"
    ok("profile/backup", "previous profile kept as .bak")


UI_STATE_JS = """(() => ({
  voices: document.querySelectorAll('#f-voice option').length,
  role: (document.getElementById('f-role') || {}).value || '',
  disabled: document.getElementById('btn-start').disabled,
  banner: document.getElementById('error-banner').classList.contains('on'),
  hint: document.getElementById('start-hint').textContent || ''
}))()"""


async def test_ui_bootstrap(mock: MockLLM) -> None:
    seeded = {
        "role": "UI测试岗位",
        "background": "用于界面回归测试的背景信息，包含项目与数据。",
        "jd": "用于界面回归测试的岗位描述，负责产品规划与落地。",
        "params": {"harshness": 3},
        "end_silence_ms": 3500,
    }
    status, _ = http("POST", "/api/profile", seeded)
    assert status == 200
    browser = Browser()
    await browser.start()
    try:
        await browser.navigate(SERVER.base + "/")
        state = await browser.evaluate(UI_STATE_JS)
        assert state["voices"] >= 3, f"voice options missing: {state}"
        assert state["role"] == seeded["role"], f"profile not loaded: {state}"
        assert state["disabled"] is False, f"start still disabled: {state}"
        assert state["banner"] is False, f"error banner shown: {state}"
    finally:
        await browser.close()
    ok("ui/bootstrap", "voices + cached profile + start enabled")


async def test_ui_presets(mock: MockLLM) -> None:
    browser = Browser()
    await browser.start()
    try:
        await browser.navigate(SERVER.base + "/")
        state = await browser.evaluate(
            """(() => {
              document.getElementById('preset-pressure').click();
              const read = () => ({
                interrupt: +document.getElementById('p-interrupt').value,
                harsh: +document.getElementById('p-harsh').value,
                stress: +document.getElementById('p-stress').value,
                event: +document.getElementById('p-event').value,
                on: (document.querySelector('.preset.on') || {}).id || ''
              });
              const pressure = read();
              document.getElementById('preset-gentle').click();
              const gentle = read();
              document.getElementById('preset-standard').click();
              const standard = read();
              return { pressure, gentle, standard };
            })()"""
        )
        assert state["pressure"] == {"interrupt": 40, "harsh": 4, "stress": 30, "event": 30, "on": "preset-pressure"}, state
        assert state["gentle"] == {"interrupt": 5, "harsh": 2, "stress": 5, "event": 10, "on": "preset-gentle"}, state
        assert state["standard"] == {"interrupt": 15, "harsh": 3, "stress": 15, "event": 25, "on": "preset-standard"}, state
    finally:
        await browser.close()
    ok("ui/presets", "温和/标准/压力面写入参数并高亮")


async def test_ui_end_silence(mock: MockLLM) -> None:
    browser = Browser()
    await browser.start()
    try:
        await browser.navigate(SERVER.base + "/")
        state = await browser.evaluate(
            """(() => {
              const el = document.getElementById('f-endsilence');
              const min = el.min, max = el.max, step = el.step;
              el.value = '6800';              el.dispatchEvent(new Event('input', { bubbles: true }));
              return { min, max, step, label: document.getElementById('v-endsilence').textContent };
            })()"""
        )
        assert state["min"] == "1000" and state["max"] == "10000", state
        assert state["step"] == "100", state
        assert state["label"] == "6.8 秒", state
    finally:
        await browser.close()
    ok("ui/end-silence", "1–10s slider + live label")


async def test_ui_restart_recovery(mock: MockLLM) -> None:
    seeded = {
        "role": "UI断线恢复岗位",
        "background": "用于断线恢复测试的背景，内容足够长。",
        "jd": "用于断线恢复测试的岗位描述，内容足够长。",
        "params": {"harshness": 2},
    }
    status, _ = http("POST", "/api/profile", seeded)
    assert status == 200
    browser = Browser()
    await browser.start()
    try:
        await browser.block(["*/api/bootstrap*", "*/api/settings*", "*/api/profile*"])
        await browser.navigate(SERVER.base + "/", wait=2.0)
        broken = await browser.evaluate(UI_STATE_JS)
        assert broken["banner"] is True, f"failure not surfaced: {broken}"
        assert broken["disabled"] is True, f"start should be disabled on load failure: {broken}"
        assert broken["voices"] >= 3, f"voice list must not be empty on load failure: {broken}"

        # a failed UI load must never wipe the saved profile
        status, data = http_get("/api/profile")
        assert data["profile"]["role"] == seeded["role"], data

        await browser.unblock()
        await browser.evaluate("document.getElementById('btn-retry').click()")
        await asyncio.sleep(2.2)
        recovered = await browser.evaluate(UI_STATE_JS)
        assert recovered["banner"] is False, f"banner not cleared after retry: {recovered}"
        assert recovered["role"] == seeded["role"], f"profile not reloaded: {recovered}"
        assert recovered["disabled"] is False, f"start still disabled after recovery: {recovered}"
    finally:
        await browser.close()
    ok("ui/restart-recovery", "load failure surfaced, no data loss, retry restores UI")


async def test_extract_json_unit(mock: MockLLM) -> None:
    from app.llm import LLMError, _extract_json

    assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _extract_json('前言 {"b": [1,2]} 尾') == {"b": [1, 2]}
    try:
        _extract_json("")
        raise AssertionError("empty should raise")
    except LLMError:
        pass
    ok("llm/json-extraction", "fenced + embedded json")


async def test_ws_foreign_origin_rejected(mock: MockLLM) -> None:
    import inspect
    kw = "additional_headers" if "additional_headers" in inspect.signature(websockets.connect).parameters else "extra_headers"
    for path in ("/ws/interview", "/ws/asr"):
        url = f"ws://127.0.0.1:{SERVER.port}{path}"
        rejected = False
        try:
            async with websockets.connect(url, ping_interval=None, **{kw: {"Origin": "https://evil.example"}}) as ws:
                await asyncio.wait_for(ws.recv(), timeout=5)
        except Exception:
            rejected = True
        assert rejected, f"foreign Origin was not rejected on {path}"
    ok("ws/foreign-origin-rejected", "/ws/interview and /ws/asr reject foreign Origin")


async def test_local_token_port_scoping_and_403_log(mock: MockLLM) -> None:
    # 1) Same-origin POST without cookie -> 403 + server.log warning.
    payload = json.dumps({"message": "probe403", "context": "test"}).encode("utf-8")
    req_403 = urllib.request.Request(
        SERVER.base + "/api/client-log",
        data=payload,
        headers={"Content-Type": "application/json", "Origin": SERVER.base},
        method="POST",
    )
    status_403 = 0
    body_403: dict = {}
    try:
        with urllib.request.urlopen(req_403, timeout=10) as resp:
            status_403 = resp.status
    except urllib.error.HTTPError as exc:
        status_403 = exc.code
        body_403 = json.loads(exc.read().decode("utf-8", errors="replace"))
    assert status_403 == 403 and body_403.get("message") == "local token missing", (status_403, body_403)

    # 2) GET /api/health issues a port-scoped cookie with 7-day Max-Age.
    with urllib.request.urlopen(urllib.request.Request(SERVER.base + "/api/health"), timeout=10) as resp:
        assert resp.status == 200
        set_cookies = resp.headers.get_all("Set-Cookie") or []
    expected_name = f"xcm_local_token_{SERVER.port}="
    matched = [c for c in set_cookies if expected_name in c]
    assert matched, f"missing port-scoped cookie {expected_name!r} in {set_cookies!r}"
    assert "Max-Age=604800" in matched[0], matched[0]
    cookie_pair = matched[0].split(";", 1)[0].strip()

    # 3) Retry POST /api/client-log with port-scoped cookie succeeds.
    req_ok = urllib.request.Request(
        SERVER.base + "/api/client-log",
        data=payload,
        headers={"Content-Type": "application/json", "Origin": SERVER.base, "Cookie": cookie_pair},
        method="POST",
    )
    with urllib.request.urlopen(req_ok, timeout=10) as resp:
        assert resp.status == 200
        assert json.loads(resp.read().decode("utf-8")).get("ok") is True

    # 4) Verify server.log recorded the 403 instead of failing silently.
    server_log = (SERVER.data_dir / "logs" / "server.log").read_text("utf-8", errors="replace")
    assert "local_guard: rejected POST /api/client-log" in server_log, server_log[-500:]
    ok("auth/token-port-scoped-403-logged", f"{expected_name[:-1]} Max-Age=604800 + 403 logged")


async def test_tts(mock: MockLLM) -> None:
    status, data = http_get("/api/tts/preview?voice=yunyang")
    if not data.get("ok"):
        skip("tts/preview", "TTS disabled or network unavailable: " + str(data.get("message"))[:60])
        return
    ok("tts/preview", data.get("audio_url", ""))


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------
TESTS = [
    ("static", test_static),
    ("share-page", test_share_page),
    ("default-settings", test_default_settings),
    ("ws-missing-fields", test_ws_missing_fields),
    ("ws-no-key", test_ws_no_key),
    ("non-ascii-key", test_non_ascii_key_rejected),
    ("test-no-key", test_settings_test_no_key),
    ("key-guide-no-key", test_ui_key_guide_no_key),
    ("feedback-api", test_feedback_api),
    ("feedback-ui", test_feedback_ui),
    ("configure-mock", test_configure_mock),
    ("prewarm", test_prewarm_plan),
    ("tick-interrupt", test_ws_tick_interrupt),
    ("full-session", test_full_session_thinking_disabled),
    ("expression-no-metrics", test_expression_absent_without_metrics),
    ("insufficient", test_insufficient_report),
    ("empty-response", test_empty_response_error),
    ("auth-error", test_auth_error),
    ("profile", test_profile_roundtrip),
    ("profile-backup", test_profile_backup),
    ("ui-bootstrap", test_ui_bootstrap),
    ("ui-presets", test_ui_presets),
    ("ui-end-silence", test_ui_end_silence),
    ("ui-restart-recovery", test_ui_restart_recovery),
    ("bank", test_bank_growth),
    ("ping", test_ping),
    ("double-start", test_ws_double_start),
    ("disconnect", test_ws_disconnect_finalized),
    ("ws-foreign-origin", test_ws_foreign_origin_rejected),
    ("token-port-scope", test_local_token_port_scoping_and_403_log),
    ("logs", test_logs_endpoint),
    ("json-unit", test_extract_json_unit),
    ("tts", test_tts),
]


async def run_all(mock: MockLLM) -> int:
    for name, fn in TESTS:
        try:
            await fn(mock)
        except AssertionError as exc:
            fail(name, str(exc) or "assertion failed")
        except Exception as exc:  # noqa: BLE001
            fail(name, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}")
    failed = [r for r in RESULTS if not r[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} passed, {len(failed)} failed")
    if failed:
        print("FAILED:")
        for name, _, detail in failed:
            print(f"  - {name}: {detail[:200]}")
        if SERVER:
            print(f"\nserver log: {SERVER.log_path}")
        return 1
    return 0


def main() -> int:
    global SERVER
    mock = MockLLM()
    mock.start()
    SERVER = Server()
    code = 1
    try:
        SERVER.start()
        code = asyncio.run(run_all(mock))
    except Exception:  # noqa: BLE001
        print("FATAL:", traceback.format_exc())
    finally:
        if SERVER:
            SERVER.stop()
            if code == 0:
                shutil.rmtree(SERVER.data_dir, ignore_errors=True)
        mock.stop()
    return code


if __name__ == "__main__":
    sys.exit(main())
