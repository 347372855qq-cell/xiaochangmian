"""Stage-0 DeepSeek ASR/TTS probe.

Uses the user's existing DeepSeek key from the local settings file, synthesizes
a known Chinese sentence with Edge TTS, then measures DeepSeek ASR quality and
cost. No product code path is changed.

Usage:
    python tools/deepseek_voice_probe.py
    python tools/deepseek_voice_probe.py --text "我负责会员增长，把转化率从 8% 提到 12%。"

The API key is never printed. A tiny amount of DeepSeek usage is billed.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

ASR_URL = "https://api.deepseek.com/v1/tools/asr"
TTS_URL = "https://api.deepseek.com/v1/tools/tts"
ASR_CNY_PER_HOUR = 0.39  # limited-time 50% price
TTS_CNY_PER_10K_BILLING = 1.5  # limited-time 50% price


def billing_chars(text: str) -> int:
    return sum(2 if "\u4e00" <= ch <= "\u9fff" else 1 for ch in text)


async def make_sample(text: str, out: Path) -> None:
    import edge_tts

    mp3 = out.with_suffix(".mp3")
    await edge_tts.Communicate(text, "zh-CN-YunyangNeural").save(str(mp3))
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ar", "16000", "-ac", "1", str(out)],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        mp3.unlink()
    except OSError:
        pass


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--text", default="我负责会员增长，把转化率从 8% 提到 12%，团队一共五个人。")
    parser.add_argument("--tts", action="store_true", help="also probe DeepSeek TTS")
    args = parser.parse_args()

    from app.server import load_settings

    settings = load_settings()
    key = str((settings.get("llm") or {}).get("api_key") or "").strip()
    base = str((settings.get("llm") or {}).get("base_url") or "")
    if not key:
        print("没有读到本机 DeepSeek API Key；先在设置里填 Key。")
        return 1
    if "deepseek" not in base.lower():
        print(f"当前 Base URL 不是 DeepSeek（{base}）；probe 只测 DeepSeek。")
        return 1

    with tempfile.TemporaryDirectory(prefix="youpu-voice-probe-") as tmp:
        wav = Path(tmp) / "sample.wav"
        print("1) Edge TTS 生成测试音频…")
        await make_sample(args.text, wav)
        print(f"   audio={wav.stat().st_size} bytes")

        headers = {"Authorization": f"Bearer {key}"}
        print("2) DeepSeek ASR…")
        started = time.monotonic()
        with wav.open("rb") as fh:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(ASR_URL, headers=headers, files={"file": ("sample.wav", fh, "audio/wav")})
        elapsed = time.monotonic() - started
        if resp.status_code >= 400:
            print(f"   ASR 失败 HTTP {resp.status_code}: {resp.text[:300]}")
            return 2
        data = resp.json()
        text = str(data.get("text") or "")
        duration_ms = float(data.get("duration_ms") or 0.0)
        cost = duration_ms / 1000.0 / 3600.0 * ASR_CNY_PER_HOUR
        print(f"   text={text}")
        print(f"   duration_ms={duration_ms:.0f} latency={elapsed:.2f}s est_cost=¥{cost:.4f}")

        if args.tts:
            print("3) DeepSeek TTS…")
            started = time.monotonic()
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(
                    TTS_URL,
                    headers={**headers, "Content-Type": "application/json"},
                    json={"text": text, "voice_id": "stella", "format": "wav"},
                )
            elapsed = time.monotonic() - started
            if resp.status_code >= 400:
                print(f"   TTS 失败 HTTP {resp.status_code}: {resp.text[:300]}")
                return 3
            tts_path = Path(tmp) / "tts.wav"
            tts_path.write_bytes(resp.content)
            units = billing_chars(text)
            cost = units / 10000.0 * TTS_CNY_PER_10K_BILLING
            print(f"   audio={len(resp.content)} bytes latency={elapsed:.2f}s billing_chars={units} est_cost=¥{cost:.4f}")

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
