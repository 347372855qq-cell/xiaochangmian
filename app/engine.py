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
"""
from __future__ import annotations

import asyncio
import hashlib
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any

from . import db, tts
from .llm import LLM, LLMError

FILLER_WORDS = [
    "嗯", "呃", "额", "那个", "这个", "就是", "然后", "就是说", "怎么说呢",
    "其实", "可能", "应该", "反正", "差不多", "之类的",
]

# The first question is fixed and synthesized immediately; the rest of the plan
# is generated in the background while the candidate answers the self-intro.
GREETING = "你好，我是今天的面试官。"
FIXED_OPENING = "先简单介绍一下你自己。"

# ---------------------------------------------------------------------------
# starter question bank (used when no API key / as plan seeds)
# ---------------------------------------------------------------------------
TEMPLATES: dict[str, list[dict]] = {
    "product": [
        {"text": "先简单介绍一下你自己，重点讲讲和你应聘岗位最相关的一段经历。", "competency": "自我认知"},
        {"text": "讲一个你最有成就感的项目。你具体做了什么，结果怎么样？", "competency": "项目复盘"},
        {"text": "如果让你负责一个从 0 到 1 的产品，你会怎么判断值不值得做？", "competency": "产品判断"},
        {"text": "线上核心指标突然下降了 20%，你会怎么排查？", "competency": "数据分析"},
        {"text": "讲一次你和研发或设计意见不一致的经历，最后怎么解决的？", "competency": "跨团队协作"},
        {"text": "需求很多但资源有限，你怎么排优先级？举个真实例子。", "competency": "优先级管理"},
        {"text": "你为什么想来我们公司、做这个岗位？", "competency": "动机匹配"},
        {"text": "你最近一年主动学过什么？为什么学它？", "competency": "学习能力"},
    ],
    "tech": [
        {"text": "先简单介绍一下你自己，重点讲一个你最有代表性的技术项目。", "competency": "自我认知"},
        {"text": "挑一个你主导过的系统，讲讲它的整体架构和你做的关键取舍。", "competency": "系统设计"},
        {"text": "你遇到过最难排查的线上问题是什么？最后怎么定位的？", "competency": "故障排查"},
        {"text": "如果让你重新设计刚才那个系统，你会改哪里？为什么？", "competency": "反思与取舍"},
        {"text": "你怎么做技术选型？举一个你做过取舍的例子。", "competency": "技术判断"},
        {"text": "讲一次你和同事在方案上分歧很大的经历。", "competency": "协作沟通"},
        {"text": "你最近在学什么技术？为什么觉得它重要？", "competency": "学习能力"},
        {"text": "你对这个岗位最想了解的是什么？", "competency": "动机匹配"},
    ],
    "data": [
        {"text": "先简单介绍一下你自己，重点讲一个你做过的最有代表性的分析项目。", "competency": "自我认知"},
        {"text": "业务方说「数据不准」，你会怎么处理？", "competency": "数据治理"},
        {"text": "讲一个你从数据里发现业务机会或问题的例子。", "competency": "业务洞察"},
        {"text": "指标口径不一致导致结论冲突，你怎么解决？", "competency": "沟通协作"},
        {"text": "你怎么评估一个 A/B 实验的结论是否可信？", "competency": "实验设计"},
        {"text": "讲一次你的分析结论被业务方否定的经历。", "competency": "抗压与复盘"},
        {"text": "你为什么想做数据方向？", "competency": "动机匹配"},
        {"text": "你还有什么想问我的？", "competency": "反问"},
    ],
    "general": [
        {"text": "先简单介绍一下你自己。", "competency": "自我认知"},
        {"text": "讲一个你最有成就感的项目。你具体做了什么，结果怎么样？", "competency": "项目复盘"},
        {"text": "讲一次你遇到的最大困难，你是怎么解决的？", "competency": "问题解决"},
        {"text": "讲一次失败的经历，你从中学到了什么？", "competency": "反思能力"},
        {"text": "你和同事意见不一致的时候通常怎么处理？举个真实例子。", "competency": "协作沟通"},
        {"text": "时间紧、任务重的时候，你怎么安排？", "competency": "时间管理"},
        {"text": "你为什么选择我们公司、这个岗位？", "competency": "动机匹配"},
        {"text": "你还有什么想问我的？", "competency": "反问"},
    ],
}
ROLE_KEYWORDS = {
    "product": ["产品", "pm", "product", "策划", "增长"],
    "tech": ["开发", "工程师", "前端", "后端", "算法", "架构", "技术", "java", "python", "golang", "engineer"],
    "data": ["数据", "分析", "bi", "数仓", "算法", "data"],
}

STRESS_QUESTIONS = [
    "如果这次面试没有通过，你觉得最主要的原因会是什么？",
    "你刚才说的这些，换成别人是不是也能做？你的独特价值到底在哪？",
    "我感觉你的回答比较套路，有没有更真实、更具体的例子？",
    "你简历里写的这件事，听起来你只是参与，不是主导。你怎么证明是你做的？",
    "如果我告诉你，我们更倾向于招一个经验比你少但更有冲劲的人，你怎么看？",
    "你刚才的回答里，有哪些是你自己判断的，哪些是照着别人的方案做的？",
]

PROBE_FOCUS = [
    "你个人具体做了什么？",
    "当时最关键的判断是什么？",
    "结果有数据吗？基线是多少？",
    "如果重来一次，你会改哪里？",
    "这件事里最难的部分是什么？",
]

# ---------------------------------------------------------------------------
# plan generation prompts
# ---------------------------------------------------------------------------
PLAN_SYSTEM = """你是一位资深面试官。请根据候选人的背景和目标岗位 JD，生成一场真实面试的问题计划。
要求：
1. 6-9 道题，覆盖：自我介绍、经历深挖、能力/专业题、协作或抗压、动机匹配、反问。
2. 问题必须口语化、具体、可回答；不要出现「请列举」「请分析」这种书面语。
3. 每题给一个 competency（考察点，4-8 字）。
4. 结合候选人背景与 JD 的具体线索（项目、行业、技能）出题，不要泛泛而谈。
5. 只输出 JSON，格式：
{"questions":[{"text":"...","competency":"...","kind":"normal"}]}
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
    "closing": "结束这场面试，不透露结果，只说后续会通知。",
}

