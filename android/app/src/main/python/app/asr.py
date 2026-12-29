"""Local, private speech recognition for 有谱 YOUPU (faster-whisper).

This module is the only speech-to-text backend in the product. Audio never
leaves the machine and is never written to disk: bytes are decoded in memory,
transcribed on the local CPU, and discarded. There is no cloud ASR fallback and
no model download on any HTTP/WebSocket route.

Surfaces
--------
* ``GET  /api/asr/health``      capability probe; always HTTP 200 (see below).
* ``POST /api/asr/transcribe``  one raw audio body -> one final payload. The
  body is the audio blob itself, not multipart (``python-multipart`` is not a
  dependency). Container formats are sniffed by PyAV; the comfort limit is a
  short answer (documented 60 s), the hard cap is ``MIRROR_ASR_MAX_MS``.
* ``WS   /ws/asr``              streaming protocol version 1. Text frames are
  JSON control messages, binary frames are 16 kHz mono little-endian signed
  16-bit PCM. Every answer produces replaceable ``partial`` messages and
  exactly one ``final``.

Runtime and model
-----------------
``faster_whisper``, ``numpy`` and ``av`` are optional. Nothing in this module
imports them at module scope, so the FastAPI app starts on a machine without
the ASR stack and reports ``runtime_missing`` instead of failing. The default
model is ``small`` on CPU with int8 (~484 MB); a model is loaded only when it
already exists on disk (``local_files_only=True``).

The single download path is the explicit CLI::

    python -m app.asr --check
    python -m app.asr --install          # needs MIRROR_ASR_ALLOW_DOWNLOAD=1
    python -m app.asr --transcribe x.wav --bench

``MIRROR_ASR_ALLOW_DOWNLOAD`` defaults to ``0``; server routes and tests can
never trigger a download. If huggingface.co is unreachable, set ``HF_ENDPOINT``
to a mirror (for example ``https://hf-mirror.com``) before ``--install``.

Configuration (environment)
---------------------------
``MIRROR_ASR`` (auto|on|off), ``MIRROR_ASR_MODEL`` (name or model directory),
``MIRROR_ASR_MODEL_DIR``, ``MIRROR_ASR_DEVICE``, ``MIRROR_ASR_COMPUTE``,
``MIRROR_ASR_THREADS``, ``MIRROR_ASR_LANG``, ``MIRROR_ASR_BEAM``,
``MIRROR_ASR_PARTIAL_BEAM``, ``MIRROR_ASR_PARTIAL_MS``, ``MIRROR_ASR_MAX_MS``,
``MIRROR_ASR_ALLOW_DOWNLOAD``, ``MIRROR_ASR_WARM``, ``MIRROR_ASR_LEXICON`` and
``MIRROR_ASR_DEBUG``. See ``requirements-asr.txt`` for the operator guide.

Transcript contract
-------------------
A payload carries both ``transcript_raw`` (what the model heard, including any
dropped hallucination span) and ``transcript_normalized``. Every difference
between them is listed in ``corrections`` with Unicode code-point offsets into
``transcript_raw``; the normalized string is always rebuilt from raw plus those
corrections, so content is never silently rewritten. Filler words are kept in
both strings and only tagged in ``filler_spans``; pauses stay an audio/VAD
concern and are never inferred from text.

Privacy
-------
Audio is processed in memory only. INFO logs carry counts, durations and request
ids - never transcript text and never audio bytes. ``MIRROR_ASR_DEBUG`` only
raises the log level; it never dumps audio.

The app starts even when the runtime or the model is missing: health turns into
a Chinese explanation, the transcribe route returns a typed 503, and the
interview keeps working with text input (owned by the frontend module).
"""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import math
import os
import re
import time
from array import array
from dataclasses import dataclass, field
from importlib import metadata as importlib_metadata
from importlib import util as importlib_util
from pathlib import Path
from typing import Any, Iterable, Sequence

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from . import local_guard

logger = logging.getLogger("youpu.asr")

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_NAME = "faster-whisper"

# Protocol and transport constants.
PROTOCOL_VERSION = 1
WS_SAMPLE_RATE = 16_000
WS_FRAME_BYTES = 3_200  # 100 ms of 16 kHz mono s16le
WS_MAX_FRAME_BYTES = 32_000  # 1 s
MAX_BODY_BYTES = 25 * 1024 * 1024
ALLOWED_CONTENT_TYPES = {
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/webm",
    "audio/ogg",
    "application/octet-stream",
}

# Streaming segmentation (implementation detail, not client contract).
VAD_RMS_THRESHOLD = 0.012
VAD_COMMIT_SILENCE_MS = 500
VAD_MIN_SPEECH_MS = 250
VAD_FORCE_COMMIT_MS = 25_000
MIN_PARTIAL_MS = 250

# Inference budgets. A 5-minute answer on `small` int8 costs well under this.
QUEUE_WAIT_S = 10.0
INFER_TIMEOUT_S = 180.0

DEFAULT_MODEL = "small"
MODEL_DOWNLOAD_BYTES: dict[str, int] = {
    "tiny": 75_000_000,
    "base": 145_000_000,
    "small": 484_000_000,
    "medium": 1_500_000_000,
    "large-v3": 3_100_000_000,
}
MODEL_REPOS: dict[str, str] = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
}

LATENCY_TARGETS_MS = {"batch_p50": 2_000, "batch_p95": 4_000, "ws_final_p95": 2_000}

# Whisper hallucinates stock phrases on silence/noise; drop one only when the
# segment is both a known phrase and low-confidence.
HALLUCINATION_PATTERNS = (
    "谢谢观看",
    "谢谢收看",
    "感谢观看",
    "请不吝点赞",
    "点赞订阅",
    "订阅转发",
    "字幕由",
    "字幕组",
    "明镜与点点",
    "Amara.org",
)

# Kept: fillers are evidence, never deleted. Longest-first so "就是说" wins over
# "就是". Aligned with app/engine.py FILLER_WORDS but text-only.
FILLER_WORDS = (
    "就是说",
    "怎么说呢",
    "差不多",
    "之类的",
    "那个",
    "这个",
    "然后",
    "就是",
    "其实",
    "可能",
    "应该",
    "反正",
    "嗯",
    "呃",
    "额",
)

# The four reported recognition errors shipped as defaults (D-22). Extra terms
# belong in data/asr_lexicon.json or MIRROR_ASR_LEXICON.
DEFAULT_LEXICON: tuple[dict[str, str], ...] = (
    {"from": "闸", "to": "炸", "rule_id": "lex-zha", "note": "闸号 -> 炸号"},
    {"from": "澄研", "to": "陈言", "rule_id": "lex-chenyan", "note": "人名同音"},
    {"from": "car is", "to": "Cursor", "rule_id": "lex-cursor", "note": "工具名"},
    {"from": "boat", "to": "Bot", "rule_id": "lex-bot", "note": "机器人"},
)

HTTP_STATUS_BY_CODE = {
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
    "protocol_error": 400,
    "unsupported_sample_rate": 400,
    "invalid_frame": 400,
}

RETRYABLE_CODES = {"loading", "busy", "timeout"}

DEFAULT_MESSAGES = {
    "asr_disabled": "本地语音识别已关闭（MIRROR_ASR=off）。",
    "runtime_missing": "本地语音识别不可用：尚未安装语音识别组件。",
    "model_missing": "本地语音识别不可用：尚未安装语音模型。",
    "loading": "本地语音识别正在加载模型，请稍后再试。",
    "busy": "语音识别正忙，请稍后再试。",
    "audio_empty": "没有收到音频数据。",
    "payload_too_large": "音频数据过大，请缩短录音后重试。",
    "audio_too_long": "录音超过单次时长上限。",
    "unsupported_media_type": "不支持的音频格式。",
    "audio_undecodable": "音频无法解码，请重新录制。",
    "timeout": "语音识别超时，请重试。",
    "internal_error": "语音识别内部错误。",
    "protocol_error": "语音识别协议错误。",
    "unsupported_sample_rate": "仅支持 16kHz 单声道音频。",
    "invalid_frame": "音频帧格式不正确。",
}

DEFAULT_HINTS = {
    "asr_disabled": "面试仍可使用文字输入；设置 MIRROR_ASR=auto 可重新启用。",
    "runtime_missing": "运行 pip install -r requirements-asr.txt 后重启。",
    "model_missing": "运行 python -m app.asr --install 下载模型（需先设置 MIRROR_ASR_ALLOW_DOWNLOAD=1）。",
    "loading": "模型正在后台加载，几秒后重试即可。",
    "busy": "上一段音频仍在识别，稍后重试。",
    "audio_empty": "请先说话再结束这一题。",
    "payload_too_large": "单次请求上限 25MB；长回答请使用语音流式接口。",
    "audio_too_long": "请缩短回答，或使用语音流式接口。",
    "unsupported_media_type": "请发送 audio/wav、audio/webm、audio/ogg 或 application/octet-stream。",
    "audio_undecodable": "请确认录音未损坏、未加密，且为 wav/webm/ogg。",
    "timeout": "可以先重试，或改用文字输入。",
    "internal_error": "运行 python -m app.asr --check 排查本地语音识别。",
    "protocol_error": "请检查 /ws/asr 协议版本与消息格式。",
    "unsupported_sample_rate": "请把采样率重采样为 16kHz 单声道。",
    "invalid_frame": "二进制帧必须是偶数长度的 PCM s16le。",
}


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AsrConfig:
    """Effective ASR configuration, read from the environment on every call."""

    mode: str = "auto"
    model: str = DEFAULT_MODEL
    model_dir: Path = field(default_factory=lambda: ROOT / "data" / "models")
    device: str = "cpu"
    compute_type: str = "int8"
    cpu_threads: int = 8
    language: str = "zh"
    beam_size: int = 5
    partial_beam: int = 1
    partial_interval_ms: int = 1_200
    max_audio_ms: int = 300_000
    allow_download: bool = False
    warm: bool = True
    lexicon_path: Path = field(default_factory=lambda: ROOT / "data" / "asr_lexicon.json")
    debug: bool = False
    max_body_bytes: int = MAX_BODY_BYTES

    @property
    def model_name(self) -> str:
        """Human-facing model name; a directory path collapses to its basename."""
        return Path(self.model).name or DEFAULT_MODEL


