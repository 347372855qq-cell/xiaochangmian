"""Scoring v2 — evidence-based per-question evaluation and report data.

The v1 report measured *how long and how smooth* an answer was (内容 / 结构 /
流畅 + 表达). The external reviewer's regression signals — pre-prepared answers,
a first sentence that does not answer, answers growing from 110 s to 180 s with
``timeup`` unpenalized — cannot be produced by those dimensions, because none of
them compares the question to the answer.

This module replaces them with three user-approved blocks (D-20):

    答对没  got_it           45%
    说清没  said_it_clearly  40%
    说住没  held_up          15%

Every number, weight, band and training line lives in :data:`PROVISIONAL` with
the open-question id that still owns it (OQ-01/03/04/10).  Expression (pitch /
volume) is reference-only with weight 0; information density takes its place in
the score (R08).

Design constraints (see ``tasks/T04-scoring-v2/plan.md``):

* stdlib only at runtime — importable without a server, TTS, network or engine;
* ``evaluate_session`` never raises: a broken report must never break the WS
  reply;
* every payload from the model is untrusted and coerced field by field;
* v1 report rows stay readable through :func:`normalize_report`.

T01 adapter facts (verified against ``app/engine.py`` at the T04 baseline):

* one ``QA`` exists per main / stress / closing question;
* a follow-up line does **not** append a QA — its answer is an ``AnswerTurn``
  with ``depth`` = 1 or 2 on the parent QA;
* ``qa.attempt`` is always 1 this round (no literal re-ask);
* ``qa.timeup`` / ``qa.cut_off`` are question-level, ``AnswerTurn.interrupted``
  is turn-level, and prosody metrics live on ``AnswerTurn.metrics`` (not in
  ``qa[].answer_turns``).

Consequence, documented as a limitation: first answer vs retry is derived from
``turns`` grouped by depth, so a "retry" can only appear when T01 actually
records a second turn at the same depth (network re-send).  Follow-up layers are
scored as their own entries with ``layer``/``parent_index``.
"""
from __future__ import annotations

import asyncio
import logging
import re
import statistics
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger("youpu")

# ---------------------------------------------------------------------------
# PROVISIONAL constants — every tunable number lives here once.
#
# These values are *provisional*: they implement the decisions already taken
# (D-20 three blocks, D-21 baseline, D-27 bands/baseline/timeup) while the
# remaining open questions (OQ-01 weights, OQ-03 difficulty rubric, OQ-04 type
# profiles, OQ-10 anchor wording) stay open.  Nothing outside this block may
# hard-code a weight, band or penalty.
# ---------------------------------------------------------------------------
SCHEMA_VERSION: int = 2
SCORING_VERSION: str = "2.0"

#: D-20 / OQ-01 — user-chosen three-block structure.
BLOCK_WEIGHTS: dict[str, float] = {"got_it": 0.45, "said_it_clearly": 0.40, "held_up": 0.15}
BLOCK_NAMES: dict[str, str] = {"got_it": "答对没", "said_it_clearly": "说清没", "held_up": "说住没"}

#: OQ-01 — sub-dimension shares inside each block (plan §5).
DIM_WEIGHTS: dict[str, dict[str, float]] = {
    "got_it": {"relevance": 0.45, "clue_usage": 0.25, "correction": 0.10, "fact_consistency": 0.20},
    "said_it_clearly": {
        "first_sentence": 0.375,
        "structure": 0.25,
        "duration": 0.0,
        "information_density": 0.25,
        "closing": 0.125,
    },
    "held_up": {"timeup": 0.0, "follow_up": 0.45, "banned_phrases": 0.20, "pressure_recovery": 0.35},
}
DIM_NAMES: dict[str, str] = {
    "relevance": "切题",
    "clue_usage": "用上题目线索",
    "correction": "纠正错误前提",
    "fact_consistency": "前后说法一致",
    "first_sentence": "第一句话回答",
    "structure": "结论先行",
    "duration": "时长控制",
    "information_density": "信息密度",
    "closing": "收尾",
    "timeup": "超时",
    "follow_up": "追问抗性",
    "banned_phrases": "自贬/防御词",
    "pressure_recovery": "被打断后恢复",
}

#: OQ-04 — question-type profiles adjust weights, never truth.  A multiplier of
#: 0 removes the dimension for that question type; stress/trap move weight from
#: knowledge alignment to correction + pressure recovery and stop punishing an
#: admitted "don't know" (design doc §3.3).
TYPE_PROFILES: dict[str, dict[str, float]] = {
    "stress": {
        "relevance": 0.60,
        "clue_usage": 0.50,
        "correction": 2.40,
        "fact_consistency": 0.70,
        "pressure_recovery": 1.80,
    },
    "trap": {"relevance": 0.80, "clue_usage": 0.60, "correction": 2.00, "pressure_recovery": 1.50},
    "self_intro": {"clue_usage": 0.0},
    "motivation": {"clue_usage": 0.0},
    "closing": {"clue_usage": 0.0},
}

#: D-27 — half-open bands [0,55) [55,65) [65,75) [75,85) [85,100].
#: Ordered high → low; ``hi`` is inclusive in the report for display.
BANDS: tuple[dict[str, Any], ...] = (
    {"key": "strong", "label": "表现突出", "lo": 85, "hi": 100},
    {"key": "solid", "label": "基本达标", "lo": 75, "hi": 84},
    {"key": "approaching", "label": "接近要求", "lo": 65, "hi": 74},
    {"key": "needs_practice", "label": "需重练", "lo": 55, "hi": 64},
    {"key": "not_ready", "label": "还没到线", "lo": 0, "hi": 54},
)

#: D-21 / OQ-03 — difficulty 1-5 → training line; unknown → 3 / 70.
TRAINING_LINES: dict[int, int] = {1: 62, 2: 66, 3: 70, 4: 74, 5: 78}
DIFFICULTY_UNKNOWN: int = 3
DIFFICULTY_SCALE: int = 5
TRAINING_LINE_DEFAULT: int = 70
PERSONAL_WINDOW: int = 5

#: D-27 — the fixed timeup penalty lives in 说住没: ``TIMEUP_PENALTY`` points are
#: deducted from the block score per timed-out question, and the ``timeup``
#: dimension scores ``TIMEUP_DIM_SCORE`` for that answer (the duration dimension
#: is excluded for it, so the same behaviour is never punished twice).  The
#: session ``timeup.penalty`` echoes the fixed deduction.
TIMEUP_PENALTY: int = 0
TIMEUP_DIM_SCORE: int = 100
TIME_CUTOFF_MS: int = 90_000
TIME_BUDGET_S: int = 75
FIRST_SENTENCE_FAST_MS: int = 5_000

#: OQ-10 — rule floor for anchors and banned phrases (the reviewed list).
BANNED_PHRASES: tuple[str, ...] = ("我只是", "我没法", "我不记得", "我不是开发")
BLUFF_MARKERS: tuple[str, ...] = ("闭环", "赋能", "底层逻辑", "链路", "抓手", "颗粒度", "组合拳", "生态位")
#: An admitted "don't know" is not penalized for stress/trap questions.
BANNED_SOFT_PHRASES: tuple[str, ...] = ("我不记得", "我没法")

#: Rule thresholds — one place, so the rule path is inspectable.
RELEVANCE_ON_TOPIC = 0.30
RELEVANCE_PARTIAL = 0.12
CLOSING_REPEAT_RATIO = 0.60
FOLLOWUP_REPEAT_OVERLAP = 0.75

#: LLM guard rails (plan §8): cap, skip trivial answers, per-call + total budget.
LLM_MAX_ANSWERS = 12
LLM_TRIVIAL_CHARS = 8
LLM_CALL_TIMEOUT_S = 15.0
LLM_TOTAL_BUDGET_S = 35.0
LLM_MAX_TOKENS = 700

DISCLAIMER = "本报告仅作参考，不构成任何录用判断。"
INSUFFICIENT_SUMMARY = "样本不足，本次不评分。"
EXPRESSION_UNSCORED_NOTE = "表达（语速/停顿/音高）未采集到足够音频，本场未评分。"

#: Rule vocabulary.  Not weights — changing these changes what the rules can
#: see, so they are grouped here instead of being scattered in functions.
SELF_MARKERS = ("我做过", "我是", "我负责", "我有", "我做", "我擅长", "我一直", "我现在")
ACTION_MARKERS = ("我负责", "我做的", "我推动", "我设计", "我落地", "我主导", "我上线", "我优化", "我分析", "我组织", "我牵头", "我拉")
RESULT_MARKERS = ("提升", "增长", "下降", "节省", "达成", "结果", "最终", "上线后", "做到", "达到", "翻倍")
PROCESS_MARKERS = ("我先", "当时", "然后", "接着", "首先", "第一步", "第二步", "先说", "先讲", "背景")
CONCLUSION_MARKERS = ("我认为", "结论", "核心是", "所以", "我的判断", "本质", "一句话", "关键是", "我负责")
SUMMARY_MARKERS = ("总结", "三件事", "总的来说", "一句话", "第一", "第二", "最后说")
HEDGE_MARKERS = ("嗯", "呃", "额", "那个", "这个", "其实", "就是", "怎么说呢", "我先说一下", "我先讲", "我先说", "这个问题", "看情况", "可能")
TRAILING_MARKERS = ("然后", "就是", "差不多", "嗯", "之类的", "等等")
CORRECTION_MARKERS = ("不是", "其实不", "准确说", "纠正", "并不是", "有个误解", "说错了", "补充一下前提", "我要澄清")
ACCEPTANCE_MARKERS = ("是的", "对", "确实", "您说得对", "你说得对", "算是", "没错")
CHALLENGE_MARKERS = ("听起来你只是", "你只是", "是不是", "你是不是", "真的有人", "到底", "证明是你", "我怀疑", "是不是只是")
COLLAB_MARKERS = ("同事", "研发", "设计", "沟通", "一致", "分歧", "协作", "对齐", "开会")
SCENARIO_MARKERS = ("先", "第一", "如果", "我会", "优先", "判断")
MOTIVATION_MARKERS = ("因为", "看重", "喜欢", "贵公司", "岗位", "团队", "认同", "想做")

#: T01 field names this adapter knows about.  ``read_meta`` tries each alias in
#: order and tolerates a missing attribute, so a T01 naming drift is a one-line
#: fix here rather than a rewrite (plan Interfaces §1).
META_ALIASES: dict[str, tuple[str, ...]] = {
    "question": ("question", "asked_text", "text"),
    "question_type": ("question_type", "type"),
    "ask_points": ("ask_points",),
    "clues": ("clues",),
    "question_difficulty": ("question_difficulty", "difficulty"),
    "time_budget_s": ("time_budget_s",),
    "false_premise": ("false_premise",),
    "parent_index": ("parent_index", "parent_qa_index"),
    "attempt": ("attempt",),
    "layer": ("layer", "followup_depth"),
    "timed_out": ("timed_out", "timeup"),
    "interrupted": ("interrupted", "interrupted_pending"),
    "turns": ("turns", "answer_turns"),
    "followups": ("followups",),
    "events": ("events", "event_ids"),
    "turn_depth": ("depth",),
    "turn_timed_out": ("timed_out", "timeup"),
    "turn_interrupted": ("interrupted",),
    "turn_metrics": ("metrics",),
}

QUESTION_TYPES = (
    "self_intro",
    "project",
    "project_probe",
    "situational",
    "scenario",
    "collab",
    "collaboration",
    "stress",
    "trap",
    "motivation",
    "closing",
    "followup",
    "unknown",
)
_TYPE_ALIASES = {
    "reverse": "closing",
    "main": "unknown",
    "normal": "unknown",
    "self-intro": "self_intro",
    "selfintroduction": "self_intro",
    "collab": "collaboration",
    "behavioral": "project",
    "behavioural": "project",
    "situational": "scenario",
}


# ---------------------------------------------------------------------------
# Data contract
# ---------------------------------------------------------------------------
@dataclass
class AnswerInput:
    """One answer turn: one attempt at one question layer.

    ``index`` groups attempts that belong to the same rendered question entry;
    follow-up layers get their own ``index`` with ``parent_index`` pointing at
    the main entry.  ``attempt`` is 1-based inside the group.
    """

    index: int = 1
    question: str = ""
    answer: str = ""
    duration_s: float = 0.0
    asked_at: float = 0.0
    question_type: str = "unknown"
    ask_points: list[str] = field(default_factory=list)
    clues: list[str] = field(default_factory=list)
    question_difficulty: int = 2
    time_budget_s: int = TIME_BUDGET_S
    false_premise: str = ""
    parent_index: int | None = None
    attempt: int = 1
    layer: int = 0
    timed_out: bool = False
    interrupted: bool = False
    events: list[str] = field(default_factory=list)
    metrics: dict | None = None
    parent_answer: str = ""


@dataclass
class SessionInput:
    """Everything the evaluator may read; no evaluator touches Engine state."""

    session_id: int = 0
    role: str = ""
    duration_s: float = 0.0
    end_reason: str = ""
    answers: list[AnswerInput] = field(default_factory=list)
    turns: list[dict] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)
    target: dict | None = None
    min_report_seconds: float = 90.0
    min_report_answers: int = 2
    min_report_chars: int = 80
    # Engine-owned envelope carried through untouched (T01 additive keys).
    qa_rows: list[dict] = field(default_factory=list)
    filler_detail: dict[str, int] = field(default_factory=dict)
    extra_report: dict = field(default_factory=dict)
    closing_reason: str = ""


# ---------------------------------------------------------------------------
# Tolerant T01 metadata adapter
# ---------------------------------------------------------------------------
def read_meta(source: Any, key: str, default: Any = None) -> Any:
    """Read ``key`` from a dict row or an object, trying :data:`META_ALIASES`.

    Returns ``default`` when nothing is found, so a T01 field that never landed
    degrades instead of raising (TD-01).
    """
    if source is None:
        return default
    for alias in META_ALIASES.get(key, (key,)):
        value = source.get(alias) if isinstance(source, dict) else getattr(source, alias, None)
        if value is not None:
            return value
    return default


def normalize_question_type(value: Any, question: str = "") -> str:
    """Map T01 / plan / free-form type labels onto the v2 enum."""
    raw = str(value or "").strip().lower()
    raw = _TYPE_ALIASES.get(raw, raw)
    if raw == "closing":
        return "closing"
    if raw in QUESTION_TYPES:
        return raw
    return infer_question_type(question)


def infer_question_type(question: str) -> str:
    """Best-effort type for a question that carries no metadata."""
    text = normalize_text(question)
    if not text:
        return "unknown"
    if any(k in text for k in ("有什么想问", "想问我的", "反问")):
        return "closing"
    if any(k in text for k in ("介绍一下", "自我", "简单介绍")):
        return "self_intro"
    if any(k in text for k in ("如果这次", "没过", "独特价值", "套路", "证明是你", "短板", "听起来你只是", "是不是只是")):
        return "stress"
    if any(k in text for k in ("到底", "哪几条", "真的有人", "有多少是", "具体是几条")):
        return "trap"
    if any(k in text for k in ("同事", "研发", "意见不一致", "分歧", "协作", "吵")):
        return "collaboration"
    if any(k in text for k in ("如果", "你会怎么", "怎么排查", "怎么安排", "怎么办", "先砍", "先补")):
        return "scenario"
    if any(k in text for k in ("为什么想", "为什么选择", "为什么来", "动机", "为什么做", "为什么学")):
        return "motivation"
    return "project"


def derive_clues(question: str, limit: int = 4) -> list[str]:
    """Numeric / latin clues embedded in a question (T01 emits ``clues: []``)."""
    text = normalize_text(question)
    clues: list[str] = []
    for match in re.finditer(r"\d+(?:\.\d+)?\s*(?:%|％|小时|分钟|天|周|个月|年|万|k|K|人|次|倍|元)?", text):
        token = match.group(0).strip()
        if token and token not in clues:
            clues.append(token)
    for token in re.findall(r"[A-Za-z]{2,}", text):
        if token not in clues:
            clues.append(token)
    return clues[:limit]


def _detect_false_premise(question: str, qtype: str) -> str:
    if qtype not in ("stress", "trap"):
        return ""
    return question if any(marker in question for marker in CHALLENGE_MARKERS) else ""


