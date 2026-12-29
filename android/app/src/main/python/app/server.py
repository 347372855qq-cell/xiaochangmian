"""有谱 YOUPU — local FastAPI server.

Run from the project root:
    python -m uvicorn app.server:app --host 127.0.0.1 --port 8765
"""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import platform
import random
import re
import secrets
import sqlite3
import subprocess
import sys
import time
import traceback
import uuid
import zipfile
from logging.handlers import RotatingFileHandler

import httpx
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import asr, db, tts, share_image, deepseek_asr, scoring, opening
from . import dpapi
from . import local_guard
from .engine import Engine, FIXED_OPENING, GREETING, clear_plan_cache, prewarm_plan
from .llm import LLM, LLMError, shared_ssl_context
from .version import APP_VERSION

ROOT = Path(__file__).resolve().parent.parent
# PyInstaller puts bundled web assets in _MEIPASS while data stays in the
# user's LOCALAPPDATA directory (set by the packaged launcher).
if getattr(sys, "frozen", False):
    WEB_DIR = Path(getattr(sys, "_MEIPASS", ROOT)) / "web"
else:
    WEB_DIR = ROOT / "web"
DATA_DIR = Path(os.environ.get("MIRROR_DATA_DIR", ROOT / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
OPENING_PATH = DATA_DIR / "opening_variants.json"
SETTINGS_PATH = DATA_DIR / "settings.json"
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("youpu")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    _fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    _fh = RotatingFileHandler(LOG_DIR / "server.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
    _fh.setFormatter(_fmt)
    _sh = logging.StreamHandler()
    _sh.setFormatter(_fmt)
    logger.addHandler(_fh)
    logger.addHandler(_sh)
logger.propagate = False  # avoid duplicated lines when the supervisor also configures root
for _name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
    _lg = logging.getLogger(_name)
    if _lg.handlers:
        _lg.handlers[0].setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))

DEFAULT_SETTINGS: dict[str, Any] = {
    "llm": {
        "provider": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "api_key": "",
    },
    "tts": {"voice": tts.DEFAULT_VOICE},
    "calibration": {"upload": False},
    "refine_answers": True,
    "feedback_upload": {"enabled": False, "interval_days": 7, "last_upload_at": 0},
    "opening_variation": True,
    "telemetry": {"enabled": False, "decided": False},
    "privacy_choice_version": 4,
}

PROVIDER_PRESETS = {
    "deepseek": {
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "label": "DeepSeek（V4.1 Flash）",
    },
    "openai": {"base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini", "label": "OpenAI"},
    "custom": {"base_url": "", "model": "", "label": "自定义（OpenAI 兼容）"},
}
PROVIDER_MODELS = {
    "deepseek": ["deepseek-flash", "deepseek-v4-pro"],
    "openai": ["gpt-4o-mini", "gpt-4.1-mini"],
    "custom": [],
}
MODEL_SUGGESTIONS = ["deepseek-flash", "deepseek-v4-pro", "gpt-4o-mini", "gpt-4.1-mini"]
PROFILE_PATH = DATA_DIR / "profile.json"

# Per-process browser capability token. It is only delivered to the local page
# as an HttpOnly SameSite cookie; foreign pages cannot read or replay it.
APP_TOKEN = secrets.token_urlsafe(32)
TOKEN_COOKIE = "xcm_local_token"
TOKEN_COOKIE_MAX_AGE = 7 * 86400


def _token_cookie_name(request: Request) -> str:
    port = request.url.port
    return f"{TOKEN_COOKIE}_{port}" if port else TOKEN_COOKIE


try:
    local_guard.backup_before_startup(DATA_DIR, db.DB_PATH)
except Exception as exc:  # noqa: BLE001 - backup must never block startup
    logger.warning("backup: startup snapshot skipped: %s", type(exc).__name__)

app = FastAPI(title="小场面", version=APP_VERSION)


@app.middleware("http")
async def _local_api_guard(request: Request, call_next):
    host = request.headers.get("host")
    origin = request.headers.get("origin")
    path = request.url.path
    if not local_guard.allowed_host(host):
        logger.warning("local_guard: rejected %s %s (invalid host)", request.method, path)
        return JSONResponse({"ok": False, "message": "invalid host"}, status_code=403)
    if not local_guard.allowed_origin(origin):
        logger.warning("local_guard: rejected %s %s (origin not allowed)", request.method, path)
        return JSONResponse({"ok": False, "message": "origin not allowed"}, status_code=403)
    cookie_name = _token_cookie_name(request)
    # Browser same-origin POSTs carry Origin. Require the per-process cookie
    # for them; direct local tooling without Origin remains usable for tests.
    if origin and path.startswith("/api/") and path not in ("/api/health", "/api/bootstrap"):
        token = request.cookies.get(cookie_name) or request.cookies.get(TOKEN_COOKIE)
        if token != APP_TOKEN:
            logger.warning("local_guard: rejected %s %s (local token missing; cookie=%s)", request.method, path, cookie_name)
            return JSONResponse({"ok": False, "message": "local token missing"}, status_code=403)
    response = await call_next(request)
    if path in ("/", "/index.html", "/api/bootstrap", "/api/health") or path.endswith(".html"):
        response.set_cookie(
            cookie_name,
            APP_TOKEN,
            max_age=TOKEN_COOKIE_MAX_AGE,
            httponly=True,
            samesite="strict",
            path="/",
        )
    return response


db.init()
DATA_DIR.mkdir(exist_ok=True)

KEY_ENC_VERSION = 1
KEY_ENC_METHOD = "dpapi"


def _encrypt_api_key(key: str) -> dict[str, Any]:
    return {
        "v": KEY_ENC_VERSION,
        "method": KEY_ENC_METHOD,
        "data": dpapi.protect_text(key),
    }


def _settings_for_disk(settings: dict[str, Any]) -> dict[str, Any]:
    """Return a copy safe to write: never a plaintext api_key."""
    out = json.loads(json.dumps(settings))
    llm = out.get("llm")
    if not isinstance(llm, dict):
        llm = {}
        out["llm"] = llm
    key = llm.pop("api_key", "")
    llm.pop("_key_decrypt_failed", None)
    if isinstance(key, str) and key.strip():
        llm["api_key_enc"] = _encrypt_api_key(key.strip())
    return out


def _write_json_atomic(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _sanitize_settings_file(path: Path) -> bool:
    """Encrypt a legacy plaintext key in one settings file, if present."""
    if not path.exists():
        return False
    try:
        raw = json.loads(path.read_text("utf-8"))
    except Exception:  # noqa: BLE001
        return False
    llm = raw.get("llm") if isinstance(raw, dict) else None
    if not isinstance(llm, dict):
        return False
    key = llm.get("api_key")
    if not isinstance(key, str) or not key.strip():
        return False
    _write_json_atomic(path, _settings_for_disk(raw))
    return True


def migrate_settings() -> None:
    """Migrate legacy plaintext keys, including settings.json.bak.

    Encryption failure leaves the original file untouched; the app can still
    read the legacy key, but it will retry migration on the next start.
    """
    backup = SETTINGS_PATH.with_name(SETTINGS_PATH.name + ".bak")
    for path in (SETTINGS_PATH, backup):
        try:
            if _sanitize_settings_file(path):
                logger.info("settings: migrated plaintext API key in %s", path.name)
        except Exception as exc:  # noqa: BLE001
            logger.error("settings: DPAPI migration failed for %s: %s", path.name, type(exc).__name__)
    migrate_privacy_choices()


def migrate_privacy_choices() -> None:
    """One-time migration: old defaults had calibration/feedback uploads on.

    Users never explicitly opted in to those old defaults. Disable both once,
    then let them decide in Settings. The marker prevents re-disabling a later
    explicit opt-in.
    """
    if not SETTINGS_PATH.exists():
        return
    try:
        data = json.loads(SETTINGS_PATH.read_text("utf-8"))
        if int(data.get("privacy_choice_version") or 0) >= 4:
            return
        # v4: the initial onboarding asked for consent. If the user already
        # decided, the unified checkbox should reflect that; otherwise keep
        # everything off until they answer the consent prompt.
        decided = bool((data.get("telemetry") or {}).get("decided"))
        data["privacy_choice_version"] = 4
        data.setdefault("calibration", {})["upload"] = decided
        data.setdefault("feedback_upload", {})["enabled"] = decided
        data.setdefault("telemetry", {})["enabled"] = decided
        if not decided:
            data.setdefault("telemetry", {})["decided"] = False
        if SETTINGS_PATH.exists():
            _write_json_atomic(SETTINGS_PATH.with_name(SETTINGS_PATH.name + ".bak"), _settings_for_disk(data))
        _write_json_atomic(SETTINGS_PATH, _settings_for_disk(data))
        logger.info("settings: migrated legacy upload defaults to opt-in")
    except Exception as exc:  # noqa: BLE001
        logger.warning("settings: privacy migration skipped: %s", type(exc).__name__)


def load_settings() -> dict[str, Any]:
    if SETTINGS_PATH.exists():
        try:
            data = json.loads(SETTINGS_PATH.read_text("utf-8"))
            merged = json.loads(json.dumps(DEFAULT_SETTINGS))
            for section, values in (data or {}).items():
                if isinstance(values, dict) and section in merged:
                    merged[section].update(values)
                elif section in merged:
                    merged[section] = values
            if merged["llm"].get("provider") not in PROVIDER_PRESETS:
                merged["llm"]["provider"] = "deepseek"
            if not merged["llm"].get("model") or merged["llm"].get("model") == "deepseek-chat":
                merged["llm"]["model"] = "deepseek-flash"
            enc = merged["llm"].get("api_key_enc")
            if isinstance(enc, dict) and enc.get("v") == KEY_ENC_VERSION and enc.get("method") == KEY_ENC_METHOD:
                try:
                    merged["llm"]["api_key"] = dpapi.unprotect_text(str(enc.get("data") or ""))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("settings: DPAPI decrypt failed: %s", type(exc).__name__)
                    merged["llm"]["api_key"] = ""
                    merged["llm"]["_key_decrypt_failed"] = True
            else:
                merged["llm"]["api_key"] = str(merged["llm"].get("api_key") or "")
            return merged
        except Exception:  # noqa: BLE001
            pass
    return json.loads(json.dumps(DEFAULT_SETTINGS))


migrate_settings()


def key_error(key: str) -> str | None:
    """Return a human error if the pasted API key is obviously invalid."""
    if not key:
        return None
    if not key.isascii():
        return "API Key 里有中文或全角字符，请重新复制粘贴"
    if any(c.isspace() for c in key):
        return "API Key 里有空格或换行，请重新复制粘贴"
    if len(key) < 16:
        return "API Key 太短，请确认复制完整"
    return None


def save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    current = load_settings()
    llm = payload.get("llm") or {}
    key_provided = "api_key" in llm and isinstance(llm.get("api_key"), str)
    for key in ("provider", "base_url", "model", "api_key"):
        if key in llm and isinstance(llm[key], str):
            current["llm"][key] = llm[key].strip()
    if key_provided:
        key = str(llm.get("api_key") or "").strip()
        current["llm"]["api_key"] = key
        if not key:
            current["llm"].pop("api_key_enc", None)
    tts_cfg = payload.get("tts") or {}
    if tts_cfg.get("voice") in tts.VOICES:
        current["tts"]["voice"] = tts_cfg["voice"]
    cal_cfg = payload.get("calibration") or {}
    if "upload" in cal_cfg:
        current.setdefault("calibration", {})["upload"] = bool(cal_cfg["upload"])
    if "refine_answers" in payload:
        current["refine_answers"] = bool(payload["refine_answers"])
    if "opening_variation" in payload:
        current["opening_variation"] = bool(payload["opening_variation"])
    tel = payload.get("telemetry")
    if isinstance(tel, dict):
        cur_tel = current.setdefault("telemetry", {})
        if "enabled" in tel: cur_tel["enabled"] = bool(tel["enabled"])
        if "decided" in tel: cur_tel["decided"] = bool(tel["decided"])
    fu = payload.get("feedback_upload")
    if isinstance(fu, dict):
        cur_fu = current.setdefault("feedback_upload", {})
        if "enabled" in fu: cur_fu["enabled"] = bool(fu["enabled"])
        if "interval_days" in fu: cur_fu["interval_days"] = 3 if int(fu["interval_days"]) == 3 else 7
    # Keep a previous copy, but encrypt any legacy plaintext before writing it.
    try:
        if SETTINGS_PATH.exists():
            old = json.loads(SETTINGS_PATH.read_text("utf-8"))
            _write_json_atomic(SETTINGS_PATH.with_name(SETTINGS_PATH.name + ".bak"), _settings_for_disk(old))
    except Exception as exc:  # noqa: BLE001
        logger.warning("settings: skipped backup after read failure: %s", type(exc).__name__)
    _write_json_atomic(SETTINGS_PATH, _settings_for_disk(current))
    return current


def _seed_test_key_once() -> None:
    """Import a package-bundled beta key once, then store it DPAPI-encrypted."""
    try:
        current = load_settings()
        if str((current.get("llm") or {}).get("api_key") or "").strip():
            return
        candidates = [DATA_DIR / "api_key_seed.txt", ROOT / "api_key_seed.txt"]
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            candidates = [exe_dir / "api_key_seed.txt", exe_dir / "_internal" / "api_key_seed.txt"] + candidates
        seed = next((p for p in candidates if p.is_file()), None)
        if seed is None:
            return
        key = next((ln.strip() for ln in seed.read_text("utf-8", errors="ignore").splitlines() if ln.strip()), "")
        if not key:
            return
        save_settings({"llm": {"api_key": key}})
        logger.info("settings: imported bundled test key")
        try:
            seed.unlink()
        except OSError:
            pass
    except Exception as exc:  # noqa: BLE001 - seed must never break startup
        logger.warning("settings: bundled key import failed: %s", type(exc).__name__)


def public_settings() -> dict[str, Any]:
    s = load_settings()
    key = s["llm"].get("api_key") or ""
    return {
        "llm": {
            "provider": s["llm"].get("provider", "deepseek"),
            "base_url": s["llm"].get("base_url", ""),
            "model": s["llm"].get("model", ""),
            "has_key": bool(key),
            "key_hint": (key[:4] + "…" + key[-4:]) if len(key) > 8 else "",
            "key_decrypt_failed": bool(s["llm"].get("_key_decrypt_failed")),
        },
        "tts": {"voice": s["tts"].get("voice", tts.DEFAULT_VOICE)},
        "providers": PROVIDER_PRESETS,
        "provider_models": PROVIDER_MODELS,
        "model_suggestions": MODEL_SUGGESTIONS,
        "voices": {k: v["label"] for k, v in tts.VOICES.items()},
        "calibration": {"upload": bool((s.get("calibration") or {}).get("upload", False))},
        "refine_answers": bool(s.get("refine_answers", True)),
        "opening_variation": bool(s.get("opening_variation", True)),
        "telemetry": {
            "enabled": bool((s.get("telemetry") or {}).get("enabled", False)),
            "decided": bool((s.get("telemetry") or {}).get("decided", False)),
        },
        "feedback_upload": {
            "enabled": bool((s.get("feedback_upload") or {}).get("enabled", False)),
            "interval_days": int((s.get("feedback_upload") or {}).get("interval_days", 7)),
            "last_upload_at": float((s.get("feedback_upload") or {}).get("last_upload_at", 0)),
        },
    }


def build_llm() -> LLM | None:
    s = load_settings()["llm"]
    if not s.get("api_key"):
        return None
    base = s.get("base_url") or "https://api.deepseek.com/v1"
    return LLM(base, s["api_key"], s.get("model") or "deepseek-flash")


def load_profile() -> dict[str, Any]:
    if PROFILE_PATH.exists():
        try:
            return json.loads(PROFILE_PATH.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            pass
        # corrupt main file -> fall back to the last good backup
        bak = PROFILE_PATH.with_name(PROFILE_PATH.name + ".bak")
        if bak.exists():
            try:
                data = json.loads(bak.read_text("utf-8"))
                PROFILE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
                logger.warning("profile.json was corrupt; restored from backup")
                return data
            except Exception:  # noqa: BLE001
                pass
    # no profile at all -> recover from the latest usable session (never invent data)
    try:
        with db.connect() as c:
            row = c.execute(
                "SELECT role, background, jd, params, voice FROM sessions "
                "WHERE length(role)>0 AND length(background)>0 AND length(jd)>0 "
                "ORDER BY id DESC LIMIT 1"
            ).fetchone()
        if row:
            data = {
                "role": row["role"],
                "background": row["background"],
                "jd": row["jd"],
                "params": json.loads(row["params"]) if row["params"] else {},
            }
            PROFILE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
            logger.warning("profile.json missing; recovered from latest session")
            return data
    except Exception:  # noqa: BLE001
        pass
    return {}


def save_profile(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = ("role", "background", "jd", "city", "salary", "years", "params", "end_silence_ms", "onboarding_completed", "onboarding_skipped", "calibration_context")
    data = {k: payload[k] for k in allowed if k in payload}
    try:
        if PROFILE_PATH.exists():
            PROFILE_PATH.with_name(PROFILE_PATH.name + ".bak").write_text(
                PROFILE_PATH.read_text("utf-8"), "utf-8"
            )
    except Exception:  # noqa: BLE001
        pass
    PROFILE_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    return data


@app.post("/api/telemetry/event")
async def post_telemetry_event(payload: dict[str, Any]) -> dict[str, Any]:
    cfg = load_settings().get("telemetry") or {}
    if not cfg.get("enabled"):
        return {"ok": False, "reason": "consent_off"}
    name = str(payload.get("name") or "")
    props = payload.get("props") if isinstance(payload.get("props"), dict) else {}
    ok = db.add_telemetry_event(name, props)
    return {"ok": bool(ok)}


@app.get("/api/telemetry/pending")
async def telemetry_pending() -> dict[str, Any]:
    cfg = load_settings().get("telemetry") or {}
    if not cfg.get("enabled"):
        return {"ok": False, "reason": "consent_off", "events": []}
    return {"ok": True, "events": db.pending_telemetry_events(50)}


@app.post("/api/telemetry/ack")
async def telemetry_ack(payload: dict[str, Any]) -> dict[str, Any]:
    ids = payload.get("ids") or []
    if not isinstance(ids, list):
        return JSONResponse({"ok": False, "message": "ids required"}, status_code=400)
    return {"ok": True, "marked": db.mark_telemetry_uploaded(ids)}


@app.get("/api/telemetry/local-summary")
async def telemetry_local_summary() -> dict[str, Any]:
    return {"ok": True, "events": db.telemetry_counts()}


def _redact_diagnostics(text: str) -> str:
    text = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[REDACTED_KEY]", text)
    text = re.sub(r"(?i)(api[_-]?key|authorization|bearer)[=: ]+[^\s,]+", r"\1=[REDACTED]", text)
    return text


@app.post("/api/diagnostics/export")
async def export_diagnostics() -> Response:
    """Build a local-only diagnostic bundle with no interview content or secrets."""
    import datetime
    stats = {}
    latest = None
    try:
        c = sqlite3.connect(str(db.DB_PATH))
        c.row_factory = sqlite3.Row
        for table in ("sessions", "turns", "events", "questions", "feedback_entries", "telemetry_events"):
            try:
                stats[table] = int(c.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            except Exception:
                stats[table] = None
        row = c.execute("SELECT id, created_at, end_reason, length(coalesce(report,'')) AS report_chars FROM sessions ORDER BY id DESC LIMIT 1").fetchone()
        if row:
            latest = {"id": row["id"], "created_at": row["created_at"], "end_reason": row["end_reason"], "report_chars": row["report_chars"]}
        c.close()
    except Exception as exc:
        stats["error"] = type(exc).__name__
    settings = load_settings()
    llm = settings.get("llm") or {}
    bundle_id = uuid.uuid4().hex[:8]
    payload = {
        "app_version": app.version,
        "bundle_id": bundle_id,
        "generated_at": datetime.datetime.now().isoformat(timespec="milliseconds"),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "data_dir": str(DATA_DIR),
        "db_counts": stats,
        "latest_session": latest,
        "settings": {
            "provider": llm.get("provider"),
            "base_url": llm.get("base_url"),
            "has_key": bool(llm.get("api_key")),
            "telemetry": bool((settings.get("telemetry") or {}).get("enabled")),
            "calibration_upload": bool((settings.get("calibration") or {}).get("upload")),
            "feedback_upload": bool((settings.get("feedback_upload") or {}).get("enabled")),
        },
        "telemetry_counts": db.telemetry_counts(),
    }
    log_path = LOG_DIR / "server.log"
    logs = ""
    if log_path.exists():
        logs = _redact_diagnostics("\n".join(log_path.read_text("utf-8", errors="replace").splitlines()[-300:]))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("diagnostics.json", json.dumps(payload, ensure_ascii=False, indent=2))
        z.writestr("server.log.tail.txt", logs)
        z.writestr("README.txt", "小场面诊断包\n不含录音/逐字稿/回答内容/API Key。\nserver.log.tail.txt 可能包含设备名、岗位和错误码。\n")
    safe_version = re.sub(r"[^0-9A-Za-z._-]", "", str(app.version))
    name = "xiaochangmian-diagnostics-" + safe_version + "-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3] + "-" + bundle_id + ".zip"
    return Response(content=buf.getvalue(), media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Diagnostics-Bundle-Id": bundle_id})


@app.post("/api/feedback/survey")
async def submit_survey(payload: dict[str, Any]) -> dict[str, Any]:
    audio = str(payload.get("audio") or "").strip()[:20]
    report = str(payload.get("report") or "").strip()[:20]
    again = str(payload.get("again") or "").strip()[:20]
    if not audio or not report or not again:
        return JSONResponse({"ok": False, "message": "请完成三项评分"}, status_code=400)
    note = str(payload.get("note") or "").strip()[:1000]
    record = {"audio": audio, "report": report, "again": again, "note": note, "session_id": payload.get("session_id")}
    db.add_feedback_entry("survey", json.dumps(record, ensure_ascii=False), "ended", app.version)
    if (load_settings().get("telemetry") or {}).get("enabled"):
        db.add_telemetry_event("feedback_submitted", {"audio": audio, "report": report, "again": again, "has_note": bool(note)})
    return {"ok": True}


@app.get("/api/health")
async def health() -> dict[str, Any]:
    s = load_settings()
    return {
        "ok": True,
        "version": APP_VERSION,
        "llm_configured": bool(s["llm"].get("api_key")),
        "provider": s["llm"].get("provider"),
        "voice": s["tts"].get("voice"),
        "bank_size": db.bank_count(),
    }


@app.post("/api/system/open-mic-settings")
async def open_mic_settings() -> dict[str, Any]:
    """Open Windows microphone privacy settings from a user click."""
    if os.name != "nt":
        return {"ok": False, "message": "only supported on Windows"}
    try:
        subprocess.Popen(["cmd", "/c", "start", "", "ms-settings:privacy-microphone"])
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001 - user still gets manual steps
        return {"ok": False, "message": type(exc).__name__}


@app.get("/api/settings")
async def get_settings() -> dict[str, Any]:
    return public_settings()


@app.post("/api/settings")
async def post_settings(payload: dict[str, Any]) -> dict[str, Any]:
    llm = payload.get("llm") or {}
    if isinstance(llm.get("api_key"), str):
        err = key_error(llm["api_key"].strip())
        if err:
            return JSONResponse({"ok": False, "message": err}, status_code=400)
    try:
        save_settings(payload)
    except dpapi.DPAPIError:
        logger.exception("settings: cannot encrypt API key")
        return JSONResponse(
            {"ok": False, "message": "无法用 Windows DPAPI 加密 Key；设置未保存，请检查系统账户后重试"},
            status_code=500,
        )
    clear_plan_cache()
    return public_settings()


@app.post("/api/settings/test")
async def test_llm(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    saved = load_settings()["llm"]
    data = (payload or {}).get("llm") or {}
    base = (data.get("base_url") or saved.get("base_url") or "").strip()
    model = (data.get("model") or saved.get("model") or "").strip()
    key = (data.get("api_key") or saved.get("api_key") or "").strip()
    provider = (data.get("provider") or saved.get("provider") or "").strip()
    err = key_error(key)
    if err:
        return {"ok": False, "message": err, "models": [], "model_used": model, "provider": provider}
    if not key:
        return {"ok": False, "message": "请先填写 API Key", "models": [], "model_used": model, "provider": provider}
    llm = LLM(base or "https://api.deepseek.com/v1", key, model or "deepseek-flash")
    # Discover actual models before the chat test. This is best-effort: custom
    # endpoints may not implement /models, and that must not be reported as an
    # invalid key. The frontend keeps provider-scoped presets as fallback.
    models: list[str] = []
    models_error = ""
    try:
        models = await llm.list_models()
    except LLMError as exc:
        models_error = str(exc)
    except Exception as exc:  # noqa: BLE001
        models_error = f"模型列表获取失败：{exc}"
    if not model and models:
        model = models[0]
    if not model:
        model = "deepseek-flash"
    llm.model = model
    try:
        t0 = time.time()
        await llm.chat("你是一个测试助手。", "只回复两个字：成功", max_tokens=10)
        return {
            "ok": True,
            "message": f"连接成功（{(time.time() - t0) * 1000:.0f}ms）",
            "models": models,
            "model_used": model,
            "models_error": models_error or None,
            "provider": provider,
            "base_url": base,
        }
    except LLMError as exc:
        logger.warning("LLM test failed: %s", exc)
        return {
            "ok": False,
            "message": str(exc),
            "models": models,
            "model_used": model,
            "models_error": models_error or None,
            "provider": provider,
            "base_url": base,
        }
    except Exception as exc:  # noqa: BLE001
        logger.exception("LLM test error")
        return {
            "ok": False,
            "message": f"测试失败：{exc}",
            "models": models,
            "model_used": model,
            "models_error": models_error or None,
            "provider": provider,
            "base_url": base,
        }


@app.post("/api/client-log")
async def client_log(payload: dict[str, Any]) -> dict[str, Any]:
    logger.error("client: %s | context=%s", payload.get("message"), payload.get("context"))
    return {"ok": True}


@app.get("/api/bootstrap")
async def bootstrap() -> dict[str, Any]:
    """One round-trip bootstrap: settings + saved profile.

    The UI uses this to distinguish "no saved data" from "server temporarily
    unreachable" instead of silently rendering an empty form.
    """
    return {
        "version": APP_VERSION,
        "settings": public_settings(),
        "profile": load_profile(),
        "bank_size": db.bank_count(),
    }


@app.get("/api/profile")
async def get_profile() -> dict[str, Any]:
    return {"profile": load_profile()}


@app.post("/api/profile")
async def post_profile(payload: dict[str, Any]) -> dict[str, Any]:
    return {"ok": True, "profile": save_profile(payload)}


async def warm_fixed_audio(voice: str, harshness: int = 3) -> None:
    """Pre-synthesize the fixed greeting/opening for one harshness style."""
    h = max(1, min(5, int(harshness)))
    rate = 1.0 + (h - 3) * 0.045
    pitch = (3 - h) * 2.0
    try:
        await tts.pregen([GREETING, FIXED_OPENING], voice, rate, pitch)
    except Exception:  # noqa: BLE001 - best effort
        pass


@app.on_event("startup")
async def _warm_fixed_on_startup() -> None:
    _seed_test_key_once()
    try:
        voice = load_settings()["tts"].get("voice") or tts.DEFAULT_VOICE
        profile = load_profile()
        harshness = int((profile.get("params") or {}).get("harshness") or 3)
    except Exception:  # noqa: BLE001
        voice = tts.DEFAULT_VOICE
        harshness = 3
    asyncio.create_task(warm_fixed_audio(voice, harshness))


@app.on_event("startup")
async def _warm_asr_on_startup() -> None:
    """Warm the local ASR model only if it is already installed (never downloads)."""
    try:
        asr.warm_in_background()
    except Exception:  # noqa: BLE001 - ASR must never delay or break startup
        pass


@app.post("/api/prewarm")
async def prewarm(payload: dict[str, Any]) -> dict[str, Any]:
    """Warm the question-plan cache while the user is still editing the form.

    This is best effort: errors never surface to the UI. When the plan is ready,
    "开始面试" skips the slow LLM planning call.
    """
    role = str(payload.get("role") or "").strip()
    background = str(payload.get("background") or "").strip()
    jd = str(payload.get("jd") or "").strip()
    if not role or len(background) < 10 or len(jd) < 10:
        return {"ok": False}
    llm = build_llm()
    if not llm or not llm.enabled:
        return {"ok": False}
    try:
        ok = await asyncio.wait_for(prewarm_plan(role, background, jd, llm), timeout=20)
    except Exception:  # noqa: BLE001
        ok = False
    try:
        voice = payload.get("voice") or load_settings()["tts"].get("voice") or tts.DEFAULT_VOICE
        harshness = int(payload.get("harshness") or 3)
        asyncio.create_task(warm_fixed_audio(voice, harshness))
    except Exception:  # noqa: BLE001
        pass
    return {"ok": ok}


@app.get("/api/bank")
async def get_bank(role: str | None = None, limit: int = 200) -> dict[str, Any]:
    items = db.list_questions(role, limit)
    return {"count": db.bank_count(role), "total": db.bank_count(), "items": items}


@app.delete("/api/bank/{qid}")
async def delete_bank(qid: int) -> dict[str, Any]:
    db.delete_question(qid)
    return {"ok": True, "total": db.bank_count()}


CALIBRATION_SYSTEM = """你是一位面试题库编辑。根据目标岗位、JD 和候选人背景，生成一道用于“题库校准”的面试题。
要求：口语化、具体、可回答，不超过 35 个汉字；只考察岗位/JD/背景中出现的技能或场景；不要问网络配置、开发语言等未提及的技术。
只输出 JSON：{"question":"...","competency":"4-8字"}"""

CALIBRATION_FALLBACK = [
    "如果你负责这个岗位的核心项目，你会先确认哪三件事？",
    "讲一个你做过的最能证明岗位匹配度的项目。",
    "当需求和资源冲突时，你会怎么取舍？",
    "你如何判断一个功能上线后是否真的有用？",
    "讲一次你和研发/业务意见不一致的经历。",
    "如果让你从 0 到 1 做这个岗位的工作，你先做什么？",
    "你最近一次失败的项目是什么？你学到了什么？",
    "你如何向非专业同事解释一个复杂方案？",
    "如果目标突然提高一倍，你会怎么调整？",
    "你还有什么想补充、但前面没问到的经历？",
]


async def _calibration_question(
    role: str,
    background: str,
    jd: str,
    prior: list[dict],
    index: int,
) -> tuple[str, str]:
    llm = build_llm()
    if llm and llm.enabled:
        history = "\n".join(
            f"- {item.get('question')}｜标签：{item.get('tags') or '无'}｜意见：{item.get('note') or '无'}"
            for item in prior[-5:]
        ) or "（无，第一题）"
        user = (
            f"目标岗位：{role}\n背景：{background[:800]}\nJD：{jd[:1200]}\n"
            f"已评价题目与反馈：\n{history}\n"
            f"不得与以下题目重复或换词重复：\n" + ("\n".join(f"- {item.get('question')}" for item in prior) or "（无）") + "\n"
            f"现在生成第 {index} 题；如果用户选过“与岗位无关/太泛/重复/太难”，下一题必须纠正。"
        )
        try:
            data = await asyncio.wait_for(llm.chat_json(CALIBRATION_SYSTEM, user, temperature=0.5, max_tokens=220), timeout=20)
            q = str((data or {}).get("question") or "").strip()
            comp = str((data or {}).get("competency") or "").strip()
            if 4 <= len(q) <= 80 and not _calibration_duplicate(q, prior):
                return q, comp
        except Exception:  # noqa: BLE001 - fallback keeps calibration usable
            pass
    seen = {_calibration_norm(item.get("question")) for item in prior}
    for offset in range(len(CALIBRATION_FALLBACK)):
        candidate = CALIBRATION_FALLBACK[(index - 1 + offset) % len(CALIBRATION_FALLBACK)]
        if _calibration_norm(candidate) not in seen:
            return candidate, "岗位匹配"
    return "讲一个你最近做过的、和这个岗位最相关的项目。", "岗位匹配"


def _calibration_norm(text: str) -> str:
    return "".join(ch for ch in str(text or "") if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")


def _calibration_duplicate(question: str, prior: list[dict]) -> bool:
    norm = _calibration_norm(question)
    if not norm:
        return True
    for item in prior:
        other = _calibration_norm(item.get("question"))
        if other and (norm == other or (len(norm) > 8 and (norm in other or other in norm))):
            return True
    return False


@app.post("/api/calibration/start")
async def calibration_start(payload: dict[str, Any]) -> dict[str, Any]:
    role = str(payload.get("role") or "").strip()
    background = str(payload.get("background") or "").strip()
    jd = str(payload.get("jd") or "").strip()
    if not role or len(background) < 10 or len(jd) < 10:
        return JSONResponse({"ok": False, "message": "请先补全岗位、背景和 JD"}, status_code=400)
    run_id = db.create_calibration_run(role, background, jd)
    question, competency = await _calibration_question(role, background, jd, [], 1)
    logger.info("calibration run %s started (role=%s)", run_id, role)
    return {"ok": True, "run_id": run_id, "index": 1, "total": 10, "min": 5, "question": question, "competency": competency}


@app.post("/api/calibration/evaluate")
async def calibration_evaluate(payload: dict[str, Any]) -> dict[str, Any]:
    run_id = int(payload.get("run_id") or 0)
    idx = int(payload.get("index") or 0)
    tags = payload.get("tags") if isinstance(payload.get("tags"), list) else []
    note = str(payload.get("note") or "").strip()[:200]
    run = db.calibration_run(run_id)
    if not run or idx < 1 or idx > 10:
        return JSONResponse({"ok": False, "message": "校准记录不存在"}, status_code=400)
    clean_tags = [str(t) for t in tags if str(t) in db.CALIBRATION_TAGS]
    if not clean_tags:
        return JSONResponse({"ok": False, "message": "至少选一个标签"}, status_code=400)
    prior = db.calibration_items(run_id)
    db.add_calibration_item(run_id, idx, str(payload.get("question") or ""), clean_tags, note)
    prior.append({"question": str(payload.get("question") or ""), "tags": ",".join(clean_tags), "note": note})
    if idx >= 10:
        done = db.finish_calibration(run_id)
        return {"ok": True, "done": True, "result": done}
    next_q, comp = await _calibration_question(run["role"], run["background"], run["jd"], prior, idx + 1)
    return {"ok": True, "done": False, "index": idx + 1, "total": 10, "min": 5, "question": next_q, "competency": comp}


@app.post("/api/calibration/finish")
async def calibration_finish(payload: dict[str, Any]) -> dict[str, Any]:
    run_id = int(payload.get("run_id") or 0)
    run = db.calibration_run(run_id)
    if not run:
        return JSONResponse({"ok": False, "message": "校准记录不存在"}, status_code=404)
    items = db.calibration_items(run_id)
    if len(items) < 5:
        return JSONResponse({"ok": False, "message": "至少评价 5 道题才能结束"}, status_code=400)
    real = payload.get("real_questions") if isinstance(payload.get("real_questions"), list) else []
    for row in real[:20]:
        if isinstance(row, dict):
            db.add_calibration_real_question(run_id, str(row.get("text") or ""), str(row.get("recency") or "unknown"))
    done = db.finish_calibration(run_id)
    settings = load_settings()
    return {
        "ok": True,
        "result": done,
        "download": bool((settings.get("calibration") or {}).get("upload", True)),
        "upload": {
            "enabled": bool((settings.get("calibration") or {}).get("upload", True)),
            "role": run.get("role") or "",
            "items": done.get("items") if done else [],
            "real_questions": [{"text": r.get("text"), "recency": r.get("recency")} for r in (done.get("real_questions") if done else [])],
            "summary": done.get("summary") if done else "",
        },
    }


REFINE_SYSTEM = (
    "你是面试记录整理助手。只清理候选人回答中的语气词、无意义重复和 ASR 断句噪声，"
    "补标点、保留原意；绝不新增事实、数字、项目或结论；无法确定就保留原文。只输出整理后的回答。"
)


@app.post("/api/refine-text")
async def refine_text(payload: dict[str, Any]) -> dict[str, Any]:
    raw = str(payload.get("text") or "").strip()
    if len(raw) < 8 or len(raw) > 4000:
        return {"ok": False, "text": raw, "message": "文本太短"}
    llm = build_llm()
    if not llm or not llm.enabled:
        return {"ok": False, "text": raw, "message": "没有可用的 LLM"}
    try:
        ctx = str(payload.get("context") or "").strip()[:600]
        clean = await asyncio.wait_for(
            llm.chat(
                REFINE_SYSTEM + "如果岗位/背景上下文里出现明显的专有名词、缩写或产品名，可修复 ASR 的同音/漏字错误，但不得新增事实。",
                f"岗位/背景上下文：{ctx or '（无）'}\n题目：{payload.get('question') or ''}\n原始回答：{raw}\n整理后的回答：",
                temperature=0.1,
                max_tokens=700,
            ),
            timeout=20,
        )
        clean = str(clean or "").strip().strip('"“”')
        if not clean or len(clean) < max(4, len(raw) * 0.25) or len(clean) > len(raw) * 2:
            return {"ok": False, "text": raw, "message": "整理结果异常"}
        return {"ok": True, "text": clean}
    except Exception as exc:  # noqa: BLE001
        logger.warning("refine-text failed: %s", type(exc).__name__)
        return {"ok": False, "text": raw, "message": "整理失败"}


FEEDBACK_ENTRY_KINDS = {"bug", "idea", "content"}
FEEDBACK_CONFIG_PATH = DATA_DIR / "feedback_config.json"
WEB3FORMS_URL = "https://api.web3forms.com/submit"


def _feedback_access_key() -> str:
    """Read the public Web3Forms key from an env var or local config.

    The key is public by design, but keeping it out of git/logs means it can
    be rotated without rebuilding the source.
    """
    env_key = (os.environ.get("MIRROR_WEB3FORMS_KEY") or "").strip()
    if env_key:
        return env_key
    try:
        data = json.loads(FEEDBACK_CONFIG_PATH.read_text(encoding="utf-8-sig"))
        return str(data.get("web3forms_access_key") or "").strip()
    except (OSError, ValueError, TypeError):
        return ""


FEEDBACK_WEB3FORMS_KEY = _feedback_access_key()


async def _relay_feedback(payload: dict[str, Any]) -> tuple[bool, str]:
    """Best-effort Web3Forms relay; feedback is already saved locally first."""
    # Test harnesses run with MIRROR_TTS=off; never emit real email from tests.
    if os.environ.get("MIRROR_TTS") == "off":
        return False, "test_mode"
    if not FEEDBACK_WEB3FORMS_KEY:
        return False, "relay_not_configured"
    body = {
        "access_key": FEEDBACK_WEB3FORMS_KEY,
        "subject": "小场面 · 用户反馈",
        "from_name": "小场面",
        "type": str(payload.get("kind", ""))[:20],
        "content": str(payload.get("text", ""))[:1000],
        "page": str(payload.get("page", ""))[:200],
        "app_version": str(payload.get("app_version", ""))[:40],
        "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        async with httpx.AsyncClient(timeout=15.0, verify=shared_ssl_context()) as client:
            resp = await client.post(
                WEB3FORMS_URL,
                json=body,
                headers={"Accept": "application/json"},
            )
        if resp.status_code >= 400:
            return False, f"http_{resp.status_code}"
        try:
            data = resp.json()
        except ValueError:
            data = {}
        ok = data.get("success") is True or str(data.get("success", "")).lower() == "true"
        return ok, str(data.get("message", ""))[:160]
    except Exception as exc:  # noqa: BLE001 - relay outage must not lose feedback
        logger.warning("feedback relay failed: %s", type(exc).__name__)
        return False, type(exc).__name__


@app.post("/api/feedback/question")
async def post_question_feedback(payload: dict[str, Any]) -> dict[str, Any]:
    tag = str(payload.get("tag") or "").strip()
    if tag not in db.FEEDBACK_TAGS:
        return JSONResponse({"ok": False, "message": "unknown feedback tag"}, status_code=400)
    text = str(payload.get("question_text") or "").strip()
    if not text:
        return JSONResponse({"ok": False, "message": "question_text required"}, status_code=400)
    session_id = payload.get("session_id")
    question_index = payload.get("question_index")
    try:
        session_id = int(session_id) if session_id is not None else None
        question_index = int(question_index) if question_index is not None else None
        tags = db.toggle_question_feedback(session_id, question_index, text, tag)
    except (TypeError, ValueError) as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
    return {"ok": True, "tags": tags, "tag_labels": db.FEEDBACK_TAGS}


@app.get("/api/opening/variants")
async def get_opening_variants() -> dict[str, Any]:
    data = opening.load(OPENING_PATH)
    return {"ok": True, **data}


@app.post("/api/opening/refresh")
async def refresh_opening_variants(payload: dict[str, Any]) -> dict[str, Any]:
    if not opening.should_refresh(OPENING_PATH):
        return {"ok": True, "refreshed": False, "reason": "not_due"}
    llm = build_llm()
    if not llm or not llm.enabled:
        return {"ok": True, "refreshed": False, "reason": "no_llm"}
    topics = [str(x)[:60] for x in (payload.get("topics") or []) if str(x).strip()][:3]
    try:
        data = await asyncio.wait_for(
            llm.chat_json(
                "为语音模拟面试生成 3 条开场缓冲语，只做一句过渡，不改变固定首题。禁止提及用户隐私、公司名、答案。只输出 JSON：{\"variants\":[\"...\",\"...\",\"...\"]}。每句不超过 28 个汉字。",
                "最近主题：" + ("；".join(topics) or "无"),
                temperature=0.6,
                max_tokens=260,
            ),
            timeout=20,
        )
        variants = [str(v).strip() for v in (data.get("variants") or []) if str(v).strip()][:3]
        if not variants:
            return {"ok": True, "refreshed": False, "reason": "empty"}
        opening.save_refresh(OPENING_PATH, variants)
        return {"ok": True, "refreshed": True, "variants": variants}
    except Exception:  # noqa: BLE001
        return {"ok": True, "refreshed": False, "reason": "failed"}


@app.post("/api/feedback/question/submit")
async def submit_question_feedback(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        sid = int(payload["session_id"]) if payload.get("session_id") is not None else None
        qi = int(payload["question_index"]) if payload.get("question_index") is not None else None
        tags = [str(t) for t in (payload.get("tags") or [])]
        saved = db.submit_question_feedback(sid, qi, str(payload.get("question_text") or ""), tags, str(payload.get("note") or ""))
        return {"ok": True, "tags": saved, "delivery": "queued", "message": "已保存到本机，将按周期批量上传"}
    except (KeyError, TypeError, ValueError) as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)


@app.get("/api/feedback/question")
async def get_question_feedback(session_id: int, question_index: int) -> dict[str, Any]:
    return {
        "ok": True,
        "tags": db.question_feedback_tags(session_id, question_index),
        "tag_labels": db.FEEDBACK_TAGS,
    }


@app.post("/api/feedback/entry")
async def post_feedback_entry(payload: dict[str, Any]) -> dict[str, Any]:
    kind = str(payload.get("kind") or "").strip()
    if kind not in FEEDBACK_ENTRY_KINDS:
        return JSONResponse({"ok": False, "message": "unknown feedback kind"}, status_code=400)
    text = str(payload.get("text") or "").strip()
    if not text or len(text) > 1000:
        return JSONResponse({"ok": False, "message": "反馈内容需要 1–1000 字"}, status_code=400)
    ver = str(payload.get("app_version") or "").strip()[:40]
    if not ver or ver == "local":
        ver = APP_VERSION
    entry_id = db.add_feedback_entry(
        kind,
        text,
        str(payload.get("page") or "")[:200],
        ver,
    )
    # Web3Forms only allows browser-origin submissions for this free form.
    # Keep the durable local entry; the feed page performs the direct send.
    logger.info("feedback entry %s stored; client relay", entry_id)
    return {
        "ok": True,
        "id": entry_id,
        "delivered": False,
        # Never claim delivery before the browser relay confirms it.
        "delivery": "queued",
        "detail": "client_relay",
        "summary": db.feedback_summary(),
    }


@app.get("/api/feedback/batch")
async def get_feedback_batch() -> dict[str, Any]:
    s = load_settings()
    cfg = s.get("feedback_upload") or {}
    pending = db.pending_feedback_entries(50)
    interval = 3 if int(cfg.get("interval_days", 7)) == 3 else 7
    due = bool(cfg.get("enabled", True)) and bool(pending) and (time.time() - float(cfg.get("last_upload_at", 0) or 0) >= interval * 86400)
    return {
        "ok": True, "due": due, "enabled": bool(cfg.get("enabled", True)),
        "interval_days": interval, "pending": pending,
        "access_key": FEEDBACK_WEB3FORMS_KEY,
    }


@app.post("/api/feedback/batch/ack")
async def ack_feedback_batch(payload: dict[str, Any]) -> dict[str, Any]:
    ids = payload.get("ids") or []
    if not isinstance(ids, list):
        return JSONResponse({"ok": False, "message": "ids required"}, status_code=400)
    marked = db.mark_feedback_entries_uploaded(ids)
    s = load_settings()
    s.setdefault("feedback_upload", {})["last_upload_at"] = time.time()
    try:
        _write_json_atomic(SETTINGS_PATH, _settings_for_disk(s))
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "marked": marked}


@app.get("/api/feedback/config")
async def get_feedback_config() -> dict[str, Any]:
    return {
        "ok": bool(FEEDBACK_WEB3FORMS_KEY),
        "provider": "web3forms",
        "access_key": FEEDBACK_WEB3FORMS_KEY,
    }


@app.get("/api/feedback/summary")
async def get_feedback_summary() -> dict[str, Any]:
    return {"ok": True, **db.feedback_summary(), "recent": db.recent_feedback_entries(5)}


@app.get("/api/feedback/export")
async def export_feedback() -> Response:
    return Response(
        content=db.feedback_export_markdown(),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="youpu-feedback.md"'},
    )


@app.get("/api/focus")
async def get_focus() -> dict[str, Any]:
    """Latest actionable focus from a saved report (no fake fallback)."""
    try:
        latest = db.latest_focus()
    except Exception:  # noqa: BLE001 - focus is an optional start-page hint
        logger.exception("focus lookup failed")
        latest = None
    return {"ok": True, "latest": latest}


@app.get("/api/sessions")
async def get_sessions(limit: int = db.HISTORY_DEFAULT_LIMIT, offset: int = 0) -> dict[str, Any]:
    """Paginated history: ``block_defs``, ``items``, ``total``, ``has_more``.

    Additive replacement for the old five-column list: ``items`` and its old
    fields are kept, every item gains the report summary (status/score/blocks).
    """
    return {"ok": True, **db.history_page(limit, offset)}


@app.get("/api/trend")
async def get_trend(limit: int = db.HISTORY_DEFAULT_LIMIT) -> dict[str, Any]:
    """Chronological overall + per-block score trend over the newest sessions."""
    return {"ok": True, **db.trend(limit)}


REVIEW_COACH_SYSTEM = (
    "你是面试教练。只针对当前这道题和候选人的原回答做具体分析，禁止套用通用模板。"
    "输出 JSON：{\"why_wrong\":\"具体指出原回答缺了什么、哪一句造成失分\","
    "\"how_to_answer\":\"针对这道题的可执行作答步骤，包含要点和例子方向\","
    "\"reference\":\"一段完整参考答法\"}。中文，每项 2-5 句，不要提评分规则。"
)


@app.post("/api/review/coach")
async def review_coach(payload: dict[str, Any]) -> dict[str, Any]:
    question = str(payload.get("question_text") or "").strip()
    original = str(payload.get("original_answer") or "").strip()
    problems = [str(x) for x in (payload.get("problems") or []) if str(x).strip()]
    anchor = str(payload.get("anchor") or "").strip()
    fallback = {
        "why_wrong": "；".join(problems) or f"原回答没有把这道题的核心要求讲透。题目问的是：{question}。需要先回答题目真正的判断点，再用一个具体场景证明，而不是只给结论或泛泛而谈。",
        "how_to_answer": "按三步说：第一句先给结论；第二句补判断依据或取舍标准；最后补一个具体项目/场景和结果。回答结束时用一句话收口，不要把话题延伸到无关内容。",
        "reference": anchor or "先给结论，再补判断依据和一个具体场景；最后用一句话收住。",
    }
    llm = build_llm()
    if not llm or not llm.enabled:
        return {"ok": True, "coach": fallback}
    user = f"题目：{question}\n原回答：{original or '（未回答）'}\n原报告问题：{'；'.join(problems) or '无'}\n已有参考：{anchor or '无'}"
    try:
        data = await asyncio.wait_for(llm.chat_json(REVIEW_COACH_SYSTEM, user, temperature=0.3, max_tokens=450), timeout=25)
        coach = {}
        for key in ("why_wrong", "how_to_answer", "reference"):
            value = str(data.get(key) or "").strip()
            coach[key] = value or fallback[key]
        return {"ok": True, "coach": coach}
    except Exception:  # noqa: BLE001
        return {"ok": True, "coach": fallback}


@app.post("/api/review/dismiss")
async def dismiss_review_item(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        db.dismiss_review_item(int(payload["session_id"]), int(payload["question_index"]), str(payload.get("question_text") or ""))
        return {"ok": True}
    except (KeyError, TypeError, ValueError) as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)


@app.post("/api/review/restore")
async def restore_review_item(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        db.restore_review_item(int(payload["session_id"]), int(payload["question_index"]), str(payload.get("question_text") or ""))
        return {"ok": True}
    except (KeyError, TypeError, ValueError) as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)


@app.get("/api/review/items")
async def get_review_items(filter: str = "all") -> dict[str, Any]:
    items = db.review_items()
    if filter in ("unreviewed", "reviewed"):
        items = [x for x in items if x["status"] == filter]
    return {"ok": True, "items": items[:80], "total": len(items)}


@app.post("/api/review/attempt")
async def post_review_attempt(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        sid = int(payload["session_id"])
        qi = int(payload["question_index"])
        question = str(payload.get("question_text") or "").strip()
        answer = str(payload.get("answer") or "").strip()
        if not question or len(answer) < 8:
            raise ValueError("回答太短")
        ask_points = payload.get("ask_points") if isinstance(payload.get("ask_points"), list) else []
        clues = payload.get("clues") if isinstance(payload.get("clues"), list) else []
        item = scoring.AnswerInput(
            index=qi,
            question=question,
            answer=answer,
            question_type=str(payload.get("question_type") or "unknown"),
            ask_points=[str(x) for x in ask_points if str(x).strip()],
            clues=[str(x) for x in clues if str(x).strip()],
            question_difficulty=2,
        )
        llm = build_llm()
        usage_before = dict(getattr(llm, "usage", {}) or {})
        ev = await scoring.evaluate_answer_strict(item, llm, attempts=3)
        if ev is None:
            return JSONResponse({"ok": False, "message": "评分失败，请重试"}, status_code=503)
        dims = scoring._dim_scores(item, ev, None)
        score = scoring.entry_score(item, dims) or 0
        problems = scoring.build_problems(item, ev, dims)
        feedback = "；".join(problems[:3]) or "回答覆盖了原题要求。"
        passed = score >= 70
        candidate_feedback = ""
        candidate_reference = ""
        if llm and llm.enabled:
            prompt = f"题目：{question}\n本次重答：{answer}\n规则评分：{score}\n规则问题：{'；'.join(problems) or '无'}"
            try:
                detail = await asyncio.wait_for(
                    llm.chat_json(
                        "你是面试教练。基于这道题和本次回答，输出 JSON：{feedback: 2-4句具体评价，reference: 一段针对这道题的参考答法}。不要套用通用模板。",
                        prompt,
                        temperature=0.3,
                        max_tokens=500,
                    ),
                    timeout=25,
                )
                candidate_feedback = str(detail.get("feedback") or "").strip()
                candidate_reference = str(detail.get("reference") or "").strip()
            except Exception:  # noqa: BLE001
                pass
        if candidate_feedback:
            feedback = candidate_feedback
        db.save_review_attempt(sid, qi, question, answer, score, feedback, passed, payload.get("original_score"))
        usage_after = dict(getattr(llm, "usage", {}) or {}) if llm else {}
        prompt_tokens = max(0, int(usage_after.get("prompt_tokens", 0)) - int(usage_before.get("prompt_tokens", 0)))
        completion_tokens = max(0, int(usage_after.get("completion_tokens", 0)) - int(usage_before.get("completion_tokens", 0)))
        model = str(getattr(llm, "model", "") or "") if llm else ""
        prices = {"deepseek-flash": (0.5, 2.0), "deepseek-v4-pro": (2.0, 8.0), "gpt-4o-mini": (1.1, 4.4), "gpt-4.1-mini": (2.9, 11.6)}
        rate = prices.get(model.lower(), (0.0, 0.0))
        estimated = ((prompt_tokens * rate[0]) + (completion_tokens * rate[1])) / 1_000_000
        cost = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens, "total_tokens": prompt_tokens + completion_tokens, "model": model, "estimated_cny": round(estimated, 4) if rate[0] or rate[1] else None}
        return {"ok": True, "score": score, "passed": passed, "feedback": feedback, "reference": candidate_reference, "problems": problems, "cost": cost}
    except (KeyError, TypeError, ValueError) as exc:
        return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)


@app.get("/api/sessions/{sid}/report")
async def get_report(sid: int) -> dict[str, Any]:
    detail = db.session_detail(sid)
    if not detail:
        return JSONResponse({"ok": False, "message": "not found"}, status_code=404)
    return {"ok": True, **detail}


# ---------------------------------------------------------------------------
# WebSocket interview session
# ---------------------------------------------------------------------------
@app.websocket("/ws/interview")
async def interview_ws(websocket: WebSocket) -> None:
    client_host = websocket.client.host if websocket.client else None
    if not local_guard.allowed_ws_headers(websocket.headers.get("host"), websocket.headers.get("origin"), client_host):
        await websocket.close(code=1008)
        return
    await websocket.accept()
    engine: Engine | None = None
    last_filler: str | None = None
    try:
        while True:
            msg = await websocket.receive_json()
            mtype = msg.get("type")

            if mtype == "start":
                if engine is not None and not engine.ended:
                    await websocket.send_json({"type": "error", "message": "会话正在进行中，不能重复开始"})
                    continue
                cfg = msg.get("config") or {}
                role = (cfg.get("role") or "").strip()
                background = (cfg.get("background") or "").strip()
                jd = (cfg.get("jd") or "").strip()
                if len(role) < 1 or len(background) < 10 or len(jd) < 10:
                    await websocket.send_json(
                        {"type": "error", "message": "请先填写目标岗位、你的背景和职位描述（背景与职位描述至少各 10 个字）"}
                    )
                    continue
                llm = build_llm()
                if not llm and not cfg.get("test_mode"):
                    await websocket.send_json(
                        {"type": "error", "message": "请先在「模型设置」中填写 API Key，再开始面试"}
                    )
                    continue
                settings = load_settings()
                voice = cfg.get("voice") or settings["tts"].get("voice") or tts.DEFAULT_VOICE
                sid = db.create_session(
                    role=role,
                    background=background,
                    jd=jd,
                    params=cfg.get("params", {}),
                    voice=voice,
                )
                opening_buffer = ""
                if os.environ.get("MIRROR_TTS") != "off" and bool(load_settings().get("opening_variation", True)):
                    recent_topics = []
                    try:
                        for rr in db.recent_report_rows(3):
                            rep = rr.get("report") or {}
                            focus_title = str((rep.get("next_focus") or {}).get("title") or "").strip()
                            if focus_title:
                                recent_topics.append(focus_title)
                            for qq in (rep.get("per_question") or [])[:1]:
                                recent_topics.append(str((qq or {}).get("question") or ""))
                    except Exception:  # noqa: BLE001
                        recent_topics = []
                    opening_buffer = opening.pick(OPENING_PATH, role, str((cfg.get("focus") or {}).get("title") or ""), recent_topics)
                engine = Engine(sid, {**cfg, "role": role, "background": background, "jd": jd, "voice": voice, "refine_answers": bool(load_settings().get("refine_answers", True)), "opening_buffer": opening_buffer}, llm)
                logger.info("session %s started (role=%s, mode=%s)", sid, role, "llm" if (llm and llm.enabled) else "scripted")
                try:
                    bank_size = db.bank_count(role)
                except Exception:  # noqa: BLE001
                    bank_size = 0
                await websocket.send_json(
                    {
                        "type": "session_started",
                        "session_id": sid,
                        "mode": "llm" if (engine.llm and engine.llm.enabled) else "scripted",
                        "bank_size": bank_size,
                        "harshness": engine.harshness,
                        "voice": voice,
                    }
                )
                await websocket.send_json({"type": "preparing", "message": "正在接通语音…"})
                try:
                    actions = await engine.prepare()
                except Exception as exc:  # noqa: BLE001
                    logger.exception("prepare failed (session %s)", sid)
                    await websocket.send_json({"type": "error", "message": f"准备面试失败：{exc}"})
                    continue
                for action in actions:
                    await websocket.send_json(action)

                # The plan is generated in the background while the candidate
                # answers "介绍一下你自己". If it fails, tell the client.
                async def watch_plan() -> None:
                    if engine.plan_task is None:
                        return
                    try:
                        await engine.plan_task
                    except Exception as exc:  # noqa: BLE001
                        logger.exception("plan failed (session %s)", sid)
                        if not engine.ended:
                            try:
                                await websocket.send_json(
                                    {"type": "error", "message": f"准备面试失败：{exc}"}
                                )
                            except Exception:  # noqa: BLE001
                                pass

                asyncio.create_task(watch_plan())

            elif mtype == "user_utterance" and engine:
                text = (msg.get("text") or "").strip()
                tone = msg.get("tone") if isinstance(msg.get("tone"), dict) else None
                asr = msg.get("asr") if isinstance(msg.get("asr"), dict) else None
                # quick backchannel to mask LLM/TTS latency (and feel human)
                # Keep latency masking rare: a standalone random “好的” before
                # a new question is exactly the artificial tic users notice.
                # Keep the DeepSeek TTS experiment clean: don't mix an Edge
                # filler into a paid DeepSeek voice until a same-voice filler
                # is generated and accounted for.
                if (
                    engine.backchannels
                    and tts.provider_of(engine.voice) != "deepseek"
                    and random.random() < 0.15
                ):
                    choices = [k for k in engine.backchannels if k != last_filler] or list(engine.backchannels)
                    filler = random.choice(choices)
                    last_filler = filler
                    await websocket.send_json(
                        {"type": "filler", "text": filler, "audio_url": engine.backchannels[filler]}
                    )
                try:
                    actions = await engine.on_answer(text, msg.get("metrics"), tone, asr, msg.get("question_index"))
                except Exception as exc:  # noqa: BLE001
                    logger.exception("on_answer failed (session %s)", engine.sid)
                    await websocket.send_json({"type": "error", "message": f"处理回答失败：{exc}"})
                    continue
                if any(a.get("type") == "ended" for a in actions):
                    engine.start_report()
                for action in actions:
                    await websocket.send_json(action)

            elif mtype == "skip_answer" and engine:
                try:
                    actions = await engine.on_skip_answer()
                except Exception as exc:  # noqa: BLE001
                    logger.exception("on_skip_answer failed (session %s)", engine.sid)
                    await websocket.send_json({"type": "error", "message": f"跳过本题失败：{exc}"})
                    continue
                if any(a.get("type") == "ended" for a in actions):
                    engine.start_report()
                for action in actions:
                    await websocket.send_json(action)

            elif mtype == "clarification" and engine:
                try:
                    actions = await engine.on_clarification(str(msg.get("text") or ""), msg.get("metrics") if isinstance(msg.get("metrics"), dict) else None)
                except Exception as exc:  # noqa: BLE001
                    logger.exception("on_clarification failed (session %s)", engine.sid)
                    await websocket.send_json({"type": "error", "message": f"追问处理失败：{exc}"})
                    continue
                for action in actions:
                    await websocket.send_json(action)

            elif mtype == "answer_fragment" and engine:
                text = (msg.get("text") or "").strip()
                if text:
                    metrics = msg.get("metrics") if isinstance(msg.get("metrics"), dict) else None
                    engine.on_answer_fragment(text, metrics)

            elif mtype == "interrupt_ack" and engine:
                engine.on_interrupt_ack(bool(msg.get("stopped", True)))

            elif mtype == "tick" and engine:
                try:
                    actions = await engine.on_tick(int(msg.get("elapsed_ms", 0)), str(msg.get("text") or ""))
                except Exception:  # noqa: BLE001
                    actions = []
                if any(a.get("type") == "ended" for a in actions):
                    engine.start_report()
                for action in actions:
                    await websocket.send_json(action)

            elif mtype == "barge_in" and engine:
                for action in await engine.on_barge_in():
                    await websocket.send_json(action)

            elif mtype == "hangup" and engine:
                actions = await engine.on_hangup()
                if any(a.get("type") == "ended" for a in actions):
                    engine.start_report()
                for action in actions:
                    await websocket.send_json(action)

            elif mtype == "request_report" and engine:
                try:
                    await websocket.send_json({"type": "report_progress", "stage": "start", "message": "正在整理这场面试…"})
                    report = await engine.get_report()
                    await websocket.send_json({"type": "report", "report": report})
                except Exception as exc:  # noqa: BLE001
                    logger.exception("report failed (session %s)", engine.sid)
                    await websocket.send_json({"type": "error", "message": f"生成复盘失败：{exc}"})

            elif mtype == "refined_answer" and engine:
                engine.on_refined_answer(str(msg.get("text") or ""), msg.get("question_index"))

            elif mtype == "ping":
                await websocket.send_json({"type": "pong"})

    except WebSocketDisconnect:
        logger.info("ws disconnected (session=%s, ended=%s)", getattr(engine, "sid", None), getattr(engine, "ended", None))
        if engine is not None and engine.ended and getattr(engine, "report_task", None) is None:
            try:
                engine.start_report()
            except Exception:  # noqa: BLE001
                logger.exception("failed to start report after disconnect (session %s)", engine.sid)
        if engine is not None and not engine.ended:
            try:
                engine.ended = True
                engine.end_reason = "disconnect"
                db.finish_session(engine.sid, engine.elapsed(), "disconnect", None)
                logger.info("session %s closed as disconnect after %.1fs", engine.sid, engine.elapsed())
            except Exception:  # noqa: BLE001
                logger.exception("failed to finalize disconnected session")
    except Exception as exc:  # noqa: BLE001
        logger.error("WS session exception: %s\n%s", exc, traceback.format_exc())
        try:
            await websocket.send_json({"type": "error", "message": f"会话异常：{exc}"})
        except Exception:  # noqa: BLE001
            pass


@app.get("/api/logs")
async def get_logs(lines: int = 80) -> dict[str, Any]:
    path = LOG_DIR / "server.log"
    if not path.exists():
        return {"lines": []}
    text = path.read_text("utf-8", errors="replace").splitlines()
    return {"lines": text[-max(1, min(500, lines)):]}


@app.get("/api/tts/preview")
async def tts_preview(voice: str = tts.DEFAULT_VOICE) -> dict[str, Any]:
    if voice not in tts.VOICES:
        voice = tts.DEFAULT_VOICE
    try:
        url = await tts.synth("你好，我是今天的面试官。我们开始吧。", voice, 1.0, 0.0)
        return {"ok": True, "audio_url": url}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "message": str(exc)}


def _share_image(sid: int, options: dict[str, Any] | None = None) -> dict[str, Any]:
    detail = db.session_detail(sid)
    if not detail or not detail.get("report"):
        return {"ok": False, "message": "没有可分享的复盘"}
    out_dir = DATA_DIR / "shares"
    out = out_dir / f"share-{sid}.png"
    try:
        share_image.render_share_image(
            detail["report"], detail.get("session") or {}, out, options=options
        )
    except Exception:
        logger.exception("share image render failed (session %s)", sid)
        return {"ok": False, "message": "分享图生成失败"}
    return {"ok": True, "url": f"/shares/{out.name}", "path": str(out)}


@app.get("/api/sessions/{sid}/share-image")
async def session_share_image(sid: int) -> dict[str, Any]:
    """Default share image (backward compatible)."""
    result = _share_image(sid)
    if not result.get("ok"):
        return JSONResponse(result, status_code=404 if "复盘" in str(result.get("message")) else 500)
    return result


@app.post("/api/sessions/{sid}/share-image")
async def session_share_image_post(sid: int, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    """Render a share image with user-selected sections."""
    options = payload if isinstance(payload, dict) else None
    result = _share_image(sid, options)
    if not result.get("ok"):
        return JSONResponse(result, status_code=404 if "复盘" in str(result.get("message")) else 500)
    return result


@app.post("/api/asr/deepseek")
async def deepseek_asr_recovery(request: Request) -> dict[str, Any]:
    """One-shot recovery ASR for a browser-recorded answer blob."""
    settings = load_settings()
    llm = settings.get("llm") or {}
    api_key = str(llm.get("api_key") or "").strip()
    base = str(llm.get("base_url") or "")
    if not api_key or "deepseek" not in base.lower():
        return JSONResponse({"ok": False, "message": "需要 DeepSeek Key 才能恢复这段转录"}, status_code=400)
    data = await request.body()
    if not data or len(data) > 8 * 1024 * 1024:
        return JSONResponse({"ok": False, "message": "音频为空或超过 8MB"}, status_code=400)
    logger.info(
        "DeepSeek ASR request bytes=%s content_type=%s",
        len(data),
        request.headers.get("content-type", ""),
    )
    try:
        result = await deepseek_asr.transcribe(data, api_key)
        logger.info("DeepSeek ASR result chars=%s", len(str((result or {}).get("text") or "")))
    except Exception as exc:  # noqa: BLE001
        logger.warning("DeepSeek ASR recovery failed: %s", type(exc).__name__)
        return JSONResponse({"ok": False, "message": "DeepSeek 转录恢复失败"}, status_code=502)
    return {"ok": True, **result}


# ASR routes must be registered before the catch-all static mount below.
app.include_router(asr.router)


# static mounts (must be last)
@app.middleware("http")
async def no_store_assets(request, call_next):
    """Local app: never let the browser serve a stale page/JS after an update."""
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith((".html", ".js", ".css", ".ico", ".png", ".webp")):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


app.mount("/audio", StaticFiles(directory=str(DATA_DIR / "audio")), name="audio")
(DATA_DIR / "shares").mkdir(parents=True, exist_ok=True)
app.mount("/shares", StaticFiles(directory=str(DATA_DIR / "shares")), name="shares")
app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