def _env_str(name: str, default: str) -> str:
    value = os.environ.get(name)
    if value is None:
        return default
    value = value.strip()
    return value or default


def _env_int(name: str, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(str(os.environ.get(name, "")).strip())
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, value))


def _env_bool(name: str, default: bool) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def load_config() -> AsrConfig:
    """Read the ASR configuration from the environment.

    The environment is read on every call (not cached) so a restart-free test or
    an operator toggle behaves predictably. Model caching is keyed by the
    resolved model path, device, compute type and thread count.
    """
    data_dir = Path(os.environ.get("YOUPU_DATA_DIR") or os.environ.get("MIRROR_DATA_DIR", ROOT / "data"))
    mode = _env_str("MIRROR_ASR", "auto").lower()
    if mode not in {"auto", "on", "off"}:
        mode = "auto"
    default_threads = min(8, max(1, (os.cpu_count() or 2) - 2))
    model_dir = Path(os.environ.get("MIRROR_ASR_MODEL_DIR", data_dir / "models"))
    lexicon_path = Path(os.environ.get("MIRROR_ASR_LEXICON", data_dir / "asr_lexicon.json"))
    return AsrConfig(
        mode=mode,
        model=_env_str("MIRROR_ASR_MODEL", DEFAULT_MODEL),
        model_dir=model_dir,
        device=_env_str("MIRROR_ASR_DEVICE", "cpu"),
        compute_type=_env_str("MIRROR_ASR_COMPUTE", "int8"),
        cpu_threads=_env_int("MIRROR_ASR_THREADS", default_threads, 1, 64),
        language=_env_str("MIRROR_ASR_LANG", "zh"),
        beam_size=_env_int("MIRROR_ASR_BEAM", 5, 1, 10),
        partial_beam=_env_int("MIRROR_ASR_PARTIAL_BEAM", 1, 1, 5),
        partial_interval_ms=_env_int("MIRROR_ASR_PARTIAL_MS", 1_200, 100, 10_000),
        max_audio_ms=_env_int("MIRROR_ASR_MAX_MS", 300_000, 1_000, 1_800_000),
        allow_download=_env_bool("MIRROR_ASR_ALLOW_DOWNLOAD", False),
        warm=_env_bool("MIRROR_ASR_WARM", True),
        lexicon_path=lexicon_path,
        debug=_env_bool("MIRROR_ASR_DEBUG", False),
    )


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class AsrError(Exception):
    """Typed, non-fatal-to-the-app ASR failure.

    ``code`` is the machine-readable contract code, ``state`` mirrors the health
    status when the failure is an availability problem, and ``retryable`` tells
    the client whether retrying the same request can help.
    """

    def __init__(
        self,
        code: str,
        message: str | None = None,
        *,
        hint: str | None = None,
        state: str | None = None,
        retryable: bool | None = None,
        http_status: int | None = None,
    ) -> None:
        self.code = code
        self.message = message or DEFAULT_MESSAGES.get(code, "语音识别失败。")
        self.hint = hint if hint is not None else DEFAULT_HINTS.get(code)
        self.state = state or _state_for_code(code)
        self.retryable = (code in RETRYABLE_CODES) if retryable is None else retryable
        self.http_status = http_status or HTTP_STATUS_BY_CODE.get(code, 500)
        super().__init__(self.message)

    def to_dict(self, request_id: str | None = None) -> dict[str, Any]:
        body: dict[str, Any] = {
            "ok": False,
            "code": self.code,
            "status": self.state,
            "message": self.message,
            "hint": self.hint,
            "retryable": self.retryable,
        }
        if request_id:
            body["request_id"] = request_id
        return body


def _state_for_code(code: str) -> str:
    if code == "asr_disabled":
        return "disabled"
    if code in {"runtime_missing", "model_missing", "loading", "ready", "error"}:
        return code
    return code


class AsrUnavailable(AsrError):
    """The service cannot transcribe right now (runtime/model/config)."""


def _error_response(err: AsrError, request_id: str) -> JSONResponse:
    headers = {"X-ASR-Request-Id": request_id}
    if err.code == "loading":
        headers["Retry-After"] = "5"
    elif err.code == "busy":
        headers["Retry-After"] = "1"
    return JSONResponse(err.to_dict(request_id), status_code=err.http_status, headers=headers)


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------
@dataclass
class Segment:
    """One decoded transcript segment, in milliseconds relative to its audio."""

    index: int = 0
    text: str = ""
    start_ms: int = 0
    end_ms: int = 0
    no_speech_prob: float | None = None
    avg_logprob: float | None = None
    dropped: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "no_speech_prob": self.no_speech_prob,
            "avg_logprob": self.avg_logprob,
            "dropped": self.dropped,
        }


@dataclass
class AudioBuffer:
    """Decoded mono 16 kHz audio plus the metadata reported to the client."""

    pcm: Any
    duration_ms: int = 0
    sample_rate: int = WS_SAMPLE_RATE
    channels: int = 1
    format: str = "unknown"

    def to_dict(self, byte_count: int) -> dict[str, Any]:
        return {
            "duration_ms": int(self.duration_ms),
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "format": self.format,
            "bytes": int(byte_count),
        }


@dataclass
class TranscribeResult:
    """Output of one transcription call."""

    segments: list[Segment] = field(default_factory=list)
    language: str | None = None
    language_probability: float | None = None
    speech_ms: int = 0
    latency_ms: int = 0
    queue_ms: int = 0


@dataclass(frozen=True)
class Correction:
    """A visible, offset-bearing difference between raw and normalized text."""

    kind: str
    from_text: str
    to_text: str
    start: int
    end: int
    origin: str = "lexicon"
    rule_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "from": self.from_text,
            "to": self.to_text,
            "start": self.start,
            "end": self.end,
            "source": self.origin,
            "rule_id": self.rule_id,
        }


@dataclass(frozen=True)
class LexiconEntry:
    """One editable correction rule loaded from defaults or the JSON override."""

    source: str
    target: str
    kind: str = "term"
    note: str = ""
    enabled: bool = True
    rule_id: str = ""

    @property
    def ascii_source(self) -> bool:
        return self.source.isascii()


@dataclass(frozen=True)
class RuntimeProbe:
    """Result of checking for the optional ASR Python package (never imports it)."""

    name: str = RUNTIME_NAME
    installed: bool = False
    version: str | None = None


# ---------------------------------------------------------------------------
# Runtime / model probing
# ---------------------------------------------------------------------------
def _runtime_probe() -> RuntimeProbe:
    """Check whether faster-whisper is installed without importing it."""
    # Deterministic backend tests pin the missing-runtime path even on a
    # developer machine where the ASR stack is installed.
    if os.environ.get("MIRROR_ASR_TEST_RUNTIME") == "missing":
        return RuntimeProbe(installed=False, version=None)
    try:
        spec = importlib_util.find_spec("faster_whisper")
    except (ImportError, ValueError):  # pragma: no cover - broken environment
        spec = None
    if spec is None:
        return RuntimeProbe(installed=False, version=None)
    try:
        version = importlib_metadata.version("faster-whisper")
    except importlib_metadata.PackageNotFoundError:
        version = None
    return RuntimeProbe(installed=True, version=version)


def _has_model_files(path: Path) -> bool:
    return (path / "model.bin").is_file()


def resolve_model_path(cfg: AsrConfig | None = None) -> Path | None:
    """Resolve an on-disk model directory; ``None`` means it is not installed.

    Resolution order: ``MIRROR_ASR_MODEL`` as an existing directory, then
    ``<MIRROR_ASR_MODEL_DIR>/<name>``. There is deliberately no implicit
    Hugging Face cache lookup and no network access.
    """
    cfg = cfg or load_config()
    candidate = Path(cfg.model).expanduser()
    if candidate.is_dir():
        return candidate if _has_model_files(candidate) else None
    target = cfg.model_dir / cfg.model
    if target.is_dir() and _has_model_files(target):
        return target
    return None


def _health_state(cfg: AsrConfig, runtime: RuntimeProbe, model_path: Path | None) -> str:
    if cfg.mode == "off":
        return "disabled"
    if not runtime.installed:
        return "runtime_missing"
    if model_path is None:
        return "model_missing"
    if _LOADING and _MODEL is None:
        return "loading"
    if _LOAD_ERROR and _MODEL is None:
        return "error"
    return "ready"


