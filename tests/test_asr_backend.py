"""Tests for the local Whisper ASR backend (app/asr.py).

Run from the project root:
    python tests/test_asr_backend.py

The suite is isolated and does not need the optional ASR stack:

* a temp ``MIRROR_DATA_DIR`` (models, lexicon, logs, SQLite) is created before
  ``app.server`` is imported, so no real user data is read or written;
* TTS is off, downloads are off, and the model directory lives in the temp dir;
* ``faster-whisper`` is exercised through stubs; the real-model case prints
  ``[SKIP]`` when the runtime or model is absent, and only runs with
  ``MIRROR_ASR_TEST_MODEL=1``.

Exit code 0 = every non-skipped case passed (same convention as
``tests/regression.py``).
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ---------------------------------------------------------------------------
# Isolation: configure the environment BEFORE importing app.server.
# ---------------------------------------------------------------------------
TMP = Path(tempfile.mkdtemp(prefix="mirror-asr-test-"))
MODELS = TMP / "models"
EMPTY_MODELS = TMP / "empty-models"
EMPTY_MODELS.mkdir(parents=True, exist_ok=True)
(MODELS / "small").mkdir(parents=True, exist_ok=True)
MODEL_BIN = MODELS / "small" / "model.bin"
MODEL_BIN.write_bytes(b"stub-model")

os.environ["MIRROR_DATA_DIR"] = str(TMP)
os.environ["MIRROR_TTS"] = "off"
os.environ["MIRROR_ASR"] = "auto"
# Keep this suite deterministic on machines where the optional runtime happens
# to be installed; the ready path is covered with explicit stubs below.
os.environ["MIRROR_ASR_TEST_RUNTIME"] = "missing"
os.environ["MIRROR_ASR_ALLOW_DOWNLOAD"] = "0"
os.environ["MIRROR_ASR_MODEL_DIR"] = str(MODELS)
os.environ["MIRROR_ASR_LEXICON"] = str(TMP / "asr_lexicon.json")
os.environ["MIRROR_ASR_MODEL"] = "small"
os.environ["MIRROR_ASR_LANG"] = "zh"
os.environ.pop("MIRROR_ASR_MAX_MS", None)
os.environ.pop("MIRROR_ASR_PARTIAL_MS", None)
os.environ["PYTHONIOENCODING"] = "utf-8"

from fastapi.testclient import TestClient  # noqa: E402

import app.asr as asr  # noqa: E402
from app.server import app  # noqa: E402

CLIENT = TestClient(app, base_url="http://127.0.0.1")

HEALTH_KEYS = {
    "ok",
    "status",
    "state",
    "available",
    "warming",
    "runtime",
    "model",
    "language",
    "capabilities",
    "latency_targets_ms",
    "install_command",
    "hint",
}
HEALTH_RUNTIME_KEYS = {"name", "installed", "version"}
HEALTH_MODEL_KEYS = {
    "name",
    "engine",
    "path",
    "present",
    "download_required",
    "download_size_bytes",
    "device",
    "compute_type",
}
HEALTH_CAPABILITY_KEYS = {
    "batch_http",
    "streaming_ws",
    "partials",
    "word_timestamps",
    "corrections",
    "max_audio_ms",
    "partial_interval_ms",
}
FINAL_KEYS = {
    "ok",
    "code",
    "request_id",
    "audio",
    "audio_ms",
    "model",
    "transcript_raw",
    "transcript_normalized",
    "corrections",
    "filler_spans",
    "segments",
    "stats",
    "empty",
    "queue_ms",
    "latency_ms",
}
WS_FINAL_EXTRA_KEYS = {"type", "seq", "utterance_end"}
CORRECTION_KEYS = {"kind", "from", "to", "start", "end", "source", "rule_id"}
FILLER_KEYS = {"word", "term", "start", "end"}
STATS_KEYS = {
    "chars_raw",
    "chars_normalized",
    "segment_count",
    "speech_ms",
    "filler_count",
    "filler_ratio",
    "corrections_applied",
}
SEGMENT_KEYS = {"index", "start_ms", "end_ms", "text", "no_speech_prob", "avg_logprob", "dropped"}
MODEL_KEYS = {"engine", "name", "version", "device", "compute_type", "language", "language_probability"}
READY_KEYS = {"type", "protocol", "request_id", "seq", "audio", "capabilities", "model"}

RESULTS: list[tuple[str, bool]] = []


def ok(name: str, detail: str = "") -> None:
    RESULTS.append((name, True))
    print(f"[PASS] {name}" + (f" — {detail}" if detail else ""))


def fail(name: str, detail: str) -> None:
    RESULTS.append((name, False))
    print(f"[FAIL] {name} — {detail}")


def skip(name: str, detail: str) -> None:
    RESULTS.append((name, True))
    print(f"[SKIP] {name} — {detail}")


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def expect_keys(actual: dict, expected: set[str], label: str) -> None:
    actual_keys = set(actual)
    if actual_keys != expected:
        raise AssertionError(
            f"{label} contract (T04/T06 consumers) changed: "
            f"missing={sorted(expected - actual_keys)} extra={sorted(actual_keys - expected)}"
        )


@contextmanager
def env(**values: str | None):
    """Temporarily set/clear environment variables (config is read per call)."""
    previous: dict[str, str | None] = {}
    for key, value in values.items():
        previous[key] = os.environ.get(key)
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class Stub:
    """Deterministic stand-in for faster-whisper used by the HTTP/WS cases."""

    def __init__(self, text: str = "那个我之前做过一个闸号的项目，用 car is 写脚本。", duration_ms: int = 1_000):
        self.text = text
        self.duration_ms = duration_ms
        self.transcribe_calls = 0
        self.decode_calls = 0
        self.download_calls: list[str] = []
        self.fail_decode = False

    def decode(self, data: bytes, cfg: asr.AsrConfig) -> asr.AudioBuffer:
        self.decode_calls += 1
        if self.fail_decode:
            raise asr.AsrError("audio_undecodable")
        return asr.AudioBuffer(pcm=b"\x01\x00" * 16, duration_ms=self.duration_ms, format="wav")

    def transcribe(self, model, pcm, cfg, beam_size, language) -> asr.TranscribeResult:
        self.transcribe_calls += 1
        payload = bytes(pcm) if isinstance(pcm, (bytes, bytearray)) else b"\x01"
        if not any(payload):
            # A silent chunk contains no speech; mirror faster-whisper's empty output.
            return asr.TranscribeResult(segments=[], language="zh", language_probability=0.9, latency_ms=1)
        segment = asr.Segment(
            index=0,
            text=self.text,
            start_ms=0,
            end_ms=max(1, min(1_000, self.duration_ms)),
            no_speech_prob=0.01,
            avg_logprob=-0.2,
        )
        return asr.TranscribeResult(
            segments=[segment],
            language="zh",
            language_probability=0.99,
            latency_ms=2,
        )


@contextmanager
def stubbed(stub: Stub | None = None):
    """Pretend the optional runtime + model are present, with a stub transcriber."""
    stub = stub or Stub()
    original_probe = asr._runtime_probe
    original_ensure = asr._ensure_model
    original_transcribe = asr._transcribe_pcm
    original_decode = asr._decode_audio_bytes
    original_pcm = asr._pcm_from_bytes

    async def fake_ensure(cfg=None):
        return object()

    asr._runtime_probe = lambda: asr.RuntimeProbe(installed=True, version="1.2.1")
    asr._ensure_model = fake_ensure
    asr._transcribe_pcm = stub.transcribe
    asr._decode_audio_bytes = stub.decode
    asr._pcm_from_bytes = lambda data: bytes(data)
    asr._reset_state()
    try:
        yield stub
    finally:
        asr._runtime_probe = original_probe
        asr._ensure_model = original_ensure
        asr._transcribe_pcm = original_transcribe
        asr._decode_audio_bytes = original_decode
        asr._pcm_from_bytes = original_pcm
        asr._reset_state()


def health() -> dict:
    response = CLIENT.get("/api/asr/health")
    expect(response.status_code == 200, f"health returned {response.status_code}")
    return response.json()


_RECONSTRUCT = """
def reconstruct(raw, corrections):
    pieces = []
    cursor = 0
    for correction in sorted(corrections, key=lambda item: item["start"]):
        assert correction["start"] >= cursor, "overlapping corrections"
        assert raw[correction["start"]:correction["end"]] == correction["from"], "from mismatch"
        pieces.append(raw[cursor:correction["start"]])
        pieces.append(correction["to"])
        cursor = correction["end"]
    pieces.append(raw[cursor:])
    return "".join(pieces)
