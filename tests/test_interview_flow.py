"""T01 — interview-core contract tests.

Self-contained: a temp ``MIRROR_DATA_DIR``, a fake Edge TTS layer and a stub
LLM. No server, no network, no real API key, no model download.

Run from the project root:
    python tests/test_interview_flow.py

Exit code 0 = every required contract passed.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Must be set before app.tts/app.db are imported: both resolve data paths at
# import time (the same convention as tests/regression.py).
_DATA_DIR = Path(tempfile.mkdtemp(prefix="mirror-t01-"))
os.environ["MIRROR_DATA_DIR"] = str(_DATA_DIR)
os.environ.setdefault("MIRROR_TTS", "off")

from app import db, engine as eng, question_seed as qs, tts  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))


def section(name: str) -> None:
    print(f"\n== {name} ==")


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------
class FakeSpeak:
    """Replaces app.tts.speak/pregen so tests never touch Edge or the network."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, float, float]] = []
        self.fail_texts: set[str] = set()
        self.fail_all = False
        self.delay = 0.0
        self._saved: tuple | None = None

    def install(self) -> None:
        self._saved = (tts.speak, tts.pregen, tts.pregen_backchannels)
        tts.speak = self.speak
        tts.pregen = self.pregen
        tts.pregen_backchannels = self.pregen_backchannels

    def restore(self) -> None:
        if self._saved:
            tts.speak, tts.pregen, tts.pregen_backchannels = self._saved
            self._saved = None

    async def speak(self, text, voice=tts.DEFAULT_VOICE, rate=1.0, pitch=0.0, *, timeout_s=8.0):
        self.calls.append((text, voice, rate, pitch))
        if self.delay:
            await asyncio.sleep(self.delay)
        key, voice_id = tts.resolve_voice(voice)
        if self.fail_all or text in self.fail_texts:
            return tts.SpeechResult(
                audio_url=None,
                voice=key,
                voice_id=voice_id,
                rate=rate,
                pitch=pitch,
                state="unavailable",
                error_code="timeout",
                error_message="语音合成超时",
                retryable=True,
                elapsed_ms=int(timeout_s * 1000),
                attempts=2,
                cache="miss",
                requested_voice=voice,
            )
        digest = abs(hash((text, voice, rate, pitch))) % 10**8
        return tts.SpeechResult(
            audio_url=f"/audio/fake-{digest}.mp3",
            voice=key,
            voice_id=voice_id,
            rate=rate,
            pitch=pitch,
            state="ready",
            elapsed_ms=4,
            attempts=1,
            cache="miss",
            requested_voice=voice,
        )

    async def pregen(self, texts, voice=tts.DEFAULT_VOICE, rate=1.0, pitch=0.0):
        return None

    async def pregen_backchannels(self, voice=tts.DEFAULT_VOICE, rate=1.0, pitch=0.0):
        return {}


class StubLLM:
    enabled = True
    model = "stub-model"

    def __init__(self, plan: list[dict] | None = None, line: str = "好的，我们继续。", error: Exception | None = None):
        self.plan = plan or []
        self.line = line
        self.error = error
        self.plan_calls = 0
        self.line_calls = 0

    async def chat_json(self, system: str, user: str, **kwargs):
        self.plan_calls += 1
        if self.error:
            raise self.error
        return {"questions": self.plan}

    async def chat(self, system: str, user: str, **kwargs):
        self.line_calls += 1
        if self.error:
            raise self.error
        return self.line


def engine_cfg(**over) -> dict:
    cfg: dict = {
        "role": "产品经理",
        "background": "三年 SaaS 产品经验，负责会员增长，做过零到一项目。",
        "jd": "负责商业化产品规划与落地，主导定价与打包策略。",
        "voice": "yunyang",
        "params": {
            "interrupt_probability": 0.15,
            "harshness": 3,
            "stress_test_probability": 0.15,
            "event_frequency": 0,
            "silence_probability": 0,
        },
        "min_minutes": 60,
        "max_minutes": 120,
        "min_report_seconds": 0,
        "min_report_answers": 1,
        "min_report_chars": 1,
        "rng_seed": 7,
    }
    for key, value in over.items():
        if key == "params":
            cfg["params"] = {**cfg["params"], **value}
        else:
            cfg[key] = value
    return cfg


def new_engine(cfg: dict | None = None, llm=None, sid: int = 1) -> eng.Engine:
    return eng.Engine(sid, engine_cfg(**(cfg or {})), llm)


async def prep(e: eng.Engine) -> list[dict]:
    actions = await e.prepare()
    # Background warmup is not needed by the contract tests; cancel it so the
    # event loop shuts down cleanly.
    if e.warm_task and not e.warm_task.done():
        e.warm_task.cancel()
        try:
            await e.warm_task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    return actions


async def cleanup(e: eng.Engine) -> None:
    for task in (e.plan_task, e.warm_task):
        if task and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass


def lines_of(actions: list[dict]) -> list[dict]:
    return [a for a in actions if a.get("type") == "line"]


LONG = (
    "我负责了会员增长这一块，先做了用户分层，再把试用期从七天改成十四天，"
    "最后重做了付费墙，转化率从百分之八提到百分之十二，整个过程我主导了方案和上线。"
)
VAGUE = "整体来说差不多吧，我之前主要做会员增长，具体细节记得不太清楚，大概就是那些。"


# ---------------------------------------------------------------------------
# Voice contract
# ---------------------------------------------------------------------------
async def test_voice_ready_contract() -> None:
    section("voice: ready contract")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 11})
    try:
        emitted: list[dict] = list(lines_of(await prep(e)))
        e.last_ask_ts -= 30
        emitted += lines_of(await e.on_tick(50000))
        e.last_ask_ts -= 20
        emitted += lines_of(await e.on_answer("我先说结论：先保住付费链路，再补增长功能。", {"speech_ms": 1000}))
        emitted += lines_of(await e._begin_closing("completed"))  # noqa: SLF001 - testing the state machine
        check("voice/lines-emitted", len(emitted) >= 4, f"lines={len(emitted)}")
        bad = []
        for line in emitted:
            speech = line.get("speech")
            if not isinstance(speech, dict):
                bad.append((line.get("kind"), "missing speech"))
                continue
            if speech.get("state") != "ready":
                bad.append((line.get("kind"), "not ready"))
            if line.get("audio_url") != speech.get("audio_url") or not line.get("audio_url"):
                bad.append((line.get("kind"), "audio mirror"))
            if speech.get("voice") != "yunyang" or speech.get("voice_id") != tts.VOICES["yunyang"]["id"]:
                bad.append((line.get("kind"), f"voice={speech.get('voice')}"))
            if line.get("text", "") == "":
                bad.append((line.get("kind"), "empty text"))
        check("voice/all-lines-ready-typed", not bad, repr(bad[:3]))
        kinds = {line.get("kind") for line in emitted}
        check("voice/kinds-cover-flow", {"greeting", "question", "closing_question"} <= kinds, repr(sorted(kinds)))
    finally:
        fake.restore()
        await cleanup(e)