def answers_from_qa(qa_items: list[Any] | None, events: list[dict] | None = None) -> list[AnswerInput]:
    """Adapt T01 QA records (dicts or ``Engine.QA`` objects) to ``AnswerInput``.

    One ``AnswerInput`` per answer turn: depth-0 turns are attempts of the main
    entry, depth 1/2 turns become follow-up entries with ``layer`` and
    ``parent_index``.  A QA with no recorded turn still yields one empty answer
    so every asked question receives an anchor (R09).
    """
    out: list[AnswerInput] = []
    entry_index = 0
    qa_to_entry: dict[int, int] = {}
    depth_entry: dict[tuple[int, int], int] = {}
    layer_answers: dict[int, str] = {}
    for pos, qa in enumerate(qa_items or []):
        question = normalize_text(read_meta(qa, "question", ""))
        if not question:
            continue
        qtype = normalize_question_type(read_meta(qa, "question_type", ""), question)
        ask_points = [normalize_text(str(p)) for p in (read_meta(qa, "ask_points", []) or []) if str(p).strip()]
        clues = [str(c) for c in (read_meta(qa, "clues", []) or []) if str(c).strip()]
        followups = [normalize_text(str(f)) for f in (read_meta(qa, "followups", []) or []) if str(f).strip()]
        try:
            difficulty = int(read_meta(qa, "question_difficulty", 2))
        except (TypeError, ValueError):
            difficulty = 2
        try:
            budget = int(read_meta(qa, "time_budget_s", TIME_BUDGET_S))
        except (TypeError, ValueError):
            budget = TIME_BUDGET_S
        parent_qa = read_meta(qa, "parent_index", None)
        try:
            parent_qa = int(parent_qa) if parent_qa is not None else None
        except (TypeError, ValueError):
            parent_qa = None
        qa_timed = bool(read_meta(qa, "timed_out", False))
        event_kinds = _event_kinds(read_meta(qa, "events", []) or [])
        turns = list(read_meta(qa, "turns", []) or [])
        by_depth: dict[int, list[Any]] = {}
        for turn in turns:
            try:
                depth = int(read_meta(turn, "turn_depth", 0) or 0)
            except (TypeError, ValueError):
                depth = 0
            by_depth.setdefault(depth, []).append(turn)
        if not by_depth:
            by_depth[0] = []

        entry_index += 1
        qa_to_entry[pos] = entry_index
        first_entry = entry_index
        parent_entry = qa_to_entry.get(parent_qa) if parent_qa is not None else None

        for depth in sorted(by_depth):
            layer = 0 if depth <= 0 else depth
            target_entry = entry_index if depth <= 0 else None
            if depth > 0:
                entry_index += 1
                target_entry = entry_index
            depth_entry[(pos, depth)] = target_entry
            layer_question = question
            if depth > 0:
                layer_question = followups[depth - 1] if len(followups) >= depth else question
            # ``parent_index`` points at the main entry so the UI can group the
            # thread; the follow-up *comparison* uses the immediately previous
            # layer, which is what "did this follow-up add anything" means.
            layer_parent = None if depth <= 0 else (parent_entry or first_entry)
            previous_entry = depth_entry.get((pos, depth - 1), parent_entry or first_entry) if depth > 0 else None
            parent_text = layer_answers.get(previous_entry or 0, "") if depth > 0 else ""
            turn_list = by_depth[depth]
            if not turn_list:
                out.append(
                    AnswerInput(
                        index=target_entry or first_entry,
                        question=layer_question,
                        answer="",
                        duration_s=0.0,
                        asked_at=_safe_float(read_meta(qa, "asked_at", 0.0)),
                        question_type=qtype,
                        ask_points=list(ask_points) if depth <= 0 else [],
                        clues=clues if depth <= 0 else derive_clues(layer_question),
                        question_difficulty=difficulty,
                        time_budget_s=budget,
                        false_premise=_detect_false_premise(layer_question, qtype),
                        parent_index=layer_parent,
                        attempt=1,
                        layer=layer,
                        timed_out=False,
                        interrupted=False,
                        events=sorted(event_kinds),
                        metrics=None,
                        parent_answer=parent_text,
                    )
                )
                continue
            for attempt_no, turn in enumerate(turn_list, start=1):
                duration_ms = _safe_float(read_meta(turn, "duration_ms", 0.0))
                turn_timed = bool(read_meta(turn, "turn_timed_out", False))
                timed_out = bool(qa_timed and (duration_ms >= TIME_CUTOFF_MS or turn is turn_list[-1]))
                answer = normalize_text(read_meta(turn, "text", "") or "")
                metrics = read_meta(turn, "turn_metrics", None)
                out.append(
                    AnswerInput(
                        index=target_entry or first_entry,
                        question=layer_question,
                        answer=answer,
                        duration_s=round(duration_ms / 1000.0, 1),
                        asked_at=_safe_float(read_meta(turn, "asked_at", read_meta(qa, "asked_at", 0.0))),
                        question_type=qtype,
                        ask_points=list(ask_points) if depth <= 0 else [],
                        clues=(clues if depth <= 0 else derive_clues(layer_question)),
                        question_difficulty=difficulty,
                        time_budget_s=budget,
                        false_premise=_detect_false_premise(layer_question, qtype),
                        parent_index=layer_parent,
                        attempt=attempt_no,
                        layer=layer,
                        timed_out=timed_out or turn_timed,
                        interrupted=bool(read_meta(turn, "turn_interrupted", False)),
                        events=sorted(event_kinds),
                        metrics=metrics if isinstance(metrics, dict) else None,
                        parent_answer=parent_text,
                    )
                )
                if answer and (target_entry or first_entry) not in layer_answers:
                    layer_answers[target_entry or first_entry] = answer
    return out


def _event_kinds(events: Any) -> set[str]:
    kinds: set[str] = set()
    if not isinstance(events, (list, tuple)):
        return kinds
    for ev in events:
        if isinstance(ev, dict):
            kind = ev.get("kind")
        else:
            kind = ev
        if kind:
            kinds.add(str(kind))
    return kinds


# ---------------------------------------------------------------------------
# Text helpers (deterministic, no tokenizer)
# ---------------------------------------------------------------------------
_WS_RE = re.compile(r"\s+")
_SENT_SPLIT_RE = re.compile(r"[。！？!?；;\n]+")
_CLEAN_RE = re.compile(r"[\s，。！？!?；;：:、,.\"'“”‘’（）()\[\]【】…—\-/~～·]+")


def normalize_text(text: Any) -> str:
    return _WS_RE.sub(" ", str(text or "")).strip()


def split_sentences(text: Any) -> list[str]:
    return [s.strip() for s in _SENT_SPLIT_RE.split(normalize_text(text)) if s.strip()]


def first_sentence(text: Any) -> str:
    parts = split_sentences(text)
    return parts[0] if parts else ""


def last_sentence(text: Any) -> str:
    parts = split_sentences(text)
    return parts[-1] if parts else ""


def bigrams(text: Any) -> set[str]:
    clean = _CLEAN_RE.sub("", str(text or ""))
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def overlap_ratio(source: Any, target: Any) -> float:
    """Share of ``source`` bigrams that also appear in ``target``."""
    src = bigrams(source)
    if not src:
        return 0.0
    return len(src & bigrams(target)) / len(src)


def extract_numbers(text: Any) -> list[str]:
    return re.findall(r"\d+(?:\.\d+)?%?％?", str(text or ""))


def extract_latin(text: Any) -> list[str]:
    return re.findall(r"[A-Za-z]{2,}", str(text or ""))


def clamp_score(value: Any, lo: int = 0, hi: int = 100) -> int:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float(lo)
    if number != number:  # NaN
        number = float(lo)
    return int(max(lo, min(hi, round(number))))


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if number != number or number in (float("inf"), float("-inf")):
        return default
    return number


def _has_any(text: str, markers: tuple[str, ...]) -> bool:
    return any(marker in text for marker in markers)


# ---------------------------------------------------------------------------
# Per-answer rule evaluators (plan Approach §2/§3)
# ---------------------------------------------------------------------------
def _part_value(ask_point: str, answer: str) -> str:
    ratio = overlap_ratio(ask_point, answer)
    if ratio >= RELEVANCE_ON_TOPIC:
        return "on_topic"
    if ratio >= RELEVANCE_PARTIAL:
        return "partial"
    return "off_topic"


def _type_signal_present(qtype: str, answer: str) -> bool:
    """Would this answer shape plausibly belong to this question type?"""
    if qtype == "self_intro":
        return _has_any(answer, SELF_MARKERS)
    if qtype == "motivation":
        return _has_any(answer, MOTIVATION_MARKERS)
    if qtype == "closing":
        return "?" in answer or "？" in answer or _has_any(answer, ("想问", "想了解", "请问"))
    if qtype == "collaboration":
        return _has_any(answer, COLLAB_MARKERS)
    if qtype == "scenario":
        return _has_any(answer, SCENARIO_MARKERS)
    if qtype in ("stress", "trap"):
        return True
    return _has_any(answer, ACTION_MARKERS) or _has_any(answer, RESULT_MARKERS)


def evaluate_relevance(item: AnswerInput) -> dict:
    """Question ↔ answer alignment, per ask point, with severity precedence.

    Severity rank (D-27): ``off_topic > partial > missed_clue > on_topic``.
    """
    answer = item.answer
    ask_points = [p for p in (item.ask_points or []) if p.strip()]
    parts = []
    if ask_points:
        for ask in ask_points:
            parts.append({"ask": ask, "value": _part_value(ask, answer)})
        values = [p["value"] for p in parts]
        missing = [p["ask"] for p in parts if p["value"] == "off_topic"]
        if all(v == "off_topic" for v in values):
            # An action verb ("我负责…") does not make an unrelated answer
            # relevant. Require actual lexical overlap with the question or
            # at least one ask point before upgrading to partial.
            q_overlap = overlap_ratio(item.question + "".join(ask_points), answer)
            if len(answer) >= 20 and item.question_type in ("self_intro", "motivation") and _type_signal_present(item.question_type, answer):
                # A valid self-intro rarely repeats the words "当前身份/相关经历";
                # the type signal is strong enough to avoid a false off_topic.
                value = "partial"
            elif len(answer) >= 20 and _type_signal_present(item.question_type, answer) and q_overlap >= 0.03:
                # Some valid answers describe the right action without reusing
                # the ask-point wording. Keep a low lexical floor so bluffs that
                # only share a keyword still cannot pass.
                value = "partial"
            else:
                value = "off_topic"
        elif any(v == "off_topic" for v in values):
            value = "partial"
        elif any(v == "partial" for v in values):
            value = "partial"
        else:
            value = "on_topic"
    else:
        ratio = overlap_ratio(item.question, answer)
        if ratio >= RELEVANCE_ON_TOPIC:
            value = "on_topic"
        elif ratio >= RELEVANCE_PARTIAL or (
            len(answer) >= 30 and _type_signal_present(item.question_type, answer)
        ):
            value = "partial"
        else:
            value = "off_topic"
        missing = []

    # The closing question asks the candidate to ask something back: the only
    # relevance signal is whether a real question was asked, not ask-point
    # coverage (its 反问 quality is scored by the closing dimension).
    if item.question_type == "closing" and answer:
        asks_something = "?" in answer or "？" in answer or _has_any(answer, ("想问", "想了解", "请问"))
        value = "on_topic" if asks_something else "partial"
        if asks_something:
            missing = []

    # A clue embedded in the question that the answer ignores is its own signal
    # (design doc Q6): it only applies when coverage is otherwise adequate, so
    # it can never outrank a missing part.
    clues = [c for c in (item.clues or []) if c.strip()]
    if value == "on_topic" and clues:
        unused = [c for c in clues if not _clue_used(c, answer)]
        if unused:
            value = "missed_clue"

    label = {
        "on_topic": "切题",
        "partial": "部分偏题",
        "off_topic": "偏题",
        "missed_clue": "漏了题目线索",
    }[value]
    what_answered = first_sentence(answer)
    if len(what_answered) > 60:
        what_answered = what_answered[:60] + "…"
    return {
        "value": value,
        "label": label,
        "what_asked": "、".join(ask_points or [item.question]),
        "what_answered": what_answered,
        "missing": missing,
        "parts": parts,
        "evidence": "",
        "source": "rules",
    }


def _clue_used(clue: str, answer: str) -> bool:
    token = normalize_text(clue)
    if not token:
        return False
    if token in answer or token.replace(" ", "") in answer.replace(" ", ""):
        return True
    number = re.match(r"\d+(?:\.\d+)?", token)
    if number and number.group(0) in answer:
        return True
    return False


def evaluate_first_sentence(item: AnswerInput) -> dict:
    """Latency and directness are two independent signals, never conflated."""
    text = first_sentence(item.answer)
    onset_ms = None
    metrics = item.metrics or {}
    latency = metrics.get("latency_ms")
    if isinstance(latency, (int, float)) and latency >= 0:
        onset_ms = int(latency)
    else:
        speech_ms = metrics.get("speech_ms")
        if isinstance(speech_ms, (int, float)) and speech_ms > 0 and item.duration_s > 0:
            onset_ms = max(0, int(item.duration_s * 1000 - float(speech_ms)))
    within_5s = None if onset_ms is None else onset_ms <= FIRST_SENTENCE_FAST_MS
    verdict = "no" if not text else _first_sentence_verdict(text, item.question_type, item.answer)
    return {
        "within_5s": within_5s,
        "onset_ms": onset_ms,
        "verdict": verdict,
        "text": text,
        "source": "rules",
    }


def _first_sentence_verdict(text: str, qtype: str = "", full_text: str = "") -> str:
    if qtype == "closing" and ("?" in full_text or "？" in full_text):
        return "direct"
    if _has_any(text, HEDGE_MARKERS) or _has_any(text[:12], PROCESS_MARKERS):
        return "hedged"
    if _has_any(text, CONCLUSION_MARKERS) or extract_numbers(text):
        return "direct"
    if _has_any(text, PROCESS_MARKERS):
        return "hedged"
    return "hedged"


def evaluate_duration(item: AnswerInput) -> dict:
    budget = max(1, int(item.time_budget_s or TIME_BUDGET_S))
    ratio = round(item.duration_s / budget, 2)
    over_budget = ratio > 1.0
    if item.timed_out or item.interrupted:
        # A timed-out answer is handled by the independent timeup penalty; an
        # interrupted answer did not choose to stop.  Neither is charged twice.
        penalty = 0
    else:
        penalty = _duration_penalty(ratio)
    return {
        "seconds": round(item.duration_s, 1),
        "budget_s": budget,
        "ratio": ratio,
        "over_budget": over_budget,
        "timed_out": bool(item.timed_out),
        "interrupted": bool(item.interrupted),
        "penalty": penalty,
    }


def _duration_penalty(ratio: float) -> int:
    if ratio <= 1.0:
        return 0
    if ratio <= 1.2:
        return 6
    if ratio <= 1.4:
        return 12
    if ratio <= 1.6:
        return 18
    return 24


def evaluate_clue_usage(item: AnswerInput) -> dict:
    clues = [c for c in (item.clues or []) if c.strip()]
    rows = [{"text": clue, "used": _clue_used(clue, item.answer)} for clue in clues]
    used = sum(1 for row in rows if row["used"])
    total = len(rows)
    return {
        "clues": rows,
        "used": used,
        "total": total,
        "rate": round(used / total, 2) if total else None,
        "source": "rules",
    }


def evaluate_correction(item: AnswerInput) -> dict:
    """Only stress/trap questions with a premise can be corrected (R07)."""
    premise = normalize_text(item.false_premise) or (
        item.question if item.question_type in ("stress", "trap") and _has_any(item.question, CHALLENGE_MARKERS) else ""
    )
    if item.question_type not in ("stress", "trap") or not premise:
        return {"premise": None, "verdict": "not_applicable", "positive": False, "source": "rules"}
    answer = item.answer
    corrected = _has_any(answer, CORRECTION_MARKERS)
    accepted = _has_any(answer, ACCEPTANCE_MARKERS)
    if corrected:
        verdict = "corrected"
    elif accepted:
        verdict = "accepted_false"
    else:
        verdict = "partial"
    return {
        "premise": premise,
        "verdict": verdict,
        "positive": verdict == "corrected",
        "source": "rules",
    }


def evaluate_closing(item: AnswerInput) -> dict:
    text = normalize_text(item.answer)
    if not text:
        return {"ending": "none", "repetition": 0.0, "verdict": "not_applicable", "source": "rules"}
    ending_text = last_sentence(text)
    earlier = text[: max(0, len(text) - len(ending_text))]
    ending_grams = bigrams(ending_text)
    repetition = 0.0
    if ending_grams and earlier:
        repetition = round(len(ending_grams & bigrams(earlier)) / len(ending_grams), 2)
    has_terminator = text.endswith(("。", "！", "？", "!", "?"))
    asks_back = item.question_type == "closing" and ("?" in text or "？" in text)
    if repetition >= CLOSING_REPEAT_RATIO:
        ending = "repeat"
    elif asks_back:
        # For the closing question, asking a real question back is the point.
        ending = "judgment"
    elif _has_any(ending_text, TRAILING_MARKERS) or not has_terminator:
        ending = "trailing"
    elif _has_any(ending_text, SUMMARY_MARKERS):
        ending = "summary"
    elif _has_any(ending_text, CONCLUSION_MARKERS) or extract_numbers(ending_text):
        ending = "judgment"
    else:
        ending = "trailing"
    verdict = "needs_work" if ending in ("repeat", "trailing") else "ok"
    return {"ending": ending, "repetition": repetition, "verdict": verdict, "source": "rules"}


def evaluate_follow_up(item: AnswerInput) -> dict:
    if item.layer <= 0:
        return {"layer": 0, "verdict": "not_applicable", "adds_depth": None}
    parent = item.parent_answer or ""
    if not parent:
        return {"layer": item.layer, "verdict": "partial", "adds_depth": None}
    overlap = overlap_ratio(item.answer, parent)
    new_numbers = [n for n in extract_numbers(item.answer) if n not in set(extract_numbers(parent))]
    new_latin = [t for t in extract_latin(item.answer) if t not in set(extract_latin(parent))]
    new_evidence = bool(new_numbers or new_latin)
    if new_evidence:
        verdict = "adds_depth"
    elif overlap >= FOLLOWUP_REPEAT_OVERLAP:
        verdict = "repeats"
    elif len(item.answer) >= 30:
        verdict = "adds_depth"
    else:
        verdict = "repeats"
    return {"layer": item.layer, "verdict": verdict, "adds_depth": verdict == "adds_depth"}


