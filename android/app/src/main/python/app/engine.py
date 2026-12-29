"""有谱 YOUPU engine.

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

import logging

import asyncio
import hashlib
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import db, question_seed, scoring, tts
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
MIN_INTERRUPT_ANSWER_MS = 45_000
INTERRUPT_FORCE_RANGE_MS = (45_000, 60_000)
INTERRUPT_RESUME_LIMIT_MS = 30_000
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
1. 4-6 道主问题，围绕 3-4 个真实话题：经历深挖、能力/专业、协作或抗压、动机匹配。不要为了覆盖而硬凑题。
2. 问题必须口语化、具体、可回答；不要出现「请列举」「请分析」这种书面语。
3. 每道主问题不超过 35 个字，一句话只问一件事，不要报简历或 JD 里的数字。
4. 每题给一个 competency（考察点，4-8 字）。
5. 结合候选人背景与 JD 的具体线索（项目、行业、技能）出题；每道题都要像一个真实面试官会问的问题，不要为了显得专业而问偏、问细、问刁钻。
6. 可选字段：type（project/scenario/collaboration/stress/trap/motivation）、
   ask_points（2-4 个短句）、followups（1-2 个追问）、difficulty（1-3）、time_budget_s（60-90）。
7. 不要生成「你还有什么想问我的」这类反问：收尾反问是固定的，由系统单独提出。
8. 如果背景里有某个最突出的项目，不要每场都只问它；至少换一个不同角度或另一段经历。避免和「最近问过」的题面重复。
9. 题目只能考察岗位、JD 或候选人背景中出现的技能/场景；不要凭空引入网络配置、开发语言等未提及的技术。无法判断时改问该岗位通用的判断、协作或项目取舍，不要默认候选人做产品。
10. 读取本机用户反馈：太泛就增加岗位/JD 具体场景；重复就换角度；太难就降低隐含前提；用户明确要求优先。
11. 候选人经验以背景为准；不要假设其拥有未提及的年限/经验，0 经验时不要用“经验比你少”的对比。
12. 只输出 JSON，格式：
{"questions":[{"text":"...","competency":"...","kind":"normal","type":"project","ask_points":["...","..."],"followups":["..."],"difficulty":2,"time_budget_s":75}]}
kind 只能是 normal 或 stress，最多 1 道 stress（如「如果这次没过你觉得原因是什么」）。"""