async def test_voice_failure_is_typed() -> None:
    section("voice: typed failure")
    fake = FakeSpeak()
    fake.fail_all = True
    fake.install()
    e = new_engine({"rng_seed": 3})
    try:
        actions = await prep(e)
        lines = lines_of(actions)
        check("voice/failure-two-lines", len(lines) == 2, f"lines={len(lines)}")
        line = lines[0]
        speech = line.get("speech") or {}
        check("voice/failure-state", speech.get("state") == "unavailable", repr(speech.get("state")))
        check("voice/failure-audio-null", line.get("audio_url") is None and speech.get("audio_url") is None)
        check("voice/failure-error-typed", (speech.get("error") or {}).get("code") == "timeout", repr(speech.get("error")))
        check("voice/failure-caption", bool(line.get("text")))
        check("voice/failure-followed-by-listen", actions[-1].get("type") == "listen", repr(actions[-1]))
        # The invariant that used to break R01: no null audio without a speech status.
        for item in actions:
            if item.get("type") == "line":
                check(
                    f"voice/invariant-{item.get('kind')}",
                    isinstance(item.get("speech"), dict) and (item.get("audio_url") is None) == (item["speech"].get("state") == "unavailable"),
                )
    finally:
        fake.restore()
        await cleanup(e)


async def test_voice_disabled_typed() -> None:
    section("voice: disabled mode")
    old = os.environ.get("MIRROR_TTS")
    os.environ["MIRROR_TTS"] = "off"
    e = new_engine({"rng_seed": 3})
    try:
        actions = await prep(e)
        lines = lines_of(actions)
        speech = (lines[0].get("speech") or {}) if lines else {}
        check("voice/disabled-no-raise", len(lines) == 2)
        check("voice/disabled-code", speech.get("state") == "unavailable" and (speech.get("error") or {}).get("code") == "disabled", repr(speech.get("error")))
        check("voice/disabled-audio-null", lines and lines[0].get("audio_url") is None)
    finally:
        if old is None:
            os.environ.pop("MIRROR_TTS", None)
        else:
            os.environ["MIRROR_TTS"] = old
        await cleanup(e)


async def test_voice_fallback_same_voice() -> None:
    section("voice: deterministic fallback")
    stub = StubLLM(
        plan=[
            {"text": "先简单介绍一下你自己。", "competency": "自我认知"},
            {"text": "讲一个你最有成就感的项目。", "competency": "项目复盘"},
            {"text": "如果资源减半，你会先砍哪块？为什么？", "competency": "优先级"},
            {"text": "讲一次你和同事意见不一致的经历。", "competency": "协作"},
            {"text": "你为什么选择我们公司？", "competency": "动机"},
        ],
        line="我们先从一个具体项目开始，你最有成就感的项目是哪一个？",
    )
    fake = FakeSpeak()
    fake.fail_texts = {stub.line}
    fake.install()
    e = new_engine({"rng_seed": 5}, llm=stub)
    try:
        await prep(e)
        e.last_ask_ts -= 20
        actions = await e.on_answer(LONG, {"speech_ms": 4000})
        lines = lines_of(actions)
        check("voice/fallback-line-emitted", bool(lines), repr(actions))
        if lines:
            line = lines[0]
            check(
                "voice/fallback-text",
                line.get("text", "").endswith(e.plan[1].text)
                and "你刚才提到" not in line.get("text", ""),
                repr(line.get("text"))[:120],
            )
            check("voice/fallback-meta", (line.get("meta") or {}).get("fallback_used") is True, repr(line.get("meta")))
            check("voice/fallback-composed-flag", (line.get("meta") or {}).get("composed") is True)
            speech = line.get("speech") or {}
            check("voice/fallback-same-configured-voice", speech.get("state") == "ready" and speech.get("voice") == "yunyang", repr(speech))
    finally:
        fake.restore()
        await cleanup(e)


async def test_startup_budget() -> None:
    section("voice: startup budget")
    fake = FakeSpeak()
    fake.delay = 5.0
    fake.install()
    e = new_engine({"rng_seed": 2, "tts_startup_budget_s": 0.2, "tts_line_budget_s": 0.2})
    try:
        started = time.monotonic()
        actions = await prep(e)
        elapsed = time.monotonic() - started
        check("voice/startup-budget-respected", elapsed < 1.5, f"{elapsed:.2f}s")
        check("voice/startup-fixed-first", [a.get("text") for a in lines_of(actions)][:2] == [eng.GREETING, eng.FIXED_OPENING])
        check("voice/startup-typed-timeout", (lines_of(actions)[0].get("speech") or {}).get("state") == "unavailable")
    finally:
        fake.restore()
        await cleanup(e)


async def test_fast_start_with_slow_plan() -> None:
    section("voice: slow plan does not block start")

    class SlowPlanLLM(StubLLM):
        async def chat_json(self, system, user, **kwargs):
            await asyncio.sleep(3.0)
            return {"questions": self.plan}

    slow = SlowPlanLLM(plan=[{"text": "先简单介绍一下你自己。", "competency": "自我认知"}])
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 2, "tts_startup_budget_s": 0.5, "tts_line_budget_s": 0.5}, llm=slow)
    try:
        started = time.monotonic()
        actions = await prep(e)
        elapsed = time.monotonic() - started
        check("voice/slow-plan-fast-start", elapsed < 1.5, f"{elapsed:.2f}s")
        check("voice/slow-plan-fixed-lines", [a.get("text") for a in lines_of(actions)] == [eng.GREETING, eng.FIXED_OPENING])
    finally:
        fake.restore()
        await cleanup(e)


