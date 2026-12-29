"""Minimal OpenAI-compatible LLM client.

Notes:
  * DeepSeek's newer models (deepseek-flash / v4-pro) enable **thinking mode by
    default** and count reasoning tokens against max_tokens. With short
    max_tokens the final `content` can come back empty (finish_reason=length).
    We therefore send {"thinking": {"type": "disabled"}} for DeepSeek endpoints:
    the interviewer needs fast, short, JSON-stable replies, not chain-of-thought.
  * `json_mode=True` also sets response_format=json_object for providers that
    support it (DeepSeek / OpenAI).
"""
from __future__ import annotations

import json
import re
import ssl
from typing import Any

import httpx

_SSL_CONTEXT: ssl.SSLContext | None = None


def shared_ssl_context() -> ssl.SSLContext:
    """Cache the default SSL context so repeated AsyncClient calls don't block the loop."""
    global _SSL_CONTEXT
    if _SSL_CONTEXT is None:
        _SSL_CONTEXT = httpx.create_ssl_context()
    return _SSL_CONTEXT


class LLMError(RuntimeError):
    pass


def _extract_json(text: str) -> Any:
    text = (text or "").strip()
    if not text:
        raise LLMError("模型返回空内容")
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    for open_ch, close_ch in (("{", "}"), ("[", "]")):
        start = text.find(open_ch)
        end = text.rfind(close_ch)
        if start != -1 and end > start:
            try:
                return json.loads(text[start : end + 1])
            except json.JSONDecodeError:
                continue
    raise LLMError("模型返回的不是合法 JSON")


class LLM:
    def __init__(self, base_url: str, api_key: str, model: str, timeout: float = 45.0):
        self.base_url = (base_url or "").rstrip("/")
        self.api_key = (api_key or "").strip()
        self.model = (model or "").strip() or "deepseek-flash"
        self.timeout = timeout
        self.deepseek = "deepseek" in self.base_url.lower()
        self.usage = {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0}

    @property
    def enabled(self) -> bool:
        return bool(self.api_key and self.base_url)

    def _validate(self) -> None:
        if not self.api_key:
            raise LLMError("未配置 API Key")
        if not self.api_key.isascii() or any(c.isspace() for c in self.api_key):
            raise LLMError("API Key 格式不对：不应包含中文、空格或换行，请重新粘贴")
        if not self.base_url.isascii():
            raise LLMError("Base URL 格式不对")

    def _url(self) -> str:
        if self.base_url.endswith("/chat/completions"):
            return self.base_url
        return self.base_url + "/chat/completions"

    def _models_url(self) -> str:
        base = self.base_url
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        return base.rstrip("/") + "/models"

    async def list_models(self) -> list[str]:
        """Best-effort model discovery for OpenAI-compatible providers.

        We intentionally return only model ids and never persist them. Some
        custom endpoints do not implement /models; callers must keep a preset
        fallback and must not treat this failure as "invalid key".
        """
        if not self.enabled:
            raise LLMError("LLM not configured")
        self._validate()
        headers = {"Authorization": f"Bearer {self.api_key}"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout, verify=shared_ssl_context()) as client:
                resp = await client.get(self._models_url(), headers=headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"模型列表网络错误: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"模型列表接口 {resp.status_code}: {resp.text[:200]}")
        try:
            data = resp.json()
            items = data.get("data") if isinstance(data, dict) else data
        except (TypeError, ValueError) as exc:
            raise LLMError(f"模型列表返回格式异常: {resp.text[:200]}") from exc
        if not isinstance(items, list):
            raise LLMError("模型列表返回格式异常")
        models: list[str] = []
        seen: set[str] = set()
        for item in items:
            if isinstance(item, str):
                name = item
            elif isinstance(item, dict):
                name = item.get("id") or item.get("name")
            else:
                name = None
            name = str(name).strip() if name else ""
            if name and name not in seen:
                seen.add(name)
                models.append(name)
            if len(models) >= 200:
                break
        return models

    def _payload(self, system: str, user: str, temperature: float, max_tokens: int, json_mode: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        if self.deepseek:
            # Critical: disable thinking mode, otherwise short replies can be empty.
            payload["thinking"] = {"type": "disabled"}
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        return payload

    async def chat(
        self,
        system: str,
        user: str,
        temperature: float = 0.7,
        max_tokens: int = 500,
        json_mode: bool = False,
    ) -> str:
        if not self.enabled:
            raise LLMError("LLM not configured")
        self._validate()
        payload = self._payload(system, user, temperature, max_tokens, json_mode)
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout, verify=shared_ssl_context()) as client:
                resp = await client.post(self._url(), json=payload, headers=headers)
        except httpx.HTTPError as exc:
            raise LLMError(f"网络错误: {exc}") from exc
        if resp.status_code >= 400:
            raise LLMError(f"模型接口 {resp.status_code}: {resp.text[:300]}")
        try:
            data = resp.json()
            choice = data["choices"][0]
            message = choice.get("message") or {}
            content = message.get("content") or ""
            finish = choice.get("finish_reason")
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise LLMError(f"模型返回格式异常: {resp.text[:200]}") from exc
        if not content.strip():
            hint = "；thinking 模式可能吃掉了 max_tokens" if message.get("reasoning_content") else ""
            raise LLMError(f"模型返回空内容（finish_reason={finish}{hint}）")
        usage = data.get("usage") if isinstance(data, dict) else None
        if isinstance(usage, dict):
            self.usage["calls"] += 1
            self.usage["prompt_tokens"] += int(usage.get("prompt_tokens") or 0)
            self.usage["completion_tokens"] += int(usage.get("completion_tokens") or 0)
        return content

    async def chat_json(self, system: str, user: str, temperature: float = 0.4, max_tokens: int = 900) -> Any:
        text = await self.chat(system, user, temperature=temperature, max_tokens=max_tokens, json_mode=True)
        return _extract_json(text)
