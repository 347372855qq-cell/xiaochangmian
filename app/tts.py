"""Text-to-speech via edge-tts (free, no API key) with a local audio cache.

Voices are Microsoft neural voices served by the Edge read-aloud endpoint.
The engine adds slight rate/pitch shifts per persona (harshness) so the same
voice can sound neutral, cold or aggressive.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
AUDIO_DIR = Path(os.environ.get("MIRROR_DATA_DIR", ROOT / "data")) / "audio"
AUDIO_DIR.mkdir(parents=True, exist_ok=True)

# Curated Chinese voices (male/female, different timbres).
VOICES = {
    "yunyang": {"id": "zh-CN-YunyangNeural", "label": "云扬 · 男声（沉稳）"},
    "yunxi": {"id": "zh-CN-YunxiNeural", "label": "云希 · 男声（年轻）"},
    "yunjian": {"id": "zh-CN-YunjianNeural", "label": "云健 · 男声（有力）"},
    "xiaoxiao": {"id": "zh-CN-XiaoxiaoNeural", "label": "晓晓 · 女声（温和）"},
    "xiaoyi": {"id": "zh-CN-XiaoyiNeural", "label": "晓伊 · 女声（干练）"},
}
DEFAULT_VOICE = "yunyang"

# Backchannels / common interviewer lines, synthesized once per voice and reused.
BACKCHANNELS = ["嗯。", "好的。", "嗯，我理解。", "行。", "嗯，继续。"]


def _clean(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"[`*#_>]+", "", text)
    text = re.sub(r"\[(.*?)\]\(.*?\)", r"\1", text)
    text = text.replace("……", "…").replace("——", "，")
    return text.strip()


def _clamp_rate(rate: float) -> str:
    # rate given as multiplier, e.g. 1.08 -> "+8%"
    pct = max(-40, min(40, round((rate - 1.0) * 100)))
    return f"{pct:+d}%"


def _clamp_pitch(pitch: float) -> str:
    # pitch given in Hz offset
    hz = max(-30, min(30, round(pitch)))
    return f"{hz:+d}Hz"


def _cache_path(text: str, voice: str, rate: float, pitch: float) -> Path:
    key = hashlib.sha1(f"{voice}|{rate:.2f}|{pitch:.1f}|{text}".encode("utf-8")).hexdigest()[:20]
    return AUDIO_DIR / f"{key}.mp3"


async def synth(text: str, voice: str = DEFAULT_VOICE, rate: float = 1.0, pitch: float = 0.0) -> str:
    """Synthesize `text` and return a relative audio URL (cached on disk)."""
    if os.environ.get("MIRROR_TTS") == "off":
        raise RuntimeError("TTS disabled by MIRROR_TTS=off")
    text = _clean(text)
    if not text:
        raise ValueError("empty text")
    voice_id = VOICES.get(voice, VOICES[DEFAULT_VOICE])["id"]
    path = _cache_path(text, voice_id, rate, pitch)
    if not path.exists() or path.stat().st_size == 0:
        communicate = edge_tts.Communicate(
            text, voice_id, rate=_clamp_rate(rate), pitch=_clamp_pitch(pitch)
        )
        await communicate.save(str(path))
    return f"/audio/{path.name}"


async def pregen(texts: list[str], voice: str = DEFAULT_VOICE, rate: float = 1.0, pitch: float = 0.0) -> None:
    """Warm the cache (ignore individual failures)."""

    async def _one(t: str) -> None:
        try:
            await synth(t, voice, rate, pitch)
        except Exception:  # noqa: BLE001 - best effort warmup
            pass

    await asyncio.gather(*(_one(t) for t in texts if t) )


async def pregen_backchannels(voice: str = DEFAULT_VOICE, rate: float = 1.0, pitch: float = 0.0) -> dict[str, str]:
    lines = BACKCHANNELS[:4]

    async def _one(line: str) -> tuple[str, str] | None:
        try:
            return line, await synth(line, voice, rate, pitch)
        except Exception:  # noqa: BLE001
            return None

    results = await asyncio.gather(*(_one(line) for line in lines))
    return {k: v for item in results if item for k, v in [item]}