def evaluate_structure(item: AnswerInput) -> dict:
    parts = split_sentences(item.answer)
    if not parts:
        return {"score": 0, "conclusion_first": "no"}
    first_two = "".join(parts[:2])
    conclusion_in_first = _has_any(parts[0], CONCLUSION_MARKERS) or bool(
        extract_numbers(parts[0]) and _has_any(parts[0], RESULT_MARKERS)
    )
    conclusion_in_two = _has_any(first_two, CONCLUSION_MARKERS) or _has_any(first_two, SUMMARY_MARKERS)
    process_early = _has_any(parts[0], PROCESS_MARKERS)
    if conclusion_in_first and not process_early:
        state = "yes"
    elif conclusion_in_two:
        state = "partial"
    else:
        state = "no"
    return {"score": {"yes": 88, "partial": 68, "no": 48}[state], "conclusion_first": state}


def scan_banned_phrases(item: AnswerInput) -> dict:
    """Exact quotes with the question index; the filler list is never banned."""
    hits: list[dict] = []
    text = item.answer
    for phrase in BANNED_PHRASES:
        if item.question_type in ("stress", "trap") and phrase in BANNED_SOFT_PHRASES:
            continue
        count = text.count(phrase)
        if count:
            hits.append({"phrase": phrase, "count": count, "question": item.index})
    return {"hits": hits, "count": sum(hit["count"] for hit in hits)}


def evaluate_pressure_recovery(item: AnswerInput) -> dict:
    event = _pressure_event(item)
    if not event:
        return {"event": None, "recovered_within_s": None, "verdict": "not_applicable"}
    onset_ms = evaluate_first_sentence(item)["onset_ms"]
    recovered = round(onset_ms / 1000.0, 1) if onset_ms is not None else None
    conclusion = _has_any(item.answer, CONCLUSION_MARKERS) or _has_any(item.answer, RESULT_MARKERS)
    if not normalize_text(item.answer):
        verdict = "froze"
    elif conclusion and (recovered is None or recovered <= 8.0):
        verdict = "ok"
    elif conclusion:
        verdict = "slow"
    else:
        verdict = "froze"
    return {"event": event, "recovered_within_s": recovered, "verdict": verdict}


def _pressure_event(item: AnswerInput) -> str | None:
    kinds = set(item.events or [])
    for kind in ("interrupt", "timeup", "stress"):
        if kind in kinds:
            return kind
    if item.interrupted:
        return "interrupt"
    if item.timed_out:
        return "timeup"
    return None


def evaluate_information_density(item: AnswerInput) -> dict | None:
    chars = len(normalize_text(item.answer))
    if not chars:
        return None
    metrics = item.metrics or {}
    speech_ms = metrics.get("speech_ms")
    if isinstance(speech_ms, (int, float)) and speech_ms > 0:
        minutes = float(speech_ms) / 60_000.0
    else:
        minutes = max(item.duration_s, 0.0) / 60.0
    chars_per_min = round(chars / minutes) if minutes > 0 else 0
    facts = len(extract_numbers(item.answer)) + len(extract_latin(item.answer))
    facts_per_100 = round(facts / chars * 100, 2) if chars else 0.0
    speed_score = _piecewise(
        chars_per_min,
        [(0, 45), (120, 62), (180, 78), (240, 88), (300, 90), (380, 72), (520, 50)],
    )
    fact_score = _piecewise(facts_per_100, [(0, 45), (0.4, 62), (0.8, 80), (1.5, 92), (3.0, 96)])
    return {
        "score": clamp_score(speed_score * 0.5 + fact_score * 0.5),
        "chars_per_min": chars_per_min,
        "facts": facts,
        "facts_per_100_chars": facts_per_100,
    }


