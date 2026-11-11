# 有谱 YOUPU — Final Acceptance (automated scope)

Date: 2026-11-12
Integration branch: `delivery/feedback-round`
Integration tip: `eea7f02`
Automated verdict: **PASS**. Manual voice/model/trademark gates remain.

## What changed

- Voice: typed speech contract on every interviewer line; stress/probe/interrupt wording falls back to prewarmed deterministic text in the configured Edge voice; atomic TTS cache; no untyped null audio.
- Events: 45s high-salience / 90s same-kind / 180s phone-network cooldowns, per-answer and per-question caps, pending budgets, seeded RNG.
- Flow/questions: fixed closing question with reverse-question turn, two-layer follow-ups, 75s warn + 90s cut-off, 40-question structured seed bank.
- ASR: local faster-whisper `small` CPU-int8 backend, WS streaming + raw-body HTTP fallback, live stable-prefix partials, raw/normalized transcript + corrections/filler spans, no Web Speech, memory-only audio; frontend capture, 90s flush, text-input fallback, target fields.
- Scoring: v2 report with 答对没 45 / 说清没 40 / 说住没 15, per-question relevance/first-sentence/duration/timeup/facts/clues/correction/closing/follow-up/banned words/attempts, anchors, baseline (city/years/salary → 62/66/70/74/78; personal median), legacy v1 compatibility.
- History: `/api/sessions` pagination + `/api/trend`, dedicated history screen, SVG overall trend + block sparklines + data-sourced reference lines, legacy labels.
- Brand: 有谱 / YOUPU / 心里有谱，上场不慌。, route A functional tool, brand page, icons, README/launchers; clean cut, no pricing code.

## Automated results

| Suite | Result |
|---|---|
| `tests/test_interview_flow.py` | **140/140** |
| `tests/test_asr_backend.py` | **40/40** (real-model case skips; runtime absent) |
| `tests/test_scoring_v2.py` | **216/216** |
| `tests/test_history_backend.py` | **144/144** |
| `tests/test_ui_asr.py` | **58/58** |
| `tests/test_ui_history_report.py` | **122/122** |
| `tests/test_ui_brand.py` | **143/143** |
| `tests/regression.py` | **28/28** |
| `tests/e2e.py` | **29/29** |
| `tools/benchmark_start.py` | first line **0.31s** after prewarm / **0.14s** cached, audio yes |

ASR wiring spot check: a `user_utterance` carrying an `asr` object is persisted in `qa[].asr` and `answer_turns[].asr` through the real WS server.

Mock LLM now returns v2 per-question/session payloads, so E2E exercises the v2 parser.

## Known limitations / manual gates

1. **Real local Whisper model** is not installed on this machine (no `faster-whisper`, model absent, Hugging Face unreachable). The code and stub tests pass; install + real audio is a manual gate:
   `pip install -r requirements-asr.txt` → `python -m app.asr --install` (allow download / mirror) → real 30–60s Chinese answer.
2. **Real microphone / AudioWorklet** path is not automated; ScriptProcessor is tested. Need one manual real-mic run: permission, live partials, VAD auto-submit, 90s flush, text fallback.
3. **Real DeepSeek key** not used in tests; real per-question scoring quality is unverified.
4. **First-vs-retry is degraded**: `attempt` is always 1; follow-up layers are scored separately; literal re-ask is not emitted.
5. **Timeup** has a fixed 8-point held_up penalty plus a timeup sub-dimension; documented as intentional, but worth confirming on a fixture.
6. **有谱 trademark risk**: class-42 registration and a known music app; formal search required before launch; fallback 小场面.
7. Browser screenshots now show the new brand; the old name remains only in historical docs/archive/internal title strings.

## Not done in this round

- Payments/pricing/checkout (packaging route A only).
- Mobile layout.
- Real-model accuracy calibration / 5–10 real sessions baseline calibration.
- Optional setup “recent session” line (chip + dedicated screen shipped).

## Recommendation

`APPROVE_WITH_COMMENTS`: automated scope is green. Complete the three manual gates (real mic, local Whisper model, real key) and trademark search before public launch.
