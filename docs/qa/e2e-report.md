# End-to-End Test Report — Mirror Interview

- Date: 2026-11-11
- Mode: REVIEW / integration verification (no delivery bundle existed, so no PLAN or executor review was applicable)
- Scope: current working tree, isolated server, mock LLM, real browser
- Product code changed during this test: **none**
- Test code added: `tests/e2e.py` (test-only)

## Verdict

**PASS for the automated scope.** No BLOCKER/HIGH findings.

Recommended disposition: `APPROVE_WITH_COMMENTS` — merge/deploy is not blocked, but one manual real-voice/microphone pass remains before calling the release fully verified.

## Environment

| Item | Value |
|---|---|
| Server | isolated uvicorn on a free port, temp `MIRROR_DATA_DIR` |
| LLM | local mock OpenAI-compatible server (`tests/mock_llm.py`) |
| TTS | disabled for deterministic UI/E2E (`MIRROR_TTS=off`) |
| Browser | headless Edge via CDP, 1920×1080 |
| Data | temp directory; **user's real settings/profile/sessions untouched** |
| Regression baseline | `tests/regression.py` |

## Results

### 1. Full WebSocket interview

`tests/e2e.py` starts a real WS session through `app.server` and the current engine:

| Check | Result | Evidence |
|---|---|---|
| Session completes with 3 answers | PASS | `answers=3` |
| Fixed opening is first dialogue | PASS | `['你好，我是今天的面试官。', '先简单介绍一下你自己。']` |
| First line under 5s | PASS | `0.46s` (TTS disabled) |
| Report scored | PASS | `score=64` |
| Report dimensions | PASS | `3` |
| Report per-question data | PASS | `qa=4` |
| Report progress events | PASS | `1` |
| Report persisted to DB | PASS | `/api/sessions/1/report` |
| Session listed | PASS | `/api/sessions` |

### 2. Browser end-to-end

| Check | Result | Evidence |
|---|---|---|
| Setup loads at desktop width | PASS | `1400px` shell, 1920 viewport |
| Start button enabled after profile | PASS | disabled=false |
| End-silence slider 1–10s / 0.1s | PASS | `1000–10000`, step `100` |
| Slider label | PASS | `3.5 秒` |
| Favicon link + served | PASS | 200, non-empty |
| Settings drawer opens/fields exist | PASS | `#set-base`, `#set-key` |
| Bank drawer opens with rows | PASS | 6 rows |
| Call preview renders 2 captions | PASS | 2 |
| Call layout is two columns | PASS | grid columns `482.8px 653.2px` |
| Report preview opens with score/copy | PASS | score `62` |
| Share page renders real session | PASS | 4 QA cards, score `64` |
| Console JS errors | PASS | none on setup/call/report/share |

Screenshots: [e2e-call.png](../shots/e2e-call.png), [e2e-share.png](../shots/e2e-share.png)

### 3. Packaging / launcher

| Check | Result |
|---|---|
| Launcher uses `--start-maximized` | PASS |
| BAT line endings are CRLF only | PASS |
| `favicon.ico` + `icon-192.png` exist | PASS |

### 4. Startup benchmark (real Edge TTS, mock LLM)

`python tools/benchmark_start.py`:

| Scenario | session_started | First audio line | Audio |
|---|---:|---:|---|
| After page prewarm | 0.09s | **0.13s** | yes |
| Second start, fully cached | 0.02s | **0.04s** | yes |

Both fixed opening lines returned. Earlier cold-cache runs were 2.9–4.2s with a timeout fallback at 4s; normal page usage prewarms the fixed audio, so the 5s target is met. Details: [startup-latency.md](../design/startup-latency.md).

### 5. Regression suite

`python tests/regression.py`: **28/28 passed, 0 failed** (TTS preview skipped by design in offline test mode).

## Findings

### LOW-1 — Real microphone / Web Speech path is not covered by automation

- Fact: headless Edge cannot grant a real mic and the E2E session injects text over WebSocket.
- Impact: the actual `getUserMedia` → `SpeechRecognition` → VAD → auto-submit path was not exercised end-to-end in a real browser session.
- Fix / next action: one manual run with a real mic on the desktop app: start interview, answer one question aloud, verify live captions, pause auto-submit, and the "说完了" button.

### LOW-2 — Live server on port 8765 may be stale

- Fact: a server process is already listening on 8765; E2E used its own isolated server. The running process may predate the latest engine/launcher changes.
- Impact: the user may see old behavior until the service restarts.
- Fix / next action: close the app window, run `停止面镜.bat`, then start again; verify first line and icon.

### LOW-3 — In-app report drawer with a real session was not opened in-browser

- Fact: browser E2E opened the demo report drawer and separately verified the real share page with a real session. Driving a real in-browser interview would require mic automation.
- Impact: the `分享版` button inside a real report drawer is not automatically verified.
- Fix / next action: after a manual voice session, open the report and click `分享版` once.

### NOTE — Mock LLM only

No real DeepSeek call was made, intentionally, to avoid cost and user data. Settings/validation/auth error paths are covered by regression tests with mocks. A real-key smoke test remains a manual step.

## Reproduce

```powershell
cd C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview
python tests/e2e.py
python tests/regression.py
python tools/benchmark_start.py
```

## Recommendation

`APPROVE_WITH_COMMENTS`: automated end-to-end and regression checks pass; complete the three manual voice/restart checks above before treating the release as fully verified.
