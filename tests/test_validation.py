"""Validation tests for start gating + insufficient-sample reports.

Run while the server is up:
    python tests/test_validation.py
"""
import asyncio
import json
import sys

import websockets

URL = "ws://127.0.0.1:8765/ws/interview"

BASE_CFG = {
    "role": "产品经理",
    "background": "三年产品经验，做过会员增长和数据后台。",
    "jd": "负责商业化产品规划与落地，主导定价策略。",
    "voice": "yunyang",
    "params": {"interrupt_probability": 0, "harshness": 3, "stress_test_probability": 0, "event_frequency": 0},
}


async def recv_until(ws, wanted, timeout=60):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=timeout))
        if msg.get("type") in wanted:
            return msg
    raise TimeoutError(f"no {wanted}")


async def case_no_key():
    cfg = dict(BASE_CFG)
    async with websockets.connect(URL, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        msg = await recv_until(ws, {"error", "session_started"})
        assert msg["type"] == "error" and "API Key" in msg["message"], msg
        print("PASS  no key rejected:", msg["message"])


async def case_missing_fields():
    cfg = {"role": "产品经理", "background": "", "jd": "", "test_mode": True}
    async with websockets.connect(URL, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        msg = await recv_until(ws, {"error", "session_started"})
        assert msg["type"] == "error" and "请先填写" in msg["message"], msg
        print("PASS  missing fields rejected:", msg["message"])


async def case_hangup_immediately():
    cfg = dict(BASE_CFG)
    cfg.update({"test_mode": True, "min_report_seconds": 90, "min_report_answers": 2, "min_report_chars": 80})
    async with websockets.connect(URL, ping_interval=None) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        await recv_until(ws, {"session_started"})
        await ws.send(json.dumps({"type": "hangup"}))
        await recv_until(ws, {"ended"})
        await ws.send(json.dumps({"type": "request_report"}))
        report = (await recv_until(ws, {"report"}))["report"]
        assert report["insufficient"] is True, report
        assert report["score"] is None, report
        print("PASS  immediate hangup -> no score:", report["reason"])


async def main() -> int:
    for fn in (case_no_key, case_missing_fields, case_hangup_immediately):
        try:
            await fn()
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL  {fn.__name__}: {exc}")
            return 1
    print("\nall validation cases passed")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