def _piecewise(x: float, pairs: list[tuple[float, float]]) -> float:
    if x <= pairs[0][0]:
        return pairs[0][1]
    for (x0, y0), (x1, y1) in zip(pairs, pairs[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / max(1e-9, (x1 - x0))
    return pairs[-1][1]


# ---------------------------------------------------------------------------
# Cross-answer factual consistency (R07) — one session-level dimension
# ---------------------------------------------------------------------------
_UNIT_PROPERTY: dict[str, tuple[str, str]] = {
    "年": ("工作年限", "major"),
    "个月": ("周期", "minor"),
    "人": ("团队规模", "major"),
    "k": ("薪资", "major"),
    "K": ("薪资", "major"),
    "万": ("薪资", "major"),
    "%": ("百分比", "minor"),
    "％": ("百分比", "minor"),
    "天": ("周期", "minor"),
    "次": ("次数", "minor"),
    "倍": ("倍数", "minor"),
}
_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_NUM = r"[一二两三四五六七八九十]{1,3}"
_NUM = rf"(?:\d+(?:\.\d+)?|{_CN_NUM})"
_UNIT = r"(?:个月|年|人|k|K|万|%|％|天|次|倍)"
_CLAIM_RE = re.compile(rf"(?<![\d.])({_NUM})\s*({_UNIT})")
# A "from X to Y" statement is one claim, not two — whether it is written with a
# dash ("8% 到 12%") or with a verb ("从 8% 提到 12%"), in Arabic or Chinese
# numerals.  Claims inside such a span are skipped for contradiction detection.
_RANGE_RE = re.compile(rf"{_NUM}\s*{_UNIT}?\s*(?:到|至|~|～|-)\s*{_NUM}\s*{_UNIT}")
_FROM_TO_RE = re.compile(
    rf"{_NUM}\s*{_UNIT}?[^0-9。；;\n]{{0,12}}?(?:到|至|提到|提升到|做到|涨到|增长到|变成|变为)\s*{_NUM}\s*{_UNIT}"
)


def evaluate_fact_consistency(items: list[AnswerInput]) -> dict:
    """Two different values for the same property across *different* answers.

    A range inside one sentence ("8% 到 12%") is one claim, not two, so ranges
    are excluded from contradiction detection instead of being split at the
    dash.  Only the primary answer of each entry is read (retry text is scored
    separately and would create noise).
    """
    claims: list[dict] = []
    for item in items:
        answer = item.answer
        if not answer:
            continue
        ranges = [(m.start(), m.end()) for m in _RANGE_RE.finditer(answer)]
        ranges += [(m.start(), m.end()) for m in _FROM_TO_RE.finditer(answer)]
        for match in _CLAIM_RE.finditer(answer):
            if any(start <= match.start() < end for start, end in ranges):
                continue
            unit = match.group(2)
            prop, severity = _UNIT_PROPERTY.get(unit, ("其他", "minor"))
            claims.append(
                {
                    "property": prop,
                    "unit": "年" if unit == "个月" else unit,
                    "value": _claim_value(match.group(1), unit),
                    "text": f"{match.group(1)}{unit}",
                    "question": item.index,
                    "severity": severity,
                }
            )
    if not claims:
        return {"status": "unknown", "contradictions": [], "source": "rules"}
    by_property: dict[str, list[dict]] = {}
    for claim in claims:
        by_property.setdefault(claim["property"], []).append(claim)
    contradictions: list[dict] = []
    for prop, rows in by_property.items():
        seen: list[dict] = []
        for row in rows:
            earlier = next((prev for prev in seen if prev["question"] != row["question"]), None)
            if earlier is not None and earlier["value"] != row["value"]:
                contradictions.append(
                    {
                        "topic": prop,
                        "unit": row["unit"],
                        "first": {"question": earlier["question"], "text": earlier["text"]},
                        "later": {"question": row["question"], "text": row["text"]},
                        "severity": row["severity"],
                        "source": "rules",
                    }
                )
                break
            seen.append(row)
    if not contradictions:
        return {"status": "ok", "contradictions": [], "source": "rules"}
    status = "major" if any(c["severity"] == "major" for c in contradictions) else "minor"
    return {"status": status, "contradictions": contradictions, "source": "rules"}


def _claim_value(raw: str, unit: str) -> float:
    value = _to_number(raw)
    if unit == "个月":
        return round(value / 12.0, 3)
    return value


def _to_number(raw: str) -> float:
    """Accept both Arabic (3 / 3.5) and Chinese numerals (三 / 十五 / 三十五)."""
    text = normalize_text(raw)
    if re.fullmatch(r"\d+(?:\.\d+)?", text):
        return float(text)
    digits = _cn_to_int(text)
    return float(digits) if digits is not None else 0.0


def _cn_to_int(text: str) -> int | None:
    clean = text.strip()
    if not clean:
        return None
    if "十" not in clean:
        return _CN_DIGITS.get(clean) if len(clean) == 1 else None
    head, _, tail = clean.partition("十")
    tens = _CN_DIGITS.get(head, 1) if head else 1
    ones = _CN_DIGITS.get(tail, 0) if tail else 0
    return tens * 10 + ones


def fact_consistency_score(fact: dict) -> int | None:
    status = (fact or {}).get("status")
    if status == "major":
        return 40
    if status == "minor":
        return 60
    if status == "ok":
        return 95
    return None


def fact_warnings(fact: dict) -> list[dict]:
    warnings: list[dict] = []
    for row in (fact or {}).get("contradictions") or []:
        first = row.get("first") or {}
        later = row.get("later") or {}
        severity = "major" if row.get("severity") == "major" else "info"
        warnings.append(
            {
                "code": "fact_contradiction",
                "severity": severity,
                "message": (
                    f"第 {first.get('question')} 题说 {first.get('text')}，"
                    f"第 {later.get('question')} 题说 {later.get('text')}，"
                    f"{row.get('topic')}前后不一致，面试官会追问。"
                ),
            }
        )
    return warnings


# ---------------------------------------------------------------------------
# Expression reference (R08: pitch/volume weight 0) and information density
# ---------------------------------------------------------------------------
def expression_reference(answers: list[AnswerInput]) -> dict | None:
    """Keep the v1 speed/pause math as *reference*; pitch and volume are raw
    numbers with weight 0 and are excluded from the reference score."""
    items = [
        item
        for item in answers
        if item.answer and isinstance(item.metrics, dict) and _safe_float(item.metrics.get("speech_ms")) >= 800
    ]
    if len(items) < 2:
        return None
    metrics = [item.metrics or {} for item in items]
    total_speech = sum(_safe_float(m.get("speech_ms")) for m in metrics)
    if total_speech < 3000:
        return None
    chars = sum(len(item.answer) for item in items)
    minutes = total_speech / 60_000.0
    speed = chars / minutes if minutes > 0 else 0.0
    long_per_min = sum(int(_safe_float(m.get("long_pause_count"))) for m in metrics) / minutes if minutes else 0.0
    f0s = [_safe_float(m["f0_std_st"]) for m in metrics if m.get("f0_std_st")]
    rms_cvs = [_safe_float(m["rms_cv"]) for m in metrics if m.get("rms_cv")]
    latencies = [_safe_float(m["latency_ms"]) for m in metrics if m.get("latency_ms")]
    f0_std = round(statistics.fmean(f0s), 2) if f0s else None
    rms_cv = round(statistics.fmean(rms_cvs), 2) if rms_cvs else None

    speed_score = _piecewise(speed, [(100, 40), (160, 70), (200, 92), (240, 100), (280, 98), (330, 75), (400, 40)])
    pause_score = _piecewise(long_per_min, [(0, 100), (1, 95), (2, 82), (3, 68), (4, 55), (6, 32), (10, 20)])
    score = clamp_score((speed_score * 0.32 + pause_score * 0.30) / 0.62)
    return {
        "reference_only": True,
        "scored": False,
        "weight": 0,
        "score": score,
        "speed_cpm": round(speed),
        "long_pause_per_min": round(long_per_min, 2),
        "f0_std_st": f0_std,
        "rms_cv": rms_cv,
        "avg_latency_ms": round(statistics.fmean(latencies)) if latencies else None,
        "answers_used": len(items),
        "note": "仅参考，不计分；音高/音量权重为 0。",
    }


def session_information_density(items: list[AnswerInput]) -> dict | None:
    rows = [evaluate_information_density(item) for item in items if item.answer]
    rows = [row for row in rows if row]
    if not rows:
        return None
    return {
        "chars_per_min": round(statistics.fmean(row["chars_per_min"] for row in rows)),
        "facts_per_100_chars": round(statistics.fmean(row["facts_per_100_chars"] for row in rows), 2),
        "answers_used": len(rows),
    }


# ---------------------------------------------------------------------------
# Aggregation: per-question dims → three blocks → overall score
# ---------------------------------------------------------------------------
def _dim_scores(item: AnswerInput, ev: dict, fact_score: int | None) -> dict[str, int | None]:
    relevance = ev.get("relevance") or {}
    first = ev.get("first_sentence") or {}
    duration = ev.get("duration") or {}
    clue = ev.get("clue_usage") or {}
    correction = ev.get("correction") or {}
    closing = ev.get("closing") or {}
    banned = ev.get("banned_phrases") or {}
    follow = ev.get("follow_up") or {}
    structure = ev.get("structure") or {}
    pressure = ev.get("pressure_recovery") or {}
    density = ev.get("information_density")

    clue_rate = clue.get("rate")
    clue_score = None if clue_rate is None else clamp_score(30 + 62 * float(clue_rate))
    correction_score = {
        "corrected": 92,
        "partial": 65,
        "accepted_false": 32,
    }.get(correction.get("verdict", "not_applicable"))
    # A closing answer is one short question: length, structure and density do
    # not describe it (its quality is the closing dimension + relevance).
    closing_question = item.question_type == "closing"
    duration_score = None if (duration.get("timed_out") or closing_question) else _duration_score(duration.get("ratio", 0.0))
    if duration.get("interrupted") and not duration.get("timed_out") and duration.get("over_budget"):
        # An interrupted answer did not choose to stop, so over-length is not
        # its fault (the duration penalty is already zero for that reason).
        duration_score = 94
    closing_score = {"judgment": 88, "summary": 78, "repeat": 42, "trailing": 52}.get(closing.get("ending"))
    follow_score = {"adds_depth": 85, "repeats": 45, "partial": 62}.get(follow.get("verdict"))
    pressure_score = {"ok": 85, "slow": 60, "froze": 35}.get(pressure.get("verdict"))
    banned_score = max(30, 100 - 12 * int(banned.get("count", 0))) if banned.get("count") else 100
    return {
        "relevance": {
            "on_topic": 92,
            "missed_clue": 58,
            "partial": 62,
            "off_topic": 25,
        }.get(relevance.get("value")),
        "clue_usage": clue_score,
        "correction": correction_score,
        "fact_consistency": fact_score,
        "first_sentence": _first_sentence_score(first),
        "structure": None if closing_question else (clamp_score(structure.get("score")) if structure.get("score") is not None else None),
        "duration": duration_score,
        "information_density": None if closing_question else (clamp_score(density["score"]) if density else None),
        "closing": closing_score,
        "timeup": TIMEUP_DIM_SCORE if duration.get("timed_out") else 100,
        "follow_up": follow_score,
        "banned_phrases": banned_score if ev.get("banned_phrases") is not None else None,
        "pressure_recovery": pressure_score,
        "overall": (ev.get("overall") or {}).get("score"),
    }


def _first_sentence_score(first: dict) -> int | None:
    verdict = first.get("verdict")
    if verdict == "no" and not normalize_text(first.get("text")):
        return None
    base = {"direct": 88, "hedged": 55, "no": 25}.get(verdict, 55)
    within = first.get("within_5s")
    if within is None:
        return base
    latency = 100 if within else 60
    return clamp_score(base * 0.7 + latency * 0.3)


def _duration_score(ratio: float) -> int:
    if ratio <= 0.25:
        return 72
    if ratio <= 0.6:
        return 84
    if ratio <= 1.0:
        return 94
    if ratio <= 1.2:
        return 80
    if ratio <= 1.4:
        return 66
    if ratio <= 1.6:
        return 52
    return 40


def _answer_quality_cap(item: AnswerInput, score: int, dims: dict[str, int | None]) -> int:
    """Hard content gate: short/refusal/off-topic answers cannot ride structure to 65+."""
    text = str(getattr(item, "answer", "") or "").strip()
    if not text:
        return 0
    # Strip a leading filler, but only reject when little substantive text
    # remains. "啊，是这样的，我做了..." is a real answer; "嗯，不知道" is not.
    stripped = re.sub(r"^\s*(?:嗯+|啊+|哦+|额+|那个|就是)[，,。！？\s]*", "", text).strip()
    if re.match(r"^(不知道|没想好|不清楚|什么意思|随便|没有)(?:$|[，,。！？\s])", stripped):
        return 0
    if len(stripped) < 12 and len(text) < 30:
        return 0
    relevance = dims.get("relevance")
    if relevance is not None and relevance <= 30:
        # 25 is the off_topic dimension score. A substantive answer that the
        # rule path considers relevant must not become 0 from a single LLM
        # off_topic decision (transient/incomplete model judgment). Truly
        # unrelated answers, and buzzword-only bluffs, still stay at 0.
        rule_rel = evaluate_relevance(item).get("value")
        density = evaluate_information_density(item) or {}
        substantive = len(text) >= 60 and (int(density.get("facts") or 0) >= 1 or bool(extract_numbers(text)))
        if relevance <= 25 and rule_rel == "on_topic" and substantive:
            score = max(score, 35)
        else:
            score = 0 if relevance <= 25 else min(score, 30)
    # Specificity: a generic sequence of "调研/沟通/取舍" is a framework, not
    # evidence that the candidate has actually done it. Do not let relevance
    # and structure carry it into the 80s.
    density = dims.get("information_density")
    rule_density = evaluate_information_density(item) or {}
    facts = int(rule_density.get("facts") or 0)
    if density is not None and facts == 0:
        if density < 45:
            score = min(score, 30)
        elif density < 60:
            score = min(score, 50)
    return clamp_score(score)


def entry_score(item: AnswerInput, dims: dict[str, int | None]) -> int | None:
    """Prefer the LLM's overall quality anchor; dims remain explanations."""
    overall = dims.get("overall")
    if overall is not None:
        return _answer_quality_cap(item, clamp_score(overall), dims)
    weighted: list[tuple[float, int]] = []
    profile = TYPE_PROFILES.get(item.question_type, {})
    for block, weights in DIM_WEIGHTS.items():
        for dim, base in weights.items():
            value = dims.get(dim)
            if value is None:
                continue
            weight = base * float(profile.get(dim, 1.0))
            if weight <= 0:
                continue
            weighted.append((weight, clamp_score(value)))
    if not weighted:
        return None
    total = sum(weight for weight, _ in weighted)
    score = clamp_score(sum(weight * value for weight, value in weighted) / total)
    return _answer_quality_cap(item, score, dims)


@dataclass
class _Entry:
    index: int
    meta: AnswerInput
    attempts: list[AnswerInput]
    evaluations: list[dict] = field(default_factory=list)
    anchors: list[dict] = field(default_factory=list)
    scores: list[int | None] = field(default_factory=list)
    problems: list[list[str]] = field(default_factory=list)
    primary_attempt: int = 1
    dims: dict[str, int | None] = field(default_factory=dict)

    @property
    def primary(self) -> int:
        for pos, attempt in enumerate(self.attempts):
            if attempt.attempt == self.primary_attempt:
                return pos
        return 0


def group_entries(answers: list[AnswerInput]) -> list[_Entry]:
    groups: dict[int, _Entry] = {}
    order: list[int] = []
    for answer in answers:
        index = int(answer.index or 1)
        if index not in groups:
            groups[index] = _Entry(index=index, meta=answer, attempts=[])
            order.append(index)
        groups[index].attempts.append(answer)
    entries = [groups[index] for index in order]
    for entry in entries:
        entry.attempts.sort(key=lambda a: (int(a.attempt), 0))
    return entries


def aggregate_blocks(entries: list[_Entry], fact_score: int | None, timeup_count: int = 0) -> list[dict]:
    blocks: list[dict] = []
    for block, weights in DIM_WEIGHTS.items():
        dim_rows: list[dict] = []
        for dim, base in weights.items():
            values = [entry.dims.get(dim) for entry in entries if entry.dims.get(dim) is not None]
            if not values:
                continue
            dim_rows.append(
                {
                    "key": dim,
                    "name": DIM_NAMES[dim],
                    "score": clamp_score(statistics.fmean(values)),
                    "weight": base,
                    "comment": _dim_comment(dim, entries, fact_score),
                }
            )
        if not dim_rows:
            continue
        total_weight = sum(row["weight"] for row in dim_rows)
        raw = sum(row["score"] * row["weight"] for row in dim_rows) / total_weight
        # D-27: the fixed timeup penalty is deducted once per timed-out question.
        score = raw - (TIMEUP_PENALTY * timeup_count if block == "held_up" else 0)
        for row in dim_rows:
            row["weight"] = round(row["weight"] / total_weight, 2)
        blocks.append(
            {
                "key": block,
                "name": BLOCK_NAMES[block],
                "score": clamp_score(score),
                "weight": BLOCK_WEIGHTS[block],
                "one_liner": _block_one_liner(block, entries, dim_rows),
                "dims": dim_rows,
            }
        )
    return blocks


def overall_score(blocks: list[dict]) -> int | None:
    if not blocks:
        return None
    total = sum(block["weight"] for block in blocks)
    if total <= 0:
        return None
    return clamp_score(sum(block["score"] * block["weight"] for block in blocks) / total)


def _entry_evaluation(entry: _Entry) -> dict:
    """Primary evaluation, or an empty dict for an unanswered question."""
    if not entry.evaluations:
        return {}
    return entry.evaluations[entry.primary] or {}


def _dim_entries(dim: str, entries: list[_Entry]) -> list[_Entry]:
    """Entries the dimension actually applies to (for comments/evidence)."""
    if dim == "duration":
        return [
            entry
            for entry in entries
            if entry.meta.question_type != "closing" and entry.attempts[entry.primary].duration_s > 0
        ]
    return [entry for entry in entries if entry.dims.get(dim) is not None]


def _dim_comment(dim: str, entries: list[_Entry], fact_score: int | None) -> str:
    total = len(entries)
    entries = _dim_entries(dim, entries) or list(entries)
    n = total
    ev = [(entry, _entry_evaluation(entry)) for entry in entries]

    def value_of(entry: _Entry) -> dict:
        return _entry_evaluation(entry)

    if dim == "relevance":
        off = [entry.index for entry, _ in ev if (value_of(entry).get("relevance") or {}).get("value") == "off_topic"]
        missed = [entry.index for entry, _ in ev if (value_of(entry).get("relevance") or {}).get("value") == "missed_clue"]
        partial = [entry.index for entry, _ in ev if (value_of(entry).get("relevance") or {}).get("value") == "partial"]
        if off or missed or partial:
            pieces = []
            if off:
                pieces.append(f"{_qlist(off)}答的不是题目问的那件事")
            if partial:
                pieces.append(f"{_qlist(partial)}只答了一部分")
            if missed:
                pieces.append(f"{_qlist(missed)}漏了题目里的线索")
            return "；".join(pieces) + "。"
        return "每题都答在问题上。"
    if dim == "clue_usage":
        rows = [(entry, (value_of(entry).get("clue_usage") or {})) for entry in entries]
        missed = [entry.index for entry, row in rows if row.get("total") and row.get("used", 0) < row.get("total", 0)]
        if missed:
            return f"{_qlist(missed)} 给了线索但没用上。"
        return "题目里给的线索基本都用上了。"
    if dim == "correction":
        corrected = [entry.index for entry in entries if (value_of(entry).get("correction") or {}).get("verdict") == "corrected"]
        accepted = [entry.index for entry in entries if (value_of(entry).get("correction") or {}).get("verdict") == "accepted_false"]
        if corrected:
            return f"{_qlist(corrected)} 主动纠正了错误前提，加分。"
        if accepted:
            return f"{_qlist(accepted)} 默认了错误前提。"
        return "本场没有需要纠正的前提。"
    if dim == "fact_consistency":
        if fact_score is None:
            return "没有可交叉核对的数字。"
        if fact_score < 90:
            return "前后数字对不上，面试官会追问。"
        return "前后说法一致。"
    if dim == "first_sentence":
        weak = []
        for entry in entries:
            first = (value_of(entry).get("first_sentence") or {})
            if first.get("verdict") in ("hedged", "no") or first.get("within_5s") is False:
                weak.append(entry.index)
        if weak:
            return f"{n} 题里 {len(weak)} 题第一句在铺垫（{_qlist(weak)}）。"
        return "第一句基本都直接回答。"
    if dim == "structure":
        late = [entry.index for entry in entries if (value_of(entry).get("structure") or {}).get("conclusion_first") != "yes"]
        if late:
            return f"{_qlist(late)} 结论出现得偏晚。"
        return "多数题能先给判断。"
    if dim == "duration":
        over = [entry.index for entry in entries if (value_of(entry).get("duration") or {}).get("over_budget")]
        seconds = [(value_of(entry).get("duration") or {}).get("seconds", 0) for entry in entries]
        average = round(statistics.fmean(seconds)) if seconds else 0
        if over:
            return f"平均 {average} 秒，{_qlist(over)} 超过建议时长。"
        return f"平均 {average} 秒，时长控制住了。"
    if dim == "information_density":
        rows = [value_of(entry).get("information_density") for entry in entries]
        rows = [row for row in rows if row]
        if rows:
            return f"每 100 字 {statistics.fmean(row['facts_per_100_chars'] for row in rows):.1f} 个可自证事实。"
        return "没有可统计的内容。"
    if dim == "closing":
        weak = [entry.index for entry in entries if (value_of(entry).get("closing") or {}).get("verdict") == "needs_work"]
        if weak:
            return f"{_qlist(weak)} 收尾拖尾或重复。"
        return "收尾基本收在判断上。"
    if dim == "timeup":
        timed = [entry.index for entry in entries if (value_of(entry).get("duration") or {}).get("timed_out")]
        if timed:
            return f"{_qlist(timed)} 到 90 秒被要求收尾。"
        return "没有超时。"
    if dim == "follow_up":
        rows = [(entry.index, (value_of(entry).get("follow_up") or {})) for entry in entries]
        rows = [(index, row) for index, row in rows if row.get("verdict") != "not_applicable"]
        if not rows:
            return "本场没有追问层。"
        repeats = [index for index, row in rows if row.get("verdict") == "repeats"]
        if repeats:
            return f"{_qlist(repeats)} 追问只是重复前面的话。"
        return "追问都补了新信息。"
    if dim == "banned_phrases":
        hits = [hit for entry in entries for hit in ((value_of(entry).get("banned_phrases") or {}).get("hits") or [])]
        if hits:
            phrases = "、".join(f"「{phrase}」" for phrase in sorted({hit["phrase"] for hit in hits}))
            return f"出现 {sum(hit['count'] for hit in hits)} 次 {phrases}。"
        return "没有自贬或防御性说法。"
    if dim == "pressure_recovery":
        rows = [(entry.index, (value_of(entry).get("pressure_recovery") or {})) for entry in entries]
        rows = [(index, row) for index, row in rows if row.get("verdict") != "not_applicable"]
        if not rows:
            return "本场没有打断/施压事件。"
        weak = [index for index, row in rows if row.get("verdict") != "ok"]
        if weak:
            return f"{_qlist(weak)} 被打断后没拉回结论。"
        return "被打断后都拉回了结论。"
    return ""


def _block_one_liner(block: str, entries: list[_Entry], dim_rows: list[dict]) -> str:
    weakest = min(dim_rows, key=lambda row: row["score"])
    if block == "got_it":
        off = [entry.index for entry in entries if (_entry_evaluation(entry).get("relevance") or {}).get("value") == "off_topic"]
        partial = [entry.index for entry in entries if (_entry_evaluation(entry).get("relevance") or {}).get("value") == "partial"]
        missed = [entry.index for entry in entries if (_entry_evaluation(entry).get("relevance") or {}).get("value") == "missed_clue"]
        pieces = []
        if off:
            pieces.append(f"{len(entries)} 题里 {len(off)} 题答偏")
        if partial:
            pieces.append(f"{len(partial)} 题只答了一部分")
        if missed:
            pieces.append(f"{len(missed)} 题漏线索")
        if pieces:
            return "、".join(pieces) + "。"
        return "问题都答在点上了。"
    return weakest["comment"] or "这一项没有明显问题。"


def _qlist(indexes: list[int], limit: int = 4) -> str:
    shown = "、".join(f"Q{index}" for index in indexes[:limit])
    return shown + ("…" if len(indexes) > limit else "")


# ---------------------------------------------------------------------------
# Per-question problems and anchors (R09)
# ---------------------------------------------------------------------------
def build_problems(item: AnswerInput, ev: dict, dims: dict[str, int | None]) -> list[str]:
    problems: list[str] = []
    relevance = ev.get("relevance") or {}
    if relevance.get("value") == "off_topic":
        problems.append("答的不是题目问的那件事")
    elif relevance.get("value") == "partial":
        problems.append("只答了一部分")
    elif relevance.get("value") == "missed_clue":
        problems.append("漏了题目里的线索")
    first = ev.get("first_sentence") or {}
    if first.get("verdict") == "hedged":
        problems.append("第一句在铺垫")
    elif first.get("within_5s") is False:
        problems.append("开口超过 5 秒")
    duration = ev.get("duration") or {}
    if duration.get("timed_out"):
        problems.append("超时")
    elif duration.get("over_budget"):
        problems.append("超过建议时长")
    closing = ev.get("closing") or {}
    if closing.get("ending") == "repeat":
        problems.append("收尾重复")
    elif closing.get("ending") == "trailing":
        problems.append("收尾拖尾")
    banned = ev.get("banned_phrases") or {}
    for hit in banned.get("hits") or []:
        problems.append(f"出现「{hit['phrase']}」")
    follow = ev.get("follow_up") or {}
    if follow.get("verdict") == "repeats":
        problems.append("追问没有加新东西")
    if (ev.get("structure") or {}).get("conclusion_first") == "no":
        problems.append("结论出现得太晚")
    if (ev.get("correction") or {}).get("verdict") == "accepted_false":
        problems.append("默认了错误前提")
    if (ev.get("pressure_recovery") or {}).get("verdict") == "froze":
        problems.append("被打断后没拉回结论")
    density = ev.get("information_density")
    if density and density.get("score", 100) < 60:
        problems.append("信息密度偏低")
    if item.question_type == "closing":
        # A closing answer is one short question: length/structure/density do
        # not describe it (relevance + the closing dimension do).
        problems = [problem for problem in problems if problem in ("第一句在铺垫", "开口超过 5 秒")]
    return problems[:4]


#: Anchor floor per question type when no ask point is available.
ANCHOR_MUST_COVER: dict[str, list[str]] = {
    "self_intro": ["和岗位最相关的一段经历", "你具体做了什么"],
    "project": ["你做了什么", "结果如何"],
    "project_probe": ["你具体做了什么", "一个可自证的数字"],
    "scenario": ["先做什么", "判断依据"],
    "situation": ["先做什么", "判断依据"],
    "situational": ["先做什么", "判断依据"],
    "collaboration": ["双方立场", "你的动作", "最后结果"],
    "collab": ["双方立场", "你的动作", "最后结果"],
    "stress": ["是否稳住", "怎么拉回结论"],
    "trap": ["是否承认不知道", "怎么查证"],
    "motivation": ["你看重的是什么", "和岗位的关系"],
    "closing": ["问了什么", "体现什么理解"],
    "unknown": ["这道题问的那件事", "一个具体例子"],
}


def build_anchor(item: AnswerInput, ev: dict, problems: list[str]) -> dict:
    relevance = ev.get("relevance") or {}
    must_cover = [str(part) for part in (relevance.get("missing") or []) if str(part).strip()]
    if not must_cover:
        must_cover = [p for p in (item.ask_points or []) if p.strip()]
    if not must_cover:
        must_cover = list(ANCHOR_MUST_COVER.get(item.question_type, ANCHOR_MUST_COVER["unknown"]))
    must_cover = must_cover[:3]
    avoid: list[str] = []
    if "第一句在铺垫" in problems:
        avoid.append("从背景或大学经历讲起")
    if "超过建议时长" in problems or "超时" in problems:
        avoid.append(f"超过 {item.time_budget_s or TIME_BUDGET_S} 秒还在铺垫")
    if "收尾拖尾" in problems or "收尾重复" in problems:
        avoid.append("结尾拖成「然后」")
    if "答的不是题目问的那件事" in problems:
        avoid.append("答成另一件事")
    if "漏了题目里的线索" in problems:
        avoid.append("忽略题目里给的数字")
    for problem in problems:
        if problem.startswith("出现「"):
            avoid.append("用自贬或防御性的开头")
            break
    core = must_cover[0]
    text = f"更好的回答：第一句先回答「{core}」，再用一个数字或结果收住。"
    if len(must_cover) > 1:
        text += f"别漏掉「{'、'.join(must_cover[1:2])}」。"
    if "超时" in problems:
        text += f"控制在 {item.time_budget_s or TIME_BUDGET_S} 秒内。"
    return {"text": text, "must_cover": must_cover, "avoid": avoid[:3], "source": "rules"}


def empty_anchor(item: AnswerInput) -> dict:
    must_cover = [p for p in (item.ask_points or []) if p.strip()] or list(
        ANCHOR_MUST_COVER.get(item.question_type, ANCHOR_MUST_COVER["unknown"])
    )
    core = must_cover[0]
    return {
        "text": f"先用一句话说清「{core}」，再补一个具体例子和一个数字。",
        "must_cover": must_cover[:3],
        "avoid": ["只讲背景不讲结果"],
        "source": "rules",
    }


# ---------------------------------------------------------------------------
# Baseline: band, difficulty, training line, personal median (D-21 / D-27)
# ---------------------------------------------------------------------------
_FIRST_TIER = ("一线", "北京", "上海", "深圳", "广州")
_NEW_FIRST_TIER = ("新一线", "杭州", "成都", "武汉", "南京", "苏州", "西安", "重庆", "长沙", "天津", "郑州", "东莞", "青岛", "合肥", "佛山")
_SECOND_TIER = ("二线", "三线", "四线")


def score_band(score: int | None) -> dict | None:
    if score is None:
        return None
    value = clamp_score(score)
    for band in BANDS:
        if band["lo"] <= value <= band["hi"]:
            return dict(band)
    return dict(BANDS[-1])


def training_line(difficulty: int | None) -> dict:
    if difficulty is None:
        return {"line": TRAINING_LINE_DEFAULT, "source": "default"}
    value = int(max(1, min(5, int(difficulty))))
    return {"line": TRAINING_LINES[value], "source": "computed"}


def difficulty_from_target(target: dict | None) -> dict:
    """Provisional rubric: years buckets ± city tier ± salary band, clamped 1-5.

    Returns ``difficulty``, ``source`` (computed|manual|unknown), a note, the
    echoed ``target`` and the derived training line.  A manual override always
    wins (D-21).
    """
    if not isinstance(target, dict) or not target:
        return {
            "difficulty": DIFFICULTY_UNKNOWN,
            "source": "unknown",
            "note": "未填写城市/年限/薪资，按中等难度 3 估算",
            "target": None,
            "line": training_line(DIFFICULTY_UNKNOWN)["line"],
            "line_source": "default",
        }
    manual = target.get("difficulty")
    if manual is None:
        manual = target.get("manual_difficulty", target.get("difficulty_manual"))
    if manual is not None:
        try:
            value = int(manual)
        except (TypeError, ValueError):
            value = 0
        if 1 <= value <= 5:
            line = training_line(value)
            return {
                "difficulty": value,
                "source": "manual",
                "note": "手动设置的难度",
                "target": _echo_target(target),
                "line": line["line"],
                "line_source": line["source"],
            }
    years = _difficulty_from_years(target.get("years"))
    city_adj = _city_adjustment(target.get("city"))
    salary_adj = _salary_adjustment(target.get("salary_k"))
    if years is None and city_adj == 0 and salary_adj == 0:
        return {
            "difficulty": DIFFICULTY_UNKNOWN,
            "source": "unknown",
            "note": "目标信息无法解析，按中等难度 3 估算",
            "target": _echo_target(target),
            "line": training_line(DIFFICULTY_UNKNOWN)["line"],
            "line_source": "default",
        }
    base = years if years is not None else DIFFICULTY_UNKNOWN
    value = int(max(1, min(5, base + city_adj + salary_adj)))
    line = training_line(value)
    return {
        "difficulty": value,
        "source": "computed",
        "note": "粗算，可在设置里手动改",
        "target": _echo_target(target),
        "line": line["line"],
        "line_source": line["source"],
    }


def _echo_target(target: dict) -> dict:
    return {
        "city": str(target.get("city") or ""),
        "years": str(target.get("years") or ""),
        "salary_k": str(target.get("salary_k") or ""),
        "provided": True,
    }


def _difficulty_from_years(value: Any) -> int | None:
    text = str(value or "")
    if not text:
        return None
    span = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|~|～|到|至)\s*(\d+(?:\.\d+)?)", text)
    if span:
        years = (float(span.group(1)) + float(span.group(2))) / 2
    else:
        numbers = re.findall(r"\d+(?:\.\d+)?", text)
        if numbers:
            years = float(numbers[0])
        elif any(key in text for key in ("应届", "无经验", "在校", "实习")):
            years = 0.0
        else:
            return None
    if years < 1:
        return 1
    if years < 3:
        return 2
    if years < 5:
        return 3
    if years < 8:
        return 4
    return 5


def _city_adjustment(value: Any) -> int:
    text = str(value or "")
    if not text:
        return 0
    if any(key in text for key in _FIRST_TIER):
        return 1
    if any(key in text for key in _NEW_FIRST_TIER):
        return 0
    if any(key in text for key in _SECOND_TIER):
        return -1
    return 0


def _salary_adjustment(value: Any) -> int:
    text = str(value or "").lower()
    if not text:
        return 0
    span = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|~|～|到|至)\s*(\d+(?:\.\d+)?)", text)
    if span:
        salary = (float(span.group(1)) + float(span.group(2))) / 2
    else:
        numbers = re.findall(r"\d+(?:\.\d+)?", text)
        if not numbers:
            return 0
        salary = float(numbers[0])
    if "万" in text:
        salary *= 10  # 3 万/月 ≈ 30k
    if salary < 15:
        return -1
    if salary >= 40:
        return 1
    return 0


