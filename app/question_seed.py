"""Structured question bank, interviewer line pools and question validation.

This module is pure data plus small pure functions: it must not import
``app.engine`` or ``app.db`` (the engine imports it, not the other way round).

Design rules (see docs/design/report-and-question-redesign.md):
  * a main question is one spoken ask, <= 35 counted characters, no resume/JD
    number recitation and no written-language phrasing;
  * every seed carries ``type/ask_points/followups/difficulty/time_budget_s``;
  * the fixed greeting / opening / closing question are not part of the main
    plan: the closing is always asked verbatim at the end of the interview;
  * reviewer-pattern seeds are generic abstractions. No confidential resume
    details (counts, paths, endpoint names, metric values) are copied.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field, replace

# Fixed interviewer lines. The greeting/opening live in app.engine (server.py
# imports them from there); the closing pair lives here so tests and the engine
# use one source of truth.
CLOSING_QUESTION = "今天先到这里，你有什么想问我的？"
CLOSING_ACK = "好，谢谢。"

# Deterministic fallback pools. They are pre-warmed in the configured voice so
# a slow/failed Edge synthesis costs wording, never the session voice.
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

INTERRUPT_LINES = [
    "打断一下，你先给我结论，再讲过程。",
    "等一下，你刚才说的这些，重点是什么？",
    "先停一下。你刚才那句话，我没听明白，重新说一遍。",
]

QUESTION_TYPES = (
    "self_intro",
    "project",
    "scenario",
    "collaboration",
    "stress",
    "trap",
    "motivation",
    "reverse",
)

# A second interrogative is allowed only when it is one of these short,
# natural trailing asks (OQ-08 recommendation B).
ALLOWED_TRAILING_ASKS = ("为什么", "还有呢", "具体呢", "然后呢", "举个例子", "怎么说")

WRITTEN_LANGUAGE_PHRASES = ("请列举", "请分析", "请说明", "请描述", "请谈谈", "请阐述", "请介绍")

RECITATION_PATTERNS = (
    r"几[条个点项]",
    r"第几[个条]",
    r"多少[条个点]",
    r"几个",
)

MAX_MAIN_CHARS = 35
MAX_FOLLOWUP_CHARS = 20
COUNTED_CHAR_RE = re.compile(r"[\u4e00-\u9fffA-Za-z0-9]")
NUMBER_RE = re.compile(r"\d+(?:\.\d+)?%?")


@dataclass(frozen=True)
class SeedQuestion:
    """One structured question. Frozen so a plan can share it safely."""

    id: str
    text: str
    type: str = "project"
    competency: str = ""
    skill: str = ""
    difficulty: int = 2
    time_budget_s: int = 75
    ask_points: tuple[str, ...] = ()
    followups: tuple[str, ...] = ()
    leak_risk: str = "low"
    roles: tuple[str, ...] = ("general",)
    source: str = "seed"
    reviewer_pattern: bool = False

    def to_question_dict(self) -> dict:
        """Engine-facing dict (app.engine.Question accepts these keys)."""
        return {
            "text": self.text,
            "competency": self.competency,
            "kind": "normal",
            "type": self.type,
            "ask_points": list(self.ask_points),
            "skill": self.skill,
            "difficulty": self.difficulty,
            "time_budget_s": self.time_budget_s,
            "followups": list(self.followups),
            "leak_risk": self.leak_risk,
            "source": self.source,
            "seed_id": self.id,
        }


def _seed(
    sid: str,
    text: str,
    qtype: str,
    competency: str,
    skill: str,
    ask_points: tuple[str, ...],
    followups: tuple[str, ...],
    *,
    difficulty: int = 2,
    time_budget_s: int = 75,
    roles: tuple[str, ...] = ("general",),
    leak_risk: str = "low",
    reviewer_pattern: bool = False,
) -> SeedQuestion:
    return SeedQuestion(
        id=sid,
        text=text,
        type=qtype,
        competency=competency,
        skill=skill,
        difficulty=difficulty,
        time_budget_s=time_budget_s,
        ask_points=ask_points,
        followups=followups,
        leak_risk=leak_risk,
        roles=roles,
        reviewer_pattern=reviewer_pattern,
    )


# ---------------------------------------------------------------------------
# Seed bank
# ---------------------------------------------------------------------------
_PRODUCT = (
    _seed(
        "p01",
        "讲一个你最投入的项目，你具体做了什么？",
        "project",
        "项目复盘",
        "项目落地",
        ("具体动作", "最终结果"),
        ("你个人负责哪一部分？", "结果有数据吗？"),
        difficulty=2,
        time_budget_s=80,
        roles=("product",),
    ),
    _seed(
        "p02",
        "如果核心指标一周内掉了两成，你会先查什么？",
        "scenario",
        "数据分析",
        "问题排查",
        ("先查哪一层", "判断依据"),
        ("怎么区分是数据问题还是业务问题？",),
        difficulty=3,
        time_budget_s=85,
        roles=("product",),
    ),
    _seed(
        "p03",
        "讲一次你和研发判断不一致的经历。",
        "collaboration",
        "跨团队协作",
        "协作沟通",
        ("双方分歧", "你的动作"),
        ("最后怎么达成一致的？",),
        difficulty=2,
        time_budget_s=75,
        roles=("product",),
    ),
    _seed(
        "p04",
        "你为什么想做产品经理？",
        "motivation",
        "动机匹配",
        "职业动机",
        ("动机来源", "岗位理解"),
        ("你还考虑别的方向吗？",),
        difficulty=1,
        time_budget_s=60,
        roles=("product",),
    ),
    _seed(
        "p05",
        "你简历里写的那件事，你到底是主导还是参与？",
        "trap",
        "细节陷阱",
        "边界确认",
        ("真实角色", "可验证证据"),
        ("有谁能证明这一点？",),
        difficulty=3,
        time_budget_s=65,
        leak_risk="medium",
        roles=("product",),
    ),
    _seed(
        "p06",
        "如果这次面试没过，你觉得最主要的原因会是什么？",
        "stress",
        "抗压与自省",
        "压力应对",
        ("是否稳住", "归因是否具体"),
        ("换个角度你会怎么答？",),
        difficulty=3,
        time_budget_s=60,
        roles=("product",),
    ),
    _seed(
        "p07",
        "讲一个你从零到一做过的功能，结果怎么样？",
        "project",
        "项目落地",
        "需求到上线",
        ("怎么起步", "结果如何"),
        ("最难的部分是什么？",),
        difficulty=2,
        time_budget_s=80,
        roles=("product",),
    ),
    _seed(
        "p08",
        "需求很多但资源不够，你先砍哪一块？",
        "scenario",
        "优先级管理",
        "资源取舍",
        ("先砍什么", "判断依据"),
        ("如果只能保一个呢？",),
        difficulty=2,
        time_budget_s=75,
        roles=("product",),
    ),
    _seed(
        "p09",
        "你最近一年主动学过什么？",
        "motivation",
        "学习能力",
        "自我驱动",
        ("学什么", "为什么学"),
        ("它用在工作里了吗？",),
        difficulty=1,
        time_budget_s=60,
        roles=("product",),
    ),
    _seed(
        "p10",
        "业务方和研发吵起来了，你会怎么处理？",
        "collaboration",
        "跨团队协作",
        "冲突处理",
        ("先做什么", "怎么收场"),
        ("你站哪一边？",),
        difficulty=2,
        time_budget_s=70,
        roles=("product",),
    ),
)

_TECH = (
    _seed(
        "t01",
        "挑一个你主导过的系统，讲讲关键取舍。",
        "project",
        "系统设计",
        "架构取舍",
        ("取舍点", "为什么这样选"),
        ("当时还有别的方案吗？",),
        difficulty=2,
        time_budget_s=80,
        roles=("tech",),
    ),
    _seed(
        "t02",
        "如果让你重做刚才那个系统，你会先改哪里？",
        "scenario",
        "反思与取舍",
        "架构演进",
        ("先改哪里", "为什么"),
        ("不改的代价是什么？",),
        difficulty=3,
        time_budget_s=80,
        roles=("tech",),
    ),
    _seed(
        "t03",
        "你刚才说的方案，压力最大时哪里会先崩？",
        "trap",
        "细节陷阱",
        "风险识别",
        ("薄弱点", "怎么发现"),
        ("你怎么验证它会崩？",),
        difficulty=3,
        time_budget_s=65,
        roles=("tech",),
    ),
    _seed(
        "t04",
        "讲一次你在技术方案上和同事分歧很大的经历。",
        "collaboration",
        "协作沟通",
        "技术分歧",
        ("分歧点", "怎么解决"),
        ("谁最终拍板？",),
        difficulty=2,
        time_budget_s=75,
        roles=("tech",),
    ),
    _seed(
        "t05",
        "你为什么想投这个技术方向？",
        "motivation",
        "动机匹配",
        "方向选择",
        ("为什么这个方向", "投入证据"),
        ("你为它做过什么准备？",),
        difficulty=1,
        time_budget_s=60,
        roles=("tech",),
    ),
    _seed(
        "t06",
        "这个岗位要求比你的经验高，你怎么看？",
        "stress",
        "抗压与自省",
        "压力应对",
        ("是否稳住", "怎么补差距"),
        ("你打算多久补上？",),
        difficulty=3,
        time_budget_s=60,
        roles=("tech",),
    ),
    _seed(
        "t07",
        "讲一个你排查最久的线上问题，最后怎么定位？",
        "project",
        "故障排查",
        "问题定位",
        ("排查路径", "根因"),
        ("当时怎么止损的？",),
        difficulty=2,
        time_budget_s=80,
        roles=("tech",),
    ),
    _seed(
        "t08",
        "线上接口突然变慢，你会按什么顺序排查？",
        "scenario",
        "故障排查",
        "排查框架",
        ("先看什么", "怎么缩小范围"),
        ("最容易被忽略的是什么？",),
        difficulty=3,
        time_budget_s=80,
        roles=("tech",),
    ),
    _seed(
        "t09",
        "你怎么证明这个优化真的有效，而不是运气？",
        "trap",
        "实验设计",
        "效果验证",
        ("怎么验证", "关键指标"),
        ("如果数据不支持你呢？",),
        difficulty=3,
        time_budget_s=70,
        roles=("tech",),
    ),
    _seed(
        "t10",
        "你最近在学什么技术？",
        "motivation",
        "学习能力",
        "技术判断",
        ("学什么", "为什么"),
        ("为什么学它？",),
        difficulty=1,
        time_budget_s=60,
        roles=("tech",),
    ),
)

_DATA = (
    _seed(
        "d01",
        "讲一个你从数据里发现问题的项目。",
        "project",
        "业务洞察",
        "数据分析",
        ("发现了什么", "带来什么改变"),
        ("当时怎么验证的？",),
        difficulty=2,
        time_budget_s=80,
        roles=("data",),
    ),
    _seed(
        "d02",
        "业务方说数据不准，你会先做什么？",
        "scenario",
        "数据治理",
        "口径对齐",
        ("先核对什么", "怎么沟通"),
        ("口径不一致怎么办？",),
        difficulty=2,
        time_budget_s=75,
        roles=("data",),
    ),
    _seed(
        "d03",
        "指标口径不一致导致结论打架，你怎么处理？",
        "collaboration",
        "沟通协作",
        "口径治理",
        ("分歧在哪", "你的动作"),
        ("最后以谁的为准？",),
        difficulty=2,
        time_budget_s=75,
        roles=("data",),
    ),
    _seed(
        "d04",
        "你为什么想做数据方向？",
        "motivation",
        "动机匹配",
        "职业动机",
        ("动机来源", "岗位理解"),
        ("你最喜欢哪类分析？",),
        difficulty=1,
        time_budget_s=60,
        roles=("data",),
    ),
    _seed(
        "d05",
        "你怎么判断一个实验结果是真的，而不是噪声？",
        "trap",
        "实验设计",
        "统计判断",
        ("怎么判断", "看哪些指标"),
        ("样本不够时怎么办？",),
        difficulty=3,
        time_budget_s=75,
        roles=("data",),
    ),
    _seed(
        "d06",
        "如果老板不认可你的分析结论，你会怎么办？",
        "stress",
        "抗压与沟通",
        "压力应对",
        ("是否稳住", "怎么回应"),
        ("你会改结论吗？",),
        difficulty=3,
        time_budget_s=60,
        roles=("data",),
    ),
    _seed(
        "d07",
        "讲一个你的分析结论被推翻的经历。",
        "project",
        "反思与复盘",
        "分析复盘",
        ("原来的结论", "后来怎么发现"),
        ("你从中学到了什么？",),
        difficulty=2,
        time_budget_s=75,
        roles=("data",),
    ),
    _seed(
        "d08",
        "老板要一个立刻能用的结论，但数据不全，你怎么办？",
        "scenario",
        "优先级管理",
        "信息不足决策",
        ("先给什么", "怎么标注不确定性"),
        ("风险你怎么说清楚？",),
        difficulty=3,
        time_budget_s=75,
        roles=("data",),
    ),
)

_GENERAL = (
    _seed(
        "g01",
        "讲一个你最有成就感的项目，结果怎么样？",
        "project",
        "项目复盘",
        "结果表达",
        ("你做了什么", "结果如何"),
        ("如果重来一次你会改什么？",),
        difficulty=2,
        time_budget_s=80,
    ),
    _seed(
        "g02",
        "你和同事意见不一致时，通常怎么处理？",
        "collaboration",
        "协作沟通",
        "冲突处理",
        ("双方立场", "你的做法"),
        ("举个例子说说。",),
        difficulty=2,
        time_budget_s=70,
    ),
    _seed(
        "g03",
        "时间紧、任务重的时候，你怎么安排？",
        "scenario",
        "时间管理",
        "优先级管理",
        ("先做什么", "怎么取舍"),
        ("你会放弃什么？",),
        difficulty=1,
        time_budget_s=65,
    ),
    _seed(
        "g04",
        "你觉得自己最大的短板是什么？",
        "stress",
        "抗压与自省",
        "自我认知",
        ("是否坦诚", "怎么改进"),
        ("别人也这么看吗？",),
        difficulty=3,
        time_budget_s=60,
    ),
    _seed(
        "g05",
        "你为什么选择我们公司、这个岗位？",
        "motivation",
        "动机匹配",
        "职业动机",
        ("为什么这家", "为什么这个岗位"),
        ("你还投了哪些方向？",),
        difficulty=1,
        time_budget_s=60,
    ),
    _seed(
        "g06",
        "你刚才说的成绩，有多少是团队做的？",
        "trap",
        "细节陷阱",
        "贡献边界",
        ("个人贡献", "怎么区分"),
        ("哪部分是你独有的？",),
        difficulty=3,
        time_budget_s=65,
    ),
    _seed(
        "g07",
        "如果交给你一件没做过的事，你会怎么开始？",
        "scenario",
        "学习能力",
        "陌生问题拆解",
        ("第一步", "怎么验证方向"),
        ("失败了怎么办？",),
        difficulty=2,
        time_budget_s=70,
    ),
    _seed(
        "g08",
        "讲一次失败的经历，你从中学到了什么？",
        "project",
        "反思能力",
        "复盘能力",
        ("失败在哪", "学到什么"),
        ("后来怎么避免的？",),
        difficulty=2,
        time_budget_s=75,
    ),
)

# Reviewer-pattern seeds. Generic, abstracted from the external review: no
# counts, no internal paths/endpoints, no metric values. ``reviewer_pattern``
# lets a future approved exact-wording swap replace these four in one place.
_REVIEWER = (
    _seed(
        "r01",
        "如果研发说这个权限校验没必要，你会怎么说服他？",
        "scenario",
        "方案说服",
        "工程协作",
        ("对方顾虑", "你的论据"),
        ("他不接受怎么办？",),
        difficulty=3,
        time_budget_s=80,
        roles=("product", "tech"),
        reviewer_pattern=True,
    ),
    _seed(
        "r02",
        "手上有一堆没做完的边界，你先补哪一个？为什么？",
        "scenario",
        "优先级管理",
        "边界取舍",
        ("先补哪个", "判断依据"),
        ("如果只能补一个呢？",),
        difficulty=3,
        time_budget_s=80,
        roles=("product", "tech"),
        reviewer_pattern=True,
    ),
    _seed(
        "r03",
        "这个功能真的有人用吗？",
        "scenario",
        "需求验证",
        "使用验证",
        ("怎么判断", "看什么信号"),
        ("你会怎么验证？",),
        difficulty=2,
        time_budget_s=70,
        roles=("product", "tech"),
        reviewer_pattern=True,
    ),
    _seed(
        "r04",
        "上线前你会看哪些信号判断没有回归？",
        "scenario",
        "质量保障",
        "回归判断",
        ("看哪些信号", "怎么定阈值"),
        ("发现了你会怎么办？",),
        difficulty=3,
        time_budget_s=75,
        roles=("product", "tech"),
        reviewer_pattern=True,
    ),
)

SEED_QUESTIONS: tuple[SeedQuestion, ...] = _PRODUCT + _TECH + _DATA + _GENERAL + _REVIEWER

SEED_BY_ID: dict[str, SeedQuestion] = {s.id: s for s in SEED_QUESTIONS}
SEED_BY_TEXT: dict[str, SeedQuestion] = {s.text: s for s in SEED_QUESTIONS}

ROLE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "product": ("产品", "pm", "product", "策划", "增长"),
    "tech": ("开发", "工程师", "前端", "后端", "算法", "架构", "技术", "java", "python", "golang", "engineer"),
    "data": ("数据", "分析", "bi", "数仓", "data"),
}


# ---------------------------------------------------------------------------
# Counting / validation
# ---------------------------------------------------------------------------
def count_chars(text: str) -> int:
    """Spoken-length proxy: CJK ideographs + ASCII letters + digits.

    Whitespace and punctuation are ignored. This is the counter used by the
    quality gate and the tests, so a UI counter can never disagree with it.
    """
    return len(COUNTED_CHAR_RE.findall(text or ""))


def _trailing_ask(text: str) -> str | None:
    """Return the text after the first question mark, without punctuation."""
    match = re.search(r"[？?]", text or "")
    if not match:
        return None
    tail = text[match.end():].strip().strip("。！!？?，,、；;… ")
    return tail


def _question_marks(text: str) -> int:
    return len(re.findall(r"[？?]", text or ""))


def validate_question(text: str, *, background: str = "", jd: str = "") -> list[str]:
    """Return violation codes; an empty list means the question is usable.

    Codes: ``empty``, ``too_long``, ``multi_ask``, ``written_language``,
    ``digit_leak``, ``recitation``.
    """
    raw = (text or "").strip()
    if not raw:
        return ["empty"]
    codes: list[str] = []
    if count_chars(raw) > MAX_MAIN_CHARS:
        codes.append("too_long")
    marks = _question_marks(raw)
    if marks >= 2:
        tail = _trailing_ask(raw) or ""
        if not (tail in ALLOWED_TRAILING_ASKS and count_chars(tail) <= 6):
            codes.append("multi_ask")
    if any(p in raw for p in WRITTEN_LANGUAGE_PHRASES):
        codes.append("written_language")
    source = f"{background}\n{jd}"
    leaked = [tok for tok in NUMBER_RE.findall(raw) if tok in source]
    if leaked:
        codes.append("digit_leak")
    if any(re.search(p, raw) for p in RECITATION_PATTERNS):
        codes.append("recitation")
    return codes


# ---------------------------------------------------------------------------
# Bank quality audit
# ---------------------------------------------------------------------------
# The bank is for reusable, realistic questions. Plans may mention a specific
# project/company; those are good interview follow-ups but bad bank rows.
_AUDIT_ALLOWED_LATIN = {
    "ai", "pm", "saas", "b2b", "b2c", "dau", "roi", "kpi", "okr", "api",
    "sql", "ab", "a/b", "ai/pm",
}
_AUDIT_SPECIFIC_REFS = (
    "你刚才", "你简历", "你那个", "这个项目里", "你的项目里", "上一家",
    "当前项目", "你之前说的", "刚才说的",
)
_AUDIT_TRICKY = (
    "每一层", "每层", "六层", "逐层", "每一个环节", "每个环节", "具体到",
    "精确到", "边界条件", "极端情况", "为什么不是", "怎么证明", "凭什么",
    "如果只能", "只能选", "最坏情况", "逐条",
)


def audit_bank_question(text: str, *, source: str = "") -> dict:
    """Score one question for reusable-bank quality.

    Returns ``{"keep": bool, "score": int, "reasons": [str]}``. This is
    intentionally stricter than ``validate_question`` (which only checks
    spoken form): the bank should not absorb one-off, over-specific or
    trick-question artifacts from a generated plan.
    """
    raw = (text or "").strip()
    codes = validate_question(raw)
    reasons: list[str] = list(codes)
    score = 100
    if not raw:
        return {"keep": False, "score": 0, "reasons": ["empty"]}

    # One-off references to a specific prior answer / resume are useful in the
    # live conversation but should not be reused as bank questions.
    for token in _AUDIT_SPECIFIC_REFS:
        if token in raw:
            reasons.append("specific_context")
            score -= 35

    # Unknown Latin tokens usually mean a product/company/project name.
    latin = [m.group(0).lower() for m in re.finditer(r"[A-Za-z][A-Za-z0-9_/-]*", raw)]
    if any(token not in _AUDIT_ALLOWED_LATIN for token in latin):
        reasons.append("specific_name")
        score -= 35

    tricky_hits = [token for token in _AUDIT_TRICKY if token in raw]
    if tricky_hits:
        reasons.append("over_specific")
        score -= 20 * min(2, len(tricky_hits))

    # A bank question should stand alone without a preceding answer.
    if raw.startswith(("那", "然后", "接着", "继续")) and "你" not in raw:
        reasons.append("context_dependent")
        score -= 20

    keep = not codes and score >= 70 and "specific_context" not in reasons and "specific_name" not in reasons
    return {"keep": keep, "score": max(0, score), "reasons": list(dict.fromkeys(reasons))}


def validate_followup(text: str) -> list[str]:
    """Follow-ups are short by nature; only the length cap is enforced."""
    raw = (text or "").strip()
    if not raw:
        return ["empty"]
    if count_chars(raw) > MAX_FOLLOWUP_CHARS:
        return ["too_long"]
    return []


def infer_type(text: str) -> str:
    """Best-effort question type for plans that carry no metadata (mock/old)."""
    raw = (text or "").strip()
    if not raw:
        return "project"
    if any(k in raw for k in ("有什么想问", "想问我的", "反问")):
        return "reverse"
    if any(k in raw for k in ("介绍一下", "自我", "介绍一下你")):
        return "self_intro"
    if any(k in raw for k in ("如果这次", "没过", "独特价值", "套路", "证明是你", "短板", "经验比")):
        return "stress"
    if any(k in raw for k in ("到底", "哪几条", "几条", "具体是", "真的有人", "有多少是")):
        return "trap"
    if any(k in raw for k in ("同事", "研发", "设计", "意见不一致", "分歧", "协作", "吵")):
        return "collaboration"
    if any(k in raw for k in ("如果", "你会怎么", "怎么排查", "怎么安排", "怎么办", "先砍", "先补")):
        return "scenario"
    if any(k in raw for k in ("为什么想", "为什么选择", "为什么来", "为什么做", "动机", "为什么学", "最近在学", "最近一年")):
        return "motivation"
    if any(k in raw for k in ("介绍一下", "项目", "经历", "做过", "踩过", "成就")):
        return "project"
    return "project"


def role_category(role: str, jd: str = "") -> str:
    text = f"{role} {jd}".lower()
    for cat, words in ROLE_KEYWORDS.items():
        if any(w.lower() in text for w in words):
            return cat
    return "general"


# ---------------------------------------------------------------------------
# Metadata defaults for LLM-generated questions
# ---------------------------------------------------------------------------
_TYPE_DEFAULTS: dict[str, dict] = {
    "self_intro": {
        "ask_points": ["当前身份", "相关经历"],
        "skill": "自我认知",
        "difficulty": 1,
        "time_budget_s": 75,
        "followups": ["最能代表你的一段经历是什么？"],
        "leak_risk": "low",
    },
    "project": {
        "ask_points": ["你做了什么", "结果如何"],
        "skill": "项目复盘",
        "difficulty": 2,
        "time_budget_s": 75,
        "followups": ["你个人具体负责哪部分？", "结果有数据吗？"],
        "leak_risk": "low",
    },
    "scenario": {
        "ask_points": ["先做什么", "判断依据"],
        "skill": "问题解决",
        "difficulty": 2,
        "time_budget_s": 75,
        "followups": ["为什么这么判断？", "如果只能保一个呢？"],
        "leak_risk": "low",
    },
    "collaboration": {
        "ask_points": ["双方立场", "你的动作"],
        "skill": "协作沟通",
        "difficulty": 2,
        "time_budget_s": 70,
        "followups": ["最后怎么达成一致的？"],
        "leak_risk": "low",
    },
    "stress": {
        "ask_points": ["是否稳住", "怎么拉回结论"],
        "skill": "压力应对",
        "difficulty": 3,
        "time_budget_s": 60,
        "followups": ["换个角度你会怎么答？"],
        "leak_risk": "low",
    },
    "trap": {
        "ask_points": ["是否承认不知道", "怎么查证"],
        "skill": "边界确认",
        "difficulty": 3,
        "time_budget_s": 60,
        "followups": ["那你会怎么验证？"],
        "leak_risk": "medium",
    },
    "motivation": {
        "ask_points": ["为什么这家", "为什么这个岗位"],
        "skill": "职业动机",
        "difficulty": 1,
        "time_budget_s": 60,
        "followups": ["你还考虑其他方向吗？"],
        "leak_risk": "low",
    },
    "reverse": {
        "ask_points": ["问了什么", "体现什么理解"],
        "skill": "岗位理解",
        "difficulty": 2,
        "time_budget_s": 60,
        "followups": [],
        "leak_risk": "low",
    },
}


def metadata_defaults(qtype: str) -> dict:
    """Conservative metadata for an LLM question that omitted it."""
    key = qtype if qtype in _TYPE_DEFAULTS else "project"
    data = _TYPE_DEFAULTS[key]
    return {
        "type": key,
        "ask_points": list(data["ask_points"]),
        "skill": data["skill"],
        "difficulty": int(data["difficulty"]),
        "time_budget_s": int(data["time_budget_s"]),
        "followups": list(data["followups"]),
        "leak_risk": data["leak_risk"],
    }


def normalize_question_text(text: str) -> str:
    """Stable comparison key for exact-question deduplication."""
    return re.sub(r"\s+", "", (text or "")).lower()


def normalize_llm_question(item: dict, *, background: str = "", jd: str = "") -> tuple[dict | None, list[str]]:
    """Validate one LLM question and fill metadata.

    Returns ``(question_dict, violations)``. ``question_dict`` is None when the
    question is unusable; violations explain why (for the report/log).
    """
    if not isinstance(item, dict):
        return None, ["not_object"]
    text = str(item.get("text") or "").strip()
    codes = validate_question(text, background=background, jd=jd)
    if codes:
        return None, codes
    qtype = str(item.get("type") or "").strip()
    if qtype not in QUESTION_TYPES:
        qtype = infer_type(text)
    if qtype == "reverse":
        return None, ["reverse_removed"]
    defaults = metadata_defaults(qtype)
    ask_points = item.get("ask_points")
    if not isinstance(ask_points, list) or not (2 <= len(ask_points) <= 4):
        ask_points = defaults["ask_points"]
    followups = item.get("followups")
    if not isinstance(followups, list):
        followups = defaults["followups"]
    followups = [str(f).strip() for f in followups if str(f).strip() and not validate_followup(str(f))]
    if not followups:
        followups = defaults["followups"][:1]
    try:
        difficulty = int(item.get("difficulty") or defaults["difficulty"])
    except (TypeError, ValueError):
        difficulty = defaults["difficulty"]
    try:
        time_budget_s = int(item.get("time_budget_s") or defaults["time_budget_s"])
    except (TypeError, ValueError):
        time_budget_s = defaults["time_budget_s"]
    return (
        {
            "text": text,
            "competency": str(item.get("competency") or "").strip(),
            "kind": "stress" if qtype == "stress" else str(item.get("kind") or "normal"),
            "type": qtype,
            "ask_points": [str(p).strip() for p in ask_points][:4],
            "skill": str(item.get("skill") or defaults["skill"]).strip(),
            "difficulty": max(1, min(3, difficulty)),
            "time_budget_s": max(60, min(90, time_budget_s)),
            "followups": followups[:2],
            "leak_risk": str(item.get("leak_risk") or defaults["leak_risk"]),
            "source": "llm",
            "seed_id": None,
        },
        [],
    )


# ---------------------------------------------------------------------------
# Plan selection
# ---------------------------------------------------------------------------
_REQUIRED_TYPES = (("project",), ("scenario",), ("stress", "trap"), ("collaboration",), ("motivation",))


def _shuffled(items: list[SeedQuestion], rng) -> list[SeedQuestion]:
    out = list(items)
    rng.shuffle(out)
    return out


def plan_for(
    role: str,
    jd: str = "",
    background: str = "",
    limit: int = 8,
    rng: random.Random | None = None,
    *,
    skip_self_intro: bool = True,
) -> list[SeedQuestion]:
    """Return a balanced 6-8 question plan for a role.

    Required coverage: project, scenario, stress/trap, collaboration, motivation.
    No reverse/self-intro entries (the opening/closing are fixed lines) and no
    duplicate ``ask_points`` set. Falls back to general seeds when a category is
    short, so every category yields a usable plan.
    """
    rng = rng or random
    cat = role_category(role, jd)
    category_pool = [s for s in SEED_QUESTIONS if cat in s.roles]
    general_pool = [s for s in SEED_QUESTIONS if "general" in s.roles]
    # Category first, then general seeds that add coverage.
    pool: list[SeedQuestion] = []
    for seed in category_pool + general_pool:
        if seed not in pool:
            pool.append(seed)
    if skip_self_intro:
        pool = [s for s in pool if s.type not in ("self_intro", "reverse")]
    picks: list[SeedQuestion] = []
    used_points: set[tuple[str, ...]] = set()

    def take(types: tuple[str, ...]) -> bool:
        candidates = _shuffled([s for s in pool if s.type in types and s not in picks], rng)
        for seed in candidates:
            key = tuple(seed.ask_points)
            if key in used_points:
                continue
            picks.append(seed)
            used_points.add(key)
            return True
        return False

    for types in _REQUIRED_TYPES:
        take(types)
    for seed in _shuffled([s for s in pool if s not in picks], rng):
        if len(picks) >= limit:
            break
        key = tuple(seed.ask_points)
        if key in used_points:
            continue
        picks.append(seed)
        used_points.add(key)
    return picks[: max(6, min(limit, 8))]


def plan_questions(role: str, jd: str = "", background: str = "", limit: int = 8, rng=None) -> list[dict]:
    """``plan_for`` as engine-ready dicts."""
    return [seed.to_question_dict() for seed in plan_for(role, jd, background, limit, rng)]


# ---------------------------------------------------------------------------
# DB compatibility (existing questions table columns only)
# ---------------------------------------------------------------------------
def to_db_row(seed: SeedQuestion) -> dict:
    """Only legacy ``questions`` columns; extra metadata stays in memory."""
    return {
        "text": seed.text,
        "competency": seed.competency,
        "kind": "stress" if seed.type == "stress" else "normal",
        "source": seed.source,
    }


def seed_rows_for(role: str) -> list[dict]:
    """Idempotent bank rows for this role (INSERT OR IGNORE downstream)."""
    return [to_db_row(seed) for seed in SEED_QUESTIONS if "general" in seed.roles or role_category(role) in seed.roles]


def from_bank_row(row: dict) -> SeedQuestion:
    """Rehydrate a persisted bank row; exact seed text wins, else defaults."""
    text = str((row or {}).get("text") or "").strip()
    known = SEED_BY_TEXT.get(text)
    if known:
        return known
    qtype = infer_type(text)
    defaults = metadata_defaults(qtype)
    return SeedQuestion(
        id=f"bank-{row.get('id', 'row')}",
        text=text,
        type=qtype,
        competency=str(row.get("competency") or ""),
        skill=defaults["skill"],
        difficulty=defaults["difficulty"],
        time_budget_s=defaults["time_budget_s"],
        ask_points=tuple(defaults["ask_points"]),
        followups=tuple(defaults["followups"]),
        leak_risk=defaults["leak_risk"],
        roles=("general",),
        source="bank",
    )


def reviewer_pattern_questions() -> list[SeedQuestion]:
    """The four abstracted reviewer-pattern seeds (for tests / future swap)."""
    return [s for s in SEED_QUESTIONS if s.reviewer_pattern]


def with_reviewer_wording(seed_id: str, text: str, followups: tuple[str, ...] | None = None) -> SeedQuestion:
    """Swap one reviewer-pattern text after the user approves exact wording.

    Kept as a single seam so no other code has to special-case confidential
    wording. Callers are responsible for ``validate_question`` before using it.
    """
    seed = SEED_BY_ID[seed_id]
    changes = {"text": text}
    if followups is not None:
        changes["followups"] = followups
    return replace(seed, **changes)
