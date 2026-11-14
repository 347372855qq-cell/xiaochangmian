"""DPAPI storage/migration checks. Run on Windows: python tests/test_settings_storage.py"""
from __future__ import annotations

import base64
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TMP = Path(tempfile.mkdtemp(prefix="youpu-settings-test-"))
os.environ["MIRROR_DATA_DIR"] = str(TMP)
os.environ["MIRROR_TTS"] = "off"

from app import dpapi, server  # noqa: E402

KEY = "sk-" + "a" * 40
KEY2 = "sk-" + "b" * 40
SETTINGS = TMP / "settings.json"
BAK = TMP / "settings.json.bak"
server.SETTINGS_PATH = SETTINGS
PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"[PASS] {name} — {detail}" if detail else f"[PASS] {name}")
    else:
        FAIL += 1
        print(f"[FAIL] {name} — {detail}")


def write_legacy(path: Path, key: str = KEY) -> None:
    path.write_text(
        json.dumps(
            {
                "llm": {
                    "provider": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-flash",
                    "api_key": key,
                },
                "tts": {"voice": "yunyang"},
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


def main() -> int:
    # DPAPI roundtrip / corruption
    token = dpapi.protect_text(KEY)
    check("dpapi/roundtrip", dpapi.unprotect_text(token) == KEY)
    check("dpapi/no-plaintext", KEY not in token, f"{len(token)} chars")
    try:
        dpapi.unprotect_text(base64.b64encode(b"not-cipher").decode())
        check("dpapi/corrupt-rejected", False)
    except dpapi.DPAPIError:
        check("dpapi/corrupt-rejected", True)

    # Legacy migration: both main and backup must be scrubbed.
    write_legacy(SETTINGS)
    write_legacy(BAK)
    server.migrate_settings()
    raw = json.loads(SETTINGS.read_text("utf-8"))
    bak_raw = json.loads(BAK.read_text("utf-8"))
    check("migrate/no-plaintext-main", KEY not in SETTINGS.read_text("utf-8"))
    check("migrate/no-plaintext-bak", KEY not in BAK.read_text("utf-8"))
    check("migrate/enc-present", raw["llm"].get("api_key_enc", {}).get("method") == "dpapi")
    check("migrate/enc-present-bak", bak_raw["llm"].get("api_key_enc", {}).get("method") == "dpapi")
    loaded = server.load_settings()
    check("migrate/key-readable", loaded["llm"].get("api_key") == KEY)
    check("migrate/has-key", server.public_settings()["llm"]["has_key"] is True)

    # Save a new key: disk must still be ciphertext, previous copy encrypted.
    server.save_settings({"llm": {"api_key": KEY2}})
    text = SETTINGS.read_text("utf-8")
    check("save/no-plaintext", KEY2 not in text)
    check("save/enc-present", "api_key_enc" in text and '"api_key"' not in text)
    check("save/reload", server.load_settings()["llm"].get("api_key") == KEY2)

    # Corrupt ciphertext: fail closed, flag, no crash.
    bad = json.loads(SETTINGS.read_text("utf-8"))
    bad["llm"]["api_key_enc"]["data"] = base64.b64encode(b"bad").decode()
    SETTINGS.write_text(json.dumps(bad, ensure_ascii=False, indent=2), encoding="utf-8")
    broken = server.load_settings()
    check("decrypt-fail/no-key", broken["llm"].get("api_key") == "")
    check("decrypt-fail/flag", broken["llm"].get("_key_decrypt_failed") is True)
    check("decrypt-fail/public", server.public_settings()["llm"]["key_decrypt_failed"] is True)

    # Explicit clear removes encrypted field.
    server.save_settings({"llm": {"api_key": ""}})
    cleared = json.loads(SETTINGS.read_text("utf-8"))
    check("clear/no-key", "api_key" not in cleared["llm"] and "api_key_enc" not in cleared["llm"])

    print("\n" + "=" * 60)
    print(f"{PASS}/{PASS + FAIL} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