# Plan cache: same role/background/JD does not need a fresh LLM plan every time.
# The UI pre-warms this after the profile changes, so "开始面试" can skip the plan call.
_PLAN_CACHE: dict[str, tuple[float, list[dict]]] = {}
_PLAN_TTL = 1800.0


def _plan_key(role: str, background: str, jd: str, model: str) -> str:
    raw = f"{model}\x1f{role}\x1f{background}\x1f{jd}".encode("utf-8")
    return hashlib.sha1(raw).hexdigest()


def _plan_cache_get(key: str) -> list[Question] | None:
    item = _PLAN_CACHE.get(key)
    if not item:
        return None
    ts, rows = item
    if time.time() - ts > _PLAN_TTL:
        _PLAN_CACHE.pop(key, None)
        return None
    return [Question(text=r["text"], competency=r.get("competency", ""), kind=r.get("kind", "normal")) for r in rows]


def _plan_cache_put(key: str, plan: list[Question]) -> None:
    _PLAN_CACHE[key] = (
        time.time(),
        [{"text": q.text, "competency": q.competency, "kind": q.kind} for q in plan],
    )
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


@dataclass
class Question:
    text: str
    competency: str = ""
    kind: str = "normal"


@dataclass
class QA:
    question: str
    answer: str = ""
    asked_at: float = 0.0
    duration_ms: int = 0
    events: list[str] = field(default_factory=list)
    metrics: dict | None = None


