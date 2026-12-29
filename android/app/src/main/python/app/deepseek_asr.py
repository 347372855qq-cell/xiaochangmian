"""DeepSeek batch ASR recovery for browser-recorded answers.

The browser records WebM/Opus while online captions run. If the browser speech
service aborts, this module turns that one blob into the WAV body DeepSeek ASR
accepts. It is a recovery path, not realtime captions.
"""
from __future__ import annotations

import io
import wave
from typing import Any

import httpx

from .llm import shared_ssl_context

ASR_URL = "https://api.deepseek.com/v1/tools/asr"
ASR_CNY_PER_HOUR = 0.39  # limited-time 50% price


def decode_to_wav(data: bytes, *, sample_rate: int = 16000) -> bytes:
    import av  # lazy: ASR runtime must stay optional at server startup

    bio = io.BytesIO()
    with av.open(io.BytesIO(data)) as container:
        if not container.streams.audio:
            raise ValueError("no audio stream")
        stream = container.streams.audio[0]
        resampler = av.AudioResampler(format="s16", layout="mono", rate=sample_rate)
        frame_iter = container.decode(stream)
        with wave.open(bio, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(sample_rate)
            wrote = False
            for frame in frame_iter:
                for out_frame in resampler.resample(frame):
                    arr = out_frame.to_ndarray()
                    if arr.ndim == 2:
                        arr = arr.reshape(-1)
                    out.writeframes(arr.astype("<i2", copy=False).tobytes())
                    wrote = True
            for out_frame in resampler.resample(None):
                arr = out_frame.to_ndarray()
                if arr.ndim == 2:
                    arr = arr.reshape(-1)
                out.writeframes(arr.astype("<i2", copy=False).tobytes())
                wrote = True
            if not wrote:
                raise ValueError("empty audio")
    return bio.getvalue()


def _is_16k_mono_pcm_wav(data: bytes) -> bool:
    """Return True if data is already a non-empty 16 kHz mono 16-bit PCM WAV."""
    if len(data) <= 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return False
    try:
        with wave.open(io.BytesIO(data), "rb") as wf:
            return (
                wf.getnchannels() == 1
                and wf.getsampwidth() == 2
                and wf.getframerate() == 16000
                and wf.getnframes() > 0
            )
    except Exception:  # noqa: BLE001
        return False


async def transcribe(data: bytes, api_key: str, *, timeout_s: float = 60.0) -> dict[str, Any]:
    if not api_key:
        raise ValueError("DeepSeek Key 未配置")
    wav = data if _is_16k_mono_pcm_wav(data) else decode_to_wav(data)
    headers = {"Authorization": f"Bearer {api_key}"}
    async with httpx.AsyncClient(timeout=timeout_s, verify=shared_ssl_context()) as client:
        resp = await client.post(
            ASR_URL,
            headers=headers,
            files={"file": ("answer.wav", wav, "audio/wav")},
        )
    if resp.status_code >= 400:
        raise RuntimeError(f"DeepSeek ASR HTTP {resp.status_code}: {resp.text[:160]}")
    payload = resp.json()
    duration_ms = float(payload.get("duration_ms") or 0.0)
    cost = duration_ms / 1000.0 / 3600.0 * ASR_CNY_PER_HOUR
    return {
        "text": str(payload.get("text") or "").strip(),
        "duration_ms": duration_ms,
        "est_cost_cny": round(cost, 6),
    }