def personal_baseline(prior_scores: list[int] | None, window: int = PERSONAL_WINDOW) -> dict:
    """Median of the last up-to-``window`` scored sessions (current excluded).

    ``prior_scores`` is chronological (oldest → newest).  Even counts use the
    mean of the two middle values, rounded half-up.
    """
    scores = [
        clamp_score(score)
        for score in (prior_scores or [])
        if isinstance(score, (int, float)) and not isinstance(score, bool)
    ][-window:]
    if not scores:
        return {"median": None, "samples": 0, "window": window, "sufficient": False, "note": "本场建立基线"}
    median = statistics.median(scores)
    return {
        "median": int(median + 0.5),
        "samples": len(scores),
        "window": window,
        "sufficient": len(scores) >= 1,
        "note": None,
    }


# ---------------------------------------------------------------------------
# LLM evaluation (untrusted payloads, per-field coercion, rule fallback)
# ---------------------------------------------------------------------------
ANSWER_SYSTEM = """你是一位资深面试教练，正在逐题评估模拟面试的作答。
这个产品面向产品、研发、设计、运营、数据等不同岗位，不要默认候选人是产品经理，也不要用产品经理黑话或某个岗位的固定框架套所有岗位；只按题目、岗位要求和候选人自己的经历判断。
只根据转录能支撑的内容判断，不做录用判断，不评价语气/自信（没有音频）。
相关性是第一位的：如果回答在讲另一件事、答非所问或没有回答题目要求的任何一部分，relevance 必须是 off_topic；off_topic 的题不能靠结构完整、说得长或表达流畅拿到及格分，逐题分应接近 0。
评分前先在心中构造这道题的 95 分参考答案：列出真正必须覆盖的判断点、依据和结果，再按用户答案覆盖了哪些点、证据是否成立来给分。不要因为答案短、没有数字或没有罗列而自动低分；短回答只要把高分的核心内容说齐，也可以拿高分。长度、信息密度和表达只是证据，不是硬门槛。
同时区分「会背框架」和「真的想过」：如果答案只有调研、沟通、拆解、优先级等通用步骤，没有具体对象、判断依据、约束或例子，information_density 不应超过 55；如果连一个具体动作或因果都没有，不应超过 40。高分必须能看出这道题的具体内容，而不是任何题都能套用的流程。
术语本身不是减分项；只有术语背后没有具体对象、动作、因果或结果时，才按内容空洞处理。
不要评价口头填充词（嗯 / 呃 / 那个 / 就是）的多少，也不要建议“删掉所有填充词”：语音识别会自然影响这些词，它们不是这场练习要改的内容。
规则：
1. relevance：逐个判断 ask_points 的每一部分是否被回答；漏一部分=partial，答成另一件事=off_topic，题目给了线索却没用=missed_clue，全答上=on_topic。
2. first_sentence：第一句话是否直接回答问题（direct / hedged / no）。
3. clue_usage：题目给的数字或术语用上了几个。
4. correction：只有 stress/trap 题才有：指出并纠正错误前提=corrected（加分），默认前提=accepted_false，没有前提=not_applicable。承认不知道好过自信地说错。
5. closing：最后一句是 judgment（判断）/ summary（总结）/ repeat（重复前面）/ trailing（拖尾）。
6. follow_up：追问层是否补充了新信息（adds_depth / repeats）；主问题=not_applicable。
7. structure：前两句是否先给结论（yes / partial / no）。
8. pressure_recovery：被（打断/超时/施压）后是否拉回结论（ok / slow / froze / not_applicable）。
9. information_density：给 0-100 的信息密度评分。
10. anchor：给一个「更好的回答」示范方向，不要假装是候选人的原话。
11. overall：先构造这道题的 95 分参考答案，但参考答案只是校准示例，不是唯一正确答案。用户给出不同项目、不同路径、不同观点，只要确实回答了题目要求且论证成立，必须同等给分，不能因为与参考答案不一致扣分。
题目要求分为核心点和加分细节：只把「核心点没覆盖」算 missing，参考答案里的额外细节、额外角度不能算用户缺失。面试现场有字数和时间限制，用户用简洁表达覆盖全部核心点、给出具体依据和一个有效例子，就可以给 90-95；不要要求现场回答写成满分范文。
12. overall 定档：核心点缺 2 项以上最高 70；缺 1 项最高 85；核心点全部覆盖且具体有效，90-95。长度、数字、是否和参考一致都不是加分条件。
只输出 JSON，不要解释。格式：
{"relevance":{"value":"on_topic|partial|off_topic|missed_clue","what_asked":"...","what_answered":"...","missing":["..."],"parts":[{"ask":"...","value":"on_topic"}],"evidence":"..."},
 "first_sentence":{"verdict":"direct|hedged|no","text":"..."},
 "clue_usage":{"used":0},
 "correction":{"verdict":"corrected|partial|accepted_false|not_applicable"},
 "closing":{"ending":"judgment|summary|repeat|trailing"},
 "follow_up":{"verdict":"adds_depth|repeats|not_applicable"},
 "structure":{"conclusion_first":"yes|partial|no"},
 "pressure_recovery":{"verdict":"ok|slow|froze|not_applicable"},
 "information_density":{"score":0},
 "anchor":{"text":"...","must_cover":["..."],"avoid":["..."]},
 "overall":{"score":0,"missing":["缺少的具体要点"]}}"""

SESSION_SYSTEM = """你是一位资深面试教练，正在为一场模拟面试写复盘。
只根据转录能支撑的内容判断，不做录用判断、不预测是否通过。
不要评价口头填充词（嗯 / 呃 / 那个 / 就是）的多少，也不要建议“删掉所有填充词”：语音识别会自然影响这些词，它们不是这场练习要改的内容。
只根据转录能支撑的内容判断，不做录用判断、不预测是否通过。
任务：
1. contradictions：找出跨题前后不一致的事实（数字、年限、团队规模、薪资），range（8% 到 12%）算一个说法，不算矛盾。
2. summary：2-3 句总体评价，指出最该改的一件事。
3. next_focus：下一场最该练的一件事（title / why / drill / evidence）。
只输出 JSON，不要解释。格式：
{"contradictions":[{"topic":"工作年限","unit":"年","first":{"question":1,"text":"三年"},"later":{"question":4,"text":"五年"},"severity":"major|minor"}],
 "summary":"...",
 "next_focus":{"title":"...","why":"...","drill":"...","evidence":["Q2","Q4"]}}"""

_RELEVANCE_VALUES = ("on_topic", "partial", "off_topic", "missed_clue")
_FIRST_VERDICTS = ("direct", "hedged", "no")
_CORRECTION_VERDICTS = ("corrected", "partial", "accepted_false", "not_applicable")
_ENDING_VALUES = ("judgment", "summary", "repeat", "trailing")
_FOLLOW_VERDICTS = ("adds_depth", "repeats", "not_applicable")
_CONCLUSION_VALUES = ("yes", "partial", "no")
_PRESSURE_VERDICTS = ("ok", "slow", "froze", "not_applicable")

_ENUM_SYNONYMS: dict[str, dict[str, str]] = {
    "relevance": {
        "切题": "on_topic",
        "部分偏题": "partial",
        "偏题": "off_topic",
        "漏了题目线索": "missed_clue",
        "missed": "missed_clue",
    },
    "first": {"直接": "direct", "铺垫": "hedged", "没有回答": "no"},
    "correction": {"纠正": "corrected", "接受": "accepted_false", "默认": "accepted_false"},
    "ending": {"判断": "judgment", "总结": "summary", "重复": "repeat", "拖尾": "trailing"},
    "follow": {"补充": "adds_depth", "重复": "repeats"},
    "conclusion": {"是": "yes", "部分": "partial", "否": "no"},
    "pressure": {"正常": "ok", "较慢": "slow", "僵住": "froze"},
}


def _coerce_enum(value: Any, allowed: tuple[str, ...], group: str) -> str | None:
    text = str(value or "").strip().lower()
    if not text:
        return None
    if text in allowed:
        return text
    synonym = _ENUM_SYNONYMS.get(group, {}).get(str(value or "").strip())
    if synonym in allowed:
        return synonym
    for candidate in allowed:
        if candidate in text:
            return candidate
    return None


def _text_list(value: Any, limit: int = 4) -> list[str]:
    if not isinstance(value, list):
        return []
    rows = [normalize_text(str(item)) for item in value if str(item).strip()]
    return rows[:limit]


def validate_answer_payload(payload: Any) -> dict:
    """Keep only the exact contract fields with legal values.

    Unknown keys are dropped, enums snap to the nearest legal value, numbers are
    clamped, and a field with no usable value is simply absent so the rule value
    stays.  Never raises on garbage.
    """
    if not isinstance(payload, dict):
        return {}
    out: dict[str, Any] = {}

    relevance = payload.get("relevance")
    if isinstance(relevance, dict):
        value = _coerce_enum(relevance.get("value"), _RELEVANCE_VALUES, "relevance")
        if value:
            parts = []
            for part in relevance.get("parts") or []:
                if not isinstance(part, dict):
                    continue
                ask = normalize_text(part.get("ask"))
                part_value = _coerce_enum(part.get("value"), _RELEVANCE_VALUES, "relevance")
                if ask and part_value:
                    parts.append({"ask": ask, "value": part_value})
            out["relevance"] = {
                "value": value,
                "what_asked": normalize_text(relevance.get("what_asked"))[:200],
                "what_answered": normalize_text(relevance.get("what_answered"))[:200],
                "missing": _text_list(relevance.get("missing")),
                "parts": parts[:4],
                "evidence": normalize_text(relevance.get("evidence"))[:300],
            }

    first = payload.get("first_sentence")
    if isinstance(first, dict):
        verdict = _coerce_enum(first.get("verdict"), _FIRST_VERDICTS, "first")
        if verdict:
            out["first_sentence"] = {"verdict": verdict, "text": normalize_text(first.get("text"))[:120]}

    clue = payload.get("clue_usage")
    if isinstance(clue, dict):
        try:
            used = int(clue.get("used"))
        except (TypeError, ValueError):
            used = None
        if used is not None:
            out["clue_usage"] = {"used": max(0, used)}

    correction = payload.get("correction")
    if isinstance(correction, dict):
        verdict = _coerce_enum(correction.get("verdict"), _CORRECTION_VERDICTS, "correction")
        if verdict:
            out["correction"] = {"verdict": verdict}

    closing = payload.get("closing")
    if isinstance(closing, dict):
        ending = _coerce_enum(closing.get("ending"), _ENDING_VALUES, "ending")
        if ending:
            out["closing"] = {"ending": ending}

    follow = payload.get("follow_up")
    if isinstance(follow, dict):
        verdict = _coerce_enum(follow.get("verdict"), _FOLLOW_VERDICTS, "follow")
        if verdict:
            out["follow_up"] = {"verdict": verdict}

    structure = payload.get("structure")
    if isinstance(structure, dict):
        conclusion = _coerce_enum(structure.get("conclusion_first"), _CONCLUSION_VALUES, "conclusion")
        if conclusion:
            out["structure"] = {"conclusion_first": conclusion}

    pressure = payload.get("pressure_recovery")
    if isinstance(pressure, dict):
        verdict = _coerce_enum(pressure.get("verdict"), _PRESSURE_VERDICTS, "pressure")
        if verdict:
            out["pressure_recovery"] = {"verdict": verdict}

    density = payload.get("information_density")
    if isinstance(density, dict) and density.get("score") is not None:
        try:
            score = float(density.get("score"))
        except (TypeError, ValueError):
            score = None
        if score is not None and score == score:
            out["information_density"] = {"score": clamp_score(score)}

    anchor = payload.get("anchor")
    if isinstance(anchor, dict):
        text = normalize_text(anchor.get("text"))[:240]
        if text:
            out["anchor"] = {
                "text": text,
                "must_cover": _text_list(anchor.get("must_cover")),
                "avoid": _text_list(anchor.get("avoid")),
            }

    overall = payload.get("overall")
    if isinstance(overall, dict) and overall.get("score") is not None:
        try:
            value = float(overall.get("score"))
        except (TypeError, ValueError):
            value = None
        if value is not None and value == value:
            out["overall"] = {"score": clamp_score(value), "missing": _text_list(overall.get("missing"))}
    return out


