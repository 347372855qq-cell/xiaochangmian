"""Text-to-speech via edge-tts (free, no API key) with a local audio cache.

Voices are Microsoft neural voices served by the Edge read-aloud endpoint.
The engine adds slight rate/pitch shifts per persona (harshness) so the same
voice can sound neutral, cold or aggressive.

R01 contract (see the T01 plan):
  * ``speak()`` never raises; it returns a typed ``SpeechResult`` that is either
    ``state="ready"`` with an ``audio_url`` or ``state="unavailable"`` with an
    ``error`` (code/message/retryable).
  * ``synth()`` remains the strict compatibility API used by ``app/server.py``;
    it raises ``TTSError`` exactly where the old code raised.
  * Cache writes are atomic (unique ``.part`` file + validate + ``os.replace``)
    and versioned, so a cancelled or partial synthesis can never be served as
    a valid audio file.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
AUDIO_DIR = Path(os.environ.get("YOUPU_DATA_DIR") or os.environ.get("MIRROR_DATA_DIR", ROOT / "data")) / "audio"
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

# Version salt: legacy (v1) cache files may be truncated partial writes and are
# ignored instead of trusted. Old files are not deleted (safe rollback).
TTS_CACHE_VERSION = 2
MIN_AUDIO_BYTES = 256

# Backchannels / common interviewer lines, synthesized once per voice and reused.
BACKCHANNELS = ["嗯。", "好的。", "嗯，我理解。", "行。", "嗯，继续。"]

DEFAULT_LINE_TIMEOUT_S = 8.0


class TTSError(RuntimeError):
    """Strict-mode synthesis failure with a stable code."""

    def __init__(self, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


@dataclass
class SpeechResult:
    """Typed result of one synthesis request (ready or unavailable)."""

    audio_url: str | None
    voice: str
    voice_id: str
    rate: float
    pitch: float
    state: str = "unavailable"
    error_code: str | None = None
    error_message: str | None = None
    retryable: bool = False
    elapsed_ms: int = 0
    attempts: int = 0
    cache: str = "miss"
    requested_voice: str | None = None

    @property
    def ok(self) -> bool:
        return self.state == "ready" and bool(self.audio_url)

    @property
    def error(self) -> dict | None:
        if self.state == "ready":
            return None
        return {
            "code": self.error_code or "unknown",
            "message": self.error_message or "语音合成失败",
            "retryable": bool(self.retryable),
        }

    def to_dict(self) -> dict:
        return {
            "provider": "edge",
            "voice": self.voice,
            "voice_id": self.voice_id,
            "rate": self.rate,
            "pitch": self.pitch,
            "state": self.state,
            "audio_url": self.audio_url,
            "error": self.error,
            "elapsed_ms": self.elapsed_ms,
            "attempts": self.attempts,
            "cache": self.cache,
        }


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


def resolve_voice(voice: str | None) -> tuple[str, str]:
    """Return ``(configured_key, voice_id)``; unknown keys resolve to the default.

    Resolution happens once per call/plan so the session record never claims one
    voice while the audio uses another.
    """
    key = (voice or "").strip()
    if key in VOICES:
        return key, VOICES[key]["id"]
    return DEFAULT_VOICE, VOICES[DEFAULT_VOICE]["id"]


def _cache_path(text: str, voice_id: str, rate: float, pitch: float) -> Path:
    raw = f"v{TTS_CACHE_VERSION}|{voice_id}|{rate:.2f}|{pitch:.1f}|{text}"
    key = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]
    return AUDIO_DIR / f"{key}.mp3"


def _valid_audio(path: Path) -> bool:
    try:
        return path.exists() and path.stat().st_size >= MIN_AUDIO_BYTES
    except OSError:
        return False


def _classify(exc: BaseException) -> tuple[str, str, bool]:
    """Map an exception to ``(code, user_message, retryable)``."""
    if isinstance(exc, TTSError):
        return exc.code, exc.message, exc.retryable
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        return "timeout", "语音合成超时", True
    names = {cls.__name__ for cls in type(exc).__mro__}
    if "WebSocketError" in names or "ConnectionError" in names or "ClientError" in names:
        return "network", "语音服务连接失败", True
    if isinstance(exc, OSError):
        return "io", "语音文件写入失败", True
    if "NoAudioReceived" in names:
        return "empty_audio", "语音服务没有返回音频", True
    return "unknown", f"语音合成失败：{exc}", True


def _failure(
    code: str,
    message: str,
    *,
    retryable: bool,
    started: float,
    voice: str,
    voice_id: str,
    rate: float,
    pitch: float,
    attempts: int,
    cache: str = "miss",
    requested_voice: str | None = None,
) -> SpeechResult:
    return SpeechResult(
        audio_url=None,
        voice=voice,
        voice_id=voice_id,
        rate=rate,
        pitch=pitch,
        state="unavailable",
        error_code=code,
        error_message=message,
        retryable=retryable,
        elapsed_ms=int((time.monotonic() - started) * 1000),
        attempts=attempts,
        cache=cache,
        requested_voice=requested_voice,
    )


async def _synth_once(text: str, voice_id: str, rate: float, pitch: float, dest: Path) -> None:
    communicate = edge_tts.Communicate(text, voice_id, rate=_clamp_rate(rate), pitch=_clamp_pitch(pitch))
    await communicate.save(str(dest))
    if not _valid_audio(dest):
        raise TTSError("empty_audio", "语音服务返回了空音频", retryable=True)


async def speak(
    text: str,
    voice: str = DEFAULT_VOICE,
    rate: float = 1.0,
    pitch: float = 0.0,
    *,
    timeout_s: float = DEFAULT_LINE_TIMEOUT_S,
) -> SpeechResult:
    """Synthesize ``text`` and return a typed result. Never raises (except cancel)."""
    started = time.monotonic()
    requested = voice
    key, voice_id = resolve_voice(voice)
    clean = _clean(text)
    if os.environ.get("MIRROR_TTS") == "off":
        return _failure(
            "disabled",
            "TTS disabled by MIRROR_TTS=off",
            retryable=False,
            started=started,
            voice=key,
            voice_id=voice_id,
            rate=rate,
            pitch=pitch,
            attempts=0,
            requested_voice=requested,
        )
    if not clean:
        return _failure(
            "empty_text",
            "没有可合成的文本",
            retryable=False,
            started=started,
            voice=key,
            voice_id=voice_id,
            rate=rate,
            pitch=pitch,
            attempts=0,
            requested_voice=requested,
        )
    path = _cache_path(clean, voice_id, rate, pitch)
    if _valid_audio(path):
        return SpeechResult(
            audio_url=f"/audio/{path.name}",
            voice=key,
            voice_id=voice_id,
            rate=rate,
            pitch=pitch,
            state="ready",
            elapsed_ms=int((time.monotonic() - started) * 1000),
            attempts=0,
            cache="hit",
            requested_voice=requested,
        )

    deadline = started + max(0.1, float(timeout_s))
    attempts = 0
    last: SpeechResult | None = None
    while attempts < 2:
        attempts += 1
        remaining = deadline - time.monotonic()
        if remaining <= 0.05:
            last = _failure(
                "timeout",
                "语音合成超时",
                retryable=True,
                started=started,
                voice=key,
                voice_id=voice_id,
                rate=rate,
                pitch=pitch,
                attempts=attempts,
                requested_voice=requested,
            )
            break
        part = path.with_name(f"{path.name}.{uuid.uuid4().hex}.part")
        try:
            await asyncio.wait_for(_synth_once(clean, voice_id, rate, pitch, part), timeout=remaining)
            if not _valid_audio(part):
                raise TTSError("empty_audio", "语音服务返回了空音频", retryable=True)
            os.replace(part, path)
            return SpeechResult(
                audio_url=f"/audio/{path.name}",
                voice=key,
                voice_id=voice_id,
                rate=rate,
                pitch=pitch,
                state="ready",
                elapsed_ms=int((time.monotonic() - started) * 1000),
                attempts=attempts,
                cache="miss",
                requested_voice=requested,
            )
        except asyncio.CancelledError:
            _safe_unlink(part)
            raise
        except Exception as exc:  # noqa: BLE001 - typed at this boundary
            _safe_unlink(part)
            code, message, retryable = _classify(exc)
            last = _failure(
                code,
                message,
                retryable=retryable,
                started=started,
                voice=key,
                voice_id=voice_id,
                rate=rate,
                pitch=pitch,
                attempts=attempts,
                requested_voice=requested,
            )
            if not retryable:
                break
    assert last is not None
    return last


def _safe_unlink(path: Path) -> None:
    try:
        if path.exists():
            path.unlink()
    except OSError:
        pass


async def synth(text: str, voice: str = DEFAULT_VOICE, rate: float = 1.0, pitch: float = 0.0) -> str:
    """Strict compatibility wrapper: return the URL or raise ``TTSError``."""
    result = await speak(text, voice, rate, pitch)
    if result.audio_url is None:
        raise TTSError(
            result.error_code or "unknown",
            result.error_message or "语音合成失败",
            retryable=result.retryable,
        )
    return result.audio_url


async def pregen(texts: list[str], voice: str = DEFAULT_VOICE, rate: float = 1.0, pitch: float = 0.0) -> None:
    """Warm the cache (ignore individual failures), limited to 3 concurrent calls."""
    sem = asyncio.Semaphore(3)

    async def _one(t: str) -> None:
        async with sem:
            await speak(t, voice, rate, pitch)

    await asyncio.gather(*(_one(t) for t in texts if t and t.strip()))


async def pregen_backchannels(voice: str = DEFAULT_VOICE, rate: float = 1.0, pitch: float = 0.0) -> dict[str, str]:
    lines = BACKCHANNELS[:4]

    async def _one(line: str) -> tuple[str, str] | None:
        result = await speak(line, voice, rate, pitch)
        if result.audio_url:
            return line, result.audio_url
        return None

    results = await asyncio.gather(*(_one(line) for line in lines))
    return {k: v for item in results if item for k, v in [item]}