def _health_hint(state: str, cfg: AsrConfig, load_error: str | None) -> str:
    size = MODEL_DOWNLOAD_BYTES.get(cfg.model)
    size_text = f"（约 {round(size / 1_000_000)}MB）" if size else ""
    if state == "disabled":
        return "本地语音识别已关闭（MIRROR_ASR=off）；语音面试需要本地识别。"
    if state == "runtime_missing":
        return "本地语音识别未就绪：尚未安装识别组件。运行 pip install -r requirements-asr.txt 后重启。"
    if state == "model_missing":
        return f"本地语音识别未就绪：尚未安装模型{size_text}，运行 python -m app.asr --install。"
    if state == "loading":
        return "本地语音识别正在加载模型，请稍候…"
    if state == "error":
        return f"本地语音识别加载失败：{load_error or '未知错误'}。可运行 python -m app.asr --check 排查。"
    return f"本地语音识别可用：模型 {cfg.model_name}（{cfg.device}/{cfg.compute_type}）。"


def health_payload(cfg: AsrConfig | None = None) -> dict[str, Any]:
    """Capability probe returned by ``GET /api/asr/health``.

    Never imports the runtime, never loads the model, never touches the network,
    and never raises: the endpoint must stay HTTP 200 so the frontend can show a
    banner instead of treating ASR as an error.
    """
    cfg = cfg or load_config()
    runtime = _runtime_probe()
    model_path = resolve_model_path(cfg)
    state = _health_state(cfg, runtime, model_path)
    # Deterministic UI tests run without the 464MB model; this explicit test
    # hook lets the setup gate behave as if the model were ready. It is never
    # enabled by the launcher or normal server start.
    if os.environ.get("MIRROR_ASR_TEST_READY") == "1":
        state = "ready"
        runtime = RuntimeProbe(installed=True, version=runtime.version)
        model_path = model_path or (cfg.model_dir if hasattr(cfg, "model_dir") else None)
    download_size = MODEL_DOWNLOAD_BYTES.get(cfg.model) if model_path is None else None
    return {
        "ok": True,
        "status": state,
        "state": state,
        "available": state == "ready",
        "warming": state == "loading",
        "runtime": {
            "name": RUNTIME_NAME,
            "installed": runtime.installed,
            "version": runtime.version,
        },
        "model": {
            "name": cfg.model_name,
            "engine": RUNTIME_NAME,
            "path": str(model_path) if model_path is not None else None,
            "present": model_path is not None,
            "download_required": model_path is None,
            "download_size_bytes": download_size,
            "device": cfg.device,
            "compute_type": cfg.compute_type,
        },
        "language": cfg.language,
        "capabilities": {
            "batch_http": True,
            "streaming_ws": True,
            "partials": True,
            "word_timestamps": False,
            "corrections": True,
            "max_audio_ms": cfg.max_audio_ms,
            "partial_interval_ms": cfg.partial_interval_ms,
        },
        "latency_targets_ms": dict(LATENCY_TARGETS_MS),
        "install_command": "python -m app.asr --install",
        "hint": _health_hint(state, cfg, _LOAD_ERROR),
    }


# ---------------------------------------------------------------------------
# Model lifecycle (lazy, single-flight, memory-only)
# ---------------------------------------------------------------------------
_MODEL: Any | None = None
_MODEL_KEY: tuple[str, str, str, int] | None = None
_LOAD_ERROR: str | None = None
_LOADING = False
_MODEL_LOCKS: dict[int, tuple[Any, asyncio.Lock]] = {}
_SEMAPHORES: dict[int, tuple[Any, asyncio.Semaphore]] = {}


def _model_lock() -> asyncio.Lock:
    """One lock per running event loop; avoids cross-loop binding errors."""
    loop = asyncio.get_running_loop()
    entry = _MODEL_LOCKS.get(id(loop))
    if entry is None or entry[0] is not loop:
        lock = asyncio.Lock()
        _MODEL_LOCKS[id(loop)] = (loop, lock)
        return lock
    return entry[1]


def _semaphore() -> asyncio.Semaphore:
    """Serializes inference so partials cannot starve a final answer."""
    loop = asyncio.get_running_loop()
    entry = _SEMAPHORES.get(id(loop))
    if entry is None or entry[0] is not loop:
        sem = asyncio.Semaphore(1)
        _SEMAPHORES[id(loop)] = (loop, sem)
        return sem
    return entry[1]


def _reset_state() -> None:
    """Forget a loaded model and any recorded load error (tests / CLI)."""
    global _MODEL, _MODEL_KEY, _LOAD_ERROR, _LOADING
    _MODEL = None
    _MODEL_KEY = None
    _LOAD_ERROR = None
    _LOADING = False


def _short_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text[:200]


def _construct_model(model_path: Path, cfg: AsrConfig) -> Any:
    """Build a CTranslate2 Whisper model. Imported lazily; always local-only."""
    from faster_whisper import WhisperModel

    return WhisperModel(
        str(model_path),
        device=cfg.device,
        compute_type=cfg.compute_type,
        cpu_threads=cfg.cpu_threads,
        download_root=str(cfg.model_dir),
        local_files_only=True,
    )


def _unavailable_error(state: str, cfg: AsrConfig) -> AsrUnavailable:
    if state == "disabled":
        code = "asr_disabled"
        message = DEFAULT_MESSAGES[code]
        hint = DEFAULT_HINTS[code]
    elif state == "runtime_missing":
        code = "runtime_missing"
        message = DEFAULT_MESSAGES[code]
        hint = DEFAULT_HINTS[code]
    elif state == "model_missing":
        size = MODEL_DOWNLOAD_BYTES.get(cfg.model)
        size_text = f"（约 {round(size / 1_000_000)}MB）" if size else ""
        code = "model_missing"
        message = f"本地语音识别不可用：尚未安装语音模型{size_text}。"
        hint = DEFAULT_HINTS[code]
    else:
        code = "internal_error"
        message = DEFAULT_MESSAGES[code]
        hint = DEFAULT_HINTS[code]
    return AsrUnavailable(code, message, hint=hint, state=state)


def _availability(cfg: AsrConfig) -> str:
    if cfg.mode == "off":
        return "disabled"
    runtime = _runtime_probe()
    if not runtime.installed:
        return "runtime_missing"
    if resolve_model_path(cfg) is None:
        return "model_missing"
    return "ready"


def _ensure_available(cfg: AsrConfig) -> None:
    """Raise a typed error when transcription cannot be attempted."""
    state = _availability(cfg)
    if state != "ready":
        raise _unavailable_error(state, cfg)
    if _LOADING and _MODEL is None:
        raise AsrError(
            "loading",
            DEFAULT_MESSAGES["loading"],
            hint=DEFAULT_HINTS["loading"],
            state="loading",
        )
    if _LOAD_ERROR and _MODEL is None:
        raise AsrError(
            "internal_error",
            f"本地语音识别加载失败：{_LOAD_ERROR}",
            hint=DEFAULT_HINTS["internal_error"],
            state="error",
        )


async def _ensure_model(cfg: AsrConfig | None = None) -> Any:
    """Load the model once per configuration, off the event loop."""
    global _MODEL, _MODEL_KEY, _LOAD_ERROR, _LOADING
    cfg = cfg or load_config()
    _ensure_available(cfg)
    model_path = resolve_model_path(cfg)
    if model_path is None:  # defensive: _ensure_available already checked
        raise _unavailable_error("model_missing", cfg)
    key = (str(model_path), cfg.device, cfg.compute_type, cfg.cpu_threads)
    if _MODEL is not None and _MODEL_KEY == key:
        return _MODEL
    async with _model_lock():
        if _MODEL is not None and _MODEL_KEY == key:
            return _MODEL
        _LOADING = True
        _LOAD_ERROR = None
        try:
            model = await asyncio.to_thread(_construct_model, model_path, cfg)
        except Exception as exc:  # noqa: BLE001 - reported as a typed error
            _LOAD_ERROR = _short_error(exc)
            logger.error("ASR model load failed: %s", _LOAD_ERROR)
            raise AsrError(
                "internal_error",
                "本地语音识别加载失败。",
                hint=DEFAULT_HINTS["internal_error"],
                state="error",
            ) from exc
        finally:
            _LOADING = False
        _MODEL = model
        _MODEL_KEY = key
        logger.info(
            "ASR model loaded (%s, %s/%s, threads=%d)",
            model_path.name,
            cfg.device,
            cfg.compute_type,
            cfg.cpu_threads,
        )
        return model


def warm_in_background(cfg: AsrConfig | None = None) -> asyncio.Task[None] | None:
    """Best-effort warm-up. Returns immediately and never raises.

    No-ops unless the runtime is installed and the model already exists, so a
    regression run or a fresh install can never trigger a download or block the
    startup path.
    """
    try:
        cfg = cfg or load_config()
        if cfg.mode == "off" or not cfg.warm:
            return None
        if not _runtime_probe().installed:
            return None
        if resolve_model_path(cfg) is None:
            return None
        loop = asyncio.get_running_loop()
        return loop.create_task(_warm_task(cfg))
    except RuntimeError:
        # No running loop (CLI/import time): warming is simply skipped.
        return None
    except Exception:  # noqa: BLE001 - startup must never fail because of ASR
        logger.debug("ASR warm-up skipped", exc_info=True)
        return None