def validate_session_payload(payload: Any) -> dict:
    """Session pass: contradictions, summary, next focus (all optional)."""
    if not isinstance(payload, dict):
        return {}
    out: dict[str, Any] = {}
    contradictions = []
    for row in payload.get("contradictions") or []:
        if not isinstance(row, dict):
            continue
        first = row.get("first") if isinstance(row.get("first"), dict) else {}
        later = row.get("later") if isinstance(row.get("later"), dict) else {}
        try:
            first_q = int(first.get("question"))
            later_q = int(later.get("question"))
        except (TypeError, ValueError):
            continue
        topic = normalize_text(row.get("topic"))[:30]
        if not topic or first_q == later_q:
            continue
        severity = "major" if str(row.get("severity")).lower() == "major" else "minor"
        contradictions.append(
            {
                "topic": topic,
                "unit": normalize_text(row.get("unit"))[:6],
                "first": {"question": first_q, "text": normalize_text(first.get("text"))[:20]},
                "later": {"question": later_q, "text": normalize_text(later.get("text"))[:20]},
                "severity": severity,
                "source": "llm",
            }
        )
    if contradictions:
        out["contradictions"] = contradictions[:6]
    summary = normalize_text(payload.get("summary"))[:600]
    if summary:
        out["summary"] = summary
    focus = payload.get("next_focus")
    if isinstance(focus, dict):
        title = normalize_text(focus.get("title"))[:60]
        if title:
            out["next_focus"] = {
                "title": title,
                "why": normalize_text(focus.get("why"))[:300],
                "drill": normalize_text(focus.get("drill"))[:300],
                "evidence": _text_list(focus.get("evidence"), limit=4),
            }
    return out


def _answer_user_prompt(item: AnswerInput) -> str:
    return (
        f"题目：{item.question}\n"
        f"题目类型：{item.question_type}\n"
        f"题目要求的要点：{'、'.join(item.ask_points) or '（未提供）'}\n"
        f"题目里的线索：{'、'.join(item.clues) or '（无）'}\n"
        f"建议时长 {item.time_budget_s} 秒；实际 {item.duration_s} 秒；超时：{'是' if item.timed_out else '否'}；"
        f"被打断：{'是' if item.interrupted else '否'}\n"
        f"作答层级：{'主问题' if item.layer <= 0 else f'第 {item.layer} 层追问'}\n"
        f"候选人的作答：{normalize_text(item.answer)[:1200]}"
    )


def _session_user_prompt(entries: list[_Entry], blocks: list[dict], fact: dict) -> str:
    lines = ["逐题摘要："]
    for entry in entries:
        primary = entry.attempts[entry.primary]
        lines.append(f"Q{entry.index}（{entry.meta.question_type}）：{primary.question}")
        lines.append(f"  作答：{normalize_text(primary.answer)[:180] or '（未回答）'}")
    lines.append("三个板块：" + "、".join(f"{block['name']} {block['score']}" for block in blocks))
    if fact.get("contradictions"):
        lines.append(
            "规则已发现的不一致："
            + "、".join(
                f"Q{row['first']['question']} 说 {row['first']['text']}，Q{row['later']['question']} 说 {row['later']['text']}"
                for row in fact["contradictions"]
            )
        )
    lines.append("请输出 JSON。")
    return "\n".join(lines)


async def evaluate_answer(item: AnswerInput, llm: Any = None, *, timeout_s: float = LLM_CALL_TIMEOUT_S) -> dict:
    """Evaluate one answer turn.  Rules always run; the LLM only overrides
    fields it supplies with legal values.  Never raises."""
    rule = _rule_evaluation(item)
    if llm is None or not getattr(llm, "enabled", False) or len(normalize_text(item.answer)) < LLM_TRIVIAL_CHARS:
        return rule
    try:
        payload = await asyncio.wait_for(
            llm.chat_json(ANSWER_SYSTEM, _answer_user_prompt(item), temperature=0.2, max_tokens=LLM_MAX_TOKENS),
            timeout=timeout_s,
        )
    except Exception:  # noqa: BLE001 - any failure degrades to rules
        return rule
    return merge_evaluation(rule, validate_answer_payload(payload))


async def evaluate_answer_strict(item: AnswerInput, llm: Any = None, *, attempts: int = 3) -> dict | None:
    """LLM-only evaluation with bounded retries; None means score failed."""
    if llm is None or not getattr(llm, "enabled", False) or len(normalize_text(item.answer)) < LLM_TRIVIAL_CHARS:
        return None
    for attempt in range(max(1, attempts)):
        try:
            payload = await asyncio.wait_for(
                llm.chat_json(ANSWER_SYSTEM, _answer_user_prompt(item), temperature=0.2, max_tokens=LLM_MAX_TOKENS),
                timeout=LLM_CALL_TIMEOUT_S,
            )
            normalized = validate_answer_payload(payload)
            if normalized:
                return merge_evaluation(_rule_evaluation(item), normalized)
        except Exception:  # noqa: BLE001
            pass
        await asyncio.sleep(min(4.0, 1.5 * (attempt + 1)))
    return None


def _rule_evaluation(item: AnswerInput) -> dict:
    return {
        "relevance": evaluate_relevance(item),
        "first_sentence": evaluate_first_sentence(item),
        "duration": evaluate_duration(item),
        "clue_usage": evaluate_clue_usage(item),
        "correction": evaluate_correction(item),
        "closing": evaluate_closing(item),
        "banned_phrases": scan_banned_phrases(item),
        "follow_up": evaluate_follow_up(item),
        "structure": evaluate_structure(item),
        "pressure_recovery": evaluate_pressure_recovery(item),
        "information_density": evaluate_information_density(item),
    }


def merge_evaluation(rule: dict, payload: dict) -> dict:
    merged = {key: (dict(value) if isinstance(value, dict) else value) for key, value in rule.items()}
    if not payload:
        return merged
    relevance = payload.get("relevance")
    if isinstance(relevance, dict):
        raw_parts = relevance.get("parts")
        parts = raw_parts if isinstance(raw_parts, list) else []
        part_values = {
            part["ask"]: part["value"]
            for part in parts
            if isinstance(part, dict) and part.get("ask") and part.get("value")
        }
        row = dict(merged["relevance"])
        # The LLM is the semantic authority when it returns a legal value.
        # Rules are evidence/fallback, not a veto over a contextual judgment:
        # a valid-but-synonymous answer must not be forced back to off_topic.
        row["value"] = relevance["value"]
        row["label"] = {
            "on_topic": "切题",
            "partial": "部分偏题",
            "off_topic": "偏题",
            "missed_clue": "漏了题目线索",
        }[relevance["value"]]
        for key in ("what_asked", "what_answered", "missing", "parts", "evidence"):
            if relevance.get(key):
                row[key] = relevance[key]
        if part_values:
            row["parts"] = [
                {"ask": part.get("ask"), "value": part_values.get(part.get("ask"), part.get("value"))}
                for part in row.get("parts") or []
            ] or relevance.get("parts", [])
        row["source"] = "llm"
        merged["relevance"] = row
    for key, group in (
        ("first_sentence", "first"),
        ("correction", "correction"),
        ("closing", "ending"),
        ("follow_up", "follow"),
        ("structure", "conclusion"),
        ("pressure_recovery", "pressure"),
    ):
        if payload.get(key):
            row = dict(merged[key])
            row.update(payload[key])
            row["source"] = "llm"
            merged[key] = row
    if payload.get("clue_usage") is not None:
        row = dict(merged["clue_usage"])
        used = int(payload["clue_usage"].get("used", row.get("used", 0)))
        total = row.get("total") or 0
        row["used"] = max(0, min(used, total)) if total else 0
        if total:
            row["rate"] = round(row["used"] / total, 2)
        row["source"] = "llm"
        merged["clue_usage"] = row
    if payload.get("information_density"):
        row = dict(merged["information_density"] or {})
        row["score"] = payload["information_density"]["score"]
        row["source"] = "llm"
        merged["information_density"] = row
    overall = payload.get("overall")
    if isinstance(overall, dict) and overall.get("score") is not None:
        missing = overall.get("missing") or []
        score = clamp_score(overall["score"])
        if len(missing) >= 2:
            score = min(score, 70)
        elif len(missing) == 1:
            score = min(score, 85)
        merged["overall"] = {"score": score, "missing": list(missing), "source": "llm"}
    return merged


# ---------------------------------------------------------------------------
# Report assembly (schema v2 + legacy compatibility projection)
# ---------------------------------------------------------------------------
def _insufficient_reasons(ctx: SessionInput) -> list[str]:
    reasons: list[str] = []
    total_chars = _total_chars(ctx)
    answered = _answered_questions(ctx)
    if ctx.duration_s < ctx.min_report_seconds:
        reasons.append(f"通话仅 {round(ctx.duration_s)} 秒")
    if answered < ctx.min_report_answers:
        reasons.append(f"只完整回答了 {answered} 个问题")
    if total_chars < ctx.min_report_chars:
        reasons.append(f"有效回答只有 {total_chars} 个字")
    return reasons


def _user_turns(ctx: SessionInput) -> list[dict]:
    return [turn for turn in (ctx.turns or []) if str(turn.get("role") or "") == "user"]


def _total_chars(ctx: SessionInput) -> int:
    turns = _user_turns(ctx)
    if turns:
        return sum(len(str(turn.get("text") or "")) for turn in turns)
    return sum(len(normalize_text(answer.answer)) for answer in ctx.answers)


def _answered_questions(ctx: SessionInput) -> int:
    entries = group_entries(list(ctx.answers))
    answered: set[int] = set()
    for entry in entries:
        if not any(normalize_text(attempt.answer) for attempt in entry.attempts):
            continue
        answered.add(entry.meta.parent_index if entry.meta.layer > 0 else entry.index)
    return len(answered)


def _answers_count(ctx: SessionInput) -> int:
    turns = _user_turns(ctx)
    if turns:
        return len(turns)
    return len([answer for answer in ctx.answers if normalize_text(answer.answer)])


def _questions_asked(ctx: SessionInput) -> int:
    if ctx.qa_rows:
        return len(ctx.qa_rows)
    return len([answer for answer in ctx.answers if int(answer.layer or 0) <= 0])


def _filler_block(ctx: SessionInput) -> tuple[int, float, dict[str, int]]:
    detail = {str(key): int(value) for key, value in (ctx.filler_detail or {}).items() if int(value or 0)}
    total = sum(detail.values())
    chars = _total_chars(ctx)
    rate = round(total / chars * 100, 2) if chars else 0.0
    return total, rate, detail


def _legacy_dimensions(blocks: list[dict], expression: dict | None) -> list[dict]:
    """The v1 ``dimensions`` projection the current UI and suites still read."""
    dims = [
        {"name": block["name"], "score": block["score"], "comment": block["one_liner"], "key": block["key"]}
        for block in blocks
    ]
    if expression:
        dims.append(
            {
                "name": "表达",
                "score": expression["score"],
                "comment": (
                    f"仅供参考，不计分：语速 {expression['speed_cpm']} 字/分；"
                    f"长停顿 {expression['long_pause_per_min']} 次/分。"
                ),
                "reference_only": True,
            }
        )
    return dims


def _qa_rows(ctx: SessionInput, entries: list[_Entry], views: dict[int, dict]) -> list[dict]:
    layer0 = [entry for entry in entries if int(entry.meta.layer or 0) <= 0]
    rows: list[dict] = []
    if ctx.qa_rows:
        for pos, row in enumerate(ctx.qa_rows):
            merged = dict(row)
            entry = layer0[pos] if pos < len(layer0) else None
            if entry is not None:
                view = views.get(entry.index) or {}
                merged.setdefault("question", entry.meta.question)
                merged.setdefault("relevance", (view.get("evaluation") or {}).get("relevance", {}).get("value"))
                merged.setdefault(
                    "relevance_label", (view.get("evaluation") or {}).get("relevance", {}).get("label")
                )
                merged.setdefault("score", view.get("score"))
                merged.setdefault("advice", view.get("advice"))
                merged.setdefault("duration_s", round(entry.meta.duration_s, 1))
                merged.setdefault("anchor", (view.get("anchor") or {}).get("text"))
            rows.append(merged)
        return rows
    for entry in layer0:
        view = views.get(entry.index) or {}
        rows.append(
            {
                "question": entry.meta.question,
                "answer": entry.attempts[entry.primary].answer,
                "duration_ms": int(round(entry.meta.duration_s * 1000)),
                "duration_s": round(entry.meta.duration_s, 1),
                "attempt": entry.attempts[entry.primary].attempt,
                "relevance": (view.get("evaluation") or {}).get("relevance", {}).get("value"),
                "relevance_label": (view.get("evaluation") or {}).get("relevance", {}).get("label"),
                "timed_out": entry.meta.timed_out,
                "score": view.get("score"),
                "advice": view.get("advice"),
                "anchor": (view.get("anchor") or {}).get("text"),
            }
        )
    return rows


def _advice_for(problems: list[str]) -> str:
    if not problems:
        return "这题回答得不错，下一场保持同样的结构。"
    mapping = {
        "答的不是题目问的那件事": "先复述题目问的那件事，再展开。",
        "只答了一部分": "把题目拆成两部分，各用一句话回答。",
        "漏了题目里的线索": "题目里给的数字要用上。",
        "第一句在铺垫": "第一句先给结论，再展开。",
        "开口超过 5 秒": "听完先接一句判断，不要沉默找词。",
        "超过建议时长": "说到 75 秒就自己收住。",
        "超时": "到 90 秒会强制收尾，提前给结论。",
        "收尾重复": "结尾换一句判断，不要重复前面。",
        "收尾拖尾": "结尾收在一句判断上，别拖「然后」。",
        "追问没有加新东西": "追问要补一个新事实或新数字。",
        "结论出现得太晚": "前两句先说结论。",
        "默认了错误前提": "被质疑时先纠正前提。",
        "被打断后没拉回结论": "被打断后先用一句话收住结论。",
        "信息密度偏低": "每题至少给一个可自证的数字。",
    }
    for problem in problems:
        if problem in mapping:
            return mapping[problem]
    if problems[0].startswith("出现「"):
        return "去掉「我只是」这类自贬开头。"
    return "下一场先说结论，再补一个数字。"


def _attempt_view(entry: _Entry, pos: int) -> dict:
    item = entry.attempts[pos]
    return {
        "attempt": int(item.attempt),
        "kind": "first" if int(item.attempt) <= 1 else "retry",
        "answer": item.answer,
        "duration_s": round(item.duration_s, 1),
        "timed_out": bool(item.timed_out),
        "interrupted": bool(item.interrupted),
        "score": entry.scores[pos] if pos < len(entry.scores) else None,
        "problems": entry.problems[pos] if pos < len(entry.problems) else [],
        "evaluation": entry.evaluations[pos] if pos < len(entry.evaluations) else None,
        "anchor": entry.anchors[pos] if pos < len(entry.anchors) else None,
    }


def _entry_view(entry: _Entry) -> dict:
    primary = entry.primary
    item = entry.attempts[primary]
    has_answer = any(normalize_text(attempt.answer) for attempt in entry.attempts)
    attempts = [_attempt_view(entry, pos) for pos in range(len(entry.attempts))] if has_answer else []
    for pos, attempt in enumerate(attempts):
        if pos > 0:
            base = attempts[0].get("score")
            attempt["delta"] = (attempt.get("score") - base) if attempt.get("score") is not None and base is not None else None
    score = entry.scores[primary] if primary < len(entry.scores) else None
    evaluation = entry.evaluations[primary] if primary < len(entry.evaluations) else None
    anchor = entry.anchors[primary] if primary < len(entry.anchors) else None
    problems = entry.problems[primary] if primary < len(entry.problems) else []
    return {
        "index": entry.index,
        "parent_index": item.parent_index,
        "layer": int(item.layer or 0),
        "attempt": int(item.attempt),
        "attempts_count": len(attempts),
        "primary_attempt": int(item.attempt),
        "question": item.question,
        "answer": item.answer,
        "asked_text": item.question,
        "question_type": item.question_type,
        "question_difficulty": int(item.question_difficulty or 2),
        "ask_points": list(item.ask_points),
        "clues": list(item.clues),
        "time_budget_s": int(item.time_budget_s or TIME_BUDGET_S),
        "duration_s": round(item.duration_s, 1),
        "timed_out": bool(item.timed_out),
        "interrupted": bool(item.interrupted),
        "insufficient": score is None,
        "score": score,
        "problems": problems,
        "evaluation": evaluation,
        "anchor": anchor,
        "attempts": attempts,
        "advice": _advice_for(problems),
    }


def _banned_block(entries: list[_Entry]) -> dict:
    aggregated: dict[str, dict] = {}
    for entry in entries:
        evaluation = _entry_evaluation(entry)
        for hit in (evaluation.get("banned_phrases") or {}).get("hits") or []:
            row = aggregated.setdefault(hit["phrase"], {"phrase": hit["phrase"], "count": 0, "questions": []})
            row["count"] += int(hit.get("count", 1))
            question = int(hit.get("question") or entry.index)
            if question not in row["questions"]:
                row["questions"].append(question)
    return {"total": sum(row["count"] for row in aggregated.values()), "hits": list(aggregated.values())}


def _timeup_block(entries: list[_Entry], end_reason: str) -> dict:
    timed = [entry.index for entry in entries if entry.attempts[entry.primary].timed_out]
    note = None
    if timed:
        note = f"第 {'、'.join(str(index) for index in timed)} 题到 90 秒被要求收尾"
    return {
        "session_end": str(end_reason or "") == "timeup",
        "count": len(timed),
        "questions": timed,
        "penalty": TIMEUP_PENALTY * len(timed),
        "note": note,
    }


