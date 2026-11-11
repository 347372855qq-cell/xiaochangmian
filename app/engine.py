"""Mirror Interview engine.

Design goals (from product brief):
  * Realistic, *voice-first* interview: hidden progress, hidden total duration,
    interviewer decides when to stop, attitude only conveyed by wording/prosody.
  * Adjustable "pressure index": interrupt probability / harshness 1-5 /
    stress-test probability / unexpected-event frequency.
  * Self-building question bank: every generated plan is persisted and mixed
    into future sessions for the same role.
  * Works with zero API keys (scripted interviewer) and with an OpenAI-compatible
    LLM (DeepSeek / OpenAI / ...).

Behaviour contract added by T01:
  * every interviewer line carries a typed ``speech`` object (configured Edge
    voice or typed ``unavailable``), and the preferred LLM wording always has a
    pre-warmed deterministic fallback in the same voice;
  * pressure events share one gate (45s / 90s / 180s cooldowns, per-answer and
    per-question caps, pending guaranteed events) and use an injectable RNG;
  * the question flow has a fixed closing question, a two-layer follow-up
    ladder, per-answer 75s/90s ``time_budget`` signals and rich QA metadata.
"""
from __future__ import annotations

import asyncio
import hashlib
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import db, question_seed, tts
from .llm import LLM, LLMError

FILLER_WORDS = [
    "嗯", "呃", "额", "那个", "这个", "就是", "然后", "就是说", "怎么说呢",
    "其实", "可能", "应该", "反正", "差不多", "之类的",
]

# The first question is fixed and synthesized immediately; the rest of the plan
# is generated in the background while the candidate answers the self-intro.
GREETING = "你好，我是今天的面试官。"
FIXED_OPENING = "先简单介绍一下你自己。"

# Fixed closing pair (exact text from the requirement); the closing question is
# never LLM-composed, so it cannot drift and can be pre-synthesized.
CLOSING_QUESTION = question_seed.CLOSING_QUESTION
CLOSING_ACK = question_seed.CLOSING_ACK

# Backward-compatible aliases: the pools moved to app/question_seed.py so they
# can be pre-warmed and validated without importing the engine.
STRESS_QUESTIONS = question_seed.STRESS_QUESTIONS
PROBE_FOCUS = question_seed.PROBE_FOCUS
INTERRUPT_LINES = question_seed.INTERRUPT_LINES

# ---------------------------------------------------------------------------
# Event gate constants (OQ-11 recommendation A, fixed by decisions D-16/D-30)
# ---------------------------------------------------------------------------
EVENT_FAMILIES: dict[str, str] = {
    "interrupt": "pressure",
    "stress": "pressure",
    "phone": "unexpected",
    "network": "unexpected",
    "probe": "probe",
    "timeup": "time",
    "time_budget": "time",
    "silence": "system",
    "closing": "system",
    "end": "system",
    "barge_in": "system",
    "abrupt_end": "system",
}
HIGH_SALIENCE_FAMILIES = ("pressure", "unexpected")
COOLDOWN_PRESSURE_S = 45.0
COOLDOWN_SAME_KIND_S = 90.0
COOLDOWN_LONG_KIND_S = {"phone": 180.0, "network": 180.0}
COOLDOWN_JITTER = (1.0, 1.25)
PENDING_MAX_DEFER_S = 60.0
MIN_INTERRUPT_ANSWER_MS = 18_000
INTERRUPT_FORCE_RANGE_MS = (22_000, 28_000)
TIME_REMINDER_MS = 75_000
TIME_CUTOFF_MS = 90_000
CLOSING_TIMEOUT_S = 60.0
MAX_SPOKEN_LINE_CHARS = 60

MODE_TARGETS: dict[str, dict[str, int]] = {
    "gentle": {"interrupt": 0, "stress": 0, "unexpected": 0},
    "standard": {"interrupt": 1, "stress": 1, "unexpected": 1},
    "pressure": {"interrupt": 2, "stress": 2, "unexpected": 1},
}


def derive_pressure_mode(interrupt_p: float, stress_p: float, event_p: float, explicit: str | None = None) -> str:
    """Map the three existing preset probabilities to a pressure mode.

    The UI does not send a mode today (plan OQ-11), so the thresholds mirror the
    gentle/standard/pressure presets in ``web/app.js``.
    """
    if explicit in MODE_TARGETS:
        return explicit
    if interrupt_p <= 0.05 and stress_p <= 0.05 and event_p <= 0.10:
        return "gentle"
    if interrupt_p >= 0.30 or stress_p >= 0.25 or event_p >= 0.30:
        return "pressure"
    return "standard"


# ---------------------------------------------------------------------------
# plan generation prompts
# ---------------------------------------------------------------------------
PLAN_SYSTEM = """你是一位资深面试官。请根据候选人的背景和目标岗位 JD，生成一场真实面试的问题计划。
要求：
1. 6-9 道题，覆盖：自我介绍、经历深挖、能力/专业题、协作或抗压、动机匹配。
2. 问题必须口语化、具体、可回答；不要出现「请列举」「请分析」这种书面语。
3. 每道主问题不超过 35 个字，一句话只问一件事，不要报简历或 JD 里的数字。
4. 每题给一个 competency（考察点，4-8 字）。
5. 结合候选人背景与 JD 的具体线索（项目、行业、技能）出题，不要泛泛而谈。
6. 可选字段：type（project/scenario/collaboration/stress/trap/motivation）、
   ask_points（2-4 个短句）、followups（1-2 个追问）、difficulty（1-3）、time_budget_s（60-90）。
7. 不要生成「你还有什么想问我的」这类反问：收尾反问是固定的，由系统单独提出。
8. 只输出 JSON，格式：
{"questions":[{"text":"...","competency":"...","kind":"normal","type":"project","ask_points":["...","..."],"followups":["..."],"difficulty":2,"time_budget_s":75}]}
kind 只能是 normal 或 stress，最多 1 道 stress（如「如果这次没过你觉得原因是什么」）。"""

PLAN_USER = """目标岗位：{role}
候选人背景：
{background}

岗位 JD：
{jd}

请生成问题计划。"""

LINE_SYSTEM = """你是一场真实面试的面试官，正在和候选人语音通话。
必须遵守：
1. 只说 1-2 句口语化的中文，像真人说话；不要用 Markdown、列表、括号注释。
2. 绝不评价候选人、绝不给分数、绝不透露面试进度或还剩多久、绝不透露是否通过。
3. 不要复述候选人的整段回答；可以简短回应（嗯 / 好 / 明白）后继续。
4. 语气必须符合给定的人设与严厉程度。
5. 只输出你要说的话本身，不要加引号或「面试官：」。
6. 如果上下文给了「声音线索」，只用来调整你的反应，绝对不要说破（不要说“你听起来很紧张”）。"""

LINE_USER = """人设：{persona}
严厉程度（1 温和 - 5 严厉）：{harshness}
当前任务：{task}
上下文：
{context}
请输出你这句要说的话。"""

TASK_HINTS = {
    "ask_first": "这是开场：先简短问候，再提出第一个问题。",
    "ask": "提出下一个问题（可以先用一句很短的话过渡）。",
    "probe": "针对候选人刚才的回答追问一个更具体的点，不要换话题。",
    "interrupt": "打断候选人，要求他先把结论说清楚（你正在打断他）。",
    "stress": "问一个带压力的追问或质疑（不是人身攻击）。",
    "ack_resume": "表示知道了，并把话题拉回原来的问题。",
    "closing_question": "询问候选人有没有想问你的问题，然后结束。",
    "closing_ack": "对候选人的反问表示感谢，简短收尾。",
}

# Plan cache: same role/background/JD does not need a fresh LLM plan every time.
# The UI pre-warms this after the profile changes, so "开始面试" can skip the plan call.
_PLAN_CACHE: dict[str, tuple[float, list[dict], str]] = {}
_PLAN_TTL = 1800.0


def _plan_key(role: str, background: str, jd: str, model: str) -> str:
    raw = f"{model}\x1f{role}\x1f{background}\x1f{jd}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


def _plan_cache_get(key: str) -> tuple[list[Question], str] | None:
    item = _PLAN_CACHE.get(key)
    if not item:
        return None
    ts, rows, source = item
    if time.time() - ts > _PLAN_TTL:
        _PLAN_CACHE.pop(key, None)
        return None
    return [_question_from_dict(r) for r in rows], source


def _plan_cache_put(key: str, plan: list[Question], source: str) -> None:
    _PLAN_CACHE[key] = (time.time(), [_question_to_dict(q) for q in plan], source)
    # keep the in-memory cache small
    if len(_PLAN_CACHE) > 12:
        oldest = min(_PLAN_CACHE.items(), key=lambda kv: kv[1][0])[0]
        _PLAN_CACHE.pop(oldest, None)


def clear_plan_cache() -> None:
    """Settings change (key/model) or tests may need a fresh plan."""
    _PLAN_CACHE.clear()


async def prewarm_plan(role: str, background: str, jd: str, llm: LLM | None) -> bool:
    """Generate/cache a plan without creating a session (used by /api/prewarm)."""
    if not llm or not llm.enabled:
        return False
    probe = Engine(-1, {"role": role, "background": background, "jd": jd}, llm)
    try:
        await probe._make_plan()  # noqa: SLF001 - intentional warm-up
        return True
    except Exception:  # noqa: BLE001 - warm-up is best effort
        return False


