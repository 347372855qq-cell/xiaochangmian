"""Smoke test: drive one full scripted interview over the WebSocket.

Run while the server is up:
    python tests/smoke_ws.py
"""
import asyncio
import json
import sys

import websockets

URL = "ws://127.0.0.1:8765/ws/interview"

ANSWERS = [
    "我做过三年 SaaS 产品，主要负责会员增长。去年做过一个从零到一的项目，DAU 从两万做到八万。",
    "当时最大的困难是研发资源不够，我先把需求拆成两个阶段，先上线核心的付费链路，再补增长功能。",
    "结果会员转化率提升了 23%，主要是把试用期从 7 天改成 14 天，同时优化了付费墙的文案。",
    "如果重来一次，我会更早做数据埋点，因为当时的转化归因其实不太准。",
    "我觉得自己比较擅长跨团队沟通，也愿意啃硬骨头。",
    "我选择这个岗位是因为业务和我的经验比较匹配，也想做更复杂的产品。",
    "我平时会看行业报告，也会自己写一些分析。",
    "我没什么问题了，谢谢。",
]


async def main() -> int:
    cfg = {
        "role": "高级产品经理",
        "background": "3 年 SaaS 产品经验，负责会员增长，做过 0-1 项目。",
        "jd": "负责商业化产品的规划与落地，主导定价与打包策略。",
        "voice": "yunyang",
        "params": {
            "interrupt_probability": 0.15,
            "harshness": 3,
            "stress_test_probability": 0.2,
            "event_frequency": 0.25,
            "silence_probability": 0.15,
        },
        # short hidden schedule so the smoke test finishes quickly
        "min_minutes": 0.6,
        "max_minutes": 2.0,
        "test_mode": True,
        "min_report_seconds": 5,
        "min_report_answers": 2,
        "min_report_chars": 40,
    }
    async with websockets.connect(URL, ping_interval=None, max_size=2**22) as ws:
        await ws.send(json.dumps({"type": "start", "config": cfg}, ensure_ascii=False))
        answers_sent = 0
        report = None
        lines = 0
        deadline = asyncio.get_event_loop().time() + 240
        while asyncio.get_event_loop().time() < deadline:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=90)
            except asyncio.TimeoutError:
                print("TIMEOUT waiting for server")
                return 1
            msg = json.loads(raw)
            t = msg.get("type")
            if t == "line":
                lines += 1
                print(f"  [agent] {msg.get('text')}  ({msg.get('audio_url')})")
            elif t == "filler":
                print("  [filler]", msg.get("text"))
            elif t == "listen":
                if msg.get("on") and msg.get("awaiting") in ("answer", "repeat"):
                    if answers_sent >= len(ANSWERS):
                        await ws.send(json.dumps({"type": "hangup"}))
                        continue
                    text = ANSWERS[answers_sent]
                    answers_sent += 1
                    print(f">> [me] {text}")
                    # simulate real speaking time so the hidden clock advances
                    await asyncio.sleep(1.6)
                    await ws.send(json.dumps({"type": "user_utterance", "text": text}, ensure_ascii=False))
            elif t == "ended":
                print("== ENDED:", msg)
                await ws.send(json.dumps({"type": "request_report"}))
            elif t == "report":
                report = msg["report"]
                break
            elif t == "error":
                print("== ERROR:", msg.get("message"))
                return 1
        if not report:
            print("no report produced")
            return 1
        summary = {
            k: report.get(k)
            for k in ("duration_sec", "end_reason", "questions_asked", "answers", "filler_total", "filler_rate", "source")
        }
        print("\n=== report summary ===")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print("dimensions:", [(d["name"], d["score"]) for d in report.get("dimensions", [])])
        print("events:", [e["kind"] for e in report.get("events", [])])
        print("lines spoken:", lines, "| report keys:", sorted(report.keys()))
        return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