PLAN_USER = """目标岗位：{role}
候选人背景：
{background}

岗位 JD：
{jd}

本场只练：{focus}

本机用户反馈（用于调整出题，不要照抄原文）：
{quality_feedback}

用户最近完成题库校准的偏好摘要（如果非空，必须优先遵守）：
{calibration_context}

最近问过、这次尽量避免重复的题（只用来换角度，不要照抄）：
{recent}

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
    "ask": "如果新问题和上一段属于同一话题，可以自然承接；如果换了话题，直接问，不要强行复述上一段，也不要用“明白/你提到”硬接。",
    "probe": "针对候选人刚才的回答追问一个更具体的点，不要换话题。",
    "interrupt": "打断候选人，要求他先把结论说清楚（你正在打断他）。",
    "stress": "问一个带压力的追问或质疑（不是人身攻击）。不要强行复述上一段；直接问，必要时用中性的“换个角度”。",
    "ack_resume": "表示知道了，并把话题拉回原来的问题。",
    "closing_question": "询问候选人有没有想问你的问题，然后结束。",
    "closing_ack": "对候选人的反问表示感谢，简短收尾。",
  "clarification": "候选人追问了题目含义。先用一两句话澄清题目关注点，不要评价候选人。",
  "question_repeat": "把原问题重新问一遍，不要换题，不要评价。",
}

# Plan cache: same role/background/JD does not need a fresh LLM plan every time.
# The UI pre-warms this after the profile changes, so "开始面试" can skip the plan call.
_PLAN_CACHE: dict[str, tuple[float, list[dict], str]] = {}
_PLAN_TTL = 1800.0


def _plan_key(role: str, background: str, jd: str, model: str, quality: str = "") -> str:
    raw = f"{model}\x1f{role}\x1f{background}\x1f{jd}\x1f{quality}".encode("utf-8")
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
    probe.is_prewarm = True
    try:
        await probe._make_plan()  # noqa: SLF001 - intentional warm-up
        return True
    except Exception:  # noqa: BLE001 - warm-up is best effort
        return False


logger = logging.getLogger("youpu.engine")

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
    clarification_text: str = ""
    clarification_count: int = 0
    answer_refined: str = ""
    refine_status: str = "off"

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
        focus = cfg.get("focus") if isinstance(cfg.get("focus"), dict) else {}
        self.focus = str(focus.get("title") or "").strip()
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
        self.tts_startup_budget_s = float(cfg.get("tts_startup_budget_s", 10.0))
        self.tts_line_budget_s = float(cfg.get("tts_line_budget_s", 12.0))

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
        # Lightweight session memory: enough to make the next interviewer line
        # reference the previous answer without re-sending the whole transcript.
        self.memory: dict = {
            "threads": [],
            "recent": [],
            "facts": [],
            "open_loops": [],
        }
        # Text spoken before a forced interruption. The client sends it as an
        # answer fragment; it is prepended to the final answer so the report
        # never loses the candidate's first few dozen words.
        self._answer_fragments: list[str] = []
        # minimum signal required before a report gets a score
        self.min_report_duration = float(cfg.get("min_report_seconds", 90))
        self.min_report_answers = int(cfg.get("min_report_answers", 2))
        self.min_report_chars = int(cfg.get("min_report_chars", 80))

        self.plan: list[Question] = []
        self.plan_source = "seed"
        self.is_prewarm = False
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
        self.refine_enabled = bool(cfg.get("refine_answers", False))
        self.llm_usage_start = dict(getattr(llm, "usage", {}) or {}) if llm else {}
        self.opening_buffer = str(cfg.get("opening_buffer") or "").strip()
        self.refine_tasks: set[asyncio.Task] = set()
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
        self._interrupt_at = 0.0
        self._interrupt_cut_sent = False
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
        target_years = self.params.get("target", {}).get("years") if isinstance(self.params.get("target"), dict) else None
        zero_exp = (target_years == 0) or bool(__import__("re").search(r"无.{0,6}经验|0\s*年|零经验", self.background or ""))
        if zero_exp:
            # Never imply a fresh candidate has experience they do not have.
            self._stress_pool = [q for q in self._stress_pool if "经验比你少" not in q]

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
        self.voice_usage = {
            "provider": tts.provider_of(self.voice),
            "tts_calls": 0,
            "tts_cache_hits": 0,
            "tts_billing_chars": 0,
            "tts_est_cost_cny": 0.0,
            "tts_latency_ms": 0,
            "tts_fallback_calls": 0,
        }

    # ------------------------------------------------------------------ util
    def elapsed(self) -> float:
        return time.time() - self.started

    def style(self) -> dict:
        h = self.harshness
        rate = 1.15 + (h - 3) * 0.045
        pitch = (3 - h) * 2.0
        return {"rate": round(max(0.82, min(1.35, rate)), 2), "pitch": round(pitch, 1)}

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
        if result.state != "ready" and tts.provider_of(self.voice) == "deepseek":
            # Keep the interview audible if the paid provider fails. This is
            # explicitly counted as a fallback, not as DeepSeek audio.
            try:
                edge = await asyncio.wait_for(
                    tts.speak(text, tts.DEFAULT_VOICE, st["rate"], st["pitch"], timeout_s=min(3.0, budget)),
                    timeout=min(3.25, budget + 0.25),
                )
                if edge.audio_url:
                    result = edge
                    self.voice_usage["tts_fallback_calls"] += 1
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001 - best effort
                pass
        if result.state == "ready" and result.provider == "deepseek":
            if result.cache == "hit":
                self.voice_usage["tts_cache_hits"] += 1
            else:
                self.voice_usage["tts_calls"] += 1
                self.voice_usage["tts_billing_chars"] += int(result.billing_chars or 0)
                self.voice_usage["tts_est_cost_cny"] += float(result.est_cost_cny or 0.0)
                self.voice_usage["tts_latency_ms"] += int(result.elapsed_ms or 0)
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
        try:
            logger.info("line kind=%s speech=%s audio=%s", kind, getattr(speech, "state", "?"), bool(speech.audio_url))
        except Exception:
            pass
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
        if preferred and any(p in preferred for p in ("反问我", "不是让你", "什么意思", "我问你项目", "我问你项目里")):
            preferred = None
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
        buffer_task = None
        if self.opening_buffer:
            buffer_task = asyncio.create_task(
                self._tts(self.opening_buffer, kind="opening_buffer", budget_s=self.tts_startup_budget_s)
            )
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
        buffer_audio = await buffer_task if buffer_task is not None else None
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
        prefix = []
        if self.opening_buffer:
            self._record_turn("agent", self.opening_buffer)
            prefix.append(self._line(self.opening_buffer, buffer_audio, kind="opening_buffer"))
        return [
            self._line(GREETING, greeting, kind="greeting"),
            *prefix,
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
            self._build_threads()
            first = plan[0].text if plan else ""
            # Generated plans usually start with a self-intro, which we just asked.
            self.plan_start_index = 1 if self._is_self_intro(first) else 0
        except Exception as exc:  # noqa: BLE001
            self.plan_error = exc
            raise
        finally:
            self.plan_ready = True

    THREAD_LABELS = {
        "self_intro": "开场与背景",
        "project": "项目深挖",
        "scenario": "场景判断",
        "collaboration": "协作方式",
        "motivation": "动机匹配",
        "stress": "压力反应",
        "trap": "压力反应",
    }

    def _build_threads(self) -> None:
        """Group the plan into 3-5 conversational threads.

        The plan is still an agenda, not a script. Thread labels let the next
        interviewer line name what it is doing, and let the fallback transition
        bridge from the previous answer instead of saying "好的，下一题".
        """
        threads: list[dict] = []
        by_index: dict[int, int] = {}
        for index, question in enumerate(self.plan):
            label = self.THREAD_LABELS.get(question.type or "", "综合判断")
            if threads and threads[-1]["title"] == label and len(threads[-1]["indices"]) < 2:
                threads[-1]["indices"].append(index)
            else:
                threads.append({"id": len(threads), "title": label, "indices": [index]})
            by_index[index] = len(threads) - 1
        while len(threads) > 5:
            # Merge the two smallest adjacent threads; keep a small agenda.
            smallest = min(
                range(len(threads) - 1),
                key=lambda i: len(threads[i]["indices"]) + len(threads[i + 1]["indices"]),
            )
            threads[smallest]["indices"].extend(threads[smallest + 1]["indices"])
            threads.pop(smallest + 1)
            by_index = {}
            for tid, thread in enumerate(threads):
                for idx in thread["indices"]:
                    by_index[idx] = tid
        for tid, thread in enumerate(threads):
            thread["id"] = tid
        self.memory["threads"] = threads
        self.memory["thread_by_index"] = by_index

    def _thread_title(self, index: int) -> str:
        threads = self.memory.get("threads") or []
        tid = (self.memory.get("thread_by_index") or {}).get(index)
        if tid is None or tid >= len(threads):
            return "综合判断"
        return str(threads[tid].get("title") or "综合判断")

    def _remember(self, text: str, qa: QA | None) -> None:
        """Store a compact answer digest for the next transition."""
        answer = (text or "").strip()
        if not answer:
            return
        question = qa.question if qa is not None else ""
        thread = self._thread_title(qa.question_index) if qa is not None else "综合判断"
        clean = re.sub(r"\s+", " ", answer)
        facts = re.findall(r"\d+(?:\.\d+)?\s*(?:%|个|万|千|百|人|天|周|月|年)?", clean)[:5]
        vague = len(clean) < 60 or bool(re.search(r"(差不多|还行|挺好的|大概|可能吧|没想好|说不清)", clean))
        self.memory["recent"].append(
            {"question": question, "answer": clean[:500], "thread": thread, "vague": vague}
        )
        self.memory["recent"] = self.memory["recent"][-4:]
        for fact in facts:
            if fact not in self.memory["facts"]:
                self.memory["facts"].append(fact)
        if vague:
            self.memory["open_loops"].append(question)
            self.memory["open_loops"] = self.memory["open_loops"][-5:]

    def _bridge_sentence(self) -> str:
        recent = self.memory.get("recent") or []
        if not recent:
            return ""
        answer = re.sub(r"^[嗯啊额那个就是]+", "", recent[-1].get("answer") or "").strip()
        if not answer:
            return ""
        snippet = re.split(r"[，。；！？,.;!?]", answer)[0].strip()
        if len(snippet) > 18:
            snippet = snippet[:18]
        # Never build a transition from a greeting / filler / bare pronoun.
        # A line like "你刚才提到「你好」" looks broken to the candidate.
        if len(snippet) < 6 or snippet in ("你好", "您好", "嗯", "好的", "我是", "我觉得"):
            return ""
        last_question = str(recent[-1].get("question") or "")
        if any(k in last_question for k in ("介绍一下", "自我介绍", "你好")):
            return ""
        return f"你刚才提到「{snippet}」，"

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
            # Backchannels are free Edge fillers even when the paid DeepSeek
            # voice is selected; they are not part of the billed session lines.
            backchannel_voice = tts.DEFAULT_VOICE if tts.provider_of(self.voice) == "deepseek" else self.voice
            self.backchannels = await tts.pregen_backchannels(backchannel_voice, st["rate"], st["pitch"])
        except Exception:  # noqa: BLE001
            self.backchannels = {}

    async def _make_plan(self) -> list[Question]:
        model = getattr(self.llm, "model", "") if self.llm else ""
        quality_context = db.recent_quality_context()
        calibration_context = db.latest_calibration_context()
        key = _plan_key(self.role, self.background, self.jd, model, quality_context + "\x1f" + calibration_context)
        cached = _plan_cache_get(key)
        if cached:
            plan, source = cached
            self.plan_source = source
            # Consume the pre-warmed plan once: a second session must not get
            # the exact same plan just because the profile is unchanged.
            _PLAN_CACHE.pop(key, None)
            return plan
        # 1) try LLM generation
        if self.llm and self.llm.enabled:
            try:
                recent = db.recent_question_texts(12)
                recent_norm = {question_seed.normalize_question_text(t) for t in recent if t}
                data = await self.llm.chat_json(
                    PLAN_SYSTEM,
                    PLAN_USER.format(
                        role=self.role,
                        background=self.background[:1800] or "（未填写）",
                        jd=self.jd[:1800] or "（未填写）",
                        focus=self.focus or "（无指定；按候选人弱点选）",
                        quality_feedback=quality_context or "（无）",
                        calibration_context=calibration_context or "（无）",
                        recent="；".join(recent) or "（无）",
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
                            if question_seed.normalize_question_text(row.get("text", "")) in recent_norm:
                                continue
                            plan.append(Question(**row))
                        elif codes:
                            raw_text = str(it.get("text") or "")[:60] if isinstance(it, dict) else ""
                            rejected.append({"text": raw_text, "codes": codes})
                if len(plan) >= 4:
                    self.plan_source = "llm"
                    if self.is_prewarm:
                        _plan_cache_put(key, plan, "llm")
                    # Do not append every generated plan to the bank. The bank
                    # is for curated/reviewed questions; generated plans are
                    # session-local unless a later review promotes them.
                    return plan
                # The model answered but the quality gate left too few usable
                # questions: fall back to the seed plan (OQ-14 option A). LLM
                # errors still propagate below so 空内容/401 tests keep working.
                self.plan_source = "seed"
                self.plan_rejected = rejected
                seed_plan = self._seed_plan()
                if self.is_prewarm:
                    _plan_cache_put(key, seed_plan, "seed")
                self._persist_seed_rows()
                return seed_plan
            except LLMError as exc:
                # A bad key, quota or temporary provider error must not leave
                # the interview half-alive. Use the curated seed plan and keep
                # the session usable; scoring will fall back to rules if needed.
                self.plan_source = "seed"
                self.plan_fallback_reason = str(exc)[:200]
                seed_plan = self._seed_plan()
                if self.is_prewarm:
                    _plan_cache_put(key, seed_plan, "seed")
                self._persist_seed_rows()
                return seed_plan
            except Exception as exc:  # noqa: BLE001
                self.plan_source = "seed"
                self.plan_fallback_reason = str(exc)[:200]
                seed_plan = self._seed_plan()
                if self.is_prewarm:
                    _plan_cache_put(key, seed_plan, "seed")
                self._persist_seed_rows()
                return seed_plan

        # 2) no LLM: seeded structured plan (same contract as the fallback path)
        self.plan_source = "seed"
        plan = self._seed_plan()
        if self.is_prewarm:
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
            # A pressure question must not fake continuity. If the model starts
            # with a forced "明白/你提到" bridge, fall back to the bare question.
            if (task == "stress" or "换话题" in context) and text.startswith(("明白", "你刚才", "你提到", "你说")):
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
            current = self.plan[self.qi] if 0 <= self.qi < len(self.plan) else None
            recent = self.memory.get("recent") or []
            same_thread = bool(current and recent and (recent[-1].get("thread") == self._thread_title(self.qi) or recent[-1].get("thread") == "综合判断"))
            bridge = self._bridge_sentence() if same_thread else ""
            if not bridge:
                if h <= 2:
                    return f"我们换个方向。{q}"
                if h == 3:
                    return f"换个问题：{q}"
                return f"下一个问题。{q}"
            if h <= 2:
                return f"{bridge}我们接着看下一个问题：{q}"
            if h == 3:
                return f"{bridge}下一个问题：{q}"
            return f"{bridge}下一个问题。{q}"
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
        question_index: int | None = None,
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
        if self._answer_fragments:
            text = "".join(self._answer_fragments) + text
            self._answer_fragments = []
        if metrics is not None and isinstance(metrics, dict) and self.last_tone:
            metrics = {**metrics, "tone": self.last_tone}

        if self.awaiting_closing:
            return await self._answer_closing(text, metrics, asr_obj)
        if self.awaiting_repeat:
            return await self._answer_repeat(text, metrics, asr_obj)

        now = time.time()
        dur_ms = max(0, int((now - self.last_ask_ts) * 1000))
        qa = self.qa[-1] if self.qa else None
        if question_index is not None:
            try:
                wanted = int(question_index)
                qa = next((x for x in reversed(self.qa) if int(x.question_index) == wanted), qa)
            except (TypeError, ValueError):
                pass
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
            self._remember(text, qa)
            self._start_refinement(qa, text)
            if over_budget:
                qa.timeup = True
                qa.cut_off = qa.cut_off or self.cut_off_sent
                self._event("timeup", f"{dur_ms}ms", source="system", phase="answer")

        # Stress / follow-up / closing all answer on the same turn model.
        if qa is not None and qa.type == "stress":
            return await self._advance_main()
        if over_budget:
            return await self._advance_main()

        # A one-word/refusal answer is not context for a follow-up. Asking
        # "give a concrete example" here makes the interviewer look incoherent.
        weak_answer = len(text) < 18 or bool(re.search(r"^(嗯+|啊+|哦+|不知道|没想好|不清楚|什么意思|随便|没有)", text))
        if weak_answer:
            # Do not utter a transition line and a new question back-to-back:
            # the candidate should hear exactly one interviewer turn here.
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

    async def on_clarification(self, text: str, metrics: dict | None = None) -> list[dict]:
        """Answer a candidate clarification without recording an answer.

        Clarifications are capped at one per question and never enter QA
        answers/scoring; after the clarification the original question is
        asked again.
        """
        text = (text or "").strip()
        if not text or self.ended or self.finished or not self.awaiting_answer:
            return []
        qa = self.qa[-1] if self.qa else None
        if qa is None:
            return []
        if qa.clarification_count >= 1:
            line = await self._say(
                "clarification",
                fallback="这道题我们先只追问一次，回到刚才的问题。",
                context="候选人再次追问，但本题追问次数已用完。",
                kind="clarification",
            )
            repeat = await self._say(
                "question_repeat",
                question=qa.question,
                fallback=qa.question,
                kind="question_repeat",
                extra_meta={"question_index": qa.question_index},
            )
            return [*line, *repeat, {"type": "listen", "on": True, "awaiting": "answer"}]
        qa.clarification_count += 1
        qa.clarification_text = text
        self._event("clarification", text[:120], source="system", phase="answer")
        line = await self._say(
            "clarification",
            fallback="好，我补充一下这道题关注的重点，然后我们回到原问题。",
            context=f"候选人追问：{text[:220]}；原问题：{qa.question}",
            kind="clarification",
        )
        repeat = await self._say(
            "question_repeat",
            question=qa.question,
            fallback=qa.question,
            kind="question_repeat",
            extra_meta={"question_index": qa.question_index},
        )
        self._expect_answer()
        return [*line, *repeat, {"type": "listen", "on": True, "awaiting": "answer"}]

    async def on_skip_answer(self) -> list[dict]:
        """Advance without recording a candidate turn when ASR cannot recover.

        This is a deliberate fail-open path: a broken transcript must not trap
        the candidate on a question. The report will show this question as
        unanswered, not as a fabricated answer.
        """
        if self.ended or self.finished:
            return []
        self.awaiting_answer = False
        self.awaiting_repeat = False
        self._answer_fragments = []
        if self.awaiting_closing:
            # The closing question is already on screen; _begin_closing would
            # return [] because awaiting_closing is already true and the
            # session would hang forever. A skip is a valid close.
            self.awaiting_closing = False
            ack = await self._say("closing_ack", fallback=CLOSING_ACK, kind="closing_ack")
            return [*ack, *await self._finish("completed")]
        return await self._advance_main()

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
        # One question at a time. A duplicate advance must never append a
        # second question while the candidate is still expected to answer.
        if self.awaiting_answer or self.awaiting_closing:
            return []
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
        thread = self._thread_title(self.qi)
        recent = self.memory.get("recent") or []
        stress_q = q.type in ("stress", "trap")
        same_thread = bool(recent and (recent[-1].get("thread") == thread or recent[-1].get("thread") == "综合判断"))
        ctx = f"当前话题：{thread}。这是第 {self.qi + 1} 个问题。"
        if recent:
            prev = recent[-1]
            ctx += f"\n上一轮问题：{prev.get('question', '')}\n候选人回答：{prev.get('answer', '')[:360]}"
            if stress_q:
                ctx += "\n这是压力题：直接问，不要强行复述上一段；不要用“明白/你提到”硬接。"
            elif same_thread:
                ctx += "\n可以自然承接上一段回答；不要只说“好的，下一题”。"
            else:
                ctx += "\n这是换话题：直接问，不要强行引用上一段；必要时用中性的“我们换个方向”。"
        task = "stress" if stress_q else "ask"
        fallback = q.text if stress_q else self._template_line("ask", q.text)
        line = await self._say(
            task,
            question=q.text,
            fallback=fallback,
            context=ctx,
            extra_meta={"thread": thread},
            kind=task,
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
            due = vague and self.rng.random() < 0.75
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
        if self.stress_used >= self.targets["stress"]:
            self.pending["stress"] = False
            return []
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
        # Do not cut to the report with no explanation: the interviewer
        # explicitly says they have to leave, then the session ends.
        line = await self._say(
            "abrupt_end",
            fallback="我还有事，先到这里，之后再聊吧。",
            kind="abrupt_end",
        )
        self._event("abrupt_end", "", source="system", phase="end")
        return [*line, *await self._finish("abrupt")]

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

    async def on_tick(self, elapsed_ms: int, live_text: str = "") -> list[dict]:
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

        if self._interrupt_at and not self._interrupt_cut_sent and self.awaiting_answer and (time.time() - self._interrupt_at) >= INTERRUPT_RESUME_LIMIT_MS / 1000:
            self._interrupt_cut_sent = True
            self._event("time_budget", "after_interrupt_cutoff", source="system", phase="answer")
            line = await self._say("ack_resume", fallback="这道题先到这。", kind="ack_resume")
            return [*actions, *line, *await self._advance_main()]

        interrupt = await self._maybe_interrupt(elapsed_ms, live_text)
        return [*actions, *interrupt]

    def _looks_off_topic(self, text: str, qa: QA | None) -> bool:
        """Conservative live relevance check; None when text is too short."""
        clean = re.sub(r"\s+", "", text or "")
        if qa is None or len(clean) < 40:
            return False
        qtext = (qa.question or "") + "".join(qa.ask_points or [])
        qwords = {qtext[i:i + 2] for i in range(max(0, len(qtext) - 1))}
        hits = sum(1 for w in qwords if w and w in clean)
        # Many valid answers paraphrase, so only a clearly long answer with
        # almost no question vocabulary is treated as off-topic.
        return len(clean) >= 160 and hits == 0

    def _interrupt_due(self, elapsed_ms: int, live_text: str = "") -> tuple[bool, str]:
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
            return True, "overtime"
        qa = self.qa[-1] if self.qa else None
        if qa is not None and elapsed_ms >= 60_000 and self._looks_off_topic(live_text, qa):
            return True, "off_topic"
        return False, ""

    async def _maybe_interrupt(self, elapsed_ms: int, live_text: str = "") -> list[dict]:
        if elapsed_ms < MIN_INTERRUPT_ANSWER_MS:
            return []
        due, source = self._interrupt_due(elapsed_ms, live_text)
        if not due:
            return []
        if not self._event_allowed("interrupt"):
            if source == "budget":
                self.pending["interrupt"] = True
            return []
        self.pending["interrupt"] = False
        self.interrupt_used = True
        self.interrupt_used_count += 1
        self._interrupt_at = time.time()
        self._interrupt_cut_sent = False
        self._event("interrupt", f"at {elapsed_ms}ms", source=source, phase="answer")
        line = await self._say(
            "interrupt",
            fallback=self._template_line("interrupt"),
            context=f"候选人已经连续说了 {elapsed_ms // 1000} 秒。",
            kind="interrupt",
        )
        if self.qa:
            self.qa[-1].interrupted_pending = True
        self._expect_answer(reset_clock=False)
        return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]

    def on_refined_answer(self, text: str, question_index: int | None = None) -> None:
        clean = (text or "").strip()
        if not clean:
            return
        candidates = [q for q in reversed(self.qa) if q.answered]
        if question_index is not None:
            candidates = [q for q in candidates if int(q.question_index) == int(question_index)]
        if candidates:
            qa = candidates[0]
            if len(clean) >= max(4, len(qa.answer) * 0.25) and len(clean) <= len(qa.answer) * 2:
                qa.answer_refined = clean
                qa.refine_status = "ready"

    def on_answer_fragment(self, text: str, metrics: dict | None = None) -> None:
        """Keep candidate speech that arrived before/while being interrupted.

        The client sends this when it stops capture for a forced interviewer
        interrupt or when the candidate barge-ins over the agent. The final
        answer is assembled from these fragments plus the resumption text.
        """
        clean = (text or "").strip()
        if not clean or self.finished:
            return
        self._answer_fragments.append(clean)

    def on_interrupt_ack(self, stopped: bool = True) -> None:
        """Telemetry for the client side of a forced interruption.

        It lets a future auto-repeat watchdog distinguish "user stopped" from
        "user is still talking over the interruption line".
        """
        self._event("interrupt_ack", "stopped" if stopped else "still_speaking", source="system", phase="ask")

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
            return await self._abrupt_end()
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
    def _expect_answer(self, *, reset_clock: bool = True) -> None:
        """A line that expects an answer just finished playing.

        Resets per-answer budget/interrupt state. ``reset_clock`` is false for
        an in-answer interruption/resume: the question clock must stay anchored
        to the original question, otherwise a slow TTS line can reset it to the
        same instant as the answer and Q1 is reported as 0 seconds.
        """
        now = time.time()
        if reset_clock:
            self.last_ask_ts = now
            self._answer_fragments = []
        self.awaiting_answer = True
        self.awaiting_repeat = False
        self.awaiting_closing = False
        self._turn_started_at = now
        if reset_clock:
            self._interrupt_at = 0.0
            self._interrupt_cut_sent = False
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

    def _start_refinement(self, qa: QA, raw: str) -> None:
        if not self.refine_enabled or not (self.llm and self.llm.enabled):
            qa.refine_status = "off"
            return
        if len(raw.strip()) < 8:
            qa.refine_status = "skipped"
            return
        qa.refine_status = "pending"
        task = asyncio.create_task(self._refine_answer(qa, raw))
        self.refine_tasks.add(task)
        task.add_done_callback(lambda t: self.refine_tasks.discard(t))

    async def _refine_answer(self, qa: QA, raw: str) -> None:
        system = (
            "你是面试记录整理助手。只清理候选人回答中的语气词、无意义重复和 ASR 断句噪声，"
            "补标点、保留原意；绝不新增事实、数字、项目或结论；无法确定就保留原文。只输出整理后的回答。"
        )
        user = f"题目：{qa.question}\n原始回答：{raw}\n整理后的回答："
        try:
            text = await asyncio.wait_for(
                self.llm.chat(system, user, temperature=0.1, max_tokens=700),
                timeout=20,
            )
            clean = str(text or "").strip().strip('"“”')
            if not clean or len(clean) < max(4, len(raw) * 0.25) or len(clean) > len(raw) * 2:
                raise ValueError("bad refined length")
            if sorted(set(re.findall(r"\d+", clean))) - sorted(set(re.findall(r"\d+", raw))):
                raise ValueError("new numbers")
            qa.answer_refined = clean
            qa.refine_status = "ready"
        except Exception:
            qa.refine_status = "failed"

    async def _wait_refinements(self, timeout_s: float = 4.0) -> None:
        if not self.refine_tasks:
            return
        try:
            await asyncio.wait_for(asyncio.gather(*list(self.refine_tasks), return_exceptions=True), timeout=timeout_s)
        except asyncio.TimeoutError:
            pass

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
                    "answer": qa.answer_refined or qa.answer,
                    "answer_raw": qa.answer,
                    "refine_status": qa.refine_status,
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
            "usage": {
                **self.voice_usage,
                "tts_est_cost_cny": round(float(self.voice_usage["tts_est_cost_cny"]), 6),
            },
        }

    def _scoring_input(self, duration: float | None = None) -> scoring.SessionInput:
        """Adapt live engine state to the scoring module's input contract.

        T04 reads only public QA/turn state; dialogue, events and TTS are
        untouched.  ``params.target`` (T06's optional city/years/salary) and a
        manual difficulty override are forwarded when present (D-21/D-31).
        """
        target: dict | None = None
        raw_target = self.params.get("target")
        if isinstance(raw_target, dict) and raw_target:
            target = dict(raw_target)
        manual = self.params.get("difficulty")
        if manual is None:
            manual = self.params.get("difficulty_manual")
        if manual is not None:
            target = dict(target or {})
            target.setdefault("difficulty", manual)
        return scoring.SessionInput(
            session_id=self.sid,
            role=self.role,
            duration_s=self.elapsed() if duration is None else duration,
            end_reason=self.end_reason,
            answers=scoring.answers_from_qa(self.qa, self.events),
            turns=list(self.turns),
            events=list(self.events),
            target=target,
            min_report_seconds=self.min_report_duration,
            min_report_answers=self.min_report_answers,
            min_report_chars=self.min_report_chars,
            qa_rows=self._qa_report(),
            filler_detail=self._filler_detail(),
            extra_report={
                "event_summary": self._event_summary(),
                "question_stats": self._question_stats(),
                "voice": self._voice_report(),
                "plan_source": self.plan_source,
                "plan_rejected": self.plan_rejected,
                "pressure_mode": self.pressure_mode,
            },
            closing_reason=self.closing_reason,
        )

    def _filler_detail(self) -> dict[str, int]:
        hits = {word: 0 for word in FILLER_WORDS}
        for turn in self.turns:
            if turn.get("role") != "user":
                continue
            text = str(turn.get("text") or "")
            for word in FILLER_WORDS:
                hits[word] += text.count(word)
        return {word: count for word, count in hits.items() if count}

    def _prior_scores(self) -> list[int]:
        """Chronological scores of recent v2 scored reports.

        D-24: legacy rows are labelled and excluded from the v2 baseline math,
        and the current session is skipped so a session never baselines itself.
        """
        try:
            rows = db.recent_report_rows(limit=12)
        except Exception:  # noqa: BLE001 - the baseline is best effort
            return []
        scores: list[int] = []
        for row in reversed(rows):
            if row.get("id") == self.sid:
                continue
            report = row.get("report") or {}
            if report.get("schema_version") != scoring.SCHEMA_VERSION:
                continue
            if report.get("insufficient") is not False:
                continue
            score = report.get("score")
            if isinstance(score, (int, float)) and not isinstance(score, bool):
                scores.append(int(score))
        return scores[-scoring.PERSONAL_WINDOW:]

    def _model_usage(self) -> dict:
        usage = getattr(self.llm, "usage", {}) if self.llm else {}
        start = self.llm_usage_start or {}
        prompt = max(0, int(usage.get("prompt_tokens", 0)) - int(start.get("prompt_tokens", 0)))
        completion = max(0, int(usage.get("completion_tokens", 0)) - int(start.get("completion_tokens", 0)))
        model = str(getattr(self.llm, "model", "") or "")
        # Local estimate only; provider billing is authoritative. Unknown
        # models intentionally get no CNY number.
        prices = {
            "deepseek-flash": (0.5, 2.0),
            "deepseek-v4-pro": (2.0, 8.0),
            "gpt-4o-mini": (1.1, 4.4),
            "gpt-4.1-mini": (2.9, 11.6),
        }
        rate = prices.get(model.lower(), (0.0, 0.0))
        estimated = ((prompt * rate[0]) + (completion * rate[1])) / 1_000_000
        return {
            "calls": max(0, int(usage.get("calls", 0)) - int(start.get("calls", 0))),
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "model": model,
            "estimated_cny": round(estimated, 4) if rate[0] or rate[1] else None,
        }

    async def build_report(self) -> dict:
        """Build the v2 report, persist it and return it.

        Report generation stays off the start path (``start_report`` warm-up is
        unchanged).  ``scoring.evaluate_session`` never raises, so the WS reply
        always receives a report-shaped dict.
        """
        await self._wait_refinements(4.0)
        duration = self.elapsed()
        ctx = scoring.SessionInput(
            session_id=self.sid,
            role=self.role,
            duration_s=duration,
            end_reason=self.end_reason,
            turns=list(self.turns),
            events=list(self.events),
            min_report_seconds=self.min_report_duration,
            min_report_answers=self.min_report_answers,
            min_report_chars=self.min_report_chars,
        )
        try:
            ctx = self._scoring_input(duration)
            report = await scoring.evaluate_session(ctx, self.llm, prior_scores=self._prior_scores())
        except Exception:  # noqa: BLE001 - a broken report must never break the WS reply
            report = scoring.evaluate_session_rules(ctx)
        if isinstance(report, dict):
            report["model_usage"] = self._model_usage()
        persisted = False
        for attempt in range(3):
            try:
                db.finish_session(
                    self.sid,
                    duration,
                    self.end_reason,
                    report,
                    report_version=scoring.SCHEMA_VERSION,
                )
                persisted = True
                break
            except Exception:  # noqa: BLE001
                logger.exception("failed to persist report (session %s, attempt %s)", self.sid, attempt + 1)
                await asyncio.sleep(0.15 * (attempt + 1))
        if not persisted:
            logger.error("report persistence exhausted (session %s); returning in-memory report", self.sid)
        return report
