"""Capture setup / call / report screenshots from a temp server (no real data)."""
from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from cdp import Browser  # noqa: E402

PY = sys.executable
SHOTS = ROOT / "docs" / "shots"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def post(base: str, path: str, payload: dict) -> dict:
    req = urllib.request.Request(
        base + path,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())


async def main() -> int:
    SHOTS.mkdir(parents=True, exist_ok=True)
    data_dir = tempfile.mkdtemp(prefix="mirror-shot-")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["MIRROR_DATA_DIR"] = data_dir
    env["MIRROR_TTS"] = "off"
    env["MIRROR_ASR_TEST_READY"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    out = open(Path(data_dir) / "server.out", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.server:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), env=env, stdout=out, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=2) as r:
                    if json.loads(r.read().decode()).get("ok"):
                        break
            except Exception:
                await asyncio.sleep(0.25)
        post(base, "/api/settings", {
            "llm": {"provider": "deepseek", "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-flash", "api_key": "sk-shot-1234567890abcdef"},
            "tts": {"voice": "yunyang"},
        })
        post(base, "/api/profile", {
            "role": "高级产品经理 · 互联网 · 3–5 年",
            "background": "3 年 SaaS 产品经验，负责会员增长；做过 0-1 项目，DAU 2 万→8 万；熟悉 SQL 与 A/B 测试。",
            "jd": "负责商业化产品规划与落地；主导定价与打包策略；推动跨部门协作，用数据验证增长假设。",
            "params": {"interrupt_probability": 0.15, "harshness": 3, "stress_test_probability": 0.15,
                       "event_frequency": 0.25, "silence_probability": 0.15},
            "end_silence_ms": 3500,
        })

        browser = Browser(width=1920, height=1080)
        await browser.start()
        try:
            await browser.add_init_script(
                "window.__errs=[];"
                "addEventListener('error',e=>window.__errs.push(String(e.message||e.error)));"
                "addEventListener('unhandledrejection',e=>window.__errs.push('promise:'+String(e.reason)));"
            )
            await browser.navigate(base + "/", wait=2.5)
            await browser.screenshot(str(SHOTS / "setup.png"))
            print("setup ok, errs:", await browser.evaluate("window.__errs"))
            await browser.navigate(base + "/#preview-call", wait=2.0)
            # hash-only navigation does not reload; force reload so demoPreview runs
            await browser.cmd("Page.reload", {"ignoreCache": True}, session=browser.session)
            await asyncio.sleep(2.0)
            await browser.screenshot(str(SHOTS / "call.png"))
            print("call ok, errs:", await browser.evaluate("window.__errs"))
            await browser.navigate(base + "/#preview-report", wait=1.5)
            await browser.cmd("Page.reload", {"ignoreCache": True}, session=browser.session)
            await asyncio.sleep(2.2)
            await browser.screenshot_element("#drawer-report", str(SHOTS / "report.png"))
            print("report ok, errs:", await browser.evaluate("window.__errs"))
        finally:
            await browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        out.close()
        print("temp data:", data_dir)
        import shutil
        shutil.rmtree(data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
