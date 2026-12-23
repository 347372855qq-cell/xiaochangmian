"""Static contract checks for the production record-mode interview path.

These catch the class of failure that repeatedly reached the user:
a handler referenced in UI code but never defined in the shipped file.
They are deliberately cheap and run before browser/e2e suites.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "web" / "app.js"
SERVER = ROOT / "app" / "server.py"
RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))


def main() -> int:
    app = APP.read_text("utf-8")
    server = SERVER.read_text("utf-8")

    check("record/production-flag", 'has("asr-test")' in app and "RECORD_TRANSCRIBE_ONLY" in app)
    check("record/finish-handler-defined", app.count("async function finishRecordedAnswer") == 1,
          f"count={app.count('async function finishRecordedAnswer')}")
    check("record/finish-handler-called", "return finishRecordedAnswer(opts)" in app)
    check("record/button-bound", '$("btn-finish").onclick' in app and "S.manualStartNeeded" in app)
    check("record/wav-transcribe", "deepseekTranscribe(wav)" in app)
    check("record/send-after-transcribe", "sendUtterance(text, metrics, null)" in app)
    check("record/no-hanging-recorder", "Promise.race([stopRecorder()" in app)
    check("record/feedback-hidden", "box.hidden = true" in app and ".record-mode #answer-feedback" in (ROOT / "web" / "practice.css").read_text("utf-8"))
    check("record/feedback-removed", "feedback.remove()" in app and "html body.record-mode #screen-call .yf-feedback" in (ROOT / "web" / "practice.css").read_text("utf-8"))
    check("record/no-interrupt", "if (S.recordMode) f.params.interrupt_probability = 0" in app)
    check("record/pcm-tap", 'S.recordMode || S.asr.transport === "ws"' in app and "ensureTap();" in app)
    check("record/wav-only", "deepseekTranscribe(wav)" in app and "deepseekTranscribe(wav || blob)" not in app)
    check("record/preview-only", "S.previewOnly" in app and "startOnlineRecognition(true)" in app)
    check("closing/skip-finishes", "A skip is a valid close" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("review/voice", "startReviewRecording" in app and "deepseekTranscribe(wav)" in app)
    check("telemetry/upload-bridge", "TELEMETRY_ENDPOINT" in app and "flushTelemetry" in app and "api/telemetry/pending" in server)
    check("telemetry/worker", (ROOT / "cloudflare" / "telemetry-worker" / "src" / "index.js").exists() and (ROOT / "cloudflare" / "telemetry-worker" / "schema.sql").exists())
    check("p0/review-teardown", "function teardownReviewCapture" in app and 'screen("review")' in app and "teardownReviewCapture();" in app)
    check("p0/record-skip", "function armRecordSkip" in app and 'btn.textContent = "跳过本题"' in app)
    check("p0/provider-gate", "canRecordAsr" in app and "语音转写目前仅支持 DeepSeek Key" in app)
    check("p0/plan-seed-fallback", "plan_fallback_reason" in (ROOT / "app" / "engine.py").read_text("utf-8") and "seed_plan = self._seed_plan()" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("diagnostics/export", "/api/diagnostics/export" in server and "btn-diagnostics" in (ROOT / "web" / "index.html").read_text("utf-8") and "exportDiagnostics" in app)
    check("events/key-mic", 'trackEvent("key_configured"' in app and 'trackEvent("mic_test_passed"' in app)
    check("review/restore-route", '@app.post("/api/review/restore")' in server and "db.restore_review_item" in server and "review-bank-restore" in app and "/api/review/restore" in app)
    check("review/same-scoring-context", "ask_points" in (ROOT / "app" / "db.py").read_text("utf-8") and "clues" in (ROOT / "app" / "db.py").read_text("utf-8") and "ask_points" in server and "ask_points" in app and "evaluate_answer_strict(item, llm, attempts=3)" in server)
    check("record/retry-clears-skip", "record retry clears skip" in app and "S.skipAnswerOnNextFinish = false" in app)
    check("diagnostics/unique-name", "bundle_id" in server and "X-Diagnostics-Bundle-Id" in server and "Content-Disposition" in app)
    check("audio/manual-after-unavailable", "manualStartNeeded" in app and "面试官语音未播放" in app and "开始回答" in app)
    check("skip/single-flight", "S.skipInFlight" in app and "S.skipInFlight = true" in app)
    check("report/no-inline-survey", "session-survey" not in (ROOT / "web" / "index.html").read_text("utf-8"))
    check("update/placeholder", 'const APP_VERSION' in app and 'UPDATE_MANIFEST_URL' in app and 'checkForUpdate' in app)
    check("update/ui", 'id="update-banner"' in (ROOT / "web" / "index.html").read_text("utf-8") and 'id="app-version"' in (ROOT / "web" / "index.html").read_text("utf-8"))
    check("update/release-doc", (ROOT / "docs" / "RELEASING.md").exists() and (ROOT / "docs" / "updates" / "latest.json").exists())
    check("review/backend", "/api/review/items" in server and "/api/review/attempt" in server and "def review_items" in (ROOT / "app" / "db.py").read_text("utf-8"))
    check("review/ui", "btn-review" in (ROOT / "web" / "index.html").read_text("utf-8") and "openReviewDrawer" in app)
    check("engine/stress-budget", "self.stress_used >= self.targets[\"stress\"]" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("ui/no-mute", 'id="btn-mute"' not in (ROOT / "web" / "index.html").read_text("utf-8"))
    check("engine/one-question", "One question at a time" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("report/feedback-controls", "reportQuestionFeedbackHtml" in app and "report-qfb-tag" in app)
    check("clarify/button", 'id="btn-clarify"' in (ROOT / "web" / "index.html").read_text("utf-8") and 'btn-clarify").onclick' in app)
    check("clarify/wire", 'msg.type = "clarification"' in app and 'mtype == "clarification"' in server and "async def on_clarification" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("report/no-practice-button", "btn-practice-focus" not in app)
    check("record/failure-retry", "转写失败，请重新说一遍" in app and "S.skipAnswerOnNextFinish = false" in app)
    check("engine/single-turn-weak", "the candidate should hear exactly one interviewer turn" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("clarify/not-answer", "async def on_clarification" in (ROOT / "app" / "engine.py").read_text("utf-8"))
    check("report/no-duplicate-qa-column", '${questions.length ? `<div class="sheet-section"><h4>先看这几题</h4>' not in app)
    check("refine/endpoint", "/api/refine-text" in server and "def refine_text" in server)
    check("refine/ws-roundtrip", 'refined_answer' in app and 'mtype == "refined_answer"' in server and "engine.on_refined_answer" in server)
    check("asr/deepseek-endpoint", "/api/asr/deepseek" in server)
    check("server/record-mode-set", '"record"' in app and "S.asr.transport = S.recordMode" in app)
    share_js = (ROOT / "web" / "share.js").read_text("utf-8")
    # User decision 2026-12-18: fact consistency removed from user-visible UI.
    check(
        "report/fact-section-removed",
        "factSectionHtml" not in app
        and "factBadgeForQuestion" not in app
        and "## 事实一致性" not in app
        and "factLines" not in share_js
        and "factBadge" not in share_js,
    )
    check("auth/token-cookie-port-scoped", "_token_cookie_name" in server and "refreshLocalToken" in app)
    check("voice/worklet-per-context", "workletModules" in app and "workletModulePromise" not in app)
    check("record/preview-preserved", "markPartialUnsubmitted" in app)
    check("review/restore-no-delete-modal", 'showReviewDeleteFeedback("已放回未复习")' not in app)
    check(
        "ws/local-guard",
        "local_guard.allowed_ws_headers" in server and "local_guard.allowed_ws_headers" in (ROOT / "app" / "asr.py").read_text("utf-8"),
    )
    version_text = (ROOT / "VERSION").read_text("utf-8").strip()
    m_js = re.search(r'const\s+APP_VERSION\s*=\s*"([^"]+)"', app)
    m_iss = re.search(r'#define\s+MyAppVersion\s+"([^"]+)"', (ROOT / "packaging" / "xiaochangmian.iss").read_text("utf-8"))
    import json as _json
    manifest_ver = _json.loads((ROOT / "docs" / "updates" / "latest.json").read_text("utf-8")).get("version")
    check(
        "version/sync",
        bool(version_text)
        and (m_js.group(1) if m_js else None) == version_text
        and (m_iss.group(1) if m_iss else None) == version_text
        and manifest_ver == version_text,
        f"VERSION={version_text} js={m_js.group(1) if m_js else None} iss={m_iss.group(1) if m_iss else None} manifest={manifest_ver}",
    )

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED:", ", ".join(r[0] for r in failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