def _closing_block(entries: list[_Entry], views: dict[int, dict]) -> dict:
    closing_entries = [entry for entry in entries if entry.meta.question_type == "closing"]
    if not closing_entries:
        return {
            "asked": False,
            "question": None,
            "answer": None,
            "quality": "not_applicable",
            "score": None,
            "anchor": None,
        }
    entry = closing_entries[-1]
    view = views.get(entry.index) or {}
    evaluation = view.get("evaluation") or {}
    closing = evaluation.get("closing") or {}
    if closing.get("verdict") == "not_applicable":
        quality = "not_applicable"
    elif closing.get("verdict") == "ok" and closing.get("ending") in ("judgment", "summary"):
        quality = "good"
    elif closing.get("verdict") == "ok":
        quality = "ok"
    else:
        quality = "weak"
    return {
        "asked": True,
        "question": entry.meta.question,
        "answer": entry.attempts[entry.primary].answer,
        "quality": quality,
        "score": view.get("score"),
        "anchor": view.get("anchor"),
    }


_FOCUS_RULES: tuple[tuple[str, dict[str, str]], ...] = (
    ("relevance", {"title": "先回答问题，再展开", "drill": "练 3 题：每题第一句必须是「我认为……因为……」，说完再看计时器。"}),
    ("first_sentence", {"title": "第一句话就给答案", "drill": "练 3 题：听到问题先接一句判断，再补理由。"}),
    ("duration", {"title": "把答案压在 90 秒内", "drill": "用手机计时练 3 题，到 75 秒必须开始收尾。"}),
    ("timeup", {"title": "超时前自己收住", "drill": "练 3 题：先给结论，再给两个证据，最后一句收住。"}),
    ("structure", {"title": "先给结论，再说过程", "drill": "练 3 题：第一句是结论，第二句是依据，第三句是结果。"}),
    ("information_density", {"title": "每题给一个可自证的数字", "drill": "练 3 题：每个回答至少带一个数字、比例或时间。"}),
    ("closing", {"title": "收在一句判断上", "drill": "练 3 题：最后一句必须是判断，不许用「然后」结尾。"}),
    ("follow_up", {"title": "追问要补新信息", "drill": "练 3 题：被追问时先补一个新事实，再解释。"}),
    ("clue_usage", {"title": "用上题目里的线索", "drill": "练 3 题：先把题目里的数字复述一遍，再回答。"}),
    ("fact_consistency", {"title": "先把事实统一", "drill": "写下工作年限、团队规模、薪资三个数字，之后每场都用同一套。"}),
    ("banned_phrases", {"title": "去掉自贬开头", "drill": "练 3 题：把「我只是」换成「我负责」。"}),
    ("correction", {"title": "被质疑时先纠正前提", "drill": "练 3 题：先指出前提哪里不对，再给事实。"}),
    ("pressure_recovery", {"title": "被打断后先收住", "drill": "练 3 题：被打断后先用一句话给结论。"}),
)


def _rule_next_focus(entries: list[_Entry], blocks: list[dict]) -> dict | None:
    worst_dim: tuple[str, int] | None = None
    for block in blocks:
        for dim in block["dims"]:
            if worst_dim is None or dim["score"] < worst_dim[1]:
                worst_dim = (dim["key"], dim["score"])
    if worst_dim is None:
        return None
    key, score = worst_dim
    evidence = []
    for entry in entries:
        evaluation = _entry_evaluation(entry)
        if key == "relevance" and (evaluation.get("relevance") or {}).get("value") in ("partial", "off_topic", "missed_clue"):
            evidence.append(f"Q{entry.index}")
        elif key == "first_sentence" and (evaluation.get("first_sentence") or {}).get("verdict") in ("hedged", "no"):
            evidence.append(f"Q{entry.index}")
        elif key == "timeup" and (evaluation.get("duration") or {}).get("timed_out"):
            evidence.append(f"Q{entry.index}")
        elif key == "duration" and (evaluation.get("duration") or {}).get("over_budget"):
            evidence.append(f"Q{entry.index}")
        elif key == "closing" and (evaluation.get("closing") or {}).get("verdict") == "needs_work":
            evidence.append(f"Q{entry.index}")
        elif key == "follow_up" and (evaluation.get("follow_up") or {}).get("verdict") == "repeats":
            evidence.append(f"Q{entry.index}")
        elif key == "clue_usage" and (evaluation.get("clue_usage") or {}).get("used", 0) < (evaluation.get("clue_usage") or {}).get("total", 0):
            evidence.append(f"Q{entry.index}")
        elif key == "banned_phrases" and (evaluation.get("banned_phrases") or {}).get("count"):
            evidence.append(f"Q{entry.index}")
    template = next((rule for rule_key, rule in _FOCUS_RULES if rule_key == key), _FOCUS_RULES[0][1])
    name = DIM_NAMES.get(key, "切题")
    return {
        "title": template["title"],
        "why": f"这一项是当前最弱的「{name}」（{score} 分）。",
        "drill": template["drill"],
        "evidence": evidence[:3],
    }


def _rule_summary(entries: list[_Entry], blocks: list[dict], fact: dict) -> str:
    questions = len([entry for entry in entries if entry.meta.layer <= 0])
    pieces = [f"这场 {questions} 题，整体 {len(blocks)} 个板块已评。"]
    if blocks:
        weakest = min(blocks, key=lambda block: block["score"])
        pieces.append(f"最弱的是「{weakest['name']}」：{weakest['one_liner']}")
    if fact.get("contradictions"):
        rows = fact["contradictions"][:2]
        pieces.append(
            "；".join(
                f"第 {row['first']['question']} 题说 {row['first']['text']}、第 {row['later']['question']} 题说 {row['later']['text']}"
                for row in rows
            )
            + "，需要自己先统一。"
        )
    return "".join(pieces)


def _baseline_block(ctx: SessionInput, prior_scores: list[int] | None, score: int | None, insufficient: bool) -> dict:
    info = difficulty_from_target(ctx.target)
    personal = personal_baseline(prior_scores)
    if insufficient:
        return {
            "difficulty": None,
            "difficulty_scale": DIFFICULTY_SCALE,
            "difficulty_source": "unknown",
            "difficulty_note": "本场样本不足，不估算难度",
            "target": info.get("target"),
            "training_line": TRAINING_LINE_DEFAULT,
            "training_line_source": "default",
            "personal": {**personal, "note": "本场未建立基线"},
            "delta_vs_personal": None,
            "delta_vs_training_line": None,
        }
    line = info["line"]
    return {
        "difficulty": info["difficulty"],
        "difficulty_scale": DIFFICULTY_SCALE,
        "difficulty_source": info["source"],
        "difficulty_note": info["note"],
        "target": info.get("target"),
        "training_line": line,
        "training_line_source": info.get("line_source", "computed"),
        "personal": personal,
        "delta_vs_personal": (score - personal["median"]) if score is not None and personal["median"] is not None else None,
        "delta_vs_training_line": (score - line) if score is not None else None,
    }


def _expression_for(entries: list[_Entry]) -> dict | None:
    return expression_reference([entry.attempts[entry.primary] for entry in entries])


def _build_insufficient_report(ctx: SessionInput, entries: list[_Entry], reasons: list[str], meta: dict) -> dict:
    per_question: list[dict] = []
    for entry in entries:
        item = entry.attempts[entry.primary]
        per_question.append(
            {
                "index": entry.index,
                "parent_index": item.parent_index,
                "layer": int(item.layer or 0),
                "attempt": 1,
                "attempts_count": 0,
                "primary_attempt": 1,
                "question": item.question,
                "asked_text": item.question,
                "question_type": item.question_type,
                "question_difficulty": int(item.question_difficulty or 2),
                "ask_points": list(item.ask_points),
                "clues": list(item.clues),
                "time_budget_s": int(item.time_budget_s or TIME_BUDGET_S),
                "duration_s": round(item.duration_s, 1),
                "answer": item.answer,
                "timed_out": bool(item.timed_out),
                "interrupted": bool(item.interrupted),
                "insufficient": True,
                "score": None,
                "problems": ["未回答"],
                "evaluation": None,
                "anchor": empty_anchor(item),
                "attempts": [],
            }
        )
    fact = evaluate_fact_consistency([])
    filler_total, filler_rate, filler_detail = _filler_block(ctx)
    report = {
        "schema_version": SCHEMA_VERSION,
        "scoring_version": SCORING_VERSION,
        "generated_at": round(time.time(), 3),
        "insufficient": True,
        "reason": "；".join(reasons) or "有效信息不足",
        "insufficient_detail": {
            "reasons": reasons,
            "duration_s": round(ctx.duration_s, 1),
            "answers": _answered_questions(ctx),
            "total_chars": _total_chars(ctx),
        },
        "score": None,
        "score_band": None,
        "duration_sec": round(ctx.duration_s, 1),
        "end_reason": ctx.end_reason,
        "closing_reason": ctx.closing_reason,
        "questions_asked": _questions_asked(ctx),
        "answers": _answers_count(ctx),
        "total_chars": _total_chars(ctx),
        "filler_total": filler_total,
        "filler_rate": filler_rate,
        "filler_detail": filler_detail,
        "baseline": _baseline_block(ctx, None, None, True),
        "blocks": [],
        "fact_consistency": fact,
        "banned_phrases": {"total": 0, "hits": []},
        "timeup": {"session_end": str(ctx.end_reason) == "timeup", "count": 0, "questions": [], "penalty": 0, "note": None},
        "closing_question": {
            "asked": False,
            "question": None,
            "answer": None,
            "quality": "not_applicable",
            "score": None,
            "anchor": None,
        },
        "expression": None,
        "information_density": {"session": None},
        "per_question": per_question,
        "dimensions": [],
        "qa": _qa_rows(ctx, entries, {}),
        "events": list(ctx.events or []),
        "transcript": [{"role": turn.get("role"), "text": turn.get("text")} for turn in (ctx.turns or [])],
        "summary": INSUFFICIENT_SUMMARY,
        "next_focus": None,
        "warnings": [{"code": "insufficient_signal", "severity": "info", "message": INSUFFICIENT_SUMMARY}],
        "source": "none",
        "source_detail": {
            "per_question": "none",
            "session_pass": "none",
            "fallback_fields": list(meta.get("fallback_fields") or []),
            "llm_calls": int(meta.get("llm_calls", 0)),
            "llm_failures": int(meta.get("llm_failures", 0)),
        },
        "unscored_note": EXPRESSION_UNSCORED_NOTE,
        "disclaimer": DISCLAIMER,
    }
    report.update(ctx.extra_report or {})
    return report


def _build_report(
    ctx: SessionInput,
    *,
    llm_answers: dict[int, dict] | None = None,
    session_payload: dict | None = None,
    meta: dict | None = None,
    prior_scores: list[int] | None = None,
) -> dict:
    meta = dict(meta or {})
    entries = group_entries(list(ctx.answers))
    reasons = _insufficient_reasons(ctx)
    if reasons:
        return _build_insufficient_report(ctx, entries, reasons, meta)

    fact = evaluate_fact_consistency([entry.attempts[entry.primary] for entry in entries])
    if session_payload and session_payload.get("contradictions"):
        fact = _merge_fact(fact, session_payload["contradictions"])
    fact_score = fact_consistency_score(fact)

    llm_answers = llm_answers or {}
    views: dict[int, dict] = {}
    # Rule evaluation for every attempt; the LLM may override the primary one.
    for entry in entries:
        if not any(normalize_text(attempt.answer) for attempt in entry.attempts):
            # R09: an unanswered question is still reported with an anchor, but
            # it carries no score and does not enter any block (plan §5).
            entry.evaluations = [None for _ in entry.attempts]
            entry.anchors = [empty_anchor(attempt) for attempt in entry.attempts]
            entry.problems = [["未回答"] for _ in entry.attempts]
            entry.scores = [None for _ in entry.attempts]
            entry.dims = {}
            views[entry.index] = {
                "score": None,
                "evaluation": None,
                "anchor": entry.anchors[0],
                "advice": "这题没有作答记录。",
            }
            continue
        entry.evaluations = []
        entry.anchors = []
        entry.problems = []
        for pos, attempt in enumerate(entry.attempts):
            evaluation = _rule_evaluation(attempt)
            payload = llm_answers.get(entry.index) if pos == entry.primary else None
            if payload:
                evaluation = merge_evaluation(evaluation, payload)
                if payload.get("anchor"):
                    evaluation["_anchor"] = payload["anchor"]
            entry.evaluations.append(evaluation)
            problems = build_problems(attempt, evaluation, {})
            entry.problems.append(problems)
            anchor_payload = evaluation.pop("_anchor", None)
            if anchor_payload:
                base_anchor = build_anchor(attempt, evaluation, problems)
                anchor = dict(anchor_payload)
                anchor["must_cover"] = anchor.get("must_cover") or base_anchor["must_cover"]
                anchor["avoid"] = anchor.get("avoid") or base_anchor["avoid"]
                anchor["source"] = "llm"
            else:
                anchor = build_anchor(attempt, evaluation, problems)
            entry.anchors.append(anchor)
        entry.dims = _dim_scores(entry.attempts[entry.primary], entry.evaluations[entry.primary], fact_score)
        entry.scores = [
            entry_score(entry.attempts[pos], _dim_scores(entry.attempts[pos], entry.evaluations[pos], fact_score))
            for pos in range(len(entry.attempts))
        ]
        views[entry.index] = {
            "score": entry.scores[entry.primary],
            "evaluation": entry.evaluations[entry.primary],
            "anchor": entry.anchors[entry.primary],
            "advice": _advice_for(entry.problems[entry.primary]),
        }

    # Content gate: an answer that is off-topic must not collect points for
    # duration, structure, filler or any other surface signal. This prevents
    # long rambling / ASR garbage from producing a 50+ score.
    answered_entries = [
        entry for entry in entries
        if any(normalize_text(attempt.answer) for attempt in entry.attempts)
    ]
    off_topic_entries = []
    for entry in answered_entries:
        relevance = _entry_evaluation(entry).get("relevance") or {}
        # Only an LLM-confirmed off-topic answer is strong enough to hard-gate:
        # the rule fallback is intentionally conservative and used when no LLM
        # is available. This avoids punishing terse but valid answers.
        if relevance.get("value") == "off_topic" and relevance.get("source") == "llm":
            off_topic_entries.append(entry)
    if answered_entries and len(off_topic_entries) == len(answered_entries):
        return _build_insufficient_report(
            ctx,
            entries,
            ["所有回答都偏题或无法识别"],
            meta,
        )
    if off_topic_entries:
        all_dims = {dim for weights in DIM_WEIGHTS.values() for dim in weights}
        for entry in off_topic_entries:
            entry.dims = {dim: 0 for dim in all_dims}
            entry.scores = [0 for _ in entry.attempts]
            if entry.index in views:
                views[entry.index]["score"] = 0

    blocks = aggregate_blocks(entries, fact_score, timeup_count=len([entry for entry in entries if entry.attempts[entry.primary].timed_out]))
    score = overall_score(blocks)
    if score is not None and off_topic_entries and answered_entries:
        valid_ratio = (len(answered_entries) - len(off_topic_entries)) / len(answered_entries)
        score = min(score, round(100 * valid_ratio))
    band = score_band(score)
    baseline = _baseline_block(ctx, prior_scores, score, False)
    expression = _expression_for(entries)
    banned = _banned_block(entries)
    timeup = _timeup_block(entries, ctx.end_reason)
    closing = _closing_block(entries, views)
    density = session_information_density([entry.attempts[entry.primary] for entry in entries])
    summary = (session_payload or {}).get("summary") or _rule_summary(entries, blocks, fact)
    next_focus = (session_payload or {}).get("next_focus") or _rule_next_focus(entries, blocks)
    warnings = fact_warnings(fact)

    per_question = [_entry_view(entry) for entry in entries]
    filler_total, filler_rate, filler_detail = _filler_block(ctx)
    report = {
        "schema_version": SCHEMA_VERSION,
        "scoring_version": SCORING_VERSION,
        "generated_at": round(time.time(), 3),
        "insufficient": False,
        "reason": None,
        "source": "rules",
        "source_detail": {
            "per_question": meta.get("per_question", "rules"),
            "session_pass": meta.get("session_pass", "rules"),
            "fallback_fields": list(meta.get("fallback_fields") or []),
            "llm_calls": int(meta.get("llm_calls", 0)),
            "llm_failures": int(meta.get("llm_failures", 0)),
        },
        "score": score,
        "score_band": band,
        "duration_sec": round(ctx.duration_s, 1),
        "end_reason": ctx.end_reason,
        "closing_reason": ctx.closing_reason,
        "questions_asked": _questions_asked(ctx),
        "answers": _answers_count(ctx),
        "total_chars": _total_chars(ctx),
        "filler_total": filler_total,
        "filler_rate": filler_rate,
        "filler_detail": filler_detail,
        "baseline": baseline,
        "blocks": blocks,
        "fact_consistency": fact,
        "banned_phrases": banned,
        "timeup": timeup,
        "closing_question": closing,
        "expression": expression,
        "information_density": {"session": density},
        "per_question": per_question,
        "dimensions": _legacy_dimensions(blocks, expression),
        "qa": _qa_rows(ctx, entries, views),
        "events": list(ctx.events or []),
        "transcript": [{"role": turn.get("role"), "text": turn.get("text")} for turn in (ctx.turns or [])],
        "summary": summary,
        "next_focus": next_focus,
        "warnings": warnings,
        "unscored_note": None if expression else EXPRESSION_UNSCORED_NOTE,
        "disclaimer": DISCLAIMER,
    }
    contributed = bool(llm_answers) or bool(meta.get("session_contributed"))
    if contributed:
        report["source"] = "llm"
    report.update(ctx.extra_report or {})
    return report