# ---------------------------------------------------------------------------
# Question / answer model
# ---------------------------------------------------------------------------
@dataclass
class Question:
    text: str
    competency: str = ""
    kind: str = "normal"
    type: str = "project"
    ask_points: list[str] = field(default_factory=list)
    skill: str = ""
    difficulty: int = 2
    time_budget_s: int = 75
    followups: list[str] = field(default_factory=list)
    leak_risk: str = "low"
    source: str = "seed"
    seed_id: str | None = None

    def to_seed_question(self) -> question_seed.SeedQuestion:
        return question_seed.SeedQuestion(
            id=self.seed_id or f"q-{self.text[:8]}",
            text=self.text,
            type=self.type,
            competency=self.competency,
            skill=self.skill,
            difficulty=self.difficulty,
            time_budget_s=self.time_budget_s,
            ask_points=tuple(self.ask_points),
            followups=tuple(self.followups),
            leak_risk=self.leak_risk,
            source=self.source,
        )


def _question_to_dict(q: Question) -> dict:
    return {
        "text": q.text,
        "competency": q.competency,
        "kind": q.kind,
        "type": q.type,
        "ask_points": list(q.ask_points),
        "skill": q.skill,
        "difficulty": q.difficulty,
        "time_budget_s": q.time_budget_s,
        "followups": list(q.followups),
        "leak_risk": q.leak_risk,
        "source": q.source,
        "seed_id": q.seed_id,
    }


def _question_from_dict(row: dict) -> Question:
    return Question(
        text=str(row.get("text") or ""),
        competency=str(row.get("competency") or ""),
        kind=str(row.get("kind") or "normal"),
        type=str(row.get("type") or "project"),
        ask_points=list(row.get("ask_points") or []),
        skill=str(row.get("skill") or ""),
        difficulty=int(row.get("difficulty") or 2),
        time_budget_s=int(row.get("time_budget_s") or 75),
        followups=list(row.get("followups") or []),
        leak_risk=str(row.get("leak_risk") or "low"),
        source=str(row.get("source") or "seed"),
        seed_id=row.get("seed_id"),
    )


@dataclass
class AnswerTurn:
    text: str
    duration_ms: int = 0
    asked_at: float = 0.0
    answered_at: float = 0.0
    depth: int = 0
    metrics: dict | None = None
    interrupted: bool = False
    asr: dict | None = None


@dataclass
class QA:
    question: str
    answer: str = ""
    asked_at: float = 0.0
    duration_ms: int = 0
    events: list[str] = field(default_factory=list)
    metrics: dict | None = None
    type: str = "main"
    ask_points: list[str] = field(default_factory=list)
    skill: str = ""
    difficulty: int = 2
    time_budget_s: int = 75
    followups: list[str] = field(default_factory=list)
    followup_depth: int = 0
    timeup: bool = False
    cut_off: bool = False
    reminder_sent: bool = False
    parent_qa_index: int | None = None
    question_index: int = 0
    attempt: int = 1
    turns: list[AnswerTurn] = field(default_factory=list)
    event_ids: list[str] = field(default_factory=list)
    answered: bool = False
    interrupted_pending: bool = False

    @property
    def interrupted(self) -> bool:
        return bool(self.interrupted_pending) or "interrupt" in self.events

    def add_turn(self, turn: AnswerTurn) -> None:
        self.turns.append(turn)
        self.answer = "\n".join(t.text for t in self.turns)
        self.duration_ms = sum(t.duration_ms for t in self.turns)
        if turn.metrics and self.metrics is None:
            self.metrics = turn.metrics