# ---------------------------------------------------------------------------
# TTS cache / strict API
# ---------------------------------------------------------------------------
class FakeCommunicate:
    mode = "ok"
    written = 0

    def __init__(self, text, voice_id, rate=None, pitch=None):
        self.text = text
        self.voice_id = voice_id

    async def save(self, path: str) -> None:
        dest = Path(path)
        if FakeCommunicate.mode == "partial":
            dest.write_bytes(b"x" * 100)  # below MIN_AUDIO_BYTES
            raise RuntimeError("connection dropped")
        if FakeCommunicate.mode == "slow":
            dest.write_bytes(b"x" * 1000)
            await asyncio.sleep(5)
            return
        dest.write_bytes(b"x" * 1000)
        FakeCommunicate.written += 1


def install_fake_edge_tts() -> object:
    saved = tts.edge_tts.Communicate
    tts.edge_tts.Communicate = FakeCommunicate
    return saved


def restore_fake_edge_tts(saved) -> None:
    tts.edge_tts.Communicate = saved


async def test_tts_atomic_cache() -> None:
    section("tts: atomic cache")
    saved = install_fake_edge_tts()
    old_tts = os.environ.pop("MIRROR_TTS", None)
    try:
        text = "原子缓存测试一。"
        path = tts._cache_path(tts._clean(text), tts.VOICES["yunyang"]["id"], 1.0, 0.0)  # noqa: SLF001
        _safe_remove(path)
        FakeCommunicate.mode = "partial"
        result = await tts.speak(text, "yunyang", 1.0, 0.0, timeout_s=0.5)
        parts = list(tts.AUDIO_DIR.glob("*.part"))
        check("tts/partial-unavailable", result.state == "unavailable", repr(result.error))
        check("tts/partial-no-final-file", not path.exists(), str(path.name))
        check("tts/partial-no-part-file", not parts, repr([p.name for p in parts]))

        FakeCommunicate.mode = "ok"
        result = await tts.speak(text, "yunyang", 1.0, 0.0, timeout_s=2.0)
        check("tts/ok-ready", result.state == "ready" and bool(result.audio_url), repr(result.error))
        check("tts/ok-file-valid", path.exists() and path.stat().st_size >= tts.MIN_AUDIO_BYTES)
        result2 = await tts.speak(text, "yunyang", 1.0, 0.0, timeout_s=2.0)
        check("tts/cache-hit", result2.state == "ready" and result2.cache == "hit" and result2.attempts == 0, f"cache={result2.cache} attempts={result2.attempts}")

        concurrent = [f"并发缓存测试{i}。" for i in range(6)]
        await asyncio.gather(
            tts.pregen(concurrent[:3], "yunyang", 1.0, 0.0),
            tts.pregen(concurrent[3:], "yunyang", 1.0, 0.0),
        )
        concurrent_paths = [
            tts._cache_path(tts._clean(item), tts.VOICES["yunyang"]["id"], 1.0, 0.0)  # noqa: SLF001
            for item in concurrent
        ]
        check(
            "tts/concurrent-pregen",
            all(path.exists() and path.stat().st_size >= tts.MIN_AUDIO_BYTES for path in concurrent_paths)
            and not list(tts.AUDIO_DIR.glob("*.part")),
            repr([(p.name, p.exists()) for p in concurrent_paths]),
        )

        FakeCommunicate.mode = "slow"
        slow_text = "原子缓存超时测试。"
        slow_path = tts._cache_path(tts._clean(slow_text), tts.VOICES["yunyang"]["id"], 1.0, 0.0)  # noqa: SLF001
        _safe_remove(slow_path)
        started = time.monotonic()
        result3 = await tts.speak(slow_text, "yunyang", 1.0, 0.0, timeout_s=0.3)
        elapsed = time.monotonic() - started
        check("tts/timeout-bounded", elapsed < 1.5 and result3.state == "unavailable", f"{elapsed:.2f}s {result3.error}")
        check("tts/timeout-no-residue", not slow_path.exists() and not list(tts.AUDIO_DIR.glob("*.part")))
        check("tts/disabled-typed", await _disabled_result() == "disabled")
        check("tts/synth-strict-raises", await _synth_raises())
        check("tts/invalid-voice-resolves", await _invalid_voice())
    finally:
        restore_fake_edge_tts(saved)
        if old_tts is not None:
            os.environ["MIRROR_TTS"] = old_tts
        FakeCommunicate.mode = "ok"


