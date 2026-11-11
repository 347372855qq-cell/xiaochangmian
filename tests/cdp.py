"""Tiny Chrome DevTools Protocol helper for browser-level regression tests.

Launches headless Edge with remote debugging, opens a page, and exposes
evaluate()/block() so tests can assert on the real DOM (not just the API).
"""
from __future__ import annotations

import asyncio
import json
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

import websockets

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Browser:
    def __init__(self, width: int = 1280, height: int = 900):
        self.width = width
        self.height = height
        self.proc: subprocess.Popen | None = None
        self.profile_dir: str | None = None
        self.ws = None
        self.session = None
        self._id = 0

    async def start(self) -> None:
        edge = next((p for p in EDGE_CANDIDATES if Path(p).exists()), None)
        if not edge:
            raise RuntimeError("Edge not found")
        port = _free_port()
        self.profile_dir = tempfile.mkdtemp(prefix="cdp-profile-")
        self.proc = subprocess.Popen(
            [
                edge,
                "--headless=new",
                "--disable-gpu",
                "--no-first-run",
                "--hide-scrollbars",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={self.profile_dir}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + 20
        ws_url = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=2) as resp:
                    ws_url = json.loads(resp.read().decode())["webSocketDebuggerUrl"]
                break
            except Exception:
                await asyncio.sleep(0.2)
        if not ws_url:
            raise RuntimeError("devtools not ready")
        self.ws = await websockets.connect(ws_url, max_size=32 * 2**20)
        target = await self.cmd("Target.createTarget", {"url": "about:blank"})
        attached = await self.cmd("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True})
        self.session = attached["sessionId"]
        await self.cmd("Page.enable", session=self.session)
        await self.cmd("Runtime.enable", session=self.session)
        await self.cmd("Network.enable", session=self.session)
        await self.cmd(
            "Emulation.setDeviceMetricsOverride",
            {"width": self.width, "height": self.height, "deviceScaleFactor": 1, "mobile": False},
            session=self.session,
        )

    async def cmd(self, method: str, params: dict | None = None, session: str | None = None):
        self._id += 1
        payload = {"id": self._id, "method": method, "params": params or {}}
        if session:
            payload["sessionId"] = session
        await self.ws.send(json.dumps(payload))
        while True:
            resp = json.loads(await asyncio.wait_for(self.ws.recv(), timeout=30))
            if resp.get("id") == self._id:
                if "error" in resp:
                    raise RuntimeError(f"{method}: {resp['error']}")
                return resp.get("result", {})

    async def navigate(self, url: str, wait: float = 2.5) -> None:
        await self.cmd("Page.navigate", {"url": url}, session=self.session)
        await asyncio.sleep(wait)

    async def evaluate(self, expression: str):
        result = await self.cmd(
            "Runtime.evaluate",
            {"expression": expression, "returnByValue": True, "awaitPromise": True},
            session=self.session,
        )
        return result.get("result", {}).get("value")

    async def block(self, patterns: list[str]) -> None:
        await self.cmd("Network.setBlockedURLs", {"urls": patterns}, session=self.session)

    async def screenshot(self, path: str) -> None:
        import base64

        result = await self.cmd("Page.captureScreenshot", {"format": "png"}, session=self.session)
        Path(path).write_bytes(base64.b64decode(result["data"]))

    async def screenshot_element(self, selector: str, path: str) -> None:
        """Capture one element (works for fixed drawers that fill the viewport)."""
        import base64

        rect = await self.evaluate(
            "(()=>{const el=document.querySelector(%r);if(!el)return null;"
            "const r=el.getBoundingClientRect();"
            "return {x:r.x,y:r.y,width:r.width,height:r.height};})()" % selector
        )
        if not rect or rect["width"] <= 0 or rect["height"] <= 0:
            raise RuntimeError("element not found: " + selector)
        result = await self.cmd(
            "Page.captureScreenshot",
            {
                "format": "png",
                "clip": {"x": rect["x"], "y": rect["y"], "width": rect["width"], "height": rect["height"], "scale": 1},
                "captureBeyondViewport": True,
            },
            session=self.session,
        )
        Path(path).write_bytes(base64.b64decode(result["data"]))

    async def add_init_script(self, source: str) -> None:
        await self.cmd("Page.addScriptToEvaluateOnNewDocument", {"source": source}, session=self.session)

    async def set_viewport(self, width: int, height: int) -> None:
        await self.cmd(
            "Emulation.setDeviceMetricsOverride",
            {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": False},
            session=self.session,
        )

    async def unblock(self) -> None:
        await self.cmd("Network.setBlockedURLs", {"urls": []}, session=self.session)

    async def close(self) -> None:
        try:
            if self.ws:
                await self.ws.close()
        except Exception:
            pass
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
            self.proc = None
        if self.profile_dir:
            import shutil

            shutil.rmtree(self.profile_dir, ignore_errors=True)
            self.profile_dir = None