class Engine:
    def __init__(self, session_id: int, cfg: dict, llm: LLM | None):
        self.sid = session_id
        self.cfg = cfg
        self.llm = llm
        self.role = (cfg.get("role") or "通用岗位").strip()
        self.background = (cfg.get("background") or "").strip()
        self.jd = (cfg.get("jd") or "").strip()
        self.params = cfg.get("params") or {}

        # One configured voice per session. An invalid saved key is normalised
        # once here; the report keeps requested vs actual so a mismatch is
        # visible instead of silently switching mid-session.
        self.voice_requested = str(cfg.get("voice") or tts.DEFAULT_VOICE)
        self.voice, self.voice_id = tts.resolve_voice(self.voice_requested)

        self.harshness = max(1, min(5, int(self.params.get("harshness", 3))))
        self.interrupt_p = max(0.0, min(1.0, float(self.params.get("interrupt_probability", 0.15))))
        self.stress_p = max(0.0, min(1.0, float(self.params.get("stress_test_probability", 0.15))))
        self.event_p = max(0.0, min(1.0, float(self.params.get("event_frequency", 0.25))))
        self.silence_p = max(0.0, min(1.0, float(self.params.get("silence_probability", 0.15))))

        # Injectable RNG: deterministic when a seed (or a Random instance) is
        # supplied, otherwise behaviour matches the old module-level random.
        injected = cfg.get("rng")
        seed = cfg.get("rng_seed")
        if isinstance(injected, random.Random):
            self.rng: Any = injected
        elif seed is not None:
            self.rng = random.Random(seed)
        else:
            self.rng = random

        self.pressure_mode = derive_pressure_mode(
            self.interrupt_p, self.stress_p, self.event_p, cfg.get("mode")
        )
        self.targets = dict(MODE_TARGETS[self.pressure_mode])

        # Voice budgets: startup lines stay under the E2E 5s target, mid-session
        # lines tolerate a slow Edge call without switching voices.
        self.tts_startup_budget_s = float(cfg.get("tts_startup_budget_s", 4.5))
        self.tts_line_budget_s = float(cfg.get("tts_line_budget_s", 8.0))

        # hidden schedule (candidate never sees these); configurable for tests
        if cfg.get("min_minutes"):
            self.min_end = float(cfg["min_minutes"]) * 60
        else:
            self.min_end = self.rng.uniform(5.5, 8.5) * 60
        if cfg.get("max_minutes"):
            self.max_end = float(cfg["max_minutes"]) * 60
        else:
            self.max_end = self.rng.uniform(12.0, 16.0) * 60
        self.interrupt_force_ms = int(self.rng.uniform(*INTERRUPT_FORCE_RANGE_MS))
        self._recent_probes: list[str] = []
        # minimum signal required before a report gets a score
        self.min_report_duration = float(cfg.get("min_report_seconds", 90))
        self.min_report_answers = int(cfg.get("min_report_answers", 2))
        self.min_report_chars = int(cfg.get("min_report_chars", 80))

        self.plan: list[Question] = []
        self.plan_source = "seed"
        self.plan_rejected: list[dict] = []
        self.plan_start_index = 0
        self.qi = -1
        self.qa: list[QA] = []
        self.turns: list[dict] = []
        self.events: list[dict] = []
        self.started = time.time()
        self.last_ask_ts = self.started
        self.ended = False
        self.end_reason = ""
        self.closing_reason = ""
        self.awaiting_repeat = False
        self.awaiting_answer = False
        self.awaiting_closing = False
        self.closing_started_at = 0.0
        self.finished = False
        self.backchannels: dict[str, str] = {}
        self.bank_size = 0
        self.last_tone: dict | None = None
        self.report_task: asyncio.Task | None = None
        self.report_cache: dict | None = None
        self.plan_task: asyncio.Task | None = None
        self.plan_ready = False
        self.plan_error: Exception | None = None
        self.plan_started = False
        self.warm_task: asyncio.Task | None = None

        # pressure budget / event gate state
        self.interrupt_used = False
        self.interrupt_used_count = 0
        self.stress_used = 0
        self.unexpected_used = 0
        self.pending: dict[str, bool] = {"interrupt": False, "stress": False}
        self._end_intent: str | None = None
        self._event_seq = 0
        self._last_high_epoch: float | None = None
        self._last_kind_epoch: dict[str, float] = {}
        self._next_pressure_gap = COOLDOWN_PRESSURE_S
        self._next_kind_gap: dict[str, float] = {}
        self._high_this_turn = 0
        self._turn_started_at = self.started
        self.reminder_sent = False
        self.cut_off_sent = False
        self._stress_pool = list(STRESS_QUESTIONS)

        # follow-up ladder
        self.main_since_followup = 0
        self.layer2_hit = False
        self.followups_used = 0

        # question attempt metadata (a re-asked question would become attempt 2;
        # this engine never re-asks a main question today, so it stays 1)
        self._ask_attempts: dict[str, int] = {}

        self.voice_failures: list[dict] = []
        self.voice_stats = {
            "requested": self.voice_requested,
            "configured": self.voice,
            "voice_id": self.voice_id,
            "lines_total": 0,
            "lines_unavailable": 0,
        }

    # ------------------------------------------------------------------ util
    def elapsed(self) -> float:
        return time.time() - self.started

    def style(self) -> dict:
        h = self.harshness
        rate = 1.0 + (h - 3) * 0.045
        pitch = (3 - h) * 2.0
        return {"rate": round(max(0.82, min(1.18, rate)), 2), "pitch": round(pitch, 1)}

    def _persona(self) -> str:
        h = self.harshness
        if h <= 2:
            return "一位友好、耐心的面试官"
        if h == 3:
            return "一位专业、中性的面试官"
        if h == 4:
            return "一位要求较高、不太客气的面试官"
        return "一位严厉、直接、缺乏耐心的面试官"

    def _tone_hint(self) -> str:
        tone = self.last_tone
        if not isinstance(tone, dict):
            return ""
        label = str(tone.get("label") or "").strip()
        try:
            conf = float(tone.get("confidence") or 0)
        except (TypeError, ValueError):
            conf = 0.0
        if not label or conf < 0.45:
            return ""
        return f"候选人这段回答的声音线索：{label}（置信度 {round(conf * 100)}%）。不要点破，只据此调整你的反应。"

    # ------------------------------------------------------------------ voice
    def _speech_failure(self, code: str, message: str, retryable: bool, elapsed_ms: int = 0) -> tts.SpeechResult:
        st = self.style()
        return tts.SpeechResult(
            audio_url=None,
            voice=self.voice,
            voice_id=self.voice_id,
            rate=st["rate"],
            pitch=st["pitch"],
            state="unavailable",
            error_code=code,
            error_message=message,
            retryable=retryable,
            elapsed_ms=elapsed_ms,
            attempts=1,
            cache="miss",
            requested_voice=self.voice_requested,
        )

    async def _tts(self, text: str, *, kind: str = "line", budget_s: float | None = None) -> tts.SpeechResult:
        """Synthesize with the configured voice; always typed, never raises."""
        st = self.style()
        budget = self.tts_line_budget_s if budget_s is None else max(0.1, float(budget_s))
        started = time.monotonic()
        try:
            result = await asyncio.wait_for(
                tts.speak(text, self.voice, st["rate"], st["pitch"], timeout_s=budget),
                timeout=budget + 0.25,
            )
        except asyncio.TimeoutError:
            result = self._speech_failure(
                "timeout", "语音合成超时", True, int((time.monotonic() - started) * 1000)
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - typed at this boundary
            result = self._speech_failure(
                "unknown", f"语音合成失败：{exc}", True, int((time.monotonic() - started) * 1000)
            )
        if result.state != "ready":
            self.voice_failures.append(
                {
                    "kind": kind,
                    "code": result.error_code or "unknown",
                    "ts": round(self.elapsed(), 1),
                    "elapsed_ms": result.elapsed_ms,
                }
            )
        return result

    def _line(
        self,
        text: str,
        speech: tts.SpeechResult,
        *,
        kind: str = "line",
        pause_ms: int = 0,
        meta: dict | None = None,
    ) -> dict:
        """Build a typed interviewer line; ``audio_url`` mirrors ``speech``."""
        self.voice_stats["lines_total"] += 1
        if speech.audio_url is None:
            self.voice_stats["lines_unavailable"] += 1
        return {
            "type": "line",
            "text": text,
            "audio_url": speech.audio_url,
            "speech": speech.to_dict(),
            "style": {"rate": speech.rate, "pitch": speech.pitch},
            "kind": kind,
            "pause_before_ms": pause_ms,
            "meta": meta or {},
        }

    def _line_meta(self, *, fallback_used: bool, composed: bool, extra: dict | None = None) -> dict:
        meta = {
            "question_index": self.qi,
            "qa_index": len(self.qa) - 1 if self.qa else None,
            "fallback_used": fallback_used,
            "composed": composed,
            "time_budget": {"reminder_s": TIME_REMINDER_MS // 1000, "cutoff_s": TIME_CUTOFF_MS // 1000},
        }
        if extra:
            meta.update(extra)
        return meta

    async def _say(
        self,
        task: str,
        *,
        question: str | None = None,
        fallback: str | None = None,
        context: str = "",
        kind: str | None = None,
        budget_s: float | None = None,
        extra_meta: dict | None = None,
    ) -> list[dict]:
        """Speak one interviewer line with a deterministic fallback.

        The returned line's ``text`` is always the text that was actually
        synthesized/captioned, so captions and audio cannot disagree. A failed
        line is still returned (typed ``unavailable``) and the session continues.
        """
        budget = self.tts_line_budget_s if budget_s is None else max(0.1, float(budget_s))
        deadline = time.monotonic() + budget
        fb = fallback if fallback is not None else self._template_line(task, question, context)
        preferred = await self._compose(task, question, context)
        chosen = preferred or fb
        speech = await self._tts(chosen, kind=kind or task, budget_s=self._remaining(deadline))
        fallback_used = False
        composed = bool(preferred)
        if speech.audio_url is None and preferred and fb and fb != preferred:
            fallback_used = True
            remaining = self._remaining(deadline)
            if remaining > 0.2:
                speech = await self._tts(fb, kind=kind or task, budget_s=remaining)
                chosen = fb
            else:
                chosen = fb
        elif speech.audio_url is None and not preferred:
            chosen = fb
        return [
            self._line(
                chosen,
                speech,
                kind=kind or task,
                meta=self._line_meta(fallback_used=fallback_used, composed=composed, extra=extra_meta),
            )
        ]

    @staticmethod
    def _remaining(deadline: float) -> float:
        return max(0.1, deadline - time.monotonic())

    # --------------------------------------------------------------- prepare
    async def prepare(self) -> list[dict]:
        """Start speaking immediately with a fixed opener.

        The plan is generated in the background while the candidate answers the
        self-intro, so the start latency no longer includes the planning LLM.
        """
        greeting_task = asyncio.create_task(
            self._tts(GREETING, kind="greeting", budget_s=self.tts_startup_budget_s)
        )
        opening_task = asyncio.create_task(
            self._tts(FIXED_OPENING, kind="question", budget_s=self.tts_startup_budget_s)
        )
        self.plan_task = asyncio.create_task(self._load_plan())
        try:
            self.bank_size = db.bank_count(self.role)
        except Exception:  # noqa: BLE001
            self.bank_size = 0
        # Backchannels are non-essential; do not block the first question on them.
        asyncio.create_task(self._warm_backchannels())

        greeting, opening = await asyncio.gather(greeting_task, opening_task)
        now = time.time()
        qa = QA(
            question=FIXED_OPENING,
            asked_at=now,
            type="self_intro",
            ask_points=["当前身份", "相关经历"],
            skill="自我认知",
            difficulty=1,
            time_budget_s=75,
            question_index=-1,
        )
        qa.attempt = self._next_attempt(FIXED_OPENING)
        self.qa.append(qa)
        self._record_turn("agent", FIXED_OPENING)
        self._expect_answer()
        self._schedule_warm()
        return [
            self._line(GREETING, greeting, kind="greeting"),
            self._line(
                FIXED_OPENING,
                opening,
                kind="question",
                meta=self._line_meta(fallback_used=False, composed=False, extra={"question_index": -1, "qa_index": 0}),
            ),
            {"type": "listen", "on": True, "awaiting": "answer"},
        ]

    def _schedule_warm(self) -> None:
        if self.warm_task is None or self.warm_task.done():
            self.warm_task = asyncio.create_task(self._warm_session_audio())

    async def _warm_session_audio(self) -> None:
        """Pre-synthesize deterministic fallbacks in the session voice.

        Runs after the opening has been queued, so it never blocks startup. On
        a stress/probe line the fallback text is then a cache hit even if Edge
        is slow at that moment - the failure costs wording, not the voice.
        """
        try:
            await asyncio.sleep(1.5)
        except asyncio.CancelledError:
            return
        texts: list[str] = [CLOSING_QUESTION, CLOSING_ACK, *STRESS_QUESTIONS, *INTERRUPT_LINES, *PROBE_FOCUS]
        # Pre-warm the exact deterministic fallbacks, not only the bare question
        # text: a failed preferred line speaks the template (with its lead-in).
        texts.append(self._template_line("phone"))
        texts.append(self._template_line("resume"))
        texts.append(self._template_line("network"))
        texts.extend(["好，我们继续。", "行，那回到刚才的问题。", "嗯，我们接着来。"])
        for focus in PROBE_FOCUS:
            texts.append(self._template_line("probe", focus))
        try:
            if self.plan_task is not None:
                await asyncio.wait_for(asyncio.shield(self.plan_task), timeout=10.0)
        except Exception:  # noqa: BLE001 - plan failure is handled by the server
            pass
        for q in self.plan:
            texts.append(q.text)
            texts.append(self._template_line("ask", q.text))
            for followup in q.followups:
                texts.append(followup)
                texts.append(self._template_line("probe", followup))
        st = self.style()
        try:
            await tts.pregen(list(dict.fromkeys(t for t in texts if t)), self.voice, st["rate"], st["pitch"])
        except Exception:  # noqa: BLE001 - warm-up is best effort
            pass

    async def _load_plan(self) -> None:
        try:
            plan = await self._make_plan()
            self.plan = plan
            first = plan[0].text if plan else ""
            # Generated plans usually start with a self-intro, which we just asked.
            self.plan_start_index = 1 if self._is_self_intro(first) else 0
        except Exception as exc:  # noqa: BLE001
            self.plan_error = exc
            raise
        finally:
            self.plan_ready = True

    @staticmethod
    def _is_self_intro(text: str) -> bool:
        return "介绍" in (text or "") or "自我" in (text or "")

    async def _ensure_plan(self) -> None:
        if not self.plan_started:
            if self.plan_task is not None:
                await self.plan_task
            if self.plan_error is not None:
                raise self.plan_error
            if not self.plan:
                raise LLMError("题目计划为空")
            self.qi = self.plan_start_index - 1
            self.plan_started = True

    async def _warm_backchannels(self) -> None:
        try:
            st = self.style()
            self.backchannels = await tts.pregen_backchannels(self.voice, st["rate"], st["pitch"])
        except Exception:  # noqa: BLE001
            self.backchannels = {}

    async def _make_plan(self) -> list[Question]:
        model = getattr(self.llm, "model", "") if self.llm else ""
        key = _plan_key(self.role, self.background, self.jd, model)
        cached = _plan_cache_get(key)
        if cached:
            plan, source = cached
            self.plan_source = source
            return plan
        # 1) try LLM generation
        if self.llm and self.llm.enabled:
            try:
                data = await self.llm.chat_json(
                    PLAN_SYSTEM,
                    PLAN_USER.format(
                        role=self.role,
                        background=self.background[:1800] or "（未填写）",
                        jd=self.jd[:1800] or "（未填写）",
                    ),
                    temperature=0.5,
                    max_tokens=2000,
                )
                items = data.get("questions") if isinstance(data, dict) else data
                plan: list[Question] = []
                rejected: list[dict] = []
                if isinstance(items, list):
                    for it in items[:10]:
                        row, codes = question_seed.normalize_llm_question(
                            it, background=self.background, jd=self.jd
                        )
                        if row:
                            plan.append(Question(**row))
                        elif codes:
                            raw_text = str(it.get("text") or "")[:60] if isinstance(it, dict) else ""
                            rejected.append({"text": raw_text, "codes": codes})
                if len(plan) >= 4:
                    self.plan_source = "llm"
                    _plan_cache_put(key, plan, "llm")
                    db.add_questions(
                        [
                            {
                                "text": q.text,
                                "competency": q.competency,
                                "kind": q.kind,
                                "source": "llm",
                            }
                            for q in plan
                        ],
                        self.role,
                    )
                    return plan
                # The model answered but the quality gate left too few usable
                # questions: fall back to the seed plan (OQ-14 option A). LLM
                # errors still propagate below so 空内容/401 tests keep working.
                self.plan_source = "seed"
                self.plan_rejected = rejected
                seed_plan = self._seed_plan()
                _plan_cache_put(key, seed_plan, "seed")
                self._persist_seed_rows()
                return seed_plan
            except LLMError as exc:
                raise LLMError(f"模型生成题目失败，请检查 API Key / 模型名 / 余额：{exc}") from exc
            except Exception as exc:  # noqa: BLE001
                raise LLMError(f"模型生成题目失败：{exc}") from exc

        # 2) no LLM: seeded structured plan (same contract as the fallback path)
        self.plan_source = "seed"
        plan = self._seed_plan()
        _plan_cache_put(key, plan, "seed")
        self._persist_seed_rows()
        return plan

    def _seed_plan(self) -> list[Question]:
        seeds = question_seed.plan_for(
            self.role, self.jd, self.background, limit=8, rng=self.rng
        )
        return [Question(**seed.to_question_dict()) for seed in seeds]

    def _persist_seed_rows(self) -> None:
        try:
            rows = question_seed.seed_rows_for(self.role)
            db.add_questions(rows, self.role)
        except Exception:  # noqa: BLE001 - bank persistence is best effort
            pass

    def _role_category(self) -> str:
        return question_seed.role_category(self.role, self.jd)

    # ------------------------------------------------------------- composing
    async def _compose(self, task: str, question: str | None = None, context: str = "") -> str | None:
        """Return LLM-composed wording, or None to use the deterministic line.

        Composed text is checked before use: an overly long line, a resume/JD
        number, written-language phrasing or a broken response falls back to the
        pre-warmed deterministic text instead of reaching TTS.
        """
        if task in ("closing_question", "closing_ack"):
            return None
        if not (self.llm and self.llm.enabled):
            return None
        ctx = context
        tone = self._tone_hint()
        if tone:
            ctx += "\n" + tone
        if question:
            ctx += f"\n下面这个问题需要你问出来：{question}"
        try:
            text = await self.llm.chat(
                LINE_SYSTEM,
                LINE_USER.format(
                    persona=self._persona(),
                    harshness=self.harshness,
                    task=TASK_HINTS.get(task, task),
                    context=ctx[:1200],
                ),
                temperature=0.8,
                max_tokens=120,
            )
            text = re.sub(r"^(面试官[:：]\s*)", "", text.strip())
            text = text.strip().strip("「」\"'")
            if not text:
                return None
            if question_seed.count_chars(text) > MAX_SPOKEN_LINE_CHARS:
                return None
            codes = question_seed.validate_question(text, background=self.background, jd=self.jd)
            if any(code in ("digit_leak", "written_language") for code in codes):
                return None
            return text
        except (LLMError, Exception):  # noqa: BLE001 - composing is best effort
            return None

    def _template_line(self, task: str, question: str | None = None, context: str = "") -> str:
        h = self.harshness
        if task == "ask_first":
            q = question or FIXED_OPENING
            return q if h >= 4 else f"好，那我们开始。{q}"
        if task == "ask":
            q = question or "我们继续。"
            if h <= 2:
                return f"好的，谢谢你。那我们看下一个问题：{q}"
            if h == 3:
                return f"好，下一个问题：{q}"
            return f"下一个问题。{q}"
        if task == "probe":
            if question:
                if h <= 2:
                    return f"这个地方我想再了解一下，{question}"
                if h == 3:
                    return f"具体一点，{question}"
                return f"等一下，说清楚点。{question}"
            options = [f for f in PROBE_FOCUS if f not in self._recent_probes[-2:]] or PROBE_FOCUS
            focus = self.rng.choice(options)
            self._recent_probes.append(focus)
            if h <= 2:
                return f"这个地方我想再了解一下，{focus}"
            if h == 3:
                return f"具体一点，{focus}"
            return f"等一下，说清楚点。{focus}"
        if task == "interrupt":
            pool = INTERRUPT_LINES[: (3 if h >= 3 else 1)] or INTERRUPT_LINES
            return self.rng.choice(pool)
        if task == "stress":
            return question or self._next_stress_question() or self.rng.choice(STRESS_QUESTIONS)
        if task == "ack_resume":
            return self.rng.choice(["好，我们继续。", "行，那回到刚才的问题。", "嗯，我们接着来。"])
        if task == "closing_question":
            return CLOSING_QUESTION
        if task == "closing_ack":
            return CLOSING_ACK
        if task == "closing":
            # Legacy rollback path; the closing state machine uses the two fixed
            # lines above instead.
            if h <= 2:
                return self.rng.choice(["好的，今天我们就聊到这里，谢谢你。后续有消息会通知你。", "好，感谢你的时间，今天先到这里。"])
            if h == 3:
                return self.rng.choice(["好，今天先到这里。等通知吧。", "行，差不多了，后续会联系你。"])
            return self.rng.choice(["行，今天先这样。", "好，时间差不多了，先到这里。"])
        if task == "phone":
            return "不好意思，我这边有个电话，稍等一下。"
        if task == "resume":
            return "不好意思，我们继续。刚才说到哪了？"
        if task == "network":
            return "抱歉，我这边网络卡了一下，你刚才说的能再重复一遍吗？"
        return question or ""

    def _next_stress_question(self) -> str | None:
        if not self._stress_pool:
            self._stress_pool = list(STRESS_QUESTIONS)
        if not self._stress_pool:
            return None
        index = self.rng.randrange(len(self._stress_pool))
        return self._stress_pool.pop(index)

    # --------------------------------------------------------------- dialogue
    async def on_answer(
        self,
        text: str,
        metrics: dict | None = None,
        tone: dict | None = None,
        asr: dict | None = None,
    ) -> list[dict]:
        """Handle a candidate utterance. Returns a list of WS actions."""
        if self.ended or self.finished:
            return []
        self.last_tone = tone if isinstance(tone, dict) else None
        text = (text or "").strip()
        if not text:
            return [
                {
                    "type": "listen",
                    "on": True,
                    "awaiting": "closing" if self.awaiting_closing else ("repeat" if self.awaiting_repeat else "answer"),
                }
            ]
        # T06 sends an additive asr object on user_utterance. Retain it on the
        # turn/QA path for T04; old clients without it keep working.
        if asr is None and isinstance(metrics, dict) and isinstance(metrics.get("asr"), dict):
            asr = metrics.get("asr")
        asr_obj = asr if isinstance(asr, dict) else None
        if metrics is not None and isinstance(metrics, dict) and self.last_tone:
            metrics = {**metrics, "tone": self.last_tone}

        if self.awaiting_closing:
            return await self._answer_closing(text, metrics, asr_obj)
        if self.awaiting_repeat:
            return await self._answer_repeat(text, metrics, asr_obj)

        now = time.time()
        dur_ms = max(0, int((now - self.last_ask_ts) * 1000))
        qa = self.qa[-1] if self.qa else None
        over_budget = dur_ms >= TIME_CUTOFF_MS or self.cut_off_sent
        self.awaiting_answer = False
        self._record_turn("user", text, metrics)
        if qa is not None:
            turn = AnswerTurn(
                text=text,
                duration_ms=dur_ms,
                asked_at=self.last_ask_ts,
                answered_at=now,
                depth=qa.followup_depth,
                metrics=metrics if isinstance(metrics, dict) else None,
                interrupted=qa.interrupted_pending,
                asr=asr_obj,
            )
            qa.interrupted_pending = False
            qa.add_turn(turn)
            qa.answered = True
            if over_budget:
                qa.timeup = True
                qa.cut_off = qa.cut_off or self.cut_off_sent
                self._event("timeup", f"{dur_ms}ms", source="system", phase="answer")

        # Stress / follow-up / closing all answer on the same turn model.
        if qa is not None and qa.type == "stress":
            return await self._advance_main()
        if over_budget:
            return await self._advance_main()

        actions: list[dict] = []

        # 1) guaranteed stress left pending by the gate: retry before new events
        pending_stress = await self._retry_pending_stress()
        if pending_stress:
            return pending_stress

        # 2) unexpected events (phone / network), gated and capped
        ev = self._roll_event()
        if ev == "abrupt":
            return await self._abrupt_end()
        if ev:
            self.unexpected_used += 1
            actions.extend(await self._event_actions(ev))
            if ev == "network":
                self.awaiting_repeat = True
                return [*actions, {"type": "listen", "on": True, "awaiting": "repeat"}]
            if self.ended:
                return actions
            if ev == "phone":
                # The resume line asks the candidate to continue the same answer;
                # do not stack another question on top of it.
                return [*actions, {"type": "listen", "on": True, "awaiting": "answer"}]

        # 3) ending decided by the interviewer (hidden, deferrable for budgets)
        reason = self._should_end()
        if reason:
            return [*actions, *await self._begin_closing(reason)]

        # 4) stress test: standard/pressure modes get a guaranteed budget
        if self._stress_due():
            forced = self.stress_used == 0 and self.stress_p >= 0.10
            stress = await self._ask_stress(force=forced)
            if stress:
                return [*actions, *stress]

        # 5) question-specific two-layer follow-up ladder
        followup = await self._maybe_followup(qa, text)
        if followup:
            return [*actions, *followup]

        # 6) next main question / closing
        return [*actions, *await self._advance_main()]

    async def _answer_repeat(self, text: str, metrics: dict | None, asr: dict | None) -> list[dict]:
        """Candidate repeated an answer after a network glitch."""
        self.awaiting_repeat = False
        now = time.time()
        qa = self.qa[-1] if self.qa else None
        self._record_turn("user", text, metrics)
        if qa is not None:
            qa.add_turn(
                AnswerTurn(
                    text=text,
                    duration_ms=max(0, int((now - self.last_ask_ts) * 1000)),
                    asked_at=self.last_ask_ts,
                    answered_at=now,
                    depth=qa.followup_depth,
                    metrics=metrics if isinstance(metrics, dict) else None,
                    asr=asr if isinstance(asr, dict) else None,
                )
            )
            qa.answered = True
        actions = await self._say(
            "ack_resume", fallback=self._template_line("ack_resume"), kind="ack_resume"
        )
        if qa is not None and qa.type == "stress":
            return [*actions, *await self._advance_main()]
        return [*actions, *await self._advance_main()]

    async def _advance_main(self) -> list[dict]:
        await self._ensure_plan()
        if self.qi < 0:
            self.qi = 0
        else:
            self.qi += 1
        if self.qi >= len(self.plan):
            return await self._begin_closing(self._end_intent or "completed")
        return await self._ask_next()

    async def _ask_next(self) -> list[dict]:
        if self.qi >= len(self.plan):
            return await self._begin_closing(self._end_intent or "completed")
        q = self.plan[self.qi]
        now = time.time()
        qa = QA(
            question=q.text,
            asked_at=now,
            type=q.type,
            ask_points=list(q.ask_points),
            skill=q.skill,
            difficulty=q.difficulty,
            time_budget_s=q.time_budget_s,
            followups=list(q.followups),
            question_index=self.qi,
        )
        qa.attempt = self._next_attempt(q.text)
        self.qa.append(qa)
        self._record_turn("agent", q.text)
        # occasional silence before speaking (lets the candidate feel the pause)
        pause = 0
        if self.silence_p > 0 and self.rng.random() < self.silence_p * 0.4:
            pause = self.rng.randint(1500, 3500)
            self._event("silence", f"{pause}ms", source="system", phase="ask")
        line = await self._say(
            "ask",
            question=q.text,
            fallback=self._template_line("ask", q.text),
            context=f"这是第 {self.qi + 1} 个问题。",
            kind="ask",
        )
        line[0]["pause_before_ms"] = pause
        self._expect_answer()
        return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]

    def _next_attempt(self, text: str) -> int:
        attempt = self._ask_attempts.get(text, 0) + 1
        self._ask_attempts[text] = attempt
        return attempt

    async def _maybe_followup(self, qa: QA | None, text: str) -> list[dict] | None:
        if qa is None or qa.type not in ("self_intro", "project", "scenario", "collaboration", "motivation", "trap"):
            return None
        if not qa.followups or qa.followup_depth >= min(2, len(qa.followups)):
            if qa.followup_depth == 0:
                self.main_since_followup += 1
            return None
        depth = qa.followup_depth  # layers already asked
        vague = len(text) < 50 or bool(re.search(r"(差不多|还行|挺好的|大概|可能吧)", text))
        due = False
        if depth == 0:
            due = (vague and self.rng.random() < 0.75) or self.main_since_followup >= 2
        else:
            # Guarantee at least one thread reaches layer 2 per session.
            due = (vague and self.rng.random() < 0.6) or (not self.layer2_hit and len(qa.followups) > 1)
        if not due:
            if depth == 0:
                self.main_since_followup += 1
            return None
        followup = qa.followups[depth]
        qa.followup_depth = depth + 1
        if qa.followup_depth >= 2:
            self.layer2_hit = True
        self.main_since_followup = 0
        self.followups_used += 1
        self._event("probe", f"layer {qa.followup_depth}", source="system", phase="ask")
        line = await self._say(
            "probe",
            question=followup,
            fallback=self._template_line("probe", followup),
            context=f"候选人刚才说：{text[:180]}",
            kind="probe",
        )
        self._expect_answer()
        return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]

    # ----------------------------------------------------------------- stress
    def _stress_due(self) -> bool:
        if self.targets["stress"] <= 0 or self.stress_p <= 0:
            return False
        if self.stress_used >= self.targets["stress"]:
            return False
        if self.elapsed() <= 105:
            return False
        answered = len([q for q in self.qa if q.answered and q.type not in ("stress", "reverse")])
        if answered < 2:
            return False
        if self.stress_used == 0 and self.stress_p >= 0.10:
            return True
        return self.rng.random() < self.stress_p

    async def _retry_pending_stress(self) -> list[dict]:
        if not self.pending.get("stress"):
            return []
        if not self._event_allowed("stress"):
            return []
        self.pending["stress"] = False
        return await self._ask_stress(force=True)

    async def _ask_stress(self, force: bool = False) -> list[dict]:
        if not self._event_allowed("stress"):
            # Only a guaranteed (budget) stress becomes pending; a probabilistic
            # one that the cooldown blocks is simply skipped.
            if force:
                self.pending["stress"] = True
            return []
        q = self._next_stress_question()
        if not q:
            return []
        self.pending["stress"] = False
        self.stress_used += 1
        now = time.time()
        qa = QA(
            question=q,
            asked_at=now,
            type="stress",
            ask_points=["是否稳住", "怎么拉回结论"],
            skill="压力应对",
            difficulty=3,
            time_budget_s=60,
            parent_qa_index=len(self.qa) - 1,
            question_index=self.qi,
        )
        qa.attempt = self._next_attempt(q)
        self.qa.append(qa)
        self._event("stress", q, source="budget" if force else "random", phase="ask")
        self._record_turn("agent", q)
        line = await self._say(
            "stress",
            question=q,
            fallback=q,
            context=f"候选人刚才说：{self._last_user_text()[:120]}",
            kind="stress",
        )
        self._expect_answer()
        return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]

    def _last_user_text(self) -> str:
        for turn in reversed(self.turns):
            if turn.get("role") == "user":
                return str(turn.get("text") or "")
        return ""

    # ---------------------------------------------------------------- closing
    async def _begin_closing(self, reason: str) -> list[dict]:
        if self.awaiting_closing or self.finished:
            return []
        if reason == "abrupt":
            return await self._abrupt_end()
        self.closing_reason = reason
        self.awaiting_closing = True
        self.awaiting_answer = False
        self.awaiting_repeat = False
        now = time.time()
        qa = QA(
            question=CLOSING_QUESTION,
            asked_at=now,
            type="reverse",
            ask_points=["问了什么", "体现什么理解"],
            skill="岗位理解",
            difficulty=2,
            time_budget_s=60,
            question_index=len(self.qa),
        )
        qa.attempt = self._next_attempt(CLOSING_QUESTION)
        self.qa.append(qa)
        self._event("closing", reason, source="system", phase="closing")
        self._record_turn("agent", CLOSING_QUESTION)
        line = await self._say(
            "closing_question",
            fallback=CLOSING_QUESTION,
            kind="closing_question",
        )
        self._expect_answer()
        self.awaiting_closing = True
        self.closing_started_at = time.time()
        return [*line, {"type": "listen", "on": True, "awaiting": "closing"}]

    async def _answer_closing(self, text: str, metrics: dict | None, asr: dict | None) -> list[dict]:
        qa = self.qa[-1] if self.qa else None
        now = time.time()
        self._record_turn("user", text, metrics)
        if qa is not None:
            qa.add_turn(
                AnswerTurn(
                    text=text,
                    duration_ms=max(0, int((now - self.last_ask_ts) * 1000)),
                    asked_at=self.last_ask_ts,
                    answered_at=now,
                    depth=0,
                    metrics=metrics if isinstance(metrics, dict) else None,
                    asr=asr if isinstance(asr, dict) else None,
                )
            )
            qa.answered = True
        self.awaiting_closing = False
        ack = await self._say("closing_ack", fallback=CLOSING_ACK, kind="closing_ack")
        ended = await self._finish(self.closing_reason or "completed")
        return [*ack, *ended]

    async def _abrupt_end(self) -> list[dict]:
        self._event("abrupt_end", "", source="system", phase="end")
        return await self._finish("abrupt")

    async def _finish(self, reason: str) -> list[dict]:
        """Idempotent: exactly one ``ended`` action and one ``end`` event."""
        if self.finished:
            return []
        self.finished = True
        self.ended = True
        self.end_reason = reason
        if reason in ("completed", "timeup") and not self.closing_reason:
            self.closing_reason = reason
        self._event("end", reason, source="system", phase="end")
        return [{"type": "ended", "reason": reason, "duration_sec": round(self.elapsed(), 1)}]

    async def on_tick(self, elapsed_ms: int) -> list[dict]:
        """Called by the client while the candidate is speaking (every ~2s)."""
        if self.finished or self.ended:
            return []
        if self.awaiting_closing:
            if time.time() - self.closing_started_at >= CLOSING_TIMEOUT_S:
                return await self._finish("closing_timeout")
            return []
        if not self.awaiting_answer or self.awaiting_repeat:
            return []
        elapsed_ms = max(0, int(elapsed_ms))
        actions: list[dict] = []
        qa = self.qa[-1] if self.qa else None

        # One silent reminder and one live cut-off per answer turn. Neither
        # speaks, so the buffered answer is never discarded server-side.
        if elapsed_ms >= TIME_REMINDER_MS and not self.reminder_sent and not self.cut_off_sent:
            self.reminder_sent = True
            if qa is not None:
                qa.reminder_sent = True
            self._event("time_budget", "warn", source="system", phase="answer")
            actions.append(
                {
                    "type": "time_budget",
                    "stage": "warn",
                    "elapsed_ms": elapsed_ms,
                    "limit_ms": TIME_REMINDER_MS,
                    "reminder_s": TIME_REMINDER_MS // 1000,
                    "cutoff_s": TIME_CUTOFF_MS // 1000,
                    "question_index": qa.question_index if qa else None,
                    "qa_index": len(self.qa) - 1 if self.qa else None,
                }
            )
        if elapsed_ms >= TIME_CUTOFF_MS and not self.cut_off_sent:
            self.cut_off_sent = True
            if qa is not None:
                qa.cut_off = True
            self._event("time_budget", "cut_off", source="system", phase="answer")
            actions.append(
                {
                    "type": "time_budget",
                    "stage": "cut_off",
                    "elapsed_ms": elapsed_ms,
                    "limit_ms": TIME_CUTOFF_MS,
                    "reminder_s": TIME_REMINDER_MS // 1000,
                    "cutoff_s": TIME_CUTOFF_MS // 1000,
                    "question_index": qa.question_index if qa else None,
                    "qa_index": len(self.qa) - 1 if self.qa else None,
                }
            )
            return actions

        interrupt = await self._maybe_interrupt(elapsed_ms)
        return [*actions, *interrupt]

    def _interrupt_due(self, elapsed_ms: int) -> tuple[bool, str]:
        if self.targets["interrupt"] <= 0 or self.interrupt_p <= 0:
            return False, ""
        if self.interrupt_used_count >= self.targets["interrupt"]:
            return False, ""
        qa = self.qa[-1] if self.qa else None
        if qa is not None and qa.events.count("interrupt") >= 1:
            return False, ""
        if self.pending.get("interrupt") and elapsed_ms >= MIN_INTERRUPT_ANSWER_MS:
            return True, "budget"
        if self.interrupt_used_count == 0 and elapsed_ms >= self.interrupt_force_ms:
            return True, "budget"
        if (
            elapsed_ms >= MIN_INTERRUPT_ANSWER_MS
            and self.interrupt_used_count < self.targets["interrupt"]
            and self.rng.random() < self.interrupt_p * 0.10
        ):
            return True, "random"
        return False, ""

    async def _maybe_interrupt(self, elapsed_ms: int) -> list[dict]:
        if elapsed_ms < MIN_INTERRUPT_ANSWER_MS:
            return []
        due, source = self._interrupt_due(elapsed_ms)
        if not due:
            return []
        if not self._event_allowed("interrupt"):
            if source == "budget":
                self.pending["interrupt"] = True
            return []
        self.pending["interrupt"] = False
        self.interrupt_used = True
        self.interrupt_used_count += 1
        self._event("interrupt", f"at {elapsed_ms}ms", source=source, phase="answer")
        line = await self._say(
            "interrupt",
            fallback=self._template_line("interrupt"),
            context=f"候选人已经连续说了 {elapsed_ms // 1000} 秒。",
            kind="interrupt",
        )
        if self.qa:
            self.qa[-1].interrupted_pending = True
        self._expect_answer()
        return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]

    async def on_barge_in(self) -> list[dict]:
        # Candidate interrupted the interviewer: just note it, keep listening.
        if self.finished:
            return []
        self._event("barge_in", "candidate interrupted agent", source="system", phase="ask")
        return [{"type": "listen", "on": True, "awaiting": "answer"}]

    async def on_hangup(self) -> list[dict]:
        if self.finished:
            return []
        return await self._finish("hangup")

    # --------------------------------------------------------------- events
    def _event_family(self, kind: str) -> str:
        return EVENT_FAMILIES.get(kind, "system")

    def _event_allowed(self, kind: str) -> bool:
        family = self._event_family(kind)
        if family not in HIGH_SALIENCE_FAMILIES:
            return True
        if self._high_this_turn >= 1:
            return False
        now = time.time()
        if self._last_high_epoch is not None and (now - self._last_high_epoch) < self._next_pressure_gap:
            return False
        last = self._last_kind_epoch.get(kind)
        if last is not None:
            base = COOLDOWN_LONG_KIND_S.get(kind, COOLDOWN_SAME_KIND_S)
            if (now - last) < self._next_kind_gap.get(kind, base):
                return False
        qa = self.qa[-1] if self.qa else None
        if qa is not None and kind in ("interrupt", "stress") and qa.events.count(kind) >= 1:
            return False
        return True

    def _roll_event(self) -> str | None:
        if self.event_p <= 0:
            return None
        if self.rng.random() > self.event_p * 0.28:
            return None
        # abrupt end is only allowed after a while and is a system event
        if self.elapsed() > 240 and self.rng.random() < 0.25:
            return "abrupt"
        if self.unexpected_used >= self.targets["unexpected"]:
            return None
        kind = self.rng.choice(["phone", "network"])
        if not self._event_allowed(kind):
            return None
        return kind

    async def _event_actions(self, kind: str) -> list[dict]:
        if kind == "abrupt":
            self._event("abrupt_end", "", source="system", phase="end")
            return await self._finish("abrupt")
        if kind == "phone":
            self._event("phone", "interviewer took a call", source="random", phase="answer")
            line = await self._say("phone", fallback=self._template_line("phone"), kind="phone")
            resume = await self._say("resume", fallback=self._template_line("resume"), kind="resume")
            resume[0]["pause_before_ms"] = self.rng.randint(6000, 9000)
            self._expect_answer()
            return [*line, *resume]
        if kind == "network":
            self._event("network", "audio glitch", source="random", phase="answer")
            line = await self._say("network", fallback=self._template_line("network"), kind="network")
            self._expect_answer()
            self.awaiting_repeat = True
            return [*line]
        return []

    def _should_end(self) -> str | None:
        now = self.elapsed()
        if self._end_intent is None:
            if now >= self.max_end:
                self._end_intent = "timeup"
            elif now >= self.min_end:
                p = 0.06 + 0.3 * (now - self.min_end) / max(1.0, self.max_end - self.min_end)
                if self.rng.random() < p:
                    self._end_intent = "completed"
            else:
                return None
        if self._end_intent is None:
            return None
        if self._pending_guaranteed() and now <= self.max_end + PENDING_MAX_DEFER_S:
            return None
        return self._end_intent

    def _pending_guaranteed(self) -> bool:
        return bool(self.pending.get("interrupt") or self.pending.get("stress"))

    def _event(
        self,
        kind: str,
        detail: str = "",
        *,
        source: str = "system",
        phase: str | None = None,
    ) -> dict:
        now = time.time()
        family = self._event_family(kind)
        gap_same = None
        last = self._last_kind_epoch.get(kind)
        if last is not None:
            gap_same = round(now - last, 1)
        gap_pressure = None
        if family in HIGH_SALIENCE_FAMILIES and self._last_high_epoch is not None:
            gap_pressure = round(now - self._last_high_epoch, 1)
        self._event_seq += 1
        qa_index = len(self.qa) - 1 if self.qa else None
        event = {
            "id": f"ev-{self._event_seq:04d}",
            "kind": kind,
            "family": family,
            "source": source,
            "detail": detail,
            "ts": round(now - self.started, 1),
            "at_epoch": round(now, 3),
            "question_index": self.qi,
            "qa_index": qa_index,
            "phase": phase or ("closing" if self.awaiting_closing else "answer"),
            "gap_since_same_kind_s": gap_same,
            "gap_since_any_pressure_s": gap_pressure,
        }
        self.events.append(event)
        if self.qa:
            self.qa[-1].events.append(kind)
            self.qa[-1].event_ids.append(event["id"])
        if family in HIGH_SALIENCE_FAMILIES:
            self._high_this_turn += 1
            self._last_high_epoch = now
            self._next_pressure_gap = COOLDOWN_PRESSURE_S * self.rng.uniform(*COOLDOWN_JITTER)
            base = COOLDOWN_LONG_KIND_S.get(kind, COOLDOWN_SAME_KIND_S)
            self._next_kind_gap[kind] = base * self.rng.uniform(*COOLDOWN_JITTER)
            self._last_kind_epoch[kind] = now
        try:
            db.add_event(self.sid, kind, detail)
        except Exception:  # noqa: BLE001
            pass
        return event

    def _event_summary(self) -> dict:
        counts: dict[str, int] = {}
        families: dict[str, int] = {}
        for ev in self.events:
            counts[ev["kind"]] = counts.get(ev["kind"], 0) + 1
            families[ev["family"]] = families.get(ev["family"], 0) + 1
        pressure_gaps = [
            ev["gap_since_any_pressure_s"]
            for ev in self.events
            if ev.get("gap_since_any_pressure_s") is not None
        ]
        pending_at_end = [
            {"kind": kind, "target": self.targets[kind], "used": used}
            for kind, used in (
                ("interrupt", self.interrupt_used_count),
                ("stress", self.stress_used),
            )
            if self.targets[kind] > used
        ]
        return {
            "counts": counts,
            "families": families,
            "first_at_s": self.events[0]["ts"] if self.events else None,
            "min_pressure_gap_s": min(pressure_gaps) if pressure_gaps else None,
            "budget": {
                "mode": self.pressure_mode,
                "interrupt": {"target": self.targets["interrupt"], "used": self.interrupt_used_count},
                "stress": {"target": self.targets["stress"], "used": self.stress_used},
                "unexpected": {"cap": self.targets["unexpected"], "used": self.unexpected_used},
            },
            "cooldowns": {
                "pressure_gap_s": COOLDOWN_PRESSURE_S,
                "same_kind": {
                    "interrupt": COOLDOWN_SAME_KIND_S,
                    "stress": COOLDOWN_SAME_KIND_S,
                    "phone": COOLDOWN_LONG_KIND_S["phone"],
                    "network": COOLDOWN_LONG_KIND_S["network"],
                },
            },
            "pending": {k: bool(v) for k, v in self.pending.items()},
            "pending_at_end": pending_at_end,
        }

    # --------------------------------------------------------------- helpers
    def _expect_answer(self) -> None:
        """A line that expects an answer just finished playing.

        Resets the per-answer budget/interrupt state; the question clock starts
        here (after synthesis), so a multi-turn QA does not include the previous
        line's playback time in the next answer duration.
        """
        now = time.time()
        self.last_ask_ts = now
        self.awaiting_answer = True
        self.awaiting_repeat = False
        self.awaiting_closing = False
        self._turn_started_at = now
        self._high_this_turn = 0
        self.reminder_sent = False
        self.cut_off_sent = False

    def _record_turn(self, role: str, text: str, metrics: dict | None = None) -> None:
        self.turns.append({"role": role, "text": text, "ts": time.time()})
        try:
            db.add_turn(self.sid, len(self.turns), role, text, time.time(), 0, metrics)
        except Exception:  # noqa: BLE001
            pass

    # ---------------------------------------------------------------- report
    def start_report(self) -> asyncio.Task:
        """Kick off report generation early (on hangup/ended), so clicking 复盘 is fast."""
        if self.report_task is None:
            self.report_task = asyncio.create_task(self.build_report())
        return self.report_task

    async def get_report(self) -> dict:
        if self.report_cache is not None:
            return self.report_cache
        self.report_cache = await self.start_report()
        return self.report_cache

    def _qa_report(self) -> list[dict]:
        rows: list[dict] = []
        for qa in self.qa:
            event_refs = [
                {"id": ev["id"], "kind": ev["kind"], "ts": ev["ts"]}
                for ev in self.events
                if ev["id"] in qa.event_ids
            ]
            turns = []
            for turn in qa.turns:
                row = {
                    "text": turn.text,
                    "duration_ms": turn.duration_ms,
                    "depth": turn.depth,
                    "interrupted": turn.interrupted,
                }
                if turn.asr is not None:
                    row["asr"] = turn.asr
                turns.append(row)
            last_asr = None
            for turn in reversed(qa.turns):
                if turn.asr is not None:
                    last_asr = turn.asr
                    break
            rows.append(
                {
                    # legacy keys (old reports and web/share.js keep working)
                    "question": qa.question,
                    "answer": qa.answer,
                    "duration_ms": qa.duration_ms,
                    # T04/T05 metadata (additive)
                    "asked_at": qa.asked_at,
                    "asked_at_s": round(qa.asked_at - self.started, 1),
                    "type": qa.type,
                    "question_type": qa.type,
                    "ask_points": list(qa.ask_points),
                    "clues": [],
                    "skill": qa.skill,
                    "difficulty": qa.difficulty,
                    "time_budget_s": qa.time_budget_s,
                    "followups": list(qa.followups),
                    "followup_depth": qa.followup_depth,
                    "layer": qa.followup_depth,
                    "attempt": qa.attempt,
                    "parent_qa_index": qa.parent_qa_index,
                    "parent_index": qa.parent_qa_index,
                    "timeup": qa.timeup,
                    "timed_out": qa.timeup,
                    "cut_off": qa.cut_off,
                    "reminder_sent": qa.reminder_sent,
                    "interrupted": qa.interrupted,
                    "events": event_refs,
                    "event_ids": list(qa.event_ids),
                    "answer_turns": turns,
                    "asr": last_asr,
                }
            )
        return rows

    def _question_stats(self) -> dict:
        return {
            "main": len([q for q in self.qa if q.type not in ("stress", "reverse")]),
            "stress": len([q for q in self.qa if q.type == "stress"]),
            "reverse": len([q for q in self.qa if q.type == "reverse"]),
            "followup_turns": len([t for q in self.qa for t in q.turns if t.depth > 0]),
            "timeup_questions": len([q for q in self.qa if q.timeup]),
        }

    def _voice_report(self) -> dict:
        return {
            "requested": self.voice_requested,
            "configured": self.voice,
            "voice_id": self.voice_id,
            "lines_total": self.voice_stats["lines_total"],
            "lines_unavailable": self.voice_stats["lines_unavailable"],
            "failures": self.voice_failures[-20:],
        }

    async def build_report(self) -> dict:
        duration = self.elapsed()
        user_turns = [t for t in self.turns if t["role"] == "user"]
        total_chars = sum(len(t["text"]) for t in user_turns)
        answered = len([q for q in self.qa if q.answer])
        # Not enough signal to score: too short, too few answers, or almost no content.
        insufficient = (
            duration < self.min_report_duration
            or answered < self.min_report_answers
            or total_chars < self.min_report_chars
        )
        filler_hits = {w: 0 for w in FILLER_WORDS}
        for t in user_turns:
            for w in FILLER_WORDS:
                filler_hits[w] += t["text"].count(w)
        filler_total = sum(filler_hits.values())
        filler_rate = (filler_total / total_chars * 100) if total_chars else 0

        if insufficient:
            reasons = []
            if duration < self.min_report_duration:
                reasons.append(f"通话仅 {round(duration)} 秒")
            if answered < self.min_report_answers:
                reasons.append(f"只完整回答了 {answered} 个问题")
            if total_chars < self.min_report_chars:
                reasons.append(f"有效回答只有 {total_chars} 个字")
            report = {
                "insufficient": True,
                "score": None,
                "duration_sec": round(duration, 1),
                "end_reason": self.end_reason,
                "closing_reason": self.closing_reason,
                "questions_asked": len(self.qa),
                "answers": len(user_turns),
                "total_chars": total_chars,
                "reason": "；".join(reasons) or "有效信息不足",
                "events": self.events,
                "event_summary": self._event_summary(),
                "qa": self._qa_report(),
                "question_stats": self._question_stats(),
                "voice": self._voice_report(),
                "plan_source": self.plan_source,
                "plan_rejected": self.plan_rejected,
                "pressure_mode": self.pressure_mode,
                "transcript": [{"role": t["role"], "text": t["text"]} for t in self.turns],
                "source": "none",
                "disclaimer": "样本不足，本次不评分。",
            }
            try:
                db.finish_session(self.sid, duration, self.end_reason, report)
            except Exception:  # noqa: BLE001
                pass
            return report

        dims = self._heuristic_dims(answered, total_chars, filler_rate)
        summary = self._heuristic_summary(dims, filler_hits, len(self.qa))
        source = "rules"
        if self.llm and self.llm.enabled and self.turns:
            try:
                data = await self._llm_report()
                if data:
                    dims = data.get("dimensions") or dims
                    summary = data.get("summary") or summary
                    source = "llm"
            except (LLMError, Exception):  # noqa: BLE001
                pass

        expr_dim, expr_detail = self._expression_dim()
        if expr_dim:
            dims.append(expr_dim)

        score = round(sum(d.get("score", 0) for d in dims) / max(1, len(dims)))
        report = {
            "insufficient": False,
            "score": score,
            "duration_sec": round(duration, 1),
            "end_reason": self.end_reason,
            "closing_reason": self.closing_reason,
            "questions_asked": len(self.qa),
            "answers": len(user_turns),
            "total_chars": total_chars,
            "filler_total": filler_total,
            "filler_rate": round(filler_rate, 2),
            "filler_detail": {k: v for k, v in filler_hits.items() if v},
            "dimensions": dims,
            "summary": summary,
            "expression": expr_detail,
            "unscored_note": None if expr_dim else "表达（语速/停顿/音高）未采集到足够音频，本场未评分。",
            "events": self.events,
            "event_summary": self._event_summary(),
            "qa": self._qa_report(),
            "question_stats": self._question_stats(),
            "voice": self._voice_report(),
            "plan_source": self.plan_source,
            "plan_rejected": self.plan_rejected,
            "pressure_mode": self.pressure_mode,
            "transcript": [{"role": t["role"], "text": t["text"]} for t in self.turns],
            "source": source,
            "disclaimer": "本报告为训练辅助，不构成任何录用判断。",
        }
        try:
            db.finish_session(self.sid, duration, self.end_reason, report)
        except Exception:  # noqa: BLE001
            pass
        return report

    def _heuristic_dims(self, answers: int, chars: int, filler_rate: float) -> list[dict]:
        """Text-only dimensions. Only score what the transcript can support.

        Expression/pace/intonation are intentionally NOT scored yet - they need
        audio analysis and inventing a number for them would be dishonest.
        """
        texts = [q.answer for q in self.qa if q.answer]
        avg_chars = chars / max(1, answers)
        numeric_ratio = sum(1 for t in texts if re.search(r"\d", t)) / max(1, len(texts))
        action_hits = sum(len(re.findall(r"(我负责|我做的|我推动|我设计|我落地|我主导|我上线|我优化|我分析)", t)) for t in texts)
        result_ratio = sum(1 for t in texts if re.search(r"(提升|增长|下降|节省|达成|结果|最终|上线后)", t)) / max(1, len(texts))
        connector_ratio = sum(1 for t in texts if re.search(r"(首先|然后|当时|因为|所以|但是|最后|接着|一方面)", t)) / max(1, len(texts))

        content = 32 + min(42, avg_chars * 0.32) + 12 * numeric_ratio + min(10, action_hits * 1.2)
        structure = 38 + 18 * connector_ratio + 18 * result_ratio + 12 * numeric_ratio
        fluency = 92 - filler_rate * 8 - max(0, 80 - avg_chars) * 0.28

        def clamp(v: float) -> int:
            return int(max(20, min(95, round(v))))

        return [
            {
                "name": "内容",
                "score": clamp(content),
                "comment": f"平均每题 {round(avg_chars)} 字，{round(numeric_ratio * 100)}% 的回答有数据"
                + ("；偏短，建议多讲细节和结果" if avg_chars < 70 else ""),
            },
            {
                "name": "结构",
                "score": clamp(structure),
                "comment": f"{round(connector_ratio * 100)}% 的回答有过程连接词，{round(result_ratio * 100)}% 提到结果"
                + ("；建议先给结论再展开" if connector_ratio < 0.5 else ""),
            },
            {
                "name": "流畅",
                "score": clamp(fluency),
                "comment": f"填充词 {filler_rate:.1f}/百字" + ("，偏多" if filler_rate > 2 else ""),
            },
        ]

    def _heuristic_summary(self, dims: list[dict], fillers: dict[str, int], questions: int) -> str:
        top_filler = max(fillers.items(), key=lambda kv: kv[1])[0] if any(fillers.values()) else None
        weak = min(dims, key=lambda d: d["score"])["name"] if dims else ""
        parts = [f"完成 {questions} 个问题。"]
        if top_filler:
            parts.append(f"出现最多的口头禅是「{top_filler}」。")
        if weak:
            parts.append(f"最弱的是「{weak}」，下一场先练这一项。")
        return "".join(parts)

    @staticmethod
    def _piecewise(x: float, pairs: list[tuple[float, float]]) -> float:
        if x <= pairs[0][0]:
            return pairs[0][1]
        for (x0, y0), (x1, y1) in zip(pairs, pairs[1:]):
            if x <= x1:
                return y0 + (y1 - y0) * (x - x0) / max(1e-9, (x1 - x0))
        return pairs[-1][1]

    def _expression_dim(self) -> tuple[dict | None, dict | None]:
        """规则化「表达」维度：语速 / 长停顿 / 音高波动 / 音量稳定。

        数据来自浏览器端 Web Audio 采样（随 user_utterance 的 metrics 上传）。
        没有足够音频样本时返回 (None, None)，报告里不出现该维度。
        """
        items = [
            q for q in self.qa
            if q.answer and isinstance(q.metrics, dict) and q.metrics.get("speech_ms", 0) >= 800
        ]
        if len(items) < 2:
            return None, None
        metrics = [q.metrics for q in items]
        total_speech = sum(m.get("speech_ms", 0) for m in metrics)
        if total_speech < 3000:
            return None, None
        chars = sum(len(q.answer) for q in items)
        minutes = total_speech / 60000.0
        speed = chars / minutes if minutes > 0 else 0
        long_per_min = sum(int(m.get("long_pause_count", 0)) for m in metrics) / minutes
        f0s = [float(m["f0_std_st"]) for m in metrics if m.get("f0_std_st")]
        rms_cvs = [float(m["rms_cv"]) for m in metrics if m.get("rms_cv")]
        latencies = [float(m["latency_ms"]) for m in metrics if m.get("latency_ms")]

        speed_score = self._piecewise(speed, [(100, 40), (160, 70), (200, 92), (240, 100), (280, 98), (330, 75), (400, 40)])
        pause_score = self._piecewise(long_per_min, [(0, 100), (1, 95), (2, 82), (3, 68), (4, 55), (6, 32), (10, 20)])

        parts: list[tuple[float, float]] = [(0.32, speed_score), (0.30, pause_score)]
        f0_std = sum(f0s) / len(f0s) if f0s else None
        if f0_std is not None:
            pitch_score = self._piecewise(f0_std, [(0, 50), (0.8, 65), (1.5, 85), (2.2, 100), (3.5, 100), (4.5, 78), (6, 55)])
            parts.append((0.24, pitch_score))
        rms_cv = sum(rms_cvs) / len(rms_cvs) if rms_cvs else None
        if rms_cv is not None:
            volume_score = self._piecewise(rms_cv, [(0, 70), (0.1, 85), (0.2, 100), (0.5, 100), (0.8, 80), (1.2, 60), (2, 40)])
            parts.append((0.14, volume_score))
        weight = sum(w for w, _ in parts) or 1.0
        score = int(max(20, min(95, round(sum(w * s for w, s in parts) / weight))))

        pieces = [f"语速约 {round(speed)} 字/分"]
        pieces.append(f"长停顿 {long_per_min:.1f} 次/分")
        if f0_std is not None:
            pieces.append(f"音高波动 {f0_std:.1f} 半音")
        if rms_cv is not None:
            pieces.append(f"音量波动 {rms_cv:.2f}")
        comment = "；".join(pieces) + "。"

        detail = {
            "speed_cpm": round(speed),
            "long_pause_per_min": round(long_per_min, 2),
            "f0_std_st": round(f0_std, 2) if f0_std is not None else None,
            "rms_cv": round(rms_cv, 2) if rms_cv is not None else None,
            "avg_latency_ms": round(sum(latencies) / len(latencies)) if latencies else None,
            "answers_used": len(items),
        }
        return {"name": "表达", "score": score, "comment": comment}, detail

    async def _llm_report(self) -> dict | None:
        transcript = "\n".join(
            f"{'面试官' if t['role'] == 'agent' else '候选人'}：{t['text'][:400]}" for t in self.turns[-24:]
        )
        system = (
            "你是资深面试教练。基于下面这场模拟面试的转录，给候选人一个训练用复盘。"
            "只评估转录能支撑的三个维度：内容、结构、流畅。不要评价语气/语速/自信（没有音频）。"
            "不要给录用结论。只输出 JSON："
            '{"dimensions":[{"name":"内容","score":0-100,"comment":"..."},'
            '{"name":"结构",...},{"name":"流畅",...}],'
            '"summary":"2-3 句总体评价"}'
        )
        data = await self.llm.chat_json(system, transcript, temperature=0.3, max_tokens=700)
        if isinstance(data, dict) and isinstance(data.get("dimensions"), list) and len(data["dimensions"]) >= 3:
            return data
        return None