async def _warm_task(cfg: AsrConfig) -> None:
    try:
        await _ensure_model(cfg)
    except Exception:  # noqa: BLE001 - already logged by _ensure_model
        return


# ---------------------------------------------------------------------------
# Lexicon and transcript normalization
# ---------------------------------------------------------------------------
_LEXICON_CACHE: dict[str, tuple[int | None, list[LexiconEntry]]] = {}


def _entry_from_default(raw: dict[str, str]) -> LexiconEntry:
    return LexiconEntry(
        source=raw["from"],
        target=raw["to"],
        kind="term",
        note=raw.get("note", ""),
        enabled=True,
        rule_id=raw.get("rule_id") or _derived_rule_id(raw["from"]),
    )


def _derived_rule_id(source: str) -> str:
    return "lex-" + hashlib.sha1(source.lower().encode("utf-8")).hexdigest()[:8]


def _default_entries() -> list[LexiconEntry]:
    return [_entry_from_default(item) for item in DEFAULT_LEXICON]


def _lexicon_key(source: str) -> str:
    return source if not source.isascii() else source.lower()


def _validate_lexicon_entry(raw: Any, index: int) -> LexiconEntry | None:
    if not isinstance(raw, dict):
        logger.warning("ASR lexicon entry %d ignored: not an object", index)
        return None
    source = str(raw.get("from") or "").strip()
    target = str(raw.get("to") or "").strip()
    if not source or not target:
        logger.warning("ASR lexicon entry %d ignored: 'from'/'to' required", index)
        return None
    if len(source) > 40 or len(target) > 80:
        logger.warning("ASR lexicon entry %d ignored: too long", index)
        return None
    kind = str(raw.get("kind") or "term").strip() or "term"
    note = str(raw.get("note") or "")
    enabled = bool(raw.get("enabled", True))
    rule_id = str(raw.get("rule_id") or raw.get("id") or "").strip() or _derived_rule_id(source)
    return LexiconEntry(
        source=source,
        target=target,
        kind=kind,
        note=note,
        enabled=enabled,
        rule_id=rule_id,
    )


def _read_lexicon_file(path: Path) -> list[LexiconEntry]:
    """Read the override file; a malformed file degrades to the defaults."""
    try:
        data = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as exc:
        logger.warning("ASR lexicon file unreadable (%s); using defaults", _short_error(exc))
        return []
    raw_entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(raw_entries, list):
        logger.warning("ASR lexicon file ignored: expected {\"entries\": [...]}")
        return []
    entries: list[LexiconEntry] = []
    for index, raw in enumerate(raw_entries):
        entry = _validate_lexicon_entry(raw, index)
        if entry is not None:
            entries.append(entry)
    return entries


def _merged_entries(defaults: list[LexiconEntry], overrides: list[LexiconEntry]) -> list[LexiconEntry]:
    """Overlay file entries on the defaults; an override replaces a default."""
    merged: dict[str, LexiconEntry] = {}
    for entry in overrides:
        merged[_lexicon_key(entry.source)] = entry
    for entry in defaults:
        merged.setdefault(_lexicon_key(entry.source), entry)
    entries = list(merged.values())
    entries.sort(key=lambda item: (-len(item.source), item.source.lower()))
    return entries


def load_lexicon(cfg: AsrConfig | None = None) -> list[LexiconEntry]:
    """Load defaults plus an optional editable JSON override (mtime cached)."""
    cfg = cfg or load_config()
    path = cfg.lexicon_path
    try:
        mtime: int | None = path.stat().st_mtime_ns
    except OSError:
        mtime = None
    cache_key = str(path)
    cached = _LEXICON_CACHE.get(cache_key)
    if cached is not None and cached[0] == mtime:
        return cached[1]
    defaults = _default_entries()
    overrides = _read_lexicon_file(path) if mtime is not None else []
    entries = _merged_entries(defaults, overrides)
    _LEXICON_CACHE[cache_key] = (mtime, entries)
    return entries


def _is_word_char(char: str) -> bool:
    return bool(char) and char.isascii() and (char.isalnum() or char == "_")


def _match_entry(text: str, index: int, entry: LexiconEntry) -> int | None:
    """Return the exclusive end of a match at ``index``, or ``None``."""
    source = entry.source
    end = index + len(source)
    if end > len(text):
        return None
    chunk = text[index:end]
    if entry.ascii_source:
        if chunk.lower() != source.lower():
            return None
        before = text[index - 1] if index > 0 else ""
        after = text[end] if end < len(text) else ""
        if _is_word_char(before) or _is_word_char(after):
            return None
        return end
    if chunk != source:
        return None
    return end


def _same_text(left: str, right: str, ascii_source: bool) -> bool:
    if left == right:
        return True
    return ascii_source and left.lower() == right.lower()


def apply_lexicon(
    raw: str,
    entries: Iterable[LexiconEntry] | None = None,
    blocked_spans: Sequence[tuple[int, int]] = (),
) -> list[Correction]:
    """Apply the lexicon once, left to right, longest match first.

    Only exact (CJK) or case-insensitive ASCII word-boundary matches are
    rewritten, matches never overlap, and a block that already equals its target
    is skipped - that is what keeps the rewrite conservative and idempotent.
    ``blocked_spans`` are deleted spans (hallucinations) that must not be
    matched again.
    """
    entries = list(entries) if entries is not None else load_lexicon()
    ordered = [
        entry
        for entry in entries
        if entry.enabled and entry.source and entry.target and entry.source != entry.target
    ]
    ordered.sort(key=lambda entry: (-len(entry.source), entry.source.lower()))
    blocked = sorted((start, end) for start, end in blocked_spans if end > start)
    corrections: list[Correction] = []
    blocked_idx = 0
    index = 0
    length = len(raw)
    while index < length:
        while blocked_idx < len(blocked) and index >= blocked[blocked_idx][1]:
            blocked_idx += 1
        if blocked_idx < len(blocked) and blocked[blocked_idx][0] <= index:
            index = blocked[blocked_idx][1]
            continue
        match: tuple[LexiconEntry, int] | None = None
        for entry in ordered:
            end = _match_entry(raw, index, entry)
            if end is not None:
                match = (entry, end)
                break
        if match is None:
            index += 1
            continue
        entry, end = match
        chunk = raw[index:end]
        if not _same_text(chunk, entry.target, entry.ascii_source):
            corrections.append(
                Correction(
                    kind=entry.kind,
                    from_text=chunk,
                    to_text=entry.target,
                    start=index,
                    end=end,
                    origin="lexicon",
                    rule_id=entry.rule_id,
                )
            )
        index = end
    return corrections


def _apply_corrections(raw: str, corrections: Sequence[Correction]) -> str:
    """Rebuild normalized text from raw plus the listed corrections only."""
    pieces: list[str] = []
    cursor = 0
    for correction in sorted(corrections, key=lambda item: (item.start, item.end)):
        if correction.start < cursor or correction.end > len(raw):
            continue
        if raw[correction.start:correction.end] != correction.from_text:
            continue
        pieces.append(raw[cursor:correction.start])
        pieces.append(correction.to_text)
        cursor = correction.end
    pieces.append(raw[cursor:])
    return "".join(pieces)


def find_filler_spans(text: str) -> list[dict[str, Any]]:
    """Tag filler words with offsets; the words stay in both transcripts."""
    ordered = sorted(set(FILLER_WORDS), key=lambda word: (-len(word), word))
    spans: list[dict[str, Any]] = []
    index = 0
    length = len(text)
    while index < length:
        for word in ordered:
            if text.startswith(word, index):
                spans.append({"word": word, "term": word, "start": index, "end": index + len(word)})
                index += len(word)
                break
        else:
            index += 1
    return spans


# ---------------------------------------------------------------------------
# Text assembly
# ---------------------------------------------------------------------------
def _clean_text(text: str) -> str:
    text = (text or "").replace("\u3000", " ")
    return re.sub(r"\s+", " ", text).strip()


def _is_cjk(char: str) -> bool:
    if not char:
        return False
    code = ord(char)
    return (
        0x3000 <= code <= 0x303F
        or 0x3400 <= code <= 0x4DBF
        or 0x4E00 <= code <= 0x9FFF
        or 0xF900 <= code <= 0xFAFF
        or 0xFF00 <= code <= 0xFFEF
    )


def _no_space_between(left: str, right: str) -> bool:
    return _is_cjk(left) and _is_cjk(right)


def _join_segments(segments: Sequence[Segment]) -> tuple[str, list[tuple[int, int]]]:
    """Join segment texts with a CJK-aware rule and return raw+span offsets.

    ``spans[i]`` is ``(start, end)`` of segment ``i`` inside the joined raw text,
    so a dropped segment can be reported as an offset-bearing deletion.
    """
    pieces: list[str] = []
    spans: list[tuple[int, int]] = []
    length = 0
    last_char = ""
    for segment in segments:
        text = _clean_text(segment.text)
        if not text:
            spans.append((length, length))
            continue
        if pieces and not _no_space_between(last_char, text[0]):
            pieces.append(" ")
            length += 1
        start = length
        pieces.append(text)
        length += len(text)
        last_char = text[-1]
        spans.append((start, length))
    return "".join(pieces), spans