def _safe_remove(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


async def _disabled_result() -> str:
    old = os.environ.get("MIRROR_TTS")
    os.environ["MIRROR_TTS"] = "off"
    try:
        result = await tts.speak("关闭测试", "yunyang")
        return result.error_code or ""
    finally:
        if old is None:
            os.environ.pop("MIRROR_TTS", None)
        else:
            os.environ["MIRROR_TTS"] = old


async def _synth_raises() -> bool:
    old = os.environ.get("MIRROR_TTS")
    os.environ["MIRROR_TTS"] = "off"
    try:
        await tts.synth("严格模式", "yunyang")
        return False
    except tts.TTSError as exc:
        return exc.code == "disabled"
    finally:
        if old is None:
            os.environ.pop("MIRROR_TTS", None)
        else:
            os.environ["MIRROR_TTS"] = old


async def _invalid_voice() -> bool:
    FakeCommunicate.mode = "ok"
    result = await tts.speak("未知音色测试", "does-not-exist", 1.0, 0.0, timeout_s=2.0)
    return result.state == "ready" and result.voice == tts.DEFAULT_VOICE and result.requested_voice == "does-not-exist"


# ---------------------------------------------------------------------------
# Question bank / gate
# ---------------------------------------------------------------------------
async def test_seed_plan() -> None:
    section("questions: seed bank and plan")
    roles = {"product": "产品经理", "tech": "后端开发工程师", "data": "数据分析师", "general": "运营专员"}
    for cat, role in roles.items():
        plan = qs.plan_for(role, rng=__import__("random").Random(1))
        types = [seed.type for seed in plan]
        check(f"seed/{cat}-size", 6 <= len(plan) <= 8, f"{len(plan)}")
        check(f"seed/{cat}-coverage", {"project", "scenario", "collaboration", "motivation"} <= set(types) and ({"stress", "trap"} & set(types)), repr(types))
        check(f"seed/{cat}-no-reverse-selfintro", not ({"reverse", "self_intro"} & set(types)), repr(types))
        check(f"seed/{cat}-no-duplicate-askpoints", len({tuple(s.ask_points) for s in plan}) == len(plan))
    bad = []
    for seed in qs.SEED_QUESTIONS:
        if qs.validate_question(seed.text):
            bad.append((seed.id, qs.validate_question(seed.text)))
        if not 2 <= len(seed.ask_points) <= 4:
            bad.append((seed.id, "ask_points"))
        if not 1 <= len(seed.followups) <= 2:
            bad.append((seed.id, "followups"))
        if not 60 <= seed.time_budget_s <= 90:
            bad.append((seed.id, "time_budget_s"))
        if not 1 <= seed.difficulty <= 3:
            bad.append((seed.id, "difficulty"))
        for followup in seed.followups:
            if qs.validate_followup(followup):
                bad.append((seed.id, f"followup:{followup}"))
    check("seed/all-valid", not bad, repr(bad[:3]))
    reviewer = qs.reviewer_pattern_questions()
    check("seed/reviewer-patterns", len(reviewer) == 4 and all(s.reviewer_pattern for s in reviewer), f"{len(reviewer)}")
    check("seed/reviewer-no-digits", not any(__import__("re").search(r"\d", s.text) for s in reviewer))
    rows = [qs.to_db_row(s) for s in qs.SEED_QUESTIONS[:3]]
    check("seed/db-row-legacy-columns", all(set(r) == {"text", "competency", "kind", "source"} for r in rows), repr(rows[0]))
    check("seed/from-bank-row", qs.from_bank_row({"id": 1, "text": qs.SEED_QUESTIONS[0].text, "competency": "x"}).id == qs.SEED_QUESTIONS[0].id)
    unknown = qs.from_bank_row({"id": 2, "text": "你平时怎么安排一天的工作？", "competency": "时间管理"})
    check("seed/from-bank-defaults", unknown.source == "bank" and 2 <= len(unknown.ask_points) <= 4)


async def test_question_gate() -> None:
    section("questions: LLM quality gate")
    eng.clear_plan_cache()
    stub = StubLLM(
        plan=[
            {"text": "先简单介绍一下你自己。", "competency": "自我认知"},
            {"text": "讲一个你最有成就感的项目。", "competency": "项目复盘"},
            {"text": "如果资源减半，你会先砍哪块？为什么？", "competency": "优先级"},
            {"text": "讲一次你和同事意见不一致的经历。", "competency": "协作"},
            {"text": "请详细描述一下你在上一家公司从需求调研到上线整个过程中具体负责的每一个环节以及最终结果。", "competency": "项目"},
            {"text": "你当时怎么做的？结果如何？", "competency": "结果"},
            {"text": "你简历里那个 19 条边界的项目是怎么排优先级的？", "competency": "优先级"},
            {"text": "你还有什么想问我的？", "competency": "反问"},
        ]
    )
    e = new_engine({"rng_seed": 1, "background": "做过 19 条边界的项目，负责会员增长。"}, llm=stub)
    try:
        plan = await e._make_plan()  # noqa: SLF001
        check("gate/keeps-valid-questions", e.plan_source == "llm" and len(plan) == 4, f"source={e.plan_source} n={len(plan)}")
        check("gate/no-reverse", all(q.type != "reverse" for q in plan), repr([q.type for q in plan]))
        check(
            "gate/metadata-filled",
            all(2 <= len(q.ask_points) <= 4 and 1 <= len(q.followups) <= 2 and 60 <= q.time_budget_s <= 90 and 1 <= q.difficulty <= 3 for q in plan),
            repr([(q.text[:8], q.ask_points, q.followups) for q in plan]),
        )
        check("gate/no-long-question", all(qs.count_chars(q.text) <= 35 for q in plan))
    finally:
        await cleanup(e)

    eng.clear_plan_cache()
    scarce = StubLLM(
        plan=[
            {"text": "先简单介绍一下你自己。", "competency": "自我认知"},
            {"text": "讲一个你最有成就感的项目。", "competency": "项目复盘"},
            {"text": "请列举你负责过的所有项目，并分析每个项目的成功与失败原因以及你从中学到了什么。", "competency": "项目"},
            {"text": "你当时怎么做的？结果如何？", "competency": "结果"},
        ]
    )
    e2 = new_engine({"rng_seed": 1, "background": "做过 19 条边界的项目，负责会员增长。"}, llm=scarce)
    try:
        plan = await e2._make_plan()  # noqa: SLF001
        check("gate/seed-fallback-on-too-few", e2.plan_source == "seed" and len(plan) >= 6, f"source={e2.plan_source} n={len(plan)}")
        check("gate/seed-fallback-valid", all(not qs.validate_question(q.text) for q in plan))
    finally:
        await cleanup(e2)

    eng.clear_plan_cache()
    broken = StubLLM(error=eng.LLMError("模型返回空内容"))
    e3 = new_engine({"rng_seed": 1, "background": "做过 19 条边界的项目，负责会员增长。"}, llm=broken)
    try:
        plan = await e3._make_plan()  # noqa: SLF001
        check("gate/llm-error-seed-fallback", e3.plan_source == "seed" and len(plan) >= 6, f"source={e3.plan_source} n={len(plan)}")
        check("gate/llm-error-fallback-note", bool(e3.plan_fallback_reason), repr(e3.plan_fallback_reason))
    finally:
        await cleanup(e3)


async def test_interrupt_fragment_not_lost() -> None:
    section("interrupt: pre-interrupt speech survives in the answer")
    e = new_engine({"rng_seed": 7})
    try:
        await prep(e)
        e._answer_fragments.append("我前面已经说了会员增长的核心做法")  # noqa: SLF001
        e.last_ask_ts -= 20
        await e.on_answer("后面补充转化率从 8% 提到 12%。", {"speech_ms": 3000})
        qa = next(q for q in e.qa if q.answered)
        check("fragment/prepended", "我前面已经说了" in qa.answer and "12%" in qa.answer, qa.answer[:160])
        check("fragment/cleared", e._answer_fragments == [], repr(e._answer_fragments))  # noqa: SLF001
    finally:
        await cleanup(e)


async def test_session_memory() -> None:
    section("memory: threads, answer digest, and a real bridge")
    e = new_engine({"rng_seed": 2})
    try:
        await prep(e)
        e.last_ask_ts -= 20
        actions = await e.on_answer("我负责会员增长，把转化率从 8% 提到 12%。", {"speech_ms": 3000})
        lines = lines_of(actions)
        check("memory/recent", bool(e.memory.get("recent")), repr(e.memory.get("recent")))
        check("memory/facts", "8%" in e.memory.get("facts", []) or "12%" in e.memory.get("facts", []), repr(e.memory.get("facts")))
        check("memory/threads", 3 <= len(e.memory.get("threads", [])) <= 5, repr([t.get("title") for t in e.memory.get("threads", [])]))
        ask_lines = [a for a in lines if a.get("kind") == "ask"]
        check(
            "memory/bridge",
            bool(ask_lines) and len(ask_lines[0].get("text") or "") > 5 and "你刚才提到" not in (ask_lines[0].get("text") or ""),
            repr((ask_lines[0].get("text") if ask_lines else "")[:120]),
        )
    finally:
        await cleanup(e)


async def test_bank_quality_audit() -> None:
    section("questions: bank quality audit")
    generic = qs.audit_bank_question("如果资源减半，你会先砍哪块？", source="llm")
    specific = qs.audit_bank_question("虾饺 Bot 的六层提示词，每层分别解决什么问题？", source="llm")
    tricky = qs.audit_bank_question("如果只能保留一个指标，你怎么证明它是最坏情况下也有效的？", source="llm")
    check("audit/generic-kept", generic["keep"] is True, str(generic))
    check("audit/specific-rejected", specific["keep"] is False, str(specific))
    check("audit/tricky-rejected", tricky["keep"] is False, str(tricky))

    before = db.bank_count("audit-test-role")
    db.add_questions(
        [
            {"text": "讲一次你和同事意见不一致的经历。"},
            {"text": "虾饺 Bot 的六层提示词，每层分别解决什么问题？"},
        ],
        "audit-test-role",
    )
    after = db.bank_count("audit-test-role")
    check("audit/db-gate", after == before + 1, f"{before} -> {after}")


async def test_bank_does_not_grow_on_llm_plan() -> None:
    section("questions: generated plans do not grow the bank")
    eng.clear_plan_cache()
    stub = StubLLM(
        plan=[
            {"text": "先简单介绍一下你自己。", "competency": "自我认知"},
            {"text": "讲一个你最有成就感的项目。", "competency": "项目复盘"},
            {"text": "如果资源减半，你会先砍哪块？", "competency": "优先级"},
            {"text": "讲一次你和同事意见不一致的经历。", "competency": "协作"},
        ]
    )
    e = new_engine({"rng_seed": 1}, llm=stub)
    try:
        before = db.bank_count()
        await e._make_plan()  # noqa: SLF001
        after = db.bank_count()
        check("bank/no-growth", after == before, f"{before} -> {after}")
    finally:
        await cleanup(e)


async def test_seed_plan_no_llm() -> None:
    section("questions: seed plan without LLM")
    e = new_engine({"rng_seed": 4, "role": "数据分析师", "jd": "负责指标体系与实验分析。"})
    try:
        plan = await e._make_plan()  # noqa: SLF001
        check("seed/no-llm-source", e.plan_source == "seed", e.plan_source)
        check("seed/no-llm-size", 6 <= len(plan) <= 8, f"{len(plan)}")
        check("seed/no-llm-metadata", all(q.ask_points and q.followups for q in plan))
    finally:
        await cleanup(e)


# ---------------------------------------------------------------------------
# Flow: follow-ups, closing, time budget
# ---------------------------------------------------------------------------
async def test_followup_two_layers() -> None:
    section("flow: two-layer follow-ups")
    stub = StubLLM(
        plan=[
            {"text": "先简单介绍一下你自己。", "competency": "自我认知"},
            {"text": "讲一个你最有成就感的项目。", "competency": "项目复盘"},
            {"text": "如果资源减半，你会先砍哪块？为什么？", "competency": "优先级"},
            {"text": "讲一次你和同事意见不一致的经历。", "competency": "协作"},
            {"text": "你为什么选择我们公司？", "competency": "动机"},
        ]
    )
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 13}, llm=stub)
    try:
        await prep(e)
        e.last_ask_ts -= 20
        await e.on_answer(LONG, {"speech_ms": 6000})  # opening -> question 1
        e.last_ask_ts -= 20
        await e.on_answer(LONG, {"speech_ms": 6000})  # question 1 -> question 2
        e.last_ask_ts -= 20
        acts = await e.on_answer(VAGUE, {"speech_ms": 2000})  # question 2 -> layer 1
        check("followup/layer1-asked", any(a.get("kind") == "probe" for a in lines_of(acts)), repr([a.get("kind") for a in acts]))
        e.last_ask_ts -= 20
        acts = await e.on_answer(VAGUE, {"speech_ms": 2000})
        check("followup/layer2-asked", any(a.get("kind") == "probe" for a in lines_of(acts)), repr([a.get("kind") for a in acts]))
        e.last_ask_ts -= 20
        acts = await e.on_answer(VAGUE, {"speech_ms": 2000})
        check("followup/no-third-layer", not any(a.get("kind") == "probe" for a in lines_of(acts)), repr([a.get("kind") for a in acts]))
        deep = [q for q in e.qa if q.followup_depth >= 2]
        check("followup/depth-recorded", bool(deep), repr([(q.question[:8], q.followup_depth) for q in e.qa]))
        if deep:
            qa = deep[0]
            check("followup/answer-turn-depths", [t.depth for t in qa.turns] == [0, 1, 2], repr([t.depth for t in qa.turns]))
            check("followup/answer-joined", qa.answer == "\n".join(t.text for t in qa.turns))
            check("followup/duration-summed", qa.duration_ms == sum(t.duration_ms for t in qa.turns), f"{qa.duration_ms}")
            check("followup/layer2-hit", e.layer2_hit is True)
    finally:
        fake.restore()
        await cleanup(e)