"""


def _reconstruct(raw: str, corrections: list[dict]) -> str:
    namespace: dict = {}
    exec(_RECONSTRUCT, namespace)  # noqa: S102 - fixed, local string
    return namespace["reconstruct"](raw, corrections)


def _payload(text: str, **kwargs) -> dict:
    segment = asr.Segment(
        text=text,
        start_ms=0,
        end_ms=2_000,
        no_speech_prob=kwargs.pop("no_speech_prob", 0.01),
        avg_logprob=kwargs.pop("avg_logprob", -0.2),
        **kwargs,
    )
    return asr.build_transcript([segment], 2_000, None, asr.load_config())


# ---------------------------------------------------------------------------
# Unit cases: lexicon, corrections, join, fillers, hallucination, empty
# ---------------------------------------------------------------------------
def case_lexicon_offsets() -> None:
    raw = "那个我之前做过一个闸号的项目，用 car is 写脚本。"
    payload = _payload(raw)
    expect(payload["transcript_raw"] == raw, f"raw changed: {payload['transcript_raw']!r}")
    pairs = [(item["from"], item["to"]) for item in payload["corrections"]]
    expect(pairs == [("闸", "炸"), ("car is", "Cursor")], f"unexpected corrections: {pairs}")
    for correction in payload["corrections"]:
        expect(
            raw[correction["start"]:correction["end"]] == correction["from"],
            f"offset mismatch for {correction}",
        )
        expect(correction["source"] == "lexicon", f"unexpected source: {correction}")
        expect(correction["rule_id"].startswith("lex-"), f"missing stable rule id: {correction}")
    expected = "那个我之前做过一个炸号的项目，用 Cursor 写脚本。"
    expect(payload["transcript_normalized"] == expected, payload["transcript_normalized"])
    expect(payload["stats"]["corrections_applied"] == 2, str(payload["stats"]))
    expect(payload["empty"] is False, "non-empty transcript reported empty")


def case_other_default_terms() -> None:
    payload = _payload("我在澄研做过 boat 相关的东西")
    pairs = [(item["from"], item["to"]) for item in payload["corrections"]]
    expect(pairs == [("澄研", "陈言"), ("boat", "Bot")], f"unexpected corrections: {pairs}")
    expect("澄研" in payload["transcript_raw"], "raw must retain the original words")
    expect("陈言" in payload["transcript_normalized"], payload["transcript_normalized"])


def case_no_silent_rewrite() -> None:
    segments = [
        asr.Segment(text="谢谢观看", start_ms=0, end_ms=1_000, no_speech_prob=0.9, avg_logprob=-1.3),
        asr.Segment(
            text="那个我之前做过一个闸号的项目，用 car is 写脚本。",
            start_ms=1_000,
            end_ms=4_000,
            no_speech_prob=0.01,
            avg_logprob=-0.2,
        ),
    ]
    payload = asr.build_transcript(segments, 4_000, None, asr.load_config())
    raw = payload["transcript_raw"]
    normalized = payload["transcript_normalized"]
    expect(_reconstruct(raw, payload["corrections"]) == normalized, "normalized is not raw+corrections")
    dropped = [item for item in payload["corrections"] if item["kind"] == "hallucination"]
    expect(len(dropped) == 1, f"expected one hallucination correction: {payload['corrections']}")
    expect(dropped[0]["from"] == "谢谢观看", str(dropped[0]))
    expect(raw.startswith("谢谢观看"), "raw must retain the dropped span")
    expect("闸" in raw and "炸" in normalized, "term correction missing")
    expect(payload["filler_spans"] and payload["filler_spans"][0]["word"] == "那个", str(payload["filler_spans"]))


def case_idempotent() -> None:
    payload = _payload("那个我之前做过一个闸号的项目，用 car is 写脚本。")
    again = asr.apply_lexicon(payload["transcript_normalized"])
    expect(again == [], f"second application rewrote text: {[c.to_dict() for c in again]}")


def case_ascii_boundaries() -> None:
    entries = asr.load_lexicon(asr.load_config())
    corrections = asr.apply_lexicon("boating and boat and Boat and car issue", entries)
    rewritten = [(item.from_text, item.to_text) for item in corrections]
    expect(("boat", "Bot") in rewritten, f"standalone boat not corrected: {rewritten}")
    expect(("Boat", "Bot") in rewritten, f"case-insensitive match missing: {rewritten}")
    expect(all(item.from_text != "boating" for item in corrections), "boating must not be rewritten")
    expect(all(item.from_text != "car issue" for item in corrections), "car issue must not match car is")
    expect(len(corrections) == 2, f"unexpected extra matches: {rewritten}")


def case_cjk_join() -> None:
    joined, spans = asr._join_segments(
        [asr.Segment(text="你好"), asr.Segment(text="世界"), asr.Segment(text="hello"), asr.Segment(text="world")]
    )
    expect(joined == "你好世界 hello world", f"unexpected join: {joined!r}")
    expect(spans[0] == (0, 2) and spans[1] == (2, 4), f"bad spans: {spans}")
    expect(spans[2][0] == 5, f"ASCII segment needs one separator: {spans}")
    doubled = asr._join_segments([asr.Segment(text="  多个   空白  "), asr.Segment(text="")])[0]
    expect(doubled == "多个 空白", f"whitespace not collapsed: {doubled!r}")


def case_fillers_kept() -> None:
    payload = _payload("嗯，那个我觉得然后就是这样做")
    normalized = payload["transcript_normalized"]
    words = [span["word"] for span in payload["filler_spans"]]
    expect("嗯" in words and "那个" in words and "然后" in words and "就是" in words, f"fillers: {words}")
    for word in ("嗯", "那个", "然后", "就是"):
        expect(word in normalized, f"filler {word!r} was deleted from the transcript")
    expect(payload["stats"]["filler_count"] == len(words), str(payload["stats"]))
    expect(0 < payload["stats"]["filler_ratio"] <= 1, str(payload["stats"]))
    for span in payload["filler_spans"]:
        expect(normalized[span["start"]:span["end"]] == span["word"], f"bad filler offset: {span}")


def case_hallucination_drop() -> None:
    segments = [
        asr.Segment(text="谢谢观看", start_ms=0, end_ms=1_000, no_speech_prob=0.92, avg_logprob=-1.4),
        asr.Segment(text="我负责会员增长", start_ms=1_000, end_ms=3_000, no_speech_prob=0.02, avg_logprob=-0.3),
    ]
    payload = asr.build_transcript(segments, 3_000, None, asr.load_config())
    expect(payload["segments"][0]["dropped"] is True, "low-confidence stock phrase must be dropped")
    expect(payload["segments"][1]["dropped"] is False, "normal segment must be kept")
    expect("谢谢观看" in payload["transcript_raw"], "raw must retain the dropped span")
    expect("谢谢观看" not in payload["transcript_normalized"], "normalized must remove the hallucination")
    expect(_reconstruct(payload["transcript_raw"], payload["corrections"]) == payload["transcript_normalized"],
           "deletion not reconstructible")
    high_confidence = asr.build_transcript(
        [asr.Segment(text="谢谢观看", start_ms=0, end_ms=1_000, no_speech_prob=0.1, avg_logprob=-0.2)],
        1_000,
        None,
        asr.load_config(),
    )
    expect(high_confidence["segments"][0]["dropped"] is False,
           "a confident segment must not be dropped just for matching a pattern")


def case_empty_transcript() -> None:
    payload = asr.build_transcript([], 0, None, asr.load_config())
    expect(payload["transcript_raw"] == "", "empty raw expected")
    expect(payload["transcript_normalized"] == "", "empty normalized expected")
    expect(payload["empty"] is True, "empty flag missing")
    expect(payload["stats"]["chars_raw"] == 0, str(payload["stats"]))
    expect(payload["stats"]["filler_count"] == 0, str(payload["stats"]))


def case_lexicon_file() -> None:
    path = TMP / "lexicon-override.json"
    path.write_text(
        json.dumps({"entries": [{"from": "hilis", "to": "HILIS"}, {"bad": 1}, {"from": "", "to": "x"}]}, ensure_ascii=False),
        "utf-8",
    )
    with env(MIRROR_ASR_LEXICON=str(path)):
        entries = asr.load_lexicon()
        sources = {entry.source for entry in entries}
        expect("hilis" in sources, f"override entry missing: {sources}")
        expect("闸" in sources, f"defaults lost when override present: {sources}")
        expect(len(sources) == 5, f"invalid entries were not skipped: {sources}")
    time.sleep(0.02)
    path.write_text(json.dumps({"entries": [{"from": "闸", "to": "炸", "enabled": False}]}), "utf-8")
    with env(MIRROR_ASR_LEXICON=str(path)):
        disabled = {entry.source for entry in asr.load_lexicon() if entry.enabled}
        expect("闸" not in disabled, "enabled:false did not disable a default")
    time.sleep(0.02)
    path.write_text("{not valid json", "utf-8")
    with env(MIRROR_ASR_LEXICON=str(path)):
        fallback = {entry.source for entry in asr.load_lexicon()}
        expect({"闸", "澄研", "car is", "boat"} <= fallback, "malformed file must fall back to defaults")
    path.unlink(missing_ok=True)


def case_model_resolution() -> None:
    cfg = asr.load_config()
    resolved = asr.resolve_model_path(cfg)
    expect(resolved == MODELS / "small", f"unexpected model path: {resolved}")
    with env(MIRROR_ASR_MODEL=str(MODELS / "small")):
        expect(asr.resolve_model_path() == MODELS / "small", "absolute model dir not honoured")
    with env(MIRROR_ASR_MODEL_DIR=str(EMPTY_MODELS), MIRROR_ASR_MODEL="small"):
        expect(asr.resolve_model_path() is None, "missing model dir must resolve to None")
    with env(MIRROR_ASR_MODEL_DIR=str(MODELS), MIRROR_ASR_MODEL="medium"):
        expect(asr.resolve_model_path() is None, "absent size must resolve to None")


# ---------------------------------------------------------------------------
# Health cases
# ---------------------------------------------------------------------------
def case_health_baseline() -> None:
    asr._reset_state()
    payload = health()
    expect_keys(payload, HEALTH_KEYS, "health")
    expect_keys(payload["runtime"], HEALTH_RUNTIME_KEYS, "health.runtime")
    expect_keys(payload["model"], HEALTH_MODEL_KEYS, "health.model")
    expect_keys(payload["capabilities"], HEALTH_CAPABILITY_KEYS, "health.capabilities")
    # This machine has no faster-whisper installed; that is the expected baseline.
    expect(payload["status"] == "runtime_missing", f"status={payload['status']}")
    expect(payload["state"] == payload["status"], "state must mirror status")
    expect(payload["available"] is False and payload["warming"] is False, "availability flags wrong")
    expect("本地语音识别" in payload["hint"], "Chinese hint missing")
    expect(payload["install_command"].endswith("--install"), "install command missing")
    expect(payload["runtime"]["installed"] is False, "runtime probe says installed")
    expect(payload["runtime"]["version"] is None, "version should be null when absent")


def case_health_disabled() -> None:
    with env(MIRROR_ASR="off"):
        payload = health()
    expect(payload["status"] == "disabled", payload["status"])
    expect(payload["available"] is False, "disabled must not be available")
    expect("关闭" in payload["hint"], payload["hint"])


def case_health_ready_and_missing() -> None:
    with stubbed() as stub:
        payload = health()
        expect(payload["status"] == "ready", payload["status"])
        expect(payload["available"] is True and payload["warming"] is False, "ready flags wrong")
        expect(payload["runtime"]["installed"] is True, "stubbed runtime not reported")
        expect(payload["runtime"]["version"] == "1.2.1", "runtime version not reported")
        expect(payload["model"]["present"] is True, "model should be present")
        expect(payload["model"]["path"] == str(MODELS / "small"), payload["model"])
        with env(MIRROR_ASR_MODEL_DIR=str(EMPTY_MODELS)):
            missing = health()
        expect(missing["status"] == "model_missing", missing["status"])
        expect(missing["available"] is False, "model_missing must not be available")
        expect(missing["model"]["download_required"] is True, "download_required must be set")
        expect(missing["model"]["download_size_bytes"] == 484_000_000, str(missing["model"]))
        expect("python -m app.asr --install" in missing["hint"], missing["hint"])
        asr._LOADING = True
        try:
            loading = health()
        finally:
            asr._LOADING = False
        expect(loading["status"] == "loading" and loading["warming"] is True, "loading state wrong")
        asr._LOAD_ERROR = "boom"
        try:
            broken = health()
        finally:
            asr._LOAD_ERROR = None
        expect(broken["status"] == "error", broken["status"])
        expect("boom" in broken["hint"], broken["hint"])
        expect(stub.decode_calls == 0 and stub.transcribe_calls == 0, "health touched the model")


# ---------------------------------------------------------------------------
# HTTP cases
# ---------------------------------------------------------------------------
def case_http_unavailable() -> None:
    asr._reset_state()
    response = CLIENT.post("/api/asr/transcribe", content=b"RIFF0000WAVE", headers={"Content-Type": "audio/wav"})
    expect(response.status_code == 503, f"status={response.status_code}")
    body = response.json()
    expect(body["ok"] is False and body["code"] == "runtime_missing", str(body))
    expect(body["retryable"] is False, "runtime_missing must not be retryable")
    expect("本地语音识别" in body["message"], body["message"])
    expect(response.headers["x-asr-request-id"] == body["request_id"], "request id header missing")


def case_http_stub_ok() -> None:
    stub = Stub()
    with stubbed(stub):
        response = CLIENT.post(
            "/api/asr/transcribe",
            content=b"RIFF0000WAVEdata",
            headers={"Content-Type": "audio/wav", "X-Request-Id": "asr_case_ok"},
        )
    expect(response.status_code == 200, f"{response.status_code}: {response.text[:200]}")
    body = response.json()
    expect_keys(body, FINAL_KEYS, "HTTP transcription")
    expect(body["request_id"] == "asr_case_ok", body["request_id"])
    expect(response.headers["x-asr-request-id"] == "asr_case_ok", "request id echo header")
    expect(body["audio"]["format"] == "wav", body["audio"])
    expect(body["audio"]["duration_ms"] == 1_000, body["audio"])
    expect(body["audio_ms"] == 1_000, body["audio_ms"])
    expect(body["transcript_raw"] == stub.text, body["transcript_raw"])
    expect("闸" in body["transcript_raw"] and "炸" not in body["transcript_raw"], "raw must stay raw")
    expect("炸" in body["transcript_normalized"] and "Cursor" in body["transcript_normalized"],
           body["transcript_normalized"])
    expect(body["model"]["engine"] == "faster-whisper", body["model"])
    expect(body["model"]["language_probability"] == 0.99, body["model"])
    expect(body["empty"] is False, "non-empty payload flagged empty")
    expect(stub.decode_calls == 1 and stub.transcribe_calls == 1, "stub not used as expected")


def case_http_content_type() -> None:
    with stubbed():
        response = CLIENT.post(
            "/api/asr/transcribe",
            content=b"abc",
            headers={"Content-Type": "text/plain"},
        )
    expect(response.status_code == 415, f"status={response.status_code}")
    expect(response.json()["code"] == "unsupported_media_type", str(response.json()))


def case_http_empty_and_oversize() -> None:
    with stubbed():
        empty = CLIENT.post("/api/asr/transcribe", content=b"", headers={"Content-Type": "audio/wav"})
        expect(empty.status_code == 400 and empty.json()["code"] == "audio_empty", empty.text)
        big = b"x" * (26 * 1024 * 1024)
        oversize = CLIENT.post("/api/asr/transcribe", content=big, headers={"Content-Type": "audio/wav"})
        expect(oversize.status_code == 413, f"status={oversize.status_code}")
        expect(oversize.json()["code"] == "payload_too_large", oversize.text)


def case_http_undecodable() -> None:
    stub = Stub()
    stub.fail_decode = True
    with stubbed(stub):
        response = CLIENT.post("/api/asr/transcribe", content=b"not-audio", headers={"Content-Type": "audio/wav"})
    expect(response.status_code == 400, f"status={response.status_code}")
    expect(response.json()["code"] == "audio_undecodable", response.text)


def case_http_audio_too_long() -> None:
    stub = Stub(duration_ms=400_000)
    with stubbed(stub):
        response = CLIENT.post("/api/asr/transcribe", content=b"RIFF0000WAVE", headers={"Content-Type": "audio/wav"})
    expect(response.status_code == 413, f"status={response.status_code}")
    expect(response.json()["code"] == "audio_too_long", response.text)


def case_http_loading_and_load_error() -> None:
    with stubbed():
        asr._LOADING = True
        try:
            loading = CLIENT.post("/api/asr/transcribe", content=b"RIFF0000WAVE", headers={"Content-Type": "audio/wav"})
        finally:
            asr._LOADING = False
        expect(loading.status_code == 503 and loading.json()["code"] == "loading", loading.text)
        expect(loading.headers.get("retry-after") == "5", "loading needs Retry-After: 5")
        expect(loading.json()["retryable"] is True, "loading must be retryable")
        asr._LOAD_ERROR = "boom"
        try:
            broken = CLIENT.post("/api/asr/transcribe", content=b"RIFF0000WAVE", headers={"Content-Type": "audio/wav"})
        finally:
            asr._LOAD_ERROR = None
        expect(broken.status_code == 500 and broken.json()["code"] == "internal_error", broken.text)


def case_error_code_mapping() -> None:
    expected = {
        "asr_disabled": 503,
        "runtime_missing": 503,
        "model_missing": 503,
        "loading": 503,
        "busy": 429,
        "audio_empty": 400,
        "payload_too_large": 413,
        "audio_too_long": 413,
        "unsupported_media_type": 415,
        "audio_undecodable": 400,
        "timeout": 504,
        "internal_error": 500,
    }
    retryable = {"loading", "busy", "timeout"}
    for code, status in expected.items():
        error = asr.AsrError(code)
        response = asr._error_response(error, "asr_map")
        body = json.loads(response.body)
        expect(response.status_code == status, f"{code}: status {response.status_code} != {status}")
        expect(body["ok"] is False and body["code"] == code, f"{code}: envelope {body}")
        expect(body["request_id"] == "asr_map", f"{code}: request id missing")
        expect(bool(body["message"]), f"{code}: empty message")
        expect(body["retryable"] is (code in retryable), f"{code}: retryable={body['retryable']}")
    busy = asr._error_response(asr.AsrError("busy"), "asr_busy")
    expect(busy.headers.get("retry-after") == "1", "busy needs Retry-After: 1")


# ---------------------------------------------------------------------------
# WebSocket helpers and cases
# ---------------------------------------------------------------------------
def pcm_frame(amplitude: float = 0.3, frequency: int = 200, ms: int = 100) -> bytes:
    samples = 16 * ms
    data = bytearray()
    for index in range(samples):
        value = int(amplitude * 32767 * math.sin(2 * math.pi * frequency * index / 16_000))
        data.extend(value.to_bytes(2, "little", signed=True))
    return bytes(data)


SILENCE_FRAME = b"\x00\x00" * 1_600


def ws_start(ws, **overrides) -> dict:
    config = {"format": "pcm_s16le", "sample_rate": 16_000, "channels": 1, "language": "zh"}
    config.update(overrides)
    ws.send_json({"type": "start", "protocol": 1, "config": config})
    return ws.receive_json()


def recv_until(ws, wanted: str, limit: int = 80) -> dict:
    for _ in range(limit):
        message = ws.receive_json()
        if message.get("type") == wanted:
            return message
        if message.get("type") == "error":
            raise AssertionError(f"unexpected error while waiting for {wanted}: {message}")
    raise AssertionError(f"no {wanted} message")


def ws_closed(ws) -> bool:
    try:
        ws.receive_json()
    except Exception:  # noqa: BLE001 - any close surfaces here
        return True
    return False


def case_ws_ready() -> None:
    with stubbed():
        with CLIENT.websocket_connect("/ws/asr") as ws:
            ready = ws_start(ws)
    expect(ready["type"] == "ready", str(ready))
    expect_keys({key: ready[key] for key in ready if key in READY_KEYS}, READY_KEYS, "WS ready")
    expect(ready["protocol"] == 1, "protocol version")
    expect(ready["seq"] == 0, "first answer must be seq 0")
    expect(ready["request_id"].startswith("asr_"), ready["request_id"])
    expect(ready["audio"]["sample_rate"] == 16_000 and ready["audio"]["channels"] == 1, ready["audio"])
    expect(ready["audio"]["max_frame_bytes"] == 32_000, ready["audio"])
    expect(ready["capabilities"]["partials"] is True, ready["capabilities"])
    expect(ready["model"]["engine"] == "faster-whisper", ready["model"])


def case_ws_missing_runtime() -> None:
    asr._reset_state()
    with CLIENT.websocket_connect("/ws/asr") as ws:
        ws.send_json({"type": "start", "protocol": 1, "config": {"format": "pcm_s16le"}})
        error = ws.receive_json()
        expect(error["type"] == "error", str(error))
        expect(error["code"] == "runtime_missing", str(error))
        expect(error["fatal"] is True, "unavailable start must be fatal")
        expect(ws_closed(ws), "socket must close after a fatal error")


def case_ws_protocol_rejections() -> None:
    with stubbed():
        with CLIENT.websocket_connect("/ws/asr") as ws:
            ws.send_bytes(pcm_frame())
            error = ws.receive_json()
        expect(error["code"] == "protocol_error" and error["fatal"] is True, str(error))
        expect(ws_closed(ws), "binary before start must close the socket")
        for overrides, code in (
            ({"sample_rate": 8_000}, "unsupported_sample_rate"),
            ({"format": "float32"}, "protocol_error"),
        ):
            with stubbed():
                with CLIENT.websocket_connect("/ws/asr") as ws:
                    ws.send_json(
                        {
                            "type": "start",
                            "protocol": 1,
                            "config": {"format": "pcm_s16le", "sample_rate": 16_000, "channels": 1, **overrides},
                        }
                    )
                    error = ws.receive_json()
                expect(error["code"] == code, f"{overrides}: {error}")
                expect(ws_closed(ws), f"{overrides}: socket must close")
        with stubbed():
            with CLIENT.websocket_connect("/ws/asr") as ws:
                ws.send_json({"type": "start", "protocol": 2, "config": {}})
                error = ws.receive_json()
            expect(error["code"] == "protocol_error", str(error))


def case_ws_two_answers_seq() -> None:
    stub = Stub()
    with stubbed(stub):
        with CLIENT.websocket_connect("/ws/asr") as ws:
            ws_start(ws)
            for _ in range(2):
                ws.send_bytes(pcm_frame())
            ws.send_json({"type": "finish"})
            first = recv_until(ws, "final")
            for _ in range(3):
                ws.send_bytes(pcm_frame())
            ws.send_json({"type": "finish"})
            second = recv_until(ws, "final")
    expect(first["seq"] == 0 and second["seq"] == 1, f"seqs: {first['seq']}, {second['seq']}")
    expect(first["utterance_end"] is True and second["utterance_end"] is True, "utterance_end missing")
    expect_keys({key: first[key] for key in first if key in FINAL_KEYS},
                FINAL_KEYS, "WS final")
    expect(set(first) == FINAL_KEYS | WS_FINAL_EXTRA_KEYS, f"WS final keys: {sorted(first)}")
    expect(first["transcript_normalized"] == second["transcript_normalized"], "answers differ")


def case_ws_finish_no_audio() -> None:
    with stubbed():
        with CLIENT.websocket_connect("/ws/asr") as ws:
            ws_start(ws)
            ws.send_json({"type": "finish"})
            error = ws.receive_json()
            expect(error["type"] == "error" and error["code"] == "audio_empty", str(error))
            expect(error["fatal"] is False and error["seq"] == 0, str(error))
            for _ in range(2):
                ws.send_bytes(pcm_frame())
            ws.send_json({"type": "finish"})
            final = recv_until(ws, "final")
            expect(final["seq"] == 0, f"seq must not advance after audio_empty: {final['seq']}")


def case_ws_cancel() -> None:
    with stubbed():
        with CLIENT.websocket_connect("/ws/asr") as ws:
            ws_start(ws)
            for _ in range(2):
                ws.send_bytes(pcm_frame())
            ws.send_json({"type": "cancel"})
            cancelled = recv_until(ws, "cancelled")
            expect(cancelled["seq"] == 0, str(cancelled))
            expect(cancelled["audio_ms"] == 200, str(cancelled))
            ws.send_json({"type": "finish"})
            empty = ws.receive_json()
            expect(empty["code"] == "audio_empty" and empty["seq"] == 1, str(empty))
            for _ in range(2):
                ws.send_bytes(pcm_frame())
            ws.send_json({"type": "finish"})
            final = recv_until(ws, "final")
            expect(final["seq"] == 1, f"cancelled answer must not be reused: seq={final['seq']}")


def case_ws_audio_too_long() -> None:
    with stubbed():
        with env(MIRROR_ASR_MAX_MS="1000"):
            with CLIENT.websocket_connect("/ws/asr") as ws:
                ws_start(ws)
                for _ in range(11):  # 1.1 s > the 1 s cap set above
                    ws.send_bytes(pcm_frame())
                error = ws.receive_json()
        expect(error["code"] == "audio_too_long", str(error))
        expect(error["fatal"] is True, "audio_too_long must be fatal")
        expect(ws_closed(ws), "socket must close after audio_too_long")


def case_ws_streaming_commit() -> None:
    stub = Stub(text="听写内容")
    with stubbed(stub):
        with env(MIRROR_ASR_PARTIAL_MS="10000"):  # suppress partials for this case
            with CLIENT.websocket_connect("/ws/asr") as ws:
                ws_start(ws)
                for _ in range(5):
                    ws.send_bytes(pcm_frame())
                for _ in range(5):
                    ws.send_bytes(SILENCE_FRAME)
                ws.send_json({"type": "finish"})
                final = recv_until(ws, "final")
    expect(final["transcript_normalized"] == "听写内容", f"segmentation duplicated text: {final['transcript_normalized']}")
    expect(final["stats"]["segment_count"] == 1, f"segments: {final['stats']}")
    expect(final["audio_ms"] == 1_000, f"audio_ms={final['audio_ms']}")


def case_ws_partials() -> None:
    stub = Stub(text="听写内容")
    with stubbed(stub):
        with env(MIRROR_ASR_PARTIAL_MS="100"):
            with CLIENT.websocket_connect("/ws/asr") as ws:
                ws_start(ws)
                for _ in range(4):
                    ws.send_bytes(pcm_frame())
                partial = recv_until(ws, "partial")
                expect(partial["final"] is False, str(partial))
                expect(partial["seq"] == 0, str(partial))
                expect(partial["text"] and isinstance(partial["text"], str), str(partial))
                expect(isinstance(partial["stable_chars"], int), str(partial))
                expect(0 <= partial["stable_chars"] <= len(partial["text"]), str(partial))
                expect(partial["text"][: partial["stable_chars"]] == "", "first partial has no committed prefix")
                # 500 ms of silence commits the open segment (500 ms silence rule),
                # then new speech produces a partial with a stable committed prefix.
                for _ in range(5):
                    ws.send_bytes(SILENCE_FRAME)
                for _ in range(3):
                    ws.send_bytes(pcm_frame())
                committed = recv_until(ws, "partial")
                expect(committed["stable_chars"] == len("听写内容"), f"committed prefix missing: {committed}")
                expect(
                    committed["text"][: committed["stable_chars"]] == "听写内容",
                    f"committed prefix must not be rewritten: {committed}",
                )
                expect(
                    committed["text"].startswith("听写内容听写内容"),
                    f"partial must be committed + open segment: {committed}",
                )
                ws.send_json({"type": "cancel"})
                cancelled = recv_until(ws, "cancelled")
                expect(cancelled["seq"] == 0, str(cancelled))


def case_ws_ping() -> None:
    with stubbed():
        with CLIENT.websocket_connect("/ws/asr") as ws:
            ws_start(ws)
            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            expect(pong["type"] == "pong", str(pong))


# ---------------------------------------------------------------------------
# Guard cases: no runtime import, no download, no audio artifacts, privacy
# ---------------------------------------------------------------------------
def case_import_guard() -> None:
    code = (
        "import sys, app.asr, app.server; "
        "mods = [name for name in ('numpy', 'av', 'faster_whisper', 'ctranslate2') if name in sys.modules]; "
        "print(','.join(mods) if mods else 'none')"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )
    expect(proc.returncode == 0, f"import failed: {proc.stderr[-800:]}")
    expect(proc.stdout.strip() == "none", f"optional runtime imported at startup: {proc.stdout.strip()}")


def case_no_download() -> None:
    calls: list[str] = []
    original = asr._download_model
    asr._download_model = lambda repo, target: calls.append(repo) or None
    try:
        cfg = asr.load_config()
        expect(cfg.allow_download is False, "download rail must default to off")
        code = asr._install_model(cfg, out=lambda *args, **kwargs: None)
        expect(code == 2, f"--install must refuse without MIRROR_ASR_ALLOW_DOWNLOAD: {code}")
        health()
        with env(MIRROR_ASR_MODEL_DIR=str(EMPTY_MODELS), MIRROR_ASR_MODEL="medium"):
            expect(asr.resolve_model_path() is None, "missing model must stay missing")
            original_probe = asr._runtime_probe
            asr._runtime_probe = lambda: asr.RuntimeProbe(installed=True, version="1.2.1")
            try:
                try:
                    asyncio.run(asr._ensure_model())
                    raise AssertionError("missing model should raise")
                except asr.AsrError as error:
                    expect(error.code == "model_missing", f"unexpected code: {error.code}")
            finally:
                asr._runtime_probe = original_probe
        expect(calls == [], f"download attempted: {calls}")
    finally:
        asr._download_model = original


def case_no_audio_artifacts() -> None:
    stub = Stub()
    with stubbed(stub):
        CLIENT.post("/api/asr/transcribe", content=b"RIFF0000WAVEdata", headers={"Content-Type": "audio/wav"})
    audio_suffixes = {".wav", ".webm", ".ogg", ".pcm", ".raw", ".mp3", ".m4a", ".flac", ".s16le"}
    leftovers = [str(path) for path in TMP.rglob("*") if path.is_file() and path.suffix.lower() in audio_suffixes]
    expect(leftovers == [], f"audio was written to disk: {leftovers}")
    model_files = {path.name for path in (MODELS / "small").rglob("*") if path.is_file()}
    expect(model_files == {"model.bin"}, f"unexpected model dir writes: {model_files}")


def case_privacy_logs() -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setLevel(logging.INFO)
    asr.logger.addHandler(handler)
    phrase = "隐私探针不应出现在日志里"
    stub = Stub(text=phrase)
    try:
        with stubbed(stub):
            CLIENT.post("/api/asr/transcribe", content=b"RIFF0000WAVEdata", headers={"Content-Type": "audio/wav"})
    finally:
        asr.logger.removeHandler(handler)
    logs = stream.getvalue()
    expect(logs, "expected at least one INFO line (counts and request id)")
    expect(phrase not in logs, "transcript text leaked into the logs")
    expect("chars=" in logs or "corrections=" in logs, f"logs lack counts: {logs[:300]}")


# ---------------------------------------------------------------------------
# CLI cases
# ---------------------------------------------------------------------------
def _run_cli(*args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    environment = os.environ.copy()
    environment.update(env_extra or {})
    return subprocess.run(
        [sys.executable, "-m", "app.asr", *args],
        cwd=str(ROOT),
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


def case_cli_check() -> None:
    proc = _run_cli("--check")
    expect(proc.returncode == 0, f"exit={proc.returncode}: {proc.stderr[-500:]}")
    payload = json.loads(proc.stdout)
    expect(payload["ok"] is True, "check must print a health payload")
    expect(payload["status"] in {"runtime_missing", "model_missing", "ready", "loading", "error"},
           payload["status"])
    expect_keys(payload, HEALTH_KEYS, "CLI --check")


def case_cli_install_refused() -> None:
    proc = _run_cli("--install", env_extra={"MIRROR_ASR_ALLOW_DOWNLOAD": "0"})
    expect(proc.returncode == 2, f"exit={proc.returncode}: {proc.stdout}")
    expect("MIRROR_ASR_ALLOW_DOWNLOAD" in proc.stdout, f"missing explanation: {proc.stdout}")


def case_cli_transcribe_without_runtime() -> None:
    proc = _run_cli("--transcribe", "missing.wav")
    expect(proc.returncode == 3, f"exit={proc.returncode}: {proc.stdout}")
    expect("faster-whisper" in proc.stdout or "模型" in proc.stdout, proc.stdout)


# ---------------------------------------------------------------------------
# Optional real-model case (skips cleanly without the runtime/model)
# ---------------------------------------------------------------------------
def _silence_wav(seconds: int = 1) -> bytes:
    import struct

    samples = 16_000 * seconds
    data = struct.pack("<" + "h" * samples, *([0] * samples))
    header = (
        b"RIFF"
        + struct.pack("<I", 36 + len(data))
        + b"WAVEfmt "
        + struct.pack("<IHHIIHH", 16, 1, 1, 16_000, 32_000, 2, 16)
        + b"data"
        + struct.pack("<I", len(data))
    )
    return header + data


def case_real_model() -> None:
    if os.environ.get("MIRROR_ASR_TEST_MODEL") != "1":
        skip("real-model", "set MIRROR_ASR_TEST_MODEL=1 on a machine with the model installed")
        return
    probe = asr._runtime_probe()
    cfg = asr.load_config()
    if not probe.installed or asr.resolve_model_path(cfg) is None:
        skip("real-model", "faster-whisper or the model is not installed on this machine")
        return
    audio_path = os.environ.get("MIRROR_ASR_TEST_AUDIO")
    if audio_path:
        raw = Path(audio_path).read_bytes()
    else:
        raw = _silence_wav(1)
    audio = asr._decode_audio_bytes(raw, cfg)
    result = asyncio.run(asr._transcribe_async(audio.pcm, cfg, cfg.beam_size, cfg.language))
    payload = asr.build_transcript(result.segments, audio.duration_ms, asr._model_info(cfg), cfg)
    expect(audio.duration_ms >= 900, f"decoded duration: {audio.duration_ms}")
    if not audio_path:
        expect(payload["empty"] is True, f"silence produced text: {payload['transcript_normalized']!r}")
    realtime = result.latency_ms / max(1, audio.duration_ms)
    ok(
        "real-model",
        f"{cfg.model_name} {probe.version}, audio_ms={audio.duration_ms}, "
        f"latency_ms={result.latency_ms}, rtf={realtime:.3f}, empty={payload['empty']}",
    )


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
CASES = [
    ("unit/lexicon-offsets", case_lexicon_offsets),
    ("unit/default-terms", case_other_default_terms),
    ("unit/no-silent-rewrite", case_no_silent_rewrite),
    ("unit/idempotent", case_idempotent),
    ("unit/ascii-boundaries", case_ascii_boundaries),
    ("unit/cjk-join", case_cjk_join),
    ("unit/fillers-kept", case_fillers_kept),
    ("unit/hallucination-drop", case_hallucination_drop),
    ("unit/empty-transcript", case_empty_transcript),
    ("unit/lexicon-file", case_lexicon_file),
    ("unit/model-resolution", case_model_resolution),
    ("health/baseline", case_health_baseline),
    ("health/disabled", case_health_disabled),
    ("health/ready-and-missing", case_health_ready_and_missing),
    ("http/unavailable", case_http_unavailable),
    ("http/stub-ok", case_http_stub_ok),
    ("http/content-type", case_http_content_type),
    ("http/empty-and-oversize", case_http_empty_and_oversize),
    ("http/undecodable", case_http_undecodable),
    ("http/audio-too-long", case_http_audio_too_long),
    ("http/loading-and-load-error", case_http_loading_and_load_error),
    ("http/error-mapping", case_error_code_mapping),
    ("ws/ready", case_ws_ready),
    ("ws/missing-runtime", case_ws_missing_runtime),
    ("ws/protocol-rejections", case_ws_protocol_rejections),
    ("ws/two-answers-seq", case_ws_two_answers_seq),
    ("ws/finish-no-audio", case_ws_finish_no_audio),
    ("ws/cancel", case_ws_cancel),
    ("ws/audio-too-long", case_ws_audio_too_long),
    ("ws/streaming-commit", case_ws_streaming_commit),
    ("ws/partials", case_ws_partials),
    ("ws/ping", case_ws_ping),
    ("guard/import", case_import_guard),
    ("guard/no-download", case_no_download),
    ("guard/no-audio-artifacts", case_no_audio_artifacts),
    ("guard/privacy-logs", case_privacy_logs),
    ("cli/check", case_cli_check),
    ("cli/install-refused", case_cli_install_refused),
    ("cli/transcribe-without-runtime", case_cli_transcribe_without_runtime),
    ("optional/real-model", case_real_model),
]


def main() -> int:
    failed = 0
    for name, case in CASES:
        before = len(RESULTS)
        try:
            case()
        except AssertionError as exc:
            fail(name, str(exc) or "assertion failed")
            failed += 1
        except Exception as exc:  # noqa: BLE001 - a crash is a failed case
            fail(name, f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=2)}")
            failed += 1
        else:
            if len(RESULTS) == before:  # the case did not report PASS/SKIP itself
                ok(name)
    total = len(RESULTS)
    print("\n" + "=" * 60)
    print(f"{total - failed}/{total} passed, {failed} failed")
    if failed:
        print(f"kept temp data dir for debugging: {TMP}")
        return 1
    shutil.rmtree(TMP, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
