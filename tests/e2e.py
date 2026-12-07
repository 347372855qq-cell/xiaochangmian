"""小场面 — end-to-end smoke test.

Starts an isolated server (temp data dir, TTS off, mock LLM), drives the real
browser through setup/call/report/share, then runs one complete WebSocket
interview. No real API key, TTS network, or user data is touched.

Run: python tests/e2e.py
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))

from cdp import Browser  # noqa: E402
from mock_llm import MockLLM  # noqa: E402
from regression import SHORT_ANSWERS, Server, VALID_CFG  # noqa: E402

OUT = ROOT / "docs" / "shots"
OUT.mkdir(parents=True, exist_ok=True)
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))


def post(server: Server, path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        server.base + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def get_json(server: Server, path: str) -> dict:
    with urllib.request.urlopen(server.base + path, timeout=30) as resp:
        return json.loads(resp.read().decode())


async def run_ws_session(server: Server) -> dict:
    lines: list[dict] = []
    progress: list[dict] = []
    report = None
    sid = None
    answers = 0
    t0 = time.perf_counter()
    started_at = None
    first_line_at = None
    async with websockets.connect(server.ws, ping_interval=None, max_size=2**22) as ws:
        await ws.send(json.dumps({"type": "start", "config": VALID_CFG}, ensure_ascii=False))
        deadline = time.perf_counter() + 90
        while time.perf_counter() < deadline:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=90))
            t = msg.get("type")
            if t == "session_started":
                sid = msg.get("session_id")
                started_at = time.perf_counter() - t0
            elif t == "line":
                if first_line_at is None:
                    first_line_at = time.perf_counter() - t0
                lines.append(msg)
            elif t == "listen" and msg.get("on") and msg.get("awaiting") in ("answer", "repeat", "closing"):
                if msg.get("awaiting") == "closing":
                    await ws.send(json.dumps({"type": "user_utterance", "text": "我暂时没有问题了，谢谢。"}, ensure_ascii=False))
                elif answers < len(SHORT_ANSWERS):
                    await asyncio.sleep(0.12)
                    await ws.send(json.dumps({"type": "user_utterance", "text": SHORT_ANSWERS[answers]}, ensure_ascii=False))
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
                raise AssertionError("ws error: " + str(msg.get("message")))
    assert sid and report is not None
    return {
        "sid": sid, "lines": lines, "report": report, "progress": progress,
        "answers": answers, "started_at": started_at, "first_line_at": first_line_at,
    }


async def main() -> int:
    mock = MockLLM()
    mock.start()
    server = Server()
    server.start()
    browser = Browser(width=1920, height=1080)
    await browser.start()
    try:
        post(server, "/api/settings", {
            "llm": {"provider": "custom", "base_url": mock.url, "model": "mock-model", "api_key": "sk-" + "a" * 40},
            "tts": {"voice": "yunyang"},
        })
        profile = {
            "role": VALID_CFG["role"], "background": VALID_CFG["background"], "jd": VALID_CFG["jd"],
            "end_silence_ms": 3500,
            "params": VALID_CFG["params"],
        }
        post(server, "/api/profile", profile)

        # Real WebSocket session (the same engine path the browser uses).
        result = await run_ws_session(server)
        check("ws/session-completed", result["answers"] >= 2 and result["report"] is not None,
              f"answers={result['answers']}")
        texts = [line.get("text", "") for line in result["lines"]]
        check("ws/fixed-opening", texts[:2] == ["你好，我是今天的面试官。", "先简单介绍一下你自己。"],
              repr(texts[:2]))
        check("ws/start-under-5s", (result["first_line_at"] or 99) < 5,
              f"first_line={result['first_line_at']:.2f}s")
        report = result["report"]
        score = report.get("score")
        check("report/scored", score is not None, f"score={score}")
        check("report/has-dimensions", len(report.get("dimensions") or []) >= 3,
              f"dimensions={len(report.get('dimensions') or [])}")
        check("report/has-qa", len(report.get("qa") or []) >= 2, f"qa={len(report.get('qa') or [])}")
        check("report/progress-events", bool(result["progress"]), f"events={len(result['progress'])}")
        saved = get_json(server, f"/api/sessions/{result['sid']}/report")
        check("report/persisted", bool(saved.get("report")), f"session={result['sid']}")
        sessions = get_json(server, "/api/sessions")
        ids = [s.get("id") for s in sessions.get("items", [])]
        check("report/session-listed", result["sid"] in ids)

        # Browser: setup page, real DOM at 1920x1080.
        await browser.add_init_script(
            "window.__errs=[];addEventListener('error',e=>window.__errs.push(String(e.message||e.error)));"
            "addEventListener('unhandledrejection',e=>window.__errs.push('promise:'+String(e.reason)));"
        )
        await browser.navigate(server.base + "/?skip-mic-gate=1&skip-onboarding=1", wait=2.4)
        setup = await browser.evaluate("""(() => {
          const s = document.getElementById('f-endsilence');
          return {
            title: document.title,
            active: document.getElementById('screen-setup').classList.contains('active'),
            startDisabled: document.getElementById('btn-start').disabled,
            min: s.min, max: s.max, step: s.step, value: s.value,
            label: document.getElementById('v-endsilence').textContent,
            icon: !!document.querySelector('link[rel="icon"][href="/favicon-20261112.ico"]'),
            shellWidth: Math.round(document.querySelector('#screen-setup .studio-shell').getBoundingClientRect().width),
            errs: window.__errs.slice(),
          };
        })()""")
        check("ui/setup-loaded", setup["active"] and "小场面" in setup["title"], setup["title"])
        check("ui/start-enabled-after-profile", setup["startDisabled"] is False)
        check("ui/end-silence-slider", (setup["min"], setup["max"], setup["step"]) == ("1000", "10000", "100"),
              f'{setup["min"]}-{setup["max"]} step {setup["step"]}')
        check("ui/end-silence-label", setup["label"] == "3.5 秒", setup["label"])
        check("ui/favicon-link", setup["icon"])
        check("ui/desktop-width", setup["shellWidth"] >= 900, f'{setup["shellWidth"]}px')
        check("ui/setup-no-js-errors", not setup["errs"], repr(setup["errs"]))

        # Settings + bank drawers.
        await browser.evaluate("document.getElementById('btn-settings').click()")
        settings_open = False
        for _ in range(40):
            settings_open = await browser.evaluate("document.getElementById('drawer-settings').classList.contains('on')")
            if settings_open:
                break
            await asyncio.sleep(0.1)
        if not settings_open:
            await asyncio.sleep(0.5)
            await browser.evaluate("document.getElementById('btn-settings').click()")
            for _ in range(30):
                settings_open = await browser.evaluate("document.getElementById('drawer-settings').classList.contains('on')")
                if settings_open:
                    break
                await asyncio.sleep(0.1)
        settings_fields = await browser.evaluate("!!document.getElementById('set-base') && !!document.getElementById('set-key')")
        check("ui/settings-drawer", settings_open and settings_fields)
        settings_layout = await browser.evaluate(
            """(() => {
              const labels = Array.from(document.querySelectorAll('#drawer-settings .field > span')).map(e => e.textContent.trim());
              const before = document.getElementById('set-model').value;
              const change = (id, value) => {
                const el = document.getElementById(id);
                el.value = value;
                el.dispatchEvent(new Event('change', {bubbles: true}));
              };
              change('set-provider', 'openai');
              const openai = {
                base: document.getElementById('set-base').value,
                model: document.getElementById('set-model').value,
                options: Array.from(document.querySelectorAll('#set-model option')).map(o => o.textContent),
              };
              change('set-provider', 'deepseek');
              const deepseek = {
                base: document.getElementById('set-base').value,
                model: document.getElementById('set-model').value,
                options: Array.from(document.querySelectorAll('#set-model option')).map(o => o.textContent),
              };
              const modelSelect = document.getElementById('set-model');
              modelSelect.value = '__custom__';
              modelSelect.dispatchEvent(new Event('change', {bubbles: true}));
              return {
                labels, before, openai, deepseek,
                customVisible: document.getElementById('set-model-custom').hidden === false,
                guideHref: document.querySelector('#key-guide-fallback a')?.getAttribute('href') || '',
                guideCalloutHidden: document.getElementById('key-guide-callout').hidden,
                guideFallbackHidden: document.getElementById('key-guide-fallback').hidden,
                errs: window.__errs.slice(),
              };
            })()"""
        )
        check(
            "ui/settings-api-first",
            settings_layout["labels"][:1] == ["厂商"],
            str(settings_layout["labels"]),
        )
        check(
            "ui/settings-provider-label",
            "厂商" in settings_layout["labels"] and "模型（Provider）" not in settings_layout["labels"],
            str(settings_layout["labels"]),
        )
        check(
            "ui/settings-provider-scoped-models",
            "gpt-4o-mini" in settings_layout["openai"]["options"]
            and not any(m.startswith("deepseek") for m in settings_layout["openai"]["options"])
            and any(m.startswith("deepseek") for m in settings_layout["deepseek"]["options"])
            and not any(m.startswith("gpt") for m in settings_layout["deepseek"]["options"]),
            json.dumps({"openai": settings_layout["openai"], "deepseek": settings_layout["deepseek"]}, ensure_ascii=False),
        )
        check(
            "ui/settings-model-custom",
            settings_layout["customVisible"] is True,
            f'customVisible={settings_layout["customVisible"]}',
        )
        check(
            "ui/settings-guide-link",
            settings_layout["guideHref"] == "/guide-api-key.html"
            and settings_layout["guideCalloutHidden"] is True
            and settings_layout["guideFallbackHidden"] is False,
            f'guide={settings_layout["guideHref"]} callout={settings_layout["guideCalloutHidden"]} fallback={settings_layout["guideFallbackHidden"]}',
        )
        check("ui/settings-no-js-errors", not settings_layout["errs"], repr(settings_layout["errs"]))
        await browser.evaluate("document.querySelector('#drawer-settings [data-close]').click()")
        await asyncio.sleep(0.3)
        await browser.evaluate("document.getElementById('btn-bank').click()")
        await asyncio.sleep(0.4)
        bank_open = await browser.evaluate("document.getElementById('drawer-bank').classList.contains('on')")
        bank_rows = await browser.evaluate("document.querySelectorAll('#bank-list li').length")
        check("ui/bank-drawer", bank_open and bank_rows > 0, f"rows={bank_rows}")
        await browser.evaluate("document.querySelector('#drawer-bank [data-close]').click()")

        # Preview call: two-column landscape layout.
        await browser.navigate(server.base + "/#preview-call", wait=0.5)
        await browser.cmd("Page.reload", {"ignoreCache": True}, session=browser.session)
        await asyncio.sleep(1.8)
        call = await browser.evaluate("""(() => {
          const stage = document.querySelector('.call-stage');
          return {
            active: document.getElementById('screen-call').classList.contains('active'),
            caps: document.querySelectorAll('#captions .cap').length,
            cols: stage ? getComputedStyle(stage).gridTemplateColumns : '',
            errs: window.__errs.slice(),
          };
        })()""")
        check("ui/call-preview", call["active"] and call["caps"] >= 1, f'caps={call["caps"]}')
        check("ui/call-two-column", len(call["cols"].split()) == 2, call["cols"])
        check("ui/call-no-js-errors", not call["errs"], repr(call["errs"]))
        await browser.screenshot(str(OUT / "e2e-call.png"))

        # Preview report drawer.
        await browser.navigate(server.base + "/#preview-report", wait=0.5)
        await browser.cmd("Page.reload", {"ignoreCache": True}, session=browser.session)
        await asyncio.sleep(1.8)
        rep = await browser.evaluate("""(() => ({
          open: document.getElementById('drawer-report').classList.contains('on'),
          score: (document.querySelector('#report-body .score-big')||{}).textContent,
          copy: !!document.getElementById('btn-copy-report'),
          errs: window.__errs.slice(),
        }))()""")
        check("ui/report-preview", rep["open"] and rep["copy"] and rep["score"] not in (None, "", "—"), str(rep["score"]))
        check("ui/report-no-js-errors", not rep["errs"], repr(rep["errs"]))

        # Share page with the real session data.
        await browser.navigate(f"{server.base}/share.html?session={result['sid']}", wait=2.0)
        share = await browser.evaluate("""(() => ({
          title: document.title,
          score: (document.querySelector('.score-big')||{}).textContent,
          cards: document.querySelectorAll('.qa-card').length,
          errs: window.__errs.slice(),
        }))()""")
        check("share/renders-real-session", share["cards"] > 0 and share["score"] not in (None, "", "0", "—"),
              f'cards={share["cards"]} score={share["score"]}')
        check("share/no-js-errors", not share["errs"], repr(share["errs"]))
        await browser.screenshot(str(OUT / "e2e-share.png"))

        # Static launch/package checks.
        bat = (ROOT / "启动小场面.bat").read_bytes()
        check("package/launcher-maximized", b"--start-maximized" in bat)
        check("package/bat-crlf", b"\r\n" in bat and b"\n" in bat and bat.count(b"\n") == bat.count(b"\r\n"))
        check("package/icons", (ROOT / "web" / "favicon.ico").exists() and (ROOT / "web" / "icon-192.png").exists())
        with urllib.request.urlopen(server.base + "/favicon.ico", timeout=10) as r:
            check("package/favicon-served", r.status == 200 and len(r.read()) > 100)

    finally:
        await browser.close()
        server.stop()
        mock.stop()

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    if failed:
        print("FAILED:", ", ".join(r[0] for r in failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
