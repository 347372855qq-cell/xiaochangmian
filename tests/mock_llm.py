"""A tiny OpenAI-compatible mock LLM used by the regression suite.

Modes:
  normal            - returns sensible JSON / text
  thinking_default  - emulates DeepSeek thinking mode eating max_tokens:
                      empty content + reasoning_content unless the request
                      explicitly disables thinking
  empty             - always empty content
  auth401           - HTTP 401 like an invalid API key
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _questions_json() -> str:
    qs = [
        {"text": "先简单介绍一下你自己。", "competency": "自我认知", "kind": "normal"},
        {"text": "讲一个你最有成就感的项目。", "competency": "项目复盘", "kind": "normal"},
        {"text": "如果资源减半，你会先砍哪块？为什么？", "competency": "优先级", "kind": "normal"},
        {"text": "讲一次你和同事意见不一致的经历。", "competency": "协作", "kind": "normal"},
        {"text": "你为什么选择我们公司？", "competency": "动机", "kind": "normal"},
        {"text": "你还有什么想问我的？", "competency": "反问", "kind": "normal"},
    ]
    return json.dumps({"questions": qs}, ensure_ascii=False)


def _answer_eval_json() -> str:
    return json.dumps(
        {
            "relevance": {
                "value": "on_topic",
                "what_asked": "项目结果和你负责的部分",
                "what_answered": "讲了会员增长和付费墙改造",
                "missing": [],
                "parts": [{"ask": "项目结果", "value": "on_topic"}],
                "evidence": "有具体转化率数字。",
            },
            "first_sentence": {"verdict": "direct", "text": "我负责会员增长。"},
            "clue_usage": {"used": 1},
            "correction": {"verdict": "not_applicable"},
            "closing": {"ending": "judgment"},
            "follow_up": {"verdict": "not_applicable"},
            "structure": {"conclusion_first": "yes"},
            "pressure_recovery": {"verdict": "not_applicable"},
            "information_density": {"score": 64},
            "anchor": {"text": "先给结论，再补一个具体数字。", "must_cover": [], "avoid": []},
        },
        ensure_ascii=False,
    )


def _session_report_json() -> str:
    return json.dumps(
        {
            "contradictions": [],
            "summary": "先把结论说清楚，再补细节。",
            "next_focus": {
                "title": "先回答再展开",
                "why": "有几题第一句在铺垫。",
                "drill": "每题第一句话先说判断。",
                "evidence": ["Q2", "Q4"],
            },
        },
        ensure_ascii=False,
    )


def _report_json() -> str:
    return json.dumps(
        {
            "dimensions": [
                {"name": "内容", "score": 62, "comment": "例子偏短。"},
                {"name": "结构", "score": 58, "comment": "先给结论。"},
                {"name": "流畅", "score": 72, "comment": "填充词不多。"},
            ],
            "summary": "先把结论说清楚，再补细节。",
        },
        ensure_ascii=False,
    )


def content_for(system: str, user: str) -> str:
    if "问题计划" in system:
        return _questions_json()
    if "逐题评估" in system:
        return _answer_eval_json()
    if "正在为一场模拟面试写复盘" in system:
        return _session_report_json()
    if "面试教练" in system:
        return _report_json()
    if "测试助手" in system:
        return "成功"
    if "面试官" in system:
        return "好，我们继续。"
    return "好。"


class MockLLM:
    def __init__(self) -> None:
        self.mode = "normal"
        self.calls: list[dict] = []
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def url(self) -> str:
        assert self._server is not None
        port = self._server.server_address[1]
        # "deepseek" in the path makes the client treat it as DeepSeek and
        # send thinking={type: disabled} — which is exactly what we assert.
        return f"http://127.0.0.1:{port}/deepseek/v1"

    def start(self) -> None:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence
                pass

            def do_GET(self):
                if not self.path.rstrip("/").endswith("/models"):
                    self._send(404, {"error": {"message": "not found"}})
                    return
                if outer.mode == "auth401":
                    self._send(401, {"error": {"message": "Authentication Fails"}})
                    return
                self._send(200, {"data": [{"id": "mock-model"}, {"id": "mock-alt"}]})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b"{}"
                try:
                    payload = json.loads(raw.decode("utf-8"))
                except Exception:
                    payload = {}
                outer.calls.append(payload)
                if outer.mode == "auth401":
                    self._send(401, {"error": {"message": "Authentication Fails"}})
                    return
                messages = payload.get("messages") or []
                system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
                user = next((m.get("content", "") for m in messages if m.get("role") == "user"), "")
                if outer.mode == "empty":
                    self._send(200, self._choice("", "length", None))
                    return
                if outer.mode == "thinking_default":
                    thinking = (payload.get("thinking") or {}).get("type")
                    if thinking != "disabled":
                        self._send(200, self._choice("", "length", "思考中……"))
                        return
                self._send(200, self._choice(content_for(system, user), "stop", None))

            def _choice(self, content: str, finish: str, reasoning: str | None):
                message = {"role": "assistant", "content": content}
                if reasoning is not None:
                    message["reasoning_content"] = reasoning
                return {
                    "id": "mock",
                    "object": "chat.completion",
                    "model": "mock-model",
                    "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
                }

            def _send(self, status: int, body: dict):
                data = json.dumps(body, ensure_ascii=False).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