def _merge_fact(fact: dict, contradictions: list[dict]) -> dict:
    rows = list(fact.get("contradictions") or [])
    seen = {(row.get("topic"), row["first"]["question"], row["later"]["question"]) for row in rows}
    for row in contradictions:
        key = (row.get("topic"), row["first"]["question"], row["later"]["question"])
        if key in seen:
            continue
        rows.append(row)
        seen.add(key)
    if not rows:
        return fact
    status = "major" if any(row.get("severity") == "major" for row in rows) else "minor"
    source = "llm" if any(row.get("source") == "llm" for row in rows) else "rules"
    return {"status": status, "contradictions": rows, "source": source}


# ---------------------------------------------------------------------------
# Public evaluation entry points
# ---------------------------------------------------------------------------
async def evaluate_session(
    ctx: SessionInput,
    llm: Any = None,
    *,
    prior_scores: list[int] | None = None,
    timeout_s: float = LLM_TOTAL_BUDGET_S,
    rules_only: bool = False,
) -> dict:
    """Produce a schema-v2 report.  Never raises (plan §8)."""
    try:
        return await _evaluate_session(ctx, llm, prior_scores=prior_scores, timeout_s=timeout_s, rules_only=rules_only)
    except Exception as exc:  # noqa: BLE001 - a broken report must never break the WS reply
        logger.warning("scoring: evaluate_session fell back to rules (%s)", type(exc).__name__)
        try:
            return evaluate_session_rules(ctx, prior_scores)
        except Exception:  # noqa: BLE001
            return _minimal_report(ctx)


def evaluate_session_rules(ctx: SessionInput, prior_scores: list[int] | None = None) -> dict:
    """Deterministic report with no model involved (offline / test mode)."""
    entries = group_entries(list(ctx.answers))
    meta = {
        "per_question": "rules" if entries else "none",
        "session_pass": "rules" if entries else "none",
    }
    return _build_report(ctx, meta=meta, prior_scores=prior_scores)


async def _evaluate_session(
    ctx: SessionInput,
    llm: Any,
    *,
    prior_scores: list[int] | None,
    timeout_s: float,
    rules_only: bool,
) -> dict:
    entries = group_entries(list(ctx.answers))
    meta: dict = {
        "per_question": "none",
        "session_pass": "none",
        "fallback_fields": [],
        "llm_calls": 0,
        "llm_failures": 0,
        "session_contributed": False,
    }
    llm_answers: dict[int, dict] = {}
    session_payload: dict = {}
    enabled = bool(llm is not None and getattr(llm, "enabled", False))
    if not entries:
        return _build_report(ctx, meta=meta, prior_scores=prior_scores)

    if enabled and not rules_only:
        started = time.monotonic()
        targets: list[AnswerInput] = []
        for entry in entries:
            item = entry.attempts[entry.primary]
            if len(normalize_text(item.answer)) < LLM_TRIVIAL_CHARS:
                meta["fallback_fields"].append(f"Q{entry.index}:short")
                continue
            if len(targets) >= LLM_MAX_ANSWERS:
                meta["fallback_fields"].append(f"Q{entry.index}:capped")
                continue
            targets.append(item)
        call_timeout = max(0.05, min(LLM_CALL_TIMEOUT_S, timeout_s))
        results = await _gather_answer_calls(targets, llm, call_timeout, timeout_s)
        meta["llm_calls"] = len(targets)
        used = 0
        for item, result in zip(targets, results):
            if not isinstance(result, dict):
                meta["llm_failures"] += 1
                meta["fallback_fields"].append(f"Q{item.index}:rules")
                continue
            payload = validate_answer_payload(result)
            if not payload:
                logger.warning("scoring: empty validated payload for Q%s", item.index)
                meta["llm_failures"] += 1
                meta["fallback_fields"].append(f"Q{item.index}:rules")
                continue
            llm_answers[item.index] = payload
            used += 1
        if targets:
            if used == len(targets):
                meta["per_question"] = "llm"
            elif used:
                meta["per_question"] = "mixed"
            else:
                meta["per_question"] = "rules"
            if used:
                meta["session_contributed"] = True
        remaining = timeout_s - (time.monotonic() - started)
        if remaining > 0.5:
            meta["llm_calls"] += 1
            try:
                payload = await asyncio.wait_for(
                    llm.chat_json(
                        SESSION_SYSTEM,
                        _session_user_prompt(entries, _preview_blocks(entries, llm_answers), evaluate_fact_consistency(
                            [entry.attempts[entry.primary] for entry in entries]
                        )),
                        temperature=0.2,
                        max_tokens=LLM_MAX_TOKENS,
                    ),
                    timeout=min(LLM_CALL_TIMEOUT_S, remaining),
                )
                session_payload = validate_session_payload(payload)
                if session_payload:
                    meta["session_pass"] = "llm"
                    meta["session_contributed"] = True
                else:
                    logger.warning("scoring: session_pass returned empty validated payload")
                    meta["session_pass"] = "rules"
                    meta["llm_failures"] += 1
                    meta["fallback_fields"].append("session:rules")
            except Exception as exc:  # noqa: BLE001
                logger.warning("scoring: session_pass failed: %s", type(exc).__name__)
                meta["session_pass"] = "rules"
                meta["llm_failures"] += 1
                meta["fallback_fields"].append("session:rules")
        else:
            logger.warning("scoring: session_pass skipped (remaining=%.2fs)", remaining)
            meta["session_pass"] = "rules"
            meta["fallback_fields"].append("session:budget")
    else:
        meta["per_question"] = "rules"
        meta["session_pass"] = "rules"

    report = _build_report(
        ctx,
        llm_answers=llm_answers,
        session_payload=session_payload,
        meta=meta,
        prior_scores=prior_scores,
    )
    logger.info(
        "scoring: session=%s source=%s per_q=%s session_pass=%s calls=%s failures=%s fallback=%s",
        ctx.session_id,
        report.get("source"),
        meta.get("per_question"),
        meta.get("session_pass"),
        meta.get("llm_calls"),
        meta.get("llm_failures"),
        meta.get("fallback_fields"),
    )
    return report


def _preview_blocks(entries: list[_Entry], llm_answers: dict[int, dict]) -> list[dict]:
    """Cheap block preview for the session prompt (rules + already-merged LLM)."""
    fact_score = None
    preview: list[dict] = []
    dims_by_block: dict[str, list[dict]] = {}
    for entry in entries:
        item = entry.attempts[entry.primary]
        evaluation = _rule_evaluation(item)
        payload = llm_answers.get(entry.index)
        if payload:
            evaluation = merge_evaluation(evaluation, payload)
        dims = _dim_scores(item, evaluation, fact_score)
        for block, weights in DIM_WEIGHTS.items():
            for dim, base in weights.items():
                value = dims.get(dim)
                if value is None:
                    continue
                row = next((r for r in dims_by_block.setdefault(block, []) if r["key"] == dim), None)
                if row is None:
                    dims_by_block[block].append({"key": dim, "weight": base, "values": [value]})
                else:
                    row["values"].append(value)
    for block, rows in dims_by_block.items():
        total = sum(row["weight"] for row in rows)
        score = clamp_score(
            sum(statistics.fmean(row["values"]) * row["weight"] for row in rows) / total if total else 0
        )
        preview.append({"key": block, "name": BLOCK_NAMES[block], "score": score})
    return preview


async def _gather_answer_calls(
    items: list[AnswerInput], llm: Any, call_timeout: float, total_timeout: float
) -> list[Any]:
    tasks = [asyncio.create_task(_call_answer(item, llm, call_timeout, total_timeout)) for item in items]
    if not tasks:
        return []
    done, pending = await asyncio.wait(tasks, timeout=total_timeout)
    for task in pending:
        task.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    results: list[Any] = []
    for task in tasks:
        if task in done and not task.cancelled():
            try:
                results.append(task.result())
            except Exception:  # noqa: BLE001
                results.append(None)
        else:
            results.append(None)
    return results


async def _call_answer(item: AnswerInput, llm: Any, timeout_s: float, total_timeout: float | None = None) -> Any:
    last: Any = None
    deadline = time.monotonic() + (total_timeout if total_timeout is not None else timeout_s * 3)
    for attempt in range(3):
        rem = deadline - time.monotonic()
        if rem <= 0.05:
            break
        try:
            last = await asyncio.wait_for(
                llm.chat_json(ANSWER_SYSTEM, _answer_user_prompt(item), temperature=0.2, max_tokens=LLM_MAX_TOKENS),
                timeout=min(timeout_s, rem),
            )
            if last:
                return last
        except Exception as exc:  # noqa: BLE001
            logger.warning("scoring: answer Q%s attempt %s failed: %s", item.index, attempt + 1, type(exc).__name__)
        if attempt + 1 < 3:
            delay = min(3.0, 1.0 * (attempt + 1), max(0.0, deadline - time.monotonic() - 0.05))
            if delay > 0:
                await asyncio.sleep(delay)
    return last


def _minimal_report(ctx: SessionInput) -> dict:
    """Last-resort envelope so a report request can never fail hard."""
    return {
        "schema_version": SCHEMA_VERSION,
        "scoring_version": SCORING_VERSION,
        "generated_at": round(time.time(), 3),
        "insufficient": True,
        "reason": "报告生成异常，本次不评分",
        "score": None,
        "score_band": None,
        "duration_sec": round(_safe_float(ctx.duration_s), 1),
        "end_reason": ctx.end_reason,
        "closing_reason": ctx.closing_reason,
        "questions_asked": _questions_asked(ctx),
        "answers": _answers_count(ctx),
        "total_chars": _total_chars(ctx),
        "filler_total": 0,
        "filler_rate": 0.0,
        "filler_detail": {},
        "baseline": {
            "difficulty": None,
            "difficulty_scale": DIFFICULTY_SCALE,
            "difficulty_source": "unknown",
            "difficulty_note": "报告生成异常",
            "target": None,
            "training_line": TRAINING_LINE_DEFAULT,
            "training_line_source": "default",
            "personal": personal_baseline(None),
            "delta_vs_personal": None,
            "delta_vs_training_line": None,
        },
        "blocks": [],
        "fact_consistency": {"status": "unknown", "contradictions": [], "source": "rules"},
        "banned_phrases": {"total": 0, "hits": []},
        "timeup": {"session_end": False, "count": 0, "questions": [], "penalty": 0, "note": None},
        "closing_question": {
            "asked": False,
            "question": None,
            "answer": None,
            "quality": "not_applicable",
            "score": None,
            "anchor": None,
        },
        "expression": None,
        "information_density": {"session": None},
        "per_question": [],
        "dimensions": [],
        "qa": [],
        "events": list(ctx.events or []),
        "transcript": [{"role": turn.get("role"), "text": turn.get("text")} for turn in (ctx.turns or [])],
        "summary": INSUFFICIENT_SUMMARY,
        "next_focus": None,
        "warnings": [{"code": "report_failure", "severity": "major", "message": "报告生成异常，本次不评分。"}],
        "source": "none",
        "source_detail": {
            "per_question": "none",
            "session_pass": "none",
            "fallback_fields": [],
            "llm_calls": 0,
            "llm_failures": 0,
        },
        "unscored_note": EXPRESSION_UNSCORED_NOTE,
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# Read model for T05/T07: v1 and v2 rows, never raises
# ---------------------------------------------------------------------------
def _empty_view() -> dict:
    return {
        "schema_version": 1,
        "is_legacy": True,
        "score": None,
        "band": None,
        "blocks": [],
        "baseline": None,
        "per_question": [],
        "qa": [],
        "legacy_dimensions": [],
        "fact_consistency": {"status": "unknown", "contradictions": []},
        "warnings": [],
        "expression": None,
        "summary": "",
        "source": "none",
        "insufficient": True,
    }


def normalize_report(report: dict | None) -> dict:
    """Version-agnostic read model (D-24).  Idempotent; never raises."""
    if not isinstance(report, dict):
        return _empty_view()
    try:
        return _normalize_report(report)
    except Exception:  # noqa: BLE001
        return _empty_view()


def _normalize_report(report: dict) -> dict:
    schema = report.get("schema_version")
    try:
        schema_version = int(schema) if schema is not None else (2 if report.get("blocks") else 1)
    except (TypeError, ValueError):
        schema_version = 1
    is_legacy = schema_version < 2
    raw_score = report.get("score")
    score = int(raw_score) if isinstance(raw_score, (int, float)) and not isinstance(raw_score, bool) else None
    band = report.get("score_band") or report.get("band") or (score_band(score) if score is not None else None)
    blocks = []
    per_question = []
    baseline = None
    fact = report.get("fact_consistency")
    if not isinstance(fact, dict):
        fact = {"status": "unknown", "contradictions": []}
    if not is_legacy:
        for block in report.get("blocks") or []:
            if not isinstance(block, dict):
                continue
            blocks.append(
                {
                    "key": block.get("key"),
                    "name": block.get("name"),
                    "score": block.get("score"),
                    "weight": block.get("weight"),
                    "one_liner": block.get("one_liner", ""),
                }
            )
        for row in report.get("per_question") or []:
            if not isinstance(row, dict):
                continue
            evaluation = row.get("evaluation") if isinstance(row.get("evaluation"), dict) else {}
            relevance = evaluation.get("relevance") if isinstance(evaluation.get("relevance"), dict) else {}
            anchor = row.get("anchor") if isinstance(row.get("anchor"), dict) else None
            per_question.append(
                {
                    "index": row.get("index"),
                    "question": row.get("question") or row.get("asked_text"),
                    "score": row.get("score"),
                    "timed_out": bool(row.get("timed_out")),
                    "relevance": relevance.get("value") or row.get("relevance"),
                    "layer": row.get("layer", 0),
                    "parent_index": row.get("parent_index"),
                    "attempt": row.get("attempt", 1),
                    "anchor": anchor,
                }
            )
        if isinstance(report.get("baseline"), dict):
            raw = report["baseline"]
            baseline = {
                "difficulty": raw.get("difficulty"),
                "difficulty_source": raw.get("difficulty_source"),
                "training_line": raw.get("training_line"),
                "training_line_source": raw.get("training_line_source"),
                "target": raw.get("target"),
                "personal": raw.get("personal"),
                "delta_vs_personal": raw.get("delta_vs_personal"),
                "delta_vs_training_line": raw.get("delta_vs_training_line"),
            }
    legacy_dimensions = report.get("legacy_dimensions")
    if not isinstance(legacy_dimensions, list):
        legacy_dimensions = report.get("dimensions") if isinstance(report.get("dimensions"), list) else []
    expression = report.get("expression") if isinstance(report.get("expression"), dict) else None
    return {
        "schema_version": schema_version,
        "is_legacy": is_legacy,
        "score": score,
        "band": dict(band) if isinstance(band, dict) else None,
        "blocks": blocks,
        "baseline": baseline,
        "per_question": per_question,
        "qa": [row for row in (report.get("qa") or []) if isinstance(row, dict)],
        "legacy_dimensions": [row for row in legacy_dimensions if isinstance(row, dict)],
        "fact_consistency": {
            "status": fact.get("status", "unknown"),
            "contradictions": [row for row in (fact.get("contradictions") or []) if isinstance(row, dict)],
        },
        "warnings": [row for row in (report.get("warnings") or []) if isinstance(row, dict)],
        "expression": expression,
        "summary": str(report.get("summary") or ""),
        "source": str(report.get("source") or "none"),
        "insufficient": bool(report.get("insufficient")),
    }


def trend_point(report: dict | None, session: dict | None = None) -> dict | None:
    """One trend data point, or ``None`` when the row carries no score."""
    view = normalize_report(report)
    if view.get("insufficient") or view.get("score") is None:
        return None
    session = session or {}
    baseline = view.get("baseline") or {}
    return {
        "session_id": session.get("id"),
        "created_at": session.get("created_at"),
        "score": view["score"],
        "blocks": {block["key"]: block["score"] for block in view.get("blocks") or []},
        "difficulty": baseline.get("difficulty"),
        "training_line": baseline.get("training_line"),
        "schema_version": view.get("schema_version"),
        "is_legacy": bool(view.get("is_legacy")),
    }


def trend_series(rows: list[dict] | None, window: int = 20) -> dict:
    """Chronological trend for T05; legacy rows are labelled and excluded from
    the median math (D-24)."""
    points: list[dict] = []
    for row in reversed(list(rows or [])):
        if not isinstance(row, dict):
            continue
        point = trend_point(row.get("report"), row)
        if point is not None:
            points.append(point)
    points = points[-window:]
    v2_scores = [point["score"] for point in points if not point.get("is_legacy")]
    recent = v2_scores[-PERSONAL_WINDOW:]
    return {
        "window": window,
        "points": points,
        "median": int(statistics.median(v2_scores) + 0.5) if v2_scores else None,
        "recent_median": int(statistics.median(recent) + 0.5) if recent else None,
        "has_legacy": any(point.get("is_legacy") for point in points),
        "latest": points[-1] if points else None,
    }