def _concat_text(left: str, right: str) -> tuple[str, int]:
    """Join two display strings; return the text and the stable-prefix length."""
    if not left:
        return right, 0
    if not right:
        return left, len(left)
    separator = "" if _no_space_between(left[-1], right[0]) else " "
    return left + separator + right, len(left)


def _mark_hallucinations(segments: Sequence[Segment]) -> None:
    """Flag known Whisper stock phrases only when the segment looks unreliable."""
    for segment in segments:
        if segment.dropped:
            continue
        text = segment.text or ""
        if not any(pattern in text for pattern in HALLUCINATION_PATTERNS):
            continue
        no_speech = segment.no_speech_prob
        logprob = segment.avg_logprob
        low_speech = no_speech is not None and no_speech >= 0.6
        low_confidence = logprob is not None and logprob <= -1.0
        if low_speech or low_confidence:
            segment.dropped = True


def _segment_speech_ms(segments: Sequence[Segment]) -> int:
    return sum(max(0, segment.end_ms - segment.start_ms) for segment in segments if not segment.dropped)


def build_transcript(
    segments: Sequence[Segment],
    audio_ms: int,
    model_info: dict[str, Any] | None = None,
    cfg: AsrConfig | None = None,
) -> dict[str, Any]:
    """Build the shared transcript payload used by HTTP and WebSocket finals."""
    cfg = cfg or load_config()
    _mark_hallucinations(segments)
    raw, spans = _join_segments(segments)
    corrections: list[Correction] = []
    blocked: list[tuple[int, int]] = []
    for index, segment in enumerate(segments):
        start, end = spans[index]
        if segment.dropped and end > start:
            corrections.append(
                Correction(
                    kind="hallucination",
                    from_text=raw[start:end],
                    to_text="",
                    start=start,
                    end=end,
                    origin="filter",
                    rule_id="hallucination-filter",
                )
            )
            blocked.append((start, end))
    corrections.extend(apply_lexicon(raw, load_lexicon(cfg), blocked))
    corrections.sort(key=lambda item: (item.start, item.end))
    normalized = _apply_corrections(raw, corrections)
    fillers = find_filler_spans(normalized)
    chars_raw = len(raw)
    chars_normalized = len(normalized)
    speech_ms = _segment_speech_ms(segments)
    if audio_ms > 0:
        speech_ms = min(speech_ms, audio_ms)
    stats = {
        "chars_raw": chars_raw,
        "chars_normalized": chars_normalized,
        "segment_count": len(segments),
        "speech_ms": speech_ms,
        "filler_count": len(fillers),
        "filler_ratio": round(len(fillers) / max(1, chars_normalized), 4),
        "corrections_applied": len(corrections),
    }
    return {
        "transcript_raw": raw,
        "transcript_normalized": normalized,
        "corrections": [correction.to_dict() for correction in corrections],
        "filler_spans": fillers,
        "segments": [segment.to_dict() for segment in segments],
        "stats": stats,
        "empty": chars_normalized == 0,
        "model": model_info if model_info is not None else _model_info(cfg),
    }


def _model_info(
    cfg: AsrConfig | None = None,
    runtime: RuntimeProbe | None = None,
    language_probability: float | None = None,
) -> dict[str, Any]:
    cfg = cfg or load_config()
    runtime = runtime or _runtime_probe()
    info: dict[str, Any] = {
        "engine": RUNTIME_NAME,
        "name": cfg.model_name,
        "version": runtime.version,
        "device": cfg.device,
        "compute_type": cfg.compute_type,
        "language": cfg.language,
    }
    if language_probability is not None:
        info["language_probability"] = round(float(language_probability), 4)
    return info


# ---------------------------------------------------------------------------
# Audio decode and transcription
# ---------------------------------------------------------------------------
def _sniff_format(data: bytes, content_type: str = "") -> str:
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "wav"
    if data[:4] == b"\x1aE\xdf\xa3":
        return "webm"
    if data[:4] == b"OggS":
        return "ogg"
    normalized = (content_type or "").split(";")[0].strip().lower()
    if normalized in {"audio/wav", "audio/x-wav", "audio/wave"}:
        return "wav"
    if normalized == "audio/webm":
        return "webm"
    if normalized == "audio/ogg":
        return "ogg"
    return "unknown"


def _decode_audio_bytes(data: bytes, cfg: AsrConfig) -> AudioBuffer:
    """Decode an audio container to mono 16 kHz float32 using PyAV (lazy import)."""
    try:
        from faster_whisper import decode_audio
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on the host
        raise _unavailable_error("runtime_missing", cfg) from exc
    try:
        decoded = decode_audio(io.BytesIO(data), sampling_rate=WS_SAMPLE_RATE)
    except Exception as exc:  # noqa: BLE001 - PyAV raises many types
        raise AsrError(
            "audio_undecodable",
            DEFAULT_MESSAGES["audio_undecodable"],
            hint=DEFAULT_HINTS["audio_undecodable"],
        ) from exc
    pcm = np.asarray(decoded, dtype="float32").reshape(-1)
    duration_ms = int(round(pcm.shape[0] * 1000 / WS_SAMPLE_RATE))
    return AudioBuffer(pcm=pcm, duration_ms=duration_ms)


def _pcm_from_bytes(data: bytes) -> Any:
    """Convert s16le PCM bytes to float32 in [-1, 1] (lazy numpy import)."""
    try:
        import numpy as np
    except ImportError as exc:  # pragma: no cover - depends on the host
        raise AsrError("runtime_missing", DEFAULT_MESSAGES["runtime_missing"]) from exc
    samples = np.frombuffer(bytes(data), dtype="<i2")
    return samples.astype("float32") / 32768.0


def _initial_prompt(cfg: AsrConfig) -> str:
    targets = sorted({entry.target for entry in load_lexicon(cfg) if entry.enabled and entry.target})
    if not targets:
        return ""
    prompt = "以下是中文技术面试回答，可能出现这些专有名词：" + "、".join(targets[:20])
    return prompt[:200]


def _hotwords(cfg: AsrConfig) -> str:
    targets = sorted({entry.target for entry in load_lexicon(cfg) if entry.enabled and entry.target})
    return " ".join(targets[:20])[:200]


def _transcribe_pcm(
    model: Any,
    pcm: Any,
    cfg: AsrConfig,
    beam_size: int,
    language: str | None = None,
) -> TranscribeResult:
    """Run one synchronous transcription with the frozen option set.

    Called in a worker thread; never raises for silence (silence is data).
    """
    started = time.perf_counter()
    prompt = _initial_prompt(cfg) or None
    hotwords = _hotwords(cfg) or None
    iterator, info = model.transcribe(
        pcm,
        language=language or cfg.language,
        beam_size=beam_size,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 300},
        condition_on_previous_text=False,
        temperature=0.0,
        without_timestamps=True,
        initial_prompt=prompt,
        hotwords=hotwords,
    )
    segments: list[Segment] = []
    for index, item in enumerate(iterator):
        start_ms = int(round(float(getattr(item, "start", 0.0) or 0.0) * 1000))
        end_ms = int(round(float(getattr(item, "end", 0.0) or 0.0) * 1000))
        no_speech = getattr(item, "no_speech_prob", None)
        logprob = getattr(item, "avg_logprob", None)
        segments.append(
            Segment(
                index=index,
                text=_clean_text(getattr(item, "text", "") or ""),
                start_ms=start_ms,
                end_ms=max(start_ms, end_ms),
                no_speech_prob=None if no_speech is None else float(no_speech),
                avg_logprob=None if logprob is None else float(logprob),
            )
        )
    _mark_hallucinations(segments)
    speech_ms = _segment_speech_ms(segments)
    return TranscribeResult(
        segments=segments,
        language=getattr(info, "language", None),
        language_probability=getattr(info, "language_probability", None),
        speech_ms=speech_ms,
        latency_ms=int((time.perf_counter() - started) * 1000),
    )


async def _transcribe_async(
    pcm: Any,
    cfg: AsrConfig | None = None,
    beam_size: int | None = None,
    language: str | None = None,
) -> TranscribeResult:
    """Load (once), queue and run a transcription without blocking the loop."""
    cfg = cfg or load_config()
    beam = cfg.beam_size if beam_size is None else beam_size
    model = await _ensure_model(cfg)
    sem = _semaphore()
    queued_at = time.perf_counter()
    try:
        await asyncio.wait_for(sem.acquire(), timeout=QUEUE_WAIT_S)
    except asyncio.TimeoutError as exc:
        raise AsrError(
            "busy",
            DEFAULT_MESSAGES["busy"],
            hint=DEFAULT_HINTS["busy"],
            retryable=True,
        ) from exc
    queue_ms = int((time.perf_counter() - queued_at) * 1000)
    try:
        result = await asyncio.wait_for(
            asyncio.to_thread(_transcribe_pcm, model, pcm, cfg, beam, language),
            timeout=INFER_TIMEOUT_S,
        )
    except asyncio.TimeoutError as exc:
        raise AsrError(
            "timeout",
            DEFAULT_MESSAGES["timeout"],
            hint=DEFAULT_HINTS["timeout"],
            retryable=True,
        ) from exc
    finally:
        sem.release()
    result.queue_ms = queue_ms
    return result