async def test_closing_flow() -> None:
    section("flow: fixed closing")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 21, "min_minutes": 0.02, "max_minutes": 0.03})
    try:
        await prep(e)
        e.started -= 10  # past max_end -> timeup closing
        e.last_ask_ts -= 20
        actions = await e.on_answer("我简单说两句，之前主要做增长，负责过会员增长和付费墙优化，也做过用户分层。", {"speech_ms": 2000})
        lines = lines_of(actions)
        check("closing/fixed-text", any(a.get("text") == qs.CLOSING_QUESTION for a in lines), repr([a.get("text") for a in lines]))
        check("closing/awaiting-closing", any(a.get("type") == "listen" and a.get("awaiting") == "closing" for a in actions), repr(actions[-1]))
        check("closing/no-ended-before-answer", not any(a.get("type") == "ended" for a in actions))
        check("closing/reverse-qa", e.qa[-1].type == "reverse" and e.qa[-1].question == qs.CLOSING_QUESTION)
        e.last_ask_ts -= 10
        final = await e.on_answer("我想问一下这个岗位的成长路径。", {"speech_ms": 1000})
        final_lines = lines_of(final)
        check("closing/ack-text", any(a.get("text") == qs.CLOSING_ACK for a in final_lines), repr([a.get("text") for a in final_lines]))
        ended = [a for a in final if a.get("type") == "ended"]
        check("closing/exactly-one-ended", len(ended) == 1, repr(ended))
        check("closing/end-event-once", len([ev for ev in e.events if ev["kind"] == "end"]) == 1)
        again = await e.on_hangup()
        check("closing/idempotent-finish", again == [], repr(again))
        check("closing/reverse-answer-recorded", e.qa[-1].answered and "成长路径" in e.qa[-1].answer, repr(e.qa[-1].answer))
    finally:
        fake.restore()
        await cleanup(e)


