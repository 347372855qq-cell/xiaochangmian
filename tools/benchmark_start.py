"""Measure the real 'start interview' path (TTS enabled, mock LLM).

Run: python tools/benchmark_start.py
It uses a temp data dir, so the user's settings/profile are never touched.
"""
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

import websockets

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tests"))
from mock_llm import MockLLM  # noqa: E402

PY = sys.executable
CFG = {
    "role": "高级产品经理",
    "background": "三年 SaaS 产品经验，负责会员增长，做过 0-1 项目。",
    "jd": "负责商业化产品规划与落地，主导定价与打包策略。",
    "voice": "yunyang",
    "params": {"interrupt_probability": 0.15, "harshness": 3, "stress_test_probability": 0.15, "event_frequency": 0.25},
}


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


async def one_start(base: str, label: str) -> None:
    t0 = time.perf_counter()
    session_at = None
    first_line_at = None
    first_audio_at = None
    first_text = ""
    line_texts: list[str] = []
    async with websockets.connect(base.replace("http", "ws") + "/ws/interview", ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": CFG}, ensure_ascii=False))
        while True:
            msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=30))
            now = time.perf_counter() - t0
            if msg.get("type") == "session_started" and session_at is None:
                session_at = now
            if msg.get("type") == "line":
                line_texts.append(msg.get("text", ""))
                if first_line_at is None:
                    first_line_at = now
                    first_text = msg.get("text", "")
                    if msg.get("audio_url"):
                        first_audio_at = now
            if msg.get("type") == "listen" and first_line_at is not None:
                break
            if msg.get("type") == "error":
                raise RuntimeError(msg.get("message"))
        await ws.send(json.dumps({"type": "hangup"}))
    print(f"{label}: session_started={session_at and round(session_at, 2)}s "
          f"first_line={first_line_at and round(first_line_at, 2)}s "
          f"audio={'yes' if first_audio_at else 'no'} lines={line_texts[:3]}")


async def main() -> int:
    mock = MockLLM()
    mock.start()
    data_dir = tempfile.mkdtemp(prefix="mirror-bench-")
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    env = os.environ.copy()
    env["MIRROR_DATA_DIR"] = data_dir
    env["PYTHONIOENCODING"] = "utf-8"
    env.pop("MIRROR_TTS", None)  # key: real Edge TTS network path
    log = open(Path(data_dir) / "server.out", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [PY, "-m", "uvicorn", "app.server:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
        cwd=str(ROOT), env=env, stdout=log, stderr=subprocess.STDOUT,
    )
    try:
        deadline = time.time() + 25
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(base + "/api/health", timeout=2) as r:
                    if json.loads(r.read().decode()).get("ok"):
                        break
            except Exception:
                await asyncio.sleep(0.2)
        req = urllib.request.Request(
            base + "/api/settings",
            data=json.dumps({"llm": {"provider": "custom", "base_url": mock.url, "model": "mock-model",
                                     "api_key": "sk-" + "a" * 40}, "tts": {"voice": "yunyang"}}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        urllib.request.urlopen(req, timeout=10).read()
        # Simulate the page's background prewarm after the profile is loaded.
        req = urllib.request.Request(
            base + "/api/prewarm",
            data=json.dumps({"role": CFG["role"], "background": CFG["background"], "jd": CFG["jd"],
                             "voice": CFG["voice"], "harshness": 3}).encode(),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        urllib.request.urlopen(req, timeout=30).read()
        await asyncio.sleep(1.8)
        await one_start(base, "run1 (after prewarm)")
        await one_start(base, "run2 (cached)")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        mock.stop()
        import shutil
        shutil.rmtree(data_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