class Engine:
    def __init__(self, session_id: int, cfg: dict, llm: LLM | None):
        self.sid = session_id
        self.cfg = cfg
        self.llm = llm
        self.role = (cfg.get("role") or "通用岗位").strip()
        self.background = (cfg.get("background") or "").strip()
        self.jd = (cfg.get("jd") or "").strip()
        self.params = cfg.get("params") or {}
        self.voice = cfg.get("voice") or tts.DEFAULT_VOICE

        self.harshness = max(1, min(5, int(self.params.get("harshness", 3))))
        self.interrupt_p = max(0.0, min(1.0, float(self.params.get("interrupt_probability", 0.15))))
        self.stress_p = max(0.0, min(1.0, float(self.params.get("stress_test_probability", 0.15))))
        self.event_p = max(0.0, min(1.0, float(self.params.get("event_frequency", 0.25))))
        self.silence_p = max(0.0, min(1.0, float(self.params.get("silence_probability", 0.15))))

        # hidden schedule (candidate never sees these); configurable for tests
        self.min_end = float(cfg.get("min_minutes", 0) or 0) * 60 if cfg.get("min_minutes") else random.uniform(5.5, 8.5) * 60
        self.max_end = float(cfg.get("max_minutes", 0) or 0) * 60 if cfg.get("max_minutes") else random.uniform(12.0, 16.0) * 60
        self._recent_probes: list[str] = []
        # minimum signal required before a report gets a score
        self.min_report_duration = float(cfg.get("min_report_seconds", 90))
        self.min_report_answers = int(cfg.get("min_report_answers", 2))
        self.min_report_chars = int(cfg.get("min_report_chars", 80))

        self.plan: list[Question] = []
        self.qi = 0
        self.followups_left = 2
        self.stress_used = 0
        self.qa: list[QA] = []
        self.turns: list[dict] = []
        self.events: list[dict] = []
        self.started = time.time()
        self.last_ask_ts = self.started
        self.ended = False
        self.end_reason = ""
        self.awaiting_repeat = False
        self.backchannels: dict[str, str] = {}
        self.bank_size = 0
        self.last_tone: dict | None = None
        self.interrupt_used = False
        self.report_task: asyncio.Task | None = None
        self.report_cache: dict | None = None
        self.plan_task: asyncio.Task | None = None
        self.plan_ready = False
        self.plan_error: Exception | None = None
        self.plan_started = False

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

    async def _tts(self, text: str) -> tuple[str | None, dict]:
        st = self.style()
        try:
            url = await asyncio.wait_for(tts.synth(text, self.voice, st["rate"], st["pitch"]), timeout=4.0)
        except Exception:  # noqa: BLE001 - client falls back to browser TTS
            url = None
        return url, st

    def _line(self, text: str, audio_url: str, style: dict, kind: str = "line", pause_ms: int = 0, meta: dict | None = None) -> dict:
        return {
            "type": "line",
            "text": text,
            "audio_url": audio_url,
            "style": style,
            "kind": kind,
            "pause_before_ms": pause_ms,
            "meta": meta or {},
        }

    # --------------------------------------------------------------- prepare
    async def prepare(self) -> list[dict]:
        """Start speaking immediately with a fixed opener.

        The plan is generated in the background while the candidate answers the
        self-intro, so the start latency no longer includes the planning LLM.
        """
        greeting_task = asyncio.create_task(self._tts(GREETING))
        opening_task = asyncio.create_task(self._tts(FIXED_OPENING))
        self.plan_task = asyncio.create_task(self._load_plan())
        try:
            self.bank_size = db.bank_count(self.role)
        except Exception:  # noqa: BLE001
            self.bank_size = 0
        # Backchannels are non-essential; do not block the first question on them.
        asyncio.create_task(self._warm_backchannels())

        (gurl, st), (ourl, _) = await asyncio.gather(greeting_task, opening_task)
        self.qa.append(QA(question=FIXED_OPENING, asked_at=time.time()))
        self._record_turn("agent", FIXED_OPENING)
        self.last_ask_ts = time.time()
        return [
            self._line(GREETING, gurl, st, kind="greeting"),
            self._line(FIXED_OPENING, ourl, st, kind="question"),
            {"type": "listen", "on": True, "awaiting": "answer"},
        ]

    async def _load_plan(self) -> None:
        try:
            plan = await self._make_plan()
            self.plan = plan
            first = plan[0].text if plan else ""
            # Generated plans usually start with a self-intro, which we just asked.
            self.plan_start_index = 1 if ("介绍" in first or "自我" in first) else 0
        except Exception as exc:  # noqa: BLE001
            self.plan_error = exc
            raise
        finally:
            self.plan_ready = True

    async def _ensure_plan(self) -> None:
        if not self.plan_started:
            if self.plan_task is not None:
                await self.plan_task
            if self.plan_error is not None:
                raise self.plan_error
            if not self.plan:
                raise LLMError("题目计划为空")
            self.qi = max(0, getattr(self, "plan_start_index", 0) - 1)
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
            return cached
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
                if isinstance(items, list):
                    for it in items[:10]:
                        if not isinstance(it, dict):
                            continue
                        text = str(it.get("text") or "").strip()
                        if text:
                            plan.append(Question(text, str(it.get("competency") or ""), str(it.get("kind") or "normal")))
                if len(plan) >= 4:
                    _plan_cache_put(key, plan)
                    db.add_questions([{"text": q.text, "competency": q.competency, "kind": q.kind, "source": "llm"} for q in plan], self.role)
                    return plan
                raise LLMError("模型返回的题目数量不足")
            except LLMError as exc:
                raise LLMError(f"模型生成题目失败，请检查 API Key / 模型名 / 余额：{exc}") from exc
            except Exception as exc:  # noqa: BLE001
                raise LLMError(f"模型生成题目失败：{exc}") from exc

        # 2) fallback: starter templates + bank mix
        category = self._role_category()
        base = [Question(**q) for q in TEMPLATES[category]]
        try:
            bank_items = db.bank_questions(self.role, 6)
            for b in bank_items:
                if len(base) >= 8:
                    break
                base.insert(len(base) - 1, Question(b["text"], b.get("competency") or "", "normal"))
        except Exception:  # noqa: BLE001
            pass
        _plan_cache_put(key, base)
        db.add_questions(
            [{"text": q.text, "competency": q.competency, "kind": "normal", "source": "starter"} for q in base],
            self.role,
        )
        return base

    def _role_category(self) -> str:
        text = f"{self.role} {self.jd}".lower()
        for cat, words in ROLE_KEYWORDS.items():
            if any(w.lower() in text for w in words):
                return cat
        return "general"

    # ------------------------------------------------------------- composing
    async def _compose(self, task: str, question: str | None = None, context: str = "") -> str:
        if self.llm and self.llm.enabled:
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
                if text:
                    return text[:160]
            except (LLMError, Exception):  # noqa: BLE001
                pass
        return self._template_line(task, question, context)

    def _template_line(self, task: str, question: str | None = None, context: str = "") -> str:
        h = self.harshness
        if task == "ask_first":
            q = question or "先简单介绍一下你自己。"
            return q if h >= 4 else f"好，那我们开始。{q}"
        if task == "ask":
            q = question or "我们继续。"
            if h <= 2:
                return f"好的，谢谢你。那我们看下一个问题：{q}"
            if h == 3:
                return f"好，下一个问题：{q}"
            return f"下一个问题。{q}"
        if task == "probe":
            options = [f for f in PROBE_FOCUS if f not in self._recent_probes[-2:]] or PROBE_FOCUS
            focus = random.choice(options)
            self._recent_probes.append(focus)
            if h <= 2:
                return f"这个地方我想再了解一下，{focus}"
            if h == 3:
                return f"具体一点，{focus}"
            return f"等一下，说清楚点。{focus}"
        if task == "interrupt":
            return random.choice(
                [
                    "打断一下，你先给我结论，再讲过程。",
                    "等一下，你刚才说的这些，重点是什么？",
                    "先停一下。你刚才那句话，我没听明白，重新说一遍。",
                ][: (3 if h >= 3 else 1)]
            )
        if task == "stress":
            return question or random.choice(STRESS_QUESTIONS)
        if task == "ack_resume":
            return random.choice(["好，我们继续。", "行，那回到刚才的问题。", "嗯，我们接着来。"])
        if task == "closing":
            if h <= 2:
                return random.choice(["好的，今天我们就聊到这里，谢谢你。后续有消息会通知你。", "好，感谢你的时间，今天先到这里。"])
            if h == 3:
                return random.choice(["好，今天先到这里。等通知吧。", "行，差不多了，后续会联系你。"])
            return random.choice(["行，今天先这样。", "好，时间差不多了，先到这里。"])
        if task == "phone":
            return "不好意思，我这边有个电话，稍等一下。"
        if task == "resume":
            return "不好意思，我们继续。刚才说到哪了？"
        if task == "network":
            return "抱歉，我这边网络卡了一下，你刚才说的能再重复一遍吗？"
        return question or ""

    # --------------------------------------------------------------- dialogue
    async def on_answer(self, text: str, metrics: dict | None = None, tone: dict | None = None) -> list[dict]:
        """Handle a candidate utterance. Returns a list of WS actions."""
        if self.ended:
            return []
        self.last_tone = tone if isinstance(tone, dict) else None
        now = time.time()
        dur_ms = int((now - self.last_ask_ts) * 1000)
        text = (text or "").strip()
        if not text:
            return [{"type": "listen", "on": True, "awaiting": "answer"}]
        if metrics is not None and isinstance(metrics, dict) and self.last_tone:
            metrics = {**metrics, "tone": self.last_tone}
        self._record_turn("user", text, metrics)
        if self.qa:
            self.qa[-1].answer = text
            self.qa[-1].duration_ms = dur_ms
            if metrics:
                self.qa[-1].metrics = metrics

        if self.awaiting_repeat:
            self.awaiting_repeat = False
            actions = await self._say("ack_resume")
            self.qi += 1
            self.followups_left = 2
            if self.qi >= len(self.plan):
                return [*actions, *await self._closing("completed")]
            return [*actions, *await self._ask_next()]

        actions: list[dict] = []

        # 1) unexpected events
        ev = self._roll_event()
        if ev:
            actions.extend(await self._event_actions(ev))
            if ev == "network":
                self.awaiting_repeat = True
                return [*actions, {"type": "listen", "on": True, "awaiting": "repeat"}]
            if self.ended:
                return actions

        # 2) ending decided by the interviewer (hidden)
        reason = self._should_end()
        if reason:
            return [*actions, *await self._closing(reason)]

        # 3) stress test: standard/pressure modes get at least one after enough signal
        answered = len([q for q in self.qa if q.answer])
        stress_ready = self.stress_used < 2 and self.stress_p > 0 and self.elapsed() > 105
        force_stress = self.stress_p >= 0.10 and self.stress_used == 0 and answered >= 2
        if stress_ready and (force_stress or random.random() < self.stress_p):
            self.stress_used += 1
            q = random.choice(STRESS_QUESTIONS)
            self._event("stress", q)
            line = await self._say("stress", question=q, context=f"候选人刚才说：{text[:120]}")
            return [*actions, *line, {"type": "listen", "on": True, "awaiting": "answer"}]

        # 4) follow-up probe on short / vague answers
        vague = len(text) < 50 or re.search(r"(差不多|还行|挺好的|大概|可能吧)", text)
        if self.followups_left > 0 and vague and random.random() < 0.75:
            self.followups_left -= 1
            self._event("probe", text[:80])
            line = await self._say("probe", context=f"候选人刚才说：{text[:180]}")
            return [*actions, *line, {"type": "listen", "on": True, "awaiting": "answer"}]

        # 5) next question / closing
        await self._ensure_plan()
        self.qi += 1
        self.followups_left = 2
        if self.qi >= len(self.plan):
            return [*actions, *await self._closing("completed")]
        return [*actions, *await self._ask_next()]

    async def _ask_next(self) -> list[dict]:
        q = self.plan[self.qi]
        self.qa.append(QA(question=q.text, asked_at=time.time()))
        self.last_ask_ts = time.time()
        self._record_turn("agent", q.text)
        # occasional silence before speaking (lets the candidate feel the pause)
        pause = 0
        if self.silence_p > 0 and random.random() < self.silence_p * 0.4:
            pause = random.randint(1500, 3500)
            self._event("silence", f"{pause}ms")
        line = await self._say("ask", question=q.text, context=f"这是第 {self.qi + 1} 个问题。")
        line[0]["pause_before_ms"] = pause
        return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]

    async def _closing(self, reason: str) -> list[dict]:
        self.ended = True
        self.end_reason = reason
        self._event("end", reason)
        line = await self._say("closing")
        actions = [*line, {"type": "ended", "reason": reason, "duration_sec": round(self.elapsed(), 1)}]
        return actions

    async def on_tick(self, elapsed_ms: int) -> list[dict]:
        """Called by the client while the candidate is speaking (every ~2s)."""
        if self.ended or self.interrupt_p <= 0:
            return []
        if elapsed_ms < 9000:
            return []
        # per-tick probability; standard/pressure modes guarantee one interrupt
        # on a long answer, otherwise "标准模式" often felt like no pressure at all.
        force = self.interrupt_p >= 0.10 and not self.interrupt_used and elapsed_ms >= 26000
        if force or random.random() < self.interrupt_p * 0.10:
            self.interrupt_used = True
            self._event("interrupt", f"at {elapsed_ms}ms")
            line = await self._say("interrupt", context=f"候选人已经连续说了 {elapsed_ms // 1000} 秒。")
            self.followups_left = max(self.followups_left, 1)
            return [*line, {"type": "listen", "on": True, "awaiting": "answer"}]
        return []

    async def on_barge_in(self) -> list[dict]:
        # Candidate interrupted the interviewer: just note it, keep listening.
        self._event("barge_in", "candidate interrupted agent")
        return [{"type": "listen", "on": True, "awaiting": "answer"}]

    async def on_hangup(self) -> list[dict]:
        if self.ended:
            return []
        self.ended = True
        self.end_reason = "hangup"
        self._event("end", "hangup")
        return [{"type": "ended", "reason": "hangup", "duration_sec": round(self.elapsed(), 1)}]

    # --------------------------------------------------------------- events
    def _roll_event(self) -> str | None:
        if self.event_p <= 0:
            return None
        if random.random() > self.event_p * 0.28:
            return None
        # abrupt end is only allowed after a while
        if self.elapsed() > 240 and random.random() < 0.25:
            return "abrupt"
        return random.choice(["phone", "network"])

    async def _event_actions(self, kind: str) -> list[dict]:
        if kind == "abrupt":
            self._event("abrupt_end", "")
            return await self._closing("abrupt")
        if kind == "phone":
            self._event("phone", "interviewer took a call")
            line = await self._say("phone")
            resume = await self._say("resume")
            resume[0]["pause_before_ms"] = random.randint(6000, 9000)
            return [*line, *resume]
        if kind == "network":
            self._event("network", "audio glitch")
            line = await self._say("network")
            return [*line]
        return []

    def _should_end(self) -> str | None:
        e = self.elapsed()
        if e >= self.max_end:
            return "timeup"
        if e >= self.min_end:
            p = 0.06 + 0.3 * (e - self.min_end) / max(1.0, self.max_end - self.min_end)
            if random.random() < p:
                return "completed"
        return None

    # --------------------------------------------------------------- helpers
    async def _say(self, task: str, question: str | None = None, context: str = "") -> list[dict]:
        text = await self._compose(task, question, context)
        url, st = await self._tts(text)
        return [self._line(text, url, st, kind=task)]

    def _record_turn(self, role: str, text: str, metrics: dict | None = None) -> None:
        self.turns.append({"role": role, "text": text, "ts": time.time()})
        try:
            db.add_turn(self.sid, len(self.turns), role, text, time.time(), 0, metrics)
        except Exception:  # noqa: BLE001
            pass

    def _event(self, kind: str, detail: str = "") -> None:
        ev = {"kind": kind, "detail": detail, "ts": round(time.time() - self.started, 1)}
        self.events.append(ev)
        if self.qa:
            self.qa[-1].events.append(kind)
        try:
            db.add_event(self.sid, kind, detail)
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
                "questions_asked": len(self.qa),
                "answers": len(user_turns),
                "total_chars": total_chars,
                "reason": "；".join(reasons) or "有效信息不足",
                "events": self.events,
                "qa": [{"question": q.question, "answer": q.answer, "duration_ms": q.duration_ms} for q in self.qa],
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
            "qa": [{"question": q.question, "answer": q.answer, "duration_ms": q.duration_ms} for q in self.qa],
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