async def test_closing_skipped_on_hangup_and_abrupt() -> None:
    section("flow: no closing on hangup/abrupt")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 22})
    try:
        await prep(e)
        actions = await e.on_hangup()
        check("closing/hangup-no-question", not any(a.get("kind") == "closing_question" for a in lines_of(actions)))
        check("closing/hangup-ended", any(a.get("type") == "ended" and a.get("reason") == "hangup" for a in actions))
    finally:
        fake.restore()
        await cleanup(e)

    e2 = new_engine({"rng_seed": 23})
    fake2 = FakeSpeak()
    fake2.install()
    try:
        await prep(e2)
        actions = await e2._abrupt_end()  # noqa: SLF001 - simulates the abrupt-end event path
        check("closing/abrupt-no-question", not any(a.get("kind") == "closing_question" for a in lines_of(actions)))
        check("closing/abrupt-end-reason", e2.end_reason == "abrupt" and any(ev["kind"] == "abrupt_end" for ev in e2.events))
    finally:
        fake2.restore()
        await cleanup(e2)


async def test_time_budget_signals() -> None:
    section("flow: 75s warn / 90s cut-off")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 31, "params": {"interrupt_probability": 0, "stress_test_probability": 0}})
    try:
        await prep(e)
        check("budget/nothing-at-74", await e.on_tick(74_000) == [], "tick 74s")
        warn = await e.on_tick(75_000)
        check("budget/one-warn", len(warn) == 1 and warn[0].get("stage") == "warn", repr(warn))
        check("budget/warn-no-line", all(a.get("type") != "line" for a in warn))
        check("budget/warn-once", await e.on_tick(76_000) == [])
        check("budget/nothing-at-89", await e.on_tick(89_000) == [])
        cut = await e.on_tick(90_000)
        check("budget/one-cutoff", len(cut) == 1 and cut[0].get("stage") == "cut_off", repr(cut))
        check("budget/cutoff-no-line", all(a.get("type") != "line" for a in cut))
        check("budget/cutoff-once", await e.on_tick(92_000) == [])
        timed_out = e.qa[-1]
        e.last_ask_ts -= 95
        actions = await e.on_answer("这个回答拖得太久了，我讲了很多细节但没给结论。" * 2, {"speech_ms": 30000})
        check("budget/timeup-marked", timed_out.timeup is True, f"timeup={timed_out.timeup}")
        check("budget/timeup-event", any(ev["kind"] == "timeup" for ev in e.events))
        check("budget/timeup-skips-followup", not any(a.get("kind") == "probe" for a in lines_of(actions)), repr([a.get("kind") for a in actions]))
    finally:
        fake.restore()
        await cleanup(e)


# ---------------------------------------------------------------------------
# Events: cooldown, caps, metadata, pending
# ---------------------------------------------------------------------------
async def test_event_cooldown_gate() -> None:
    section("events: cooldown and caps")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 41})
    try:
        await prep(e)
        check("events/first-allowed", e._event_allowed("interrupt") is True)  # noqa: SLF001
        ev = e._event("interrupt", "at 30000ms", source="budget", phase="answer")  # noqa: SLF001
        check("events/metadata", {"id", "kind", "family", "source", "ts", "at_epoch", "question_index", "qa_index", "phase"} <= set(ev), repr(sorted(ev)))
        check("events/family-pressure", ev["family"] == "pressure")
        check("events/jitter-range", 45.0 <= e._next_pressure_gap <= 45.0 * 1.25, f"{e._next_pressure_gap:.2f}")
        check("events/per-turn-cap", e._high_this_turn == 1 and e._event_allowed("stress") is False)  # noqa: SLF001
        e._high_this_turn = 0  # noqa: SLF001 - simulate the next answer turn
        e._last_high_epoch = time.time() - 10  # noqa: SLF001
        check("events/pressure-gap-blocks", e._event_allowed("stress") is False)  # noqa: SLF001
        e._last_high_epoch = time.time() - 60  # noqa: SLF001
        e._last_kind_epoch["interrupt"] = time.time() - 10  # noqa: SLF001
        e.qa[-1].events.clear()  # noqa: SLF001 - isolate the same-kind check
        check("events/same-kind-blocks", e._event_allowed("interrupt") is False)  # noqa: SLF001
        e._last_kind_epoch["interrupt"] = time.time() - 130  # noqa: SLF001
        check("events/allowed-after-gaps", e._event_allowed("interrupt") is True)  # noqa: SLF001
        phone_gap = e._next_kind_gap.get("phone", e._next_pressure_gap)  # noqa: SLF001
        check("events/long-kind-gap-config", phone_gap > 0 and e._event_summary()["cooldowns"]["same_kind"]["phone"] == 180.0, repr(phone_gap))
    finally:
        fake.restore()
        await cleanup(e)


