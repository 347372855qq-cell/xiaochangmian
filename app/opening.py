"""Low-cost opening buffer variants (local-first).

The opening question itself is fixed; only the short buffer line before it
varies. Most of the variation is generated locally with zero token cost.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path


LOCAL_TEMPLATES = (
    "我们直接开始。",
    "今天先从一个基础问题开始。",
    "先热身一下，再进入项目。",
    "这次我们先把表达节奏放慢一点。",
    "先看看你最近的状态，再进入正式问题。",
    "我们从最近的项目聊起。",
)

_REFRESH_MIN_SECONDS = 3 * 86400
_REFRESH_MAX_PER_WEEK = 2


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text("utf-8-sig"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(path)


def _clean_topic(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    return text[:28]


def _valid_variant(text: str) -> bool:
    """A buffer must not ask the candidate a question or contain the opener."""
    t = str(text or "").strip()
    if not t or len(t) > 36:
        return False
    if "自我介绍" in t or "介绍一下自己" in t:
        return False
    if t.endswith(("？", "?")) or re.search(r"^(请|你|能|可以|要不要)", t):
        return False
    if re.search(r"(说|讲|谈|介绍).{0,8}(一下|你的|你的经历|项目)", t):
        return False
    return True


def build_local(role: str, focus: str, recent_topics: list[str]) -> list[str]:
    """Return deterministic local variants; no LLM and no personal details."""
    variants: list[str] = []
    topic = next((_clean_topic(t) for t in recent_topics if _clean_topic(t)), "")
    if focus:
        variants.append(f"这次先把「{_clean_topic(focus)}」这一项练清楚。")
    if role:
        variants.append(f"今天按「{_clean_topic(role)}」的面试节奏来。")
    if topic:
        variants.append(f"上一场聊到「{topic}」，今天换一个角度。")
    for line in LOCAL_TEMPLATES:
        if line not in variants:
            variants.append(line)
    return variants[:8]


def load(path: Path) -> dict:
    data = _read(path)
    variants = [str(v).strip() for v in (data.get("variants") or []) if str(v).strip() and _valid_variant(str(v))]
    return {
        "variants": variants[:8],
        "next_index": int(data.get("next_index", 0) or 0),
        "last_used": data.get("last_used"),
        "last_refresh": float(data.get("last_refresh", 0) or 0),
        "refresh_count": int(data.get("refresh_count", 0) or 0),
        "refresh_week": int(data.get("refresh_week", 0) or 0),
    }


def pick(path: Path, role: str, focus: str, recent_topics: list[str]) -> str:
    """Pick the next local variant and persist usage."""
    data = load(path)
    variants = data["variants"] or [v for v in build_local(role, focus, recent_topics) if _valid_variant(v)]
    if not variants:
        return ""
    last = data.get("last_used") or ""
    candidates = [v for v in variants if v != last] or variants
    idx = data.get("next_index", 0) % len(candidates)
    chosen = candidates[idx]
    # Persist against the full variant list where possible.
    try:
        data["next_index"] = (variants.index(chosen) + 1) % len(variants)
    except ValueError:
        data["next_index"] = (idx + 1) % len(candidates)
    data["variants"] = variants
    data["last_used"] = chosen
    _write(path, data)
    return chosen


def should_refresh(path: Path) -> bool:
    data = load(path)
    now = time.time()
    week = int(now // (7 * 86400))
    count = data["refresh_count"] if data["refresh_week"] == week else 0
    return (
        len(data["variants"]) < 3
        and now - float(data["last_refresh"] or 0) >= _REFRESH_MIN_SECONDS
        and count < _REFRESH_MAX_PER_WEEK
    )


def save_refresh(path: Path, variants: list[str]) -> None:
    data = load(path)
    clean = [str(v).strip() for v in variants if str(v).strip() and _valid_variant(str(v))][:6]
    if clean:
        data["variants"] = clean
    now = time.time()
    week = int(now // (7 * 86400))
    previous_count = data["refresh_count"] if data["refresh_week"] == week else 0
    data["last_refresh"] = now
    data["refresh_week"] = week
    data["refresh_count"] = previous_count + 1
    data["next_index"] = 0
    _write(path, data)