# ---------------------------------------------------------------------------
# HTTP routes
# ---------------------------------------------------------------------------
router = APIRouter(tags=["asr"])


def _request_id(header_value: str | None) -> str:
    if header_value:
        cleaned = re.sub(r"[^A-Za-z0-9._-]", "", header_value.strip())[:64]
        if cleaned:
            return cleaned
    return "asr_" + os.urandom(4).hex()


def _content_type(header_value: str | None) -> str:
    return (header_value or "application/octet-stream").split(";")[0].strip().lower()


def _clean_language(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip().lower()
    if re.fullmatch(r"[a-z]{2,3}", text):
        return text
    return None


def _http_error(err: AsrError, request_id: str) -> JSONResponse:
    return _error_response(err, request_id)


async def _transcribe_http(request: Request) -> JSONResponse:
    cfg = load_config()
    request_id = _request_id(request.headers.get("x-request-id"))
    started = time.perf_counter()
    try:
        _ensure_available(cfg)
        content_type = _content_type(request.headers.get("content-type"))
        if content_type not in ALLOWED_CONTENT_TYPES:
            raise AsrError(
                "unsupported_media_type",
                DEFAULT_MESSAGES["unsupported_media_type"],
                hint=DEFAULT_HINTS["unsupported_media_type"],
            )
        declared_length = request.headers.get("content-length")
        if declared_length:
            try:
                if int(declared_length) > cfg.max_body_bytes:
                    raise AsrError(
                        "payload_too_large",
                        DEFAULT_MESSAGES["payload_too_large"],
                        hint=DEFAULT_HINTS["payload_too_large"],
                    )
            except ValueError:
                pass  # a malformed header is validated against the real body below
        body = await request.body()
        if len(body) > cfg.max_body_bytes:
            raise AsrError(
                "payload_too_large",
                DEFAULT_MESSAGES["payload_too_large"],
                hint=DEFAULT_HINTS["payload_too_large"],
            )
        if not body:
            raise AsrError(
                "audio_empty",
                DEFAULT_MESSAGES["audio_empty"],
                hint=DEFAULT_HINTS["audio_empty"],
            )
        language = _clean_language(request.query_params.get("language")) or cfg.language
        audio = await asyncio.to_thread(_decode_audio_bytes, body, cfg)
        audio.format = _sniff_format(body, content_type)
        if audio.duration_ms > cfg.max_audio_ms:
            raise AsrError(
                "audio_too_long",
                DEFAULT_MESSAGES["audio_too_long"],
                hint=DEFAULT_HINTS["audio_too_long"],
            )
        result = await _transcribe_async(audio.pcm, cfg, cfg.beam_size, language)
        payload = build_transcript(
            result.segments,
            audio.duration_ms,
            _model_info(cfg, language_probability=result.language_probability),
            cfg,
        )
        latency_ms = int((time.perf_counter() - started) * 1000)
        response = {
            "ok": True,
            "code": "ok",
            "request_id": request_id,
            "audio": audio.to_dict(len(body)),
            "audio_ms": int(audio.duration_ms),
            **payload,
            "queue_ms": result.queue_ms,
            "latency_ms": latency_ms,
        }
        logger.info(
            "ASR http ok (request_id=%s, audio_ms=%d, chars=%d, corrections=%d, latency_ms=%d)",
            request_id,
            audio.duration_ms,
            payload["stats"]["chars_normalized"],
            len(payload["corrections"]),
            latency_ms,
        )
        return JSONResponse(
            response,
            headers={
                "X-ASR-Request-Id": request_id,
                "X-ASR-Latency-Ms": str(latency_ms),
                "Cache-Control": "no-store",
            },
        )
    except AsrError as err:
        logger.info(
            "ASR http error (request_id=%s, code=%s, elapsed_ms=%d)",
            request_id,
            err.code,
            int((time.perf_counter() - started) * 1000),
        )
        return _http_error(err, request_id)
    except Exception:  # noqa: BLE001 - every failure must stay typed
        logger.exception("ASR transcribe failed (request_id=%s)", request_id)
        err = AsrError(
            "internal_error",
            DEFAULT_MESSAGES["internal_error"],
            hint=DEFAULT_HINTS["internal_error"],
        )
        return _http_error(err, request_id)


@router.get("/api/asr/health")
async def asr_health() -> dict[str, Any]:
    """Capability probe; always HTTP 200 so a banner can render."""
    return health_payload()


@router.post("/api/asr/transcribe")
async def asr_transcribe(request: Request) -> JSONResponse:
    """Transcribe one raw audio body (no multipart) into the final payload."""
    return await _transcribe_http(request)


# ---------------------------------------------------------------------------
# WebSocket protocol (/ws/asr, protocol 1)
# ---------------------------------------------------------------------------
@dataclass
class _StreamSession:
    """Per-socket state; one socket stays open across answers."""

    cfg: AsrConfig
    request_id: str
    language: str
    partials: bool = True
    started: bool = False
    seq: int = 0
    segments: list[Segment] = field(default_factory=list)
    audio_bytes_total: int = 0
    processed_bytes: int = 0
    bytes_since_reset: int = 0
    segment_pcm: bytearray = field(default_factory=bytearray)
    segment_start_ms: int = 0
    frame_carry: bytearray = field(default_factory=bytearray)
    open_speech_ms: int = 0
    open_silence_ms: int = 0
    speaking: bool = False
    last_partial_ms: int = 0
    last_partial_text: str = ""
    committed_text: str = ""
    last_queue_ms: int = 0
    language_probability: float | None = None
    peak_abs: int = 0
    generation: int = 0

    @property
    def audio_ms(self) -> int:
        return self.audio_bytes_total // 32

    def reset_answer(self) -> None:
        self.segments = []
        self.audio_bytes_total = 0
        self.processed_bytes = 0
        self.bytes_since_reset = 0
        self.segment_pcm = bytearray()
        self.segment_start_ms = 0
        self.frame_carry = bytearray()
        self.open_speech_ms = 0
        self.open_silence_ms = 0
        self.speaking = False
        self.last_partial_ms = 0
        self.last_partial_text = ""
        self.committed_text = ""
        self.last_queue_ms = 0
        self.language_probability = None
        self.peak_abs = 0


def _ws_close_code(err: AsrError) -> int:
    if err.code == "audio_too_long":
        return 1009
    if err.code in {"protocol_error", "unsupported_sample_rate", "invalid_frame"}:
        return 1008
    if err.code in {"asr_disabled", "runtime_missing", "model_missing", "loading"}:
        return 1013
    return 1011


async def _ws_send(websocket: WebSocket, payload: dict[str, Any]) -> bool:
    try:
        await websocket.send_json(payload)
        return True
    except Exception:  # noqa: BLE001 - the client may already be gone
        return False


async def _ws_fail(
    websocket: WebSocket,
    err: AsrError,
    *,
    seq: int | None = None,
    fatal: bool = True,
    close_code: int | None = None,
) -> None:
    await _ws_send(
        websocket,
        {
            "type": "error",
            "code": err.code,
            "message": err.message,
            "hint": err.hint,
            "fatal": fatal,
            "seq": seq,
        },
    )
    if fatal:
        try:
            await websocket.close(code=close_code or _ws_close_code(err))
        except Exception:  # noqa: BLE001
            pass


def _frame_rms(frame: bytes) -> float:
    """RMS of one PCM frame, subsampled on long frames to keep the loop cheap."""
    usable = len(frame) - (len(frame) % 2)
    if usable <= 0:
        return 0.0
    samples = array("h")
    samples.frombytes(frame[:usable])
    if not samples:
        return 0.0
    step = 4 if len(samples) > 800 else 1
    total = 0
    count = 0
    for value in samples[::step]:
        total += value * value
        count += 1
    if not count:
        return 0.0
    return math.sqrt(total / count) / 32768.0


async def _commit_segment(session: _StreamSession) -> bool:
    """Decode the open audio chunk once with the final beam and keep its text."""
    data = bytes(session.segment_pcm)
    if not data:
        return False
    offset_ms = session.segment_start_ms
    session.segment_pcm = bytearray()
    session.open_speech_ms = 0
    session.open_silence_ms = 0
    session.speaking = False
    cfg = session.cfg
    generation = session.generation
    try:
        result = await _transcribe_async(_pcm_from_bytes(data), cfg, cfg.beam_size, session.language)
    except AsrError as exc:
        # A failed decode is skipped; a failed runtime/model load is surfaceable.
        if exc.code in {"asr_disabled", "runtime_missing", "model_missing", "internal_error"}:
            raise
        logger.warning("ASR segment skipped (audio_ms=%d, code=%s)", len(data) // 32, exc.code)
        return False
    except Exception:  # noqa: BLE001 - one bad segment must not end the answer
        logger.warning("ASR segment skipped (audio_ms=%d)", len(data) // 32)
        return False
    if generation != session.generation:
        return False  # the answer was cancelled while this decode was in flight
    if result.language_probability is not None:
        session.language_probability = result.language_probability
    session.last_queue_ms = result.queue_ms
    for index, segment in enumerate(result.segments):
        segment.index = len(session.segments) + index
        segment.start_ms += offset_ms
        segment.end_ms = max(segment.start_ms, segment.end_ms + offset_ms)
    _mark_hallucinations(result.segments)
    session.segments.extend(result.segments)
    new_text, _ = _join_segments([segment for segment in result.segments if not segment.dropped])
    if new_text:
        session.committed_text, _ = _concat_text(session.committed_text, new_text)
    return True


async def _analyze_frame(session: _StreamSession, frame: bytes, allow_commit: bool = True) -> None:
    """Energy VAD on one frame; commit the open segment after a real pause."""
    if not frame:
        return
    duration_ms = max(1, len(frame) // 32)
    if not session.segment_pcm:
        session.segment_start_ms = session.processed_bytes // 32
    session.segment_pcm.extend(frame)
    session.processed_bytes += len(frame)
    rms = _frame_rms(frame)
    if rms >= VAD_RMS_THRESHOLD:
        session.open_speech_ms += duration_ms
        session.open_silence_ms = 0
        session.speaking = True
    else:
        session.open_silence_ms += duration_ms
    if not allow_commit:
        return
    long_pause = (
        session.speaking
        and session.open_silence_ms >= VAD_COMMIT_SILENCE_MS
        and session.open_speech_ms >= VAD_MIN_SPEECH_MS
    )
    forced = len(session.segment_pcm) // 32 >= VAD_FORCE_COMMIT_MS
    if long_pause or forced:
        await _commit_segment(session)


async def _maybe_partial(websocket: WebSocket, session: _StreamSession) -> None:
    """Refresh the replaceable caption of the open segment (never queued)."""
    if not session.partials or not session.segment_pcm:
        return
    cfg = session.cfg
    pending_ms = len(session.segment_pcm) // 32
    if pending_ms < MIN_PARTIAL_MS:
        return
    audio_ms = session.audio_ms
    if audio_ms - session.last_partial_ms < cfg.partial_interval_ms:
        return
    sem = _semaphore()
    locked = getattr(sem, "locked", None)
    if callable(locked) and locked():
        return
    session.last_partial_ms = audio_ms
    generation = session.generation
    try:
        result = await _transcribe_async(
            _pcm_from_bytes(bytes(session.segment_pcm)),
            cfg,
            cfg.partial_beam,
            session.language,
        )
    except Exception:  # noqa: BLE001 - a stale caption must never break the answer
        logger.debug("ASR partial skipped (audio_ms=%d)", audio_ms)
        return
    if generation != session.generation:
        return  # the answer was cancelled while this partial was in flight
    open_text, _ = _join_segments([segment for segment in result.segments if not segment.dropped])
    if not open_text:
        return
    text, stable_chars = _concat_text(session.committed_text, open_text)
    if text == session.last_partial_text:
        return
    session.last_partial_text = text
    await _ws_send(
        websocket,
        {
            "type": "partial",
            "seq": session.seq,
            "text": text,
            "stable_chars": stable_chars,
            "audio_ms": audio_ms,
            "final": False,
        },
    )


async def _ws_audio(websocket: WebSocket, session: _StreamSession, data: bytes) -> None:
    if not session.started:
        raise AsrError("protocol_error", "请先发送 start 消息。", hint=DEFAULT_HINTS["protocol_error"])
    if len(data) % 2:
        raise AsrError("invalid_frame", "音频帧必须是偶数长度的 PCM s16le。")
    if len(data) > WS_MAX_FRAME_BYTES:
        raise AsrError(
            "protocol_error",
            f"单帧最多 {WS_MAX_FRAME_BYTES} 字节（1 秒音频）。",
            hint=DEFAULT_HINTS["protocol_error"],
        )
    if not data:
        return
    # Diagnostic only: peak PCM amplitude, never audio content. A zero/near-zero
    # peak explains an empty transcript caused by a muted/wrong microphone.
    if len(data) >= 2:
        try:
            samples = array("h")
            samples.frombytes(data[: (len(data) // 2) * 2])
            if samples:
                session.peak_abs = max(session.peak_abs, max(samples), -min(samples))
        except (ValueError, OverflowError):
            pass
    cfg = session.cfg
    projected = session.audio_bytes_total + len(data)
    if projected // 32 > cfg.max_audio_ms:
        raise AsrError(
            "audio_too_long",
            DEFAULT_MESSAGES["audio_too_long"],
            hint=DEFAULT_HINTS["audio_too_long"],
        )
    session.audio_bytes_total = projected
    session.bytes_since_reset += len(data)
    session.frame_carry.extend(data)
    while len(session.frame_carry) >= WS_FRAME_BYTES:
        frame = bytes(session.frame_carry[:WS_FRAME_BYTES])
        del session.frame_carry[:WS_FRAME_BYTES]
        await _analyze_frame(session, frame)
    await _maybe_partial(websocket, session)


async def _ws_finish(websocket: WebSocket, session: _StreamSession) -> None:
    if not session.started:
        raise AsrError("protocol_error", "请先发送 start 消息。", hint=DEFAULT_HINTS["protocol_error"])
    if session.bytes_since_reset == 0 and not session.segment_pcm:
        err = AsrError(
            "audio_empty",
            DEFAULT_MESSAGES["audio_empty"],
            hint=DEFAULT_HINTS["audio_empty"],
        )
        await _ws_fail(websocket, err, seq=session.seq, fatal=False)
        return
    started_at = time.perf_counter()
    if session.frame_carry:
        tail = bytes(session.frame_carry)
        session.frame_carry = bytearray()
        await _analyze_frame(session, tail, allow_commit=False)
    if session.segment_pcm:
        await _commit_segment(session)
    audio_ms = session.audio_ms
    cfg = session.cfg
    payload = build_transcript(
        session.segments,
        audio_ms,
        _model_info(cfg, language_probability=session.language_probability),
        cfg,
    )
    latency_ms = int((time.perf_counter() - started_at) * 1000)
    final = {
        "type": "final",
        "seq": session.seq,
        "utterance_end": True,
        "ok": True,
        "code": "ok",
        "request_id": session.request_id,
        "audio": {
            "duration_ms": audio_ms,
            "sample_rate": WS_SAMPLE_RATE,
            "channels": 1,
            "format": "pcm_s16le",
            "bytes": session.audio_bytes_total,
        },
        "audio_ms": audio_ms,
        **payload,
        "queue_ms": session.last_queue_ms,
        "latency_ms": latency_ms,
    }
    await _ws_send(websocket, final)
    logger.info(
        "ASR ws final (seq=%d, audio_ms=%d, chars=%d, corrections=%d, latency_ms=%d, peak=%d)",
        session.seq,
        audio_ms,
        payload["stats"]["chars_normalized"],
        len(payload["corrections"]),
        latency_ms,
        session.peak_abs,
    )
    session.seq += 1
    session.reset_answer()


async def _ws_cancel(websocket: WebSocket, session: _StreamSession) -> None:
    if not session.started:
        raise AsrError("protocol_error", "请先发送 start 消息。", hint=DEFAULT_HINTS["protocol_error"])
    cancelled_seq = session.seq
    audio_ms = session.audio_ms
    session.generation += 1
    session.seq += 1
    session.reset_answer()
    await _ws_send(websocket, {"type": "cancelled", "seq": cancelled_seq, "audio_ms": audio_ms})


async def _ws_start(websocket: WebSocket, session: _StreamSession, message: dict[str, Any]) -> None:
    cfg = session.cfg
    if session.started:
        raise AsrError("protocol_error", "会话已开始，请先 finish 或 cancel。", hint=DEFAULT_HINTS["protocol_error"])
    protocol = message.get("protocol", PROTOCOL_VERSION)
    if protocol != PROTOCOL_VERSION:
        raise AsrError("protocol_error", "仅支持协议版本 1。", hint=DEFAULT_HINTS["protocol_error"])
    config = message.get("config") or {}
    if not isinstance(config, dict):
        config = {}
    audio_format = str(config.get("format") or "pcm_s16le").lower()
    if audio_format != "pcm_s16le":
        raise AsrError(
            "protocol_error",
            "仅支持 pcm_s16le 音频。",
            hint=DEFAULT_HINTS["protocol_error"],
        )
    try:
        sample_rate = int(config.get("sample_rate") or WS_SAMPLE_RATE)
    except (TypeError, ValueError):
        sample_rate = 0
    if sample_rate != WS_SAMPLE_RATE:
        raise AsrError(
            "unsupported_sample_rate",
            DEFAULT_MESSAGES["unsupported_sample_rate"],
            hint=DEFAULT_HINTS["unsupported_sample_rate"],
        )
    try:
        channels = int(config.get("channels") or 1)
    except (TypeError, ValueError):
        channels = 0
    if channels != 1:
        raise AsrError("protocol_error", "仅支持单声道音频。", hint=DEFAULT_HINTS["protocol_error"])
    requested_id = message.get("request_id")
    if isinstance(requested_id, str) and requested_id.strip():
        session.request_id = _request_id(requested_id)
    session.language = _clean_language(config.get("language")) or cfg.language
    session.partials = bool(config.get("partials", True))
    _ensure_available(cfg)
    session.started = True
    await _ws_send(
        websocket,
        {
            "type": "ready",
            "protocol": PROTOCOL_VERSION,
            "request_id": session.request_id,
            "seq": session.seq,
            "audio": {
                "format": "pcm_s16le",
                "sample_rate": WS_SAMPLE_RATE,
                "channels": 1,
                "max_frame_bytes": WS_MAX_FRAME_BYTES,
                "max_audio_ms": cfg.max_audio_ms,
            },
            "capabilities": {
                "partials": session.partials,
                "partial_interval_ms": cfg.partial_interval_ms,
                "word_timestamps": False,
                "corrections": True,
            },
            "model": _model_info(cfg),
        },
    )


@router.websocket("/ws/asr")
async def asr_websocket(websocket: WebSocket) -> None:
    """Streaming speech recognition (protocol 1): control JSON + binary PCM."""
    client_host = websocket.client.host if websocket.client else None
    if not local_guard.allowed_ws_headers(websocket.headers.get("host"), websocket.headers.get("origin"), client_host):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    cfg = load_config()
    session = _StreamSession(cfg=cfg, request_id="asr_" + os.urandom(4).hex(), language=cfg.language)
    try:
        while True:
            message = await websocket.receive()
            message_type = message.get("type")
            if message_type == "websocket.disconnect":
                logger.info(
                    "ASR ws disconnect requested (code=%s, reason=%s, seq=%d)",
                    message.get("code"),
                    str(message.get("reason") or "")[:120],
                    session.seq,
                )
                break
            binary = message.get("bytes")
            if binary is not None:
                await _ws_audio(websocket, session, binary)
                continue
            text = message.get("text")
            if text is None:
                continue
            try:
                payload = json.loads(text)
            except json.JSONDecodeError as exc:
                raise AsrError(
                    "protocol_error",
                    "控制消息必须是 JSON。",
                    hint=DEFAULT_HINTS["protocol_error"],
                ) from exc
            if not isinstance(payload, dict):
                raise AsrError(
                    "protocol_error",
                    "控制消息必须是 JSON 对象。",
                    hint=DEFAULT_HINTS["protocol_error"],
                )
            kind = str(payload.get("type") or "")
            if kind == "start":
                await _ws_start(websocket, session, payload)
            elif kind == "finish":
                await _ws_finish(websocket, session)
            elif kind == "cancel":
                await _ws_cancel(websocket, session)
            elif kind == "ping":
                await _ws_send(websocket, {"type": "pong"})
            else:
                await _ws_send(
                    websocket,
                    {
                        "type": "error",
                        "code": "protocol_error",
                        "message": f"未知控制消息：{kind or '(empty)'}",
                        "hint": DEFAULT_HINTS["protocol_error"],
                        "fatal": False,
                        "seq": session.seq if session.started else None,
                    },
                )
    except WebSocketDisconnect:
        logger.info("ASR ws disconnected (seq=%d)", session.seq)
    except AsrError as err:
        logger.info("ASR ws error (code=%s)", err.code)
        await _ws_fail(websocket, err, seq=session.seq if session.started else None, fatal=True)
    except Exception:  # noqa: BLE001 - typed error back to the client
        logger.exception("ASR ws failed")
        await _ws_fail(
            websocket,
            AsrError(
                "internal_error",
                DEFAULT_MESSAGES["internal_error"],
                hint=DEFAULT_HINTS["internal_error"],
            ),
            seq=session.seq if session.started else None,
            fatal=True,
            close_code=1011,
        )
    logger.info("ASR ws closed (seq=%d, started=%s)", session.seq, session.started)


# ---------------------------------------------------------------------------
# CLI: the only model download path
# ---------------------------------------------------------------------------
def _model_repo(model: str) -> str:
    if model in MODEL_REPOS:
        return MODEL_REPOS[model]
    if "/" in model:
        return model
    return f"Systran/faster-whisper-{model}"


def _download_model(repo: str, target: Path) -> str | None:
    """Download a CTranslate2 Whisper repository into ``target``.

    This is the only function in the module that touches the network and it is
    reachable only from ``python -m app.asr --install`` with the safety rail on.
    """
    from huggingface_hub import HfApi, snapshot_download

    revision: str | None = None
    try:
        info = HfApi().model_info(repo)
        revision = getattr(info, "sha", None)
    except Exception:  # noqa: BLE001 - the revision is informational only
        revision = None
    snapshot_download(repo_id=repo, local_dir=str(target))
    return revision


def _install_model(cfg: AsrConfig, out: Any = print) -> int:
    if not cfg.allow_download:
        out("下载被安全开关阻止。请先设置环境变量 MIRROR_ASR_ALLOW_DOWNLOAD=1，再运行本命令。")
        out("（该开关保证服务器与自动化测试永远不会自动下载模型。）")
        return 2
    runtime = _runtime_probe()
    if not runtime.installed:
        out(f"未安装 {RUNTIME_NAME}。请先运行：python -m pip install -r requirements-asr.txt")
        return 2
    existing = resolve_model_path(cfg)
    if existing is not None:
        out(f"模型已存在：{existing}")
        return 0
    target = cfg.model_dir / cfg.model
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        out(f"无法创建模型目录 {target}：{_short_error(exc)}")
        return 3
    repo = _model_repo(cfg.model)
    endpoint = os.environ.get("HF_ENDPOINT")
    if endpoint:
        out(f"使用 HF 镜像：{endpoint}")
    out(f"正在下载 {repo} → {target}")
    try:
        revision = _download_model(repo, target)
    except Exception as exc:  # noqa: BLE001 - CLI reports the failure
        out(f"下载失败：{_short_error(exc)}")
        out("请检查网络；如果无法访问 huggingface.co，可设置 HF_ENDPOINT 指向可用镜像后重试。")
        return 3
    if not _has_model_files(target):
        out("下载结束但未找到 model.bin；该仓库可能不是 CTranslate2 格式。")
        return 3
    total = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    out(f"完成：revision={revision or 'unknown'}，共 {total} 字节（{total / 1024 / 1024:.0f} MB）")
    out(f"模型目录：{target}")
    return 0


def _transcribe_file(path: str, cfg: AsrConfig, language: str | None, bench: bool, out: Any = print) -> int:
    runtime = _runtime_probe()
    if not runtime.installed:
        out(f"未安装 {RUNTIME_NAME}。请先运行：python -m pip install -r requirements-asr.txt")
        return 3
    model_path = resolve_model_path(cfg)
    if model_path is None:
        out("尚未安装语音模型。请先设置 MIRROR_ASR_ALLOW_DOWNLOAD=1 并运行：python -m app.asr --install")
        return 3
    try:
        from faster_whisper import decode_audio

        pcm = decode_audio(path, sampling_rate=WS_SAMPLE_RATE)
    except Exception as exc:  # noqa: BLE001 - CLI reports the failure
        out(f"音频解码失败：{_short_error(exc)}")
        return 3
    audio_ms = int(round(len(pcm) * 1000 / WS_SAMPLE_RATE))
    try:
        model = _construct_model(model_path, cfg)
        result = _transcribe_pcm(model, pcm, cfg, cfg.beam_size, language or cfg.language)
    except Exception as exc:  # noqa: BLE001 - CLI reports the failure
        out(f"识别失败：{_short_error(exc)}")
        return 3
    payload = build_transcript(
        result.segments,
        audio_ms,
        _model_info(cfg, runtime, result.language_probability),
        cfg,
    )
    out(f"model: {RUNTIME_NAME} {cfg.model_name} ({runtime.version or '?'}) {cfg.device}/{cfg.compute_type}")
    out(f"audio: {audio_ms} ms")
    out(f"transcript_raw: {payload['transcript_raw']}")
    out(f"transcript_normalized: {payload['transcript_normalized']}")
    out(f"corrections: {len(payload['corrections'])}")
    for correction in payload["corrections"]:
        out(
            f"  - {correction['kind']}: {correction['from']} -> {correction['to']} "
            f"@{correction['start']}:{correction['end']}"
        )
    out(f"fillers: {payload['stats']['filler_count']} (kept in the transcript)")
    out(f"empty: {payload['empty']}")
    if bench and audio_ms > 0:
        out(f"latency: {result.latency_ms} ms, realtime factor: {result.latency_ms / audio_ms:.3f}")
    return 0


def _cli(argv: Sequence[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        prog="python -m app.asr",
        description="Local faster-whisper backend for 有谱 YOUPU (no cloud ASR).",
    )
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check", action="store_true", help="print the /api/asr/health payload")
    group.add_argument("--install", action="store_true", help="download the model (requires MIRROR_ASR_ALLOW_DOWNLOAD=1)")
    group.add_argument("--transcribe", metavar="PATH", help="transcribe one local audio file")
    parser.add_argument("--language", default=None, help="override the transcription language (default: config)")
    parser.add_argument("--bench", action="store_true", help="also print latency and realtime factor")
    args = parser.parse_args(None if argv is None else list(argv))

    cfg = load_config()
    if args.check:
        payload = health_payload(cfg)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        if cfg.mode == "on" and not payload["available"]:
            print("MIRROR_ASR=on：本地语音识别不可用，视为配置错误。", file=sys.stderr)
            return 1
        return 0
    if args.install:
        return _install_model(cfg)
    return _transcribe_file(args.transcribe, cfg, args.language, args.bench)


if __name__ == "__main__":
    raise SystemExit(_cli())