async def test_event_budget_end_to_end() -> None:
    section("events: interrupt budget + metadata + stress")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 43, "min_minutes": 60, "max_minutes": 120})
    try:
        await prep(e)
        e.last_ask_ts -= 50
        tick = await e.on_tick(50_000)
        interrupt_lines = [a for a in lines_of(tick) if a.get("kind") == "interrupt"]
        check("events/tick-interrupt", len(interrupt_lines) == 1, repr([a.get("kind") for a in tick]))
        # An in-answer interrupt must not reset the question clock to the
        # interrupt line's completion time; that race made Q1 report 0s.
        check("events/interrupt-keeps-clock", e.last_ask_ts < time.time() - 20, f"{e.last_ask_ts}")
        ev = e.events[-1]
        check("events/interrupt-source", ev["kind"] == "interrupt" and ev["source"] in ("budget", "overtime", "off_topic"), repr(ev))
        check("events/interrupt-count", e.interrupt_used_count == 1)
        e.last_ask_ts -= 20
        e._last_high_epoch = time.time() - 60  # noqa: SLF001 - let the next budget event through
        await e.on_answer(LONG, {"speech_ms": 4000})
        # second answer, then the guaranteed stress budget is due (session >105s)
        e.started -= 120
        e._last_high_epoch = time.time() - 60  # noqa: SLF001
        e._high_this_turn = 0  # noqa: SLF001
        e.last_ask_ts -= 20
        actions = await e.on_answer(LONG, {"speech_ms": 4000})
        stress = [a for a in lines_of(actions) if a.get("kind") == "stress"]
        check("events/stress-asked", len(stress) == 1, repr([a.get("kind") for a in actions]))
        stress_qs = [q for q in e.qa if q.type == "stress"]
        check("events/stress-own-qa", len(stress_qs) == 1 and stress_qs[0].parent_qa_index is not None, repr([(q.type, q.parent_qa_index) for q in e.qa]))
        check("events/stress-event", any(ev["kind"] == "stress" for ev in e.events))
        summary = e._event_summary()  # noqa: SLF001
        check("events/budget-used", summary["budget"]["interrupt"]["used"] == 1 and summary["budget"]["stress"]["used"] == 1, repr(summary["budget"]))
        check("events/summary-mode", summary["budget"]["mode"] == "standard", repr(summary["budget"]))
        check("events/pending-at-end-shape", isinstance(summary["pending_at_end"], list))
    finally:
        fake.restore()
        await cleanup(e)


async def test_pending_and_end_deferral() -> None:
    section("events: pending + bounded end deferral")
    e = new_engine({"rng_seed": 51, "max_minutes": 0.05})
    try:
        e.pending["stress"] = True
        e.started -= 5
        check("events/end-defers-for-pending", e._should_end() is None)  # noqa: SLF001
        e.started -= 120  # beyond max_end + 60s deferral
        reason = e._should_end()  # noqa: SLF001
        check("events/end-at-bound", reason == "timeup", repr(reason))
        summary = e._event_summary()  # noqa: SLF001
        check("events/pending-recorded-at-end", any(row["kind"] == "stress" for row in summary["pending_at_end"]), repr(summary["pending_at_end"]))
    finally:
        await cleanup(e)


async def test_rng_determinism() -> None:
    section("events: deterministic RNG")
    a = new_engine({"rng_seed": 99})
    b = new_engine({"rng_seed": 99})
    try:
        check("rng/force-threshold", a.interrupt_force_ms == b.interrupt_force_ms, f"{a.interrupt_force_ms} vs {b.interrupt_force_ms}")
        check("rng/plan-shape", [q.text for q in a.plan] == [] and [q.text for q in b.plan] == [])
        plan_a = await a._make_plan()  # noqa: SLF001
        plan_b = await b._make_plan()  # noqa: SLF001
        check("rng/seed-plan-identical", [q.text for q in plan_a] == [q.text for q in plan_b])
        check("rng/force-threshold-range", 45000 <= a.interrupt_force_ms <= 60000, str(a.interrupt_force_ms))
    finally:
        await cleanup(a)
        await cleanup(b)


# ---------------------------------------------------------------------------
# Report + ASR
# ---------------------------------------------------------------------------
async def test_report_contract() -> None:
    section("report: additive T01 fields")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 61})
    try:
        await prep(e)
        e.last_ask_ts -= 20
        await e.on_answer(LONG, {"speech_ms": 6000, "long_pause_count": 1, "f0_std_st": 2.4, "rms_cv": 0.35, "latency_ms": 900})
        e.last_ask_ts -= 20
        await e.on_answer(LONG, {"speech_ms": 6000})
        report = await e.get_report()
        legacy = {"insufficient", "score", "duration_sec", "end_reason", "questions_asked", "answers", "total_chars", "events", "qa", "transcript", "source", "disclaimer"}
        check("report/legacy-keys", legacy <= set(report), repr(sorted(legacy - set(report))))
        added = {"voice", "event_summary", "question_stats", "plan_source", "pressure_mode", "closing_reason"}
        check("report/new-keys", added <= set(report), repr(sorted(added - set(report))))
        check("report/json-roundtrip", json.loads(json.dumps(report, ensure_ascii=False))["score"] == report["score"])
        qa0 = report["qa"][0]
        check("report/qa-legacy", {"question", "answer", "duration_ms"} <= set(qa0))
        check("report/qa-rich", {"type", "ask_points", "followups", "answer_turns", "timeup", "event_ids", "attempt", "parent_index", "layer"} <= set(qa0), repr(sorted(qa0)))
        check("report/question-stats", {"main", "stress", "reverse", "followup_turns", "timeup_questions"} <= set(report["question_stats"]))
        check("report/voice-block", report["voice"]["configured"] == "yunyang" and report["voice"]["voice_id"] == tts.VOICES["yunyang"]["id"])
        dims = report.get("dimensions") or []
        check("report/dimensions-preserved", len(dims) >= 3 and "表达" in [d.get("name") for d in dims], repr([d.get("name") for d in dims]))

        insufficient = new_engine({"rng_seed": 62, "min_report_seconds": 9999})
        insufficient_fake = FakeSpeak()
        insufficient_fake.install()
        try:
            await prep(insufficient)
            await insufficient.on_answer("太短。")
            rep = await insufficient.get_report()
            check("report/insufficient-legacy", rep["insufficient"] is True and rep["score"] is None)
            check("report/insufficient-additive", {"voice", "event_summary", "question_stats"} <= set(rep) and rep["qa"][0]["type"] == "self_intro")
        finally:
            insufficient_fake.restore()
            await cleanup(insufficient)
    finally:
        fake.restore()
        await cleanup(e)


async def test_asr_retained() -> None:
    section("asr: additive object retained")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 71})
    try:
        await prep(e)
        asr = {
            "raw": "嗯我这个项目主要是做增长",
            "normalized": "我这个项目主要是做增长",
            "corrections": [{"from": "称场", "to": "增长"}],
            "filler_spans": [{"start": 0, "end": 1, "word": "嗯"}],
            "stats": {"duration_ms": 4200},
            "engine": "faster-whisper",
        }
        e.last_ask_ts -= 20
        await e.on_answer("我这个项目主要是做增长。", {"speech_ms": 4200}, None, asr)
        qa = next(q for q in e.qa if q.answered)
        check("asr/turn-retained", qa.turns and qa.turns[0].asr == asr, repr(qa.turns[0].asr if qa.turns else None))
        report = await e.get_report()
        check("asr/report-retained", report["qa"][0]["answer_turns"][0].get("asr") == asr, repr(report["qa"][0].get("asr")))
        # Old clients (no asr) still work.
        e2 = new_engine({"rng_seed": 72})
        fake2 = FakeSpeak()
        fake2.install()
        try:
            await prep(e2)
            e2.last_ask_ts -= 20
            await e2.on_answer("没有 asr 的旧客户端回答。", {"speech_ms": 1000})
            answered = next(q for q in e2.qa if q.answered)
            check("asr/old-client-compatible", answered.turns[0].asr is None)
        finally:
            fake2.restore()
            await cleanup(e2)
    finally:
        fake.restore()
        await cleanup(e)


async def test_prompt_language_and_no_plan_reuse() -> None:
    section("prompt: no forced bridge, no same-plan reuse")
    stress = eng.Question("如果这次面试没过，你觉得主要原因会是什么？", type="stress")
    normal = eng.Question("你刚才提到的项目，最难的部分是什么？", type="project")
    e = new_engine({"rng_seed": 71})
    try:
        e.plan = [stress, normal]
        e.qi = 0
        e.memory["recent"] = [{"question": "你负责什么？", "answer": "我负责权限和审计。", "thread": "项目深挖"}]
        stress_line = e._template_line("stress", stress.text)  # noqa: SLF001
        check("prompt/stress-no-fake-bridge", "明白" not in stress_line and "你刚才" not in stress_line, stress_line)
        e.qi = 1
        normal_line = e._template_line("ask", normal.text)  # noqa: SLF001
        check("prompt/topic-switch-no-forced-quote", not normal_line.startswith("你刚才") and "换个" in normal_line, normal_line)

        class PlanLLM:
            model = "mock"
            enabled = True
            def __init__(self) -> None:
                self.calls = 0
            async def chat_json(self, system, user, **kwargs):
                self.calls += 1
                return {"questions": [
                    {"text": "请介绍一个你做过的项目。", "competency": "项目", "type": "project", "ask_points": ["背景", "动作"], "followups": ["结果呢"], "difficulty": 2, "time_budget_s": 75},
                    {"text": "你如何验证需求？", "competency": "需求", "type": "product", "ask_points": ["方法", "验证"], "followups": ["反例"], "difficulty": 2, "time_budget_s": 75},
                    {"text": "讲一次跨团队冲突。", "competency": "协作", "type": "behavior", "ask_points": ["冲突", "处理"], "followups": ["复盘"], "difficulty": 2, "time_budget_s": 75},
                    {"text": "你如何看权限设计？", "competency": "合规", "type": "product", "ask_points": ["边界", "风险"], "followups": ["演练"], "difficulty": 2, "time_budget_s": 75},
                ]}
        llm = PlanLLM()
        eng.clear_plan_cache()
        a = new_engine(llm=llm)
        b = new_engine(llm=llm)
        try:
            await a._make_plan()  # noqa: SLF001
            await b._make_plan()  # noqa: SLF001
            check("prompt/plan-cache-not-reused-across-sessions", llm.calls == 2, f"calls={llm.calls}")
        finally:
            await cleanup(a)
            await cleanup(b)
    finally:
        await cleanup(e)


async def test_voice_normalisation() -> None:
    section("voice: requested vs configured")
    fake = FakeSpeak()
    fake.install()
    e = new_engine({"rng_seed": 81, "voice": "not-a-voice"})
    try:
        await prep(e)
        report = await e.get_report()
        check("voice/invalid-key-normalised", e.voice == "yunyang" and e.voice_requested == "not-a-voice", f"{e.voice_requested}->{e.voice}")
        check("voice/report-requested-actual", report["voice"]["requested"] == "not-a-voice" and report["voice"]["configured"] == "yunyang")
    finally:
        fake.restore()
        await cleanup(e)


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
TESTS = [
    ("voice-ready", test_voice_ready_contract),
    ("voice-failure", test_voice_failure_is_typed),
    ("voice-disabled", test_voice_disabled_typed),
    ("voice-fallback", test_voice_fallback_same_voice),
    ("startup-budget", test_startup_budget),
    ("slow-plan-start", test_fast_start_with_slow_plan),
    ("tts-cache", test_tts_atomic_cache),
    ("seed-plan", test_seed_plan),
    ("question-gate", test_question_gate),
    ("interrupt-fragment", test_interrupt_fragment_not_lost),
    ("session-memory", test_session_memory),
    ("bank-no-growth", test_bank_does_not_grow_on_llm_plan),
    ("bank-audit", test_bank_quality_audit),
    ("seed-no-llm", test_seed_plan_no_llm),
    ("followups", test_followup_two_layers),
    ("closing", test_closing_flow),
    ("closing-skip", test_closing_skipped_on_hangup_and_abrupt),
    ("time-budget", test_time_budget_signals),
    ("event-cooldown", test_event_cooldown_gate),
    ("event-budget", test_event_budget_end_to_end),
    ("event-pending", test_pending_and_end_deferral),
    ("rng", test_rng_determinism),
    ("prompt-language", test_prompt_language_and_no_plan_reuse),
    ("report", test_report_contract),
    ("asr", test_asr_retained),
    ("voice-normalisation", test_voice_normalisation),
]


async def run_all() -> int:
    db.init()
    for name, fn in TESTS:
        try:
            await fn()
        except Exception as exc:  # noqa: BLE001 - a crashed case must fail the suite
            RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))
            print(f"[FAIL] {name} — {type(exc).__name__}: {exc}")
            traceback.print_exc()
    failed = [row for row in RESULTS if not row[1]]
    print("\n" + "=" * 60)
    print(f"{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed, {len(failed)} failed")
    if failed:
        print("FAILED:")
        for name, _, detail in failed:
            print(f"  - {name}: {detail[:220]}")
        return 1
    return 0


def main() -> int:
    code = 1
    try:
        code = asyncio.run(run_all())
    except Exception:  # noqa: BLE001
        print("FATAL:", traceback.format_exc())
    finally:
        shutil.rmtree(_DATA_DIR, ignore_errors=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
