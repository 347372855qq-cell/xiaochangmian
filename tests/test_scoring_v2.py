"""T04 — scoring v2 contract tests.

Self-contained and offline: a temp ``MIRROR_DATA_DIR``, an in-file stub LLM and
no server, TTS, network or real API key.

Run from the project root:
    python tests/test_scoring_v2.py

Exit code 0 = every required contract passed.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Must be set before app.db/app.tts are imported: both resolve data paths at
# import time (same convention as tests/regression.py).
_DATA_DIR = Path(tempfile.mkdtemp(prefix="mirror-t04-"))
os.environ["MIRROR_DATA_DIR"] = str(_DATA_DIR)
os.environ.setdefault("MIRROR_TTS", "off")

from app import db, engine as eng_mod, scoring as s  # noqa: E402

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))


def section(name: str) -> None:
    print(f"\n== {name} ==")


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
def answer(**kwargs) -> s.AnswerInput:
    base = dict(
        index=1,
        question="讲一个你最有成就感的项目。",
        answer="",
        duration_s=40.0,
        question_type="project",
    )
    base.update(kwargs)
    return s.AnswerInput(**base)


def session(answers: list[s.AnswerInput], **kwargs) -> s.SessionInput:
    base = dict(
        session_id=1,
        role="产品经理",
        duration_s=420.0,
        end_reason="completed",
        answers=answers,
        turns=[
            {"role": "agent", "text": "问题"},
            *[{"role": "user", "text": item.answer} for item in answers],
        ],
        events=[],
        min_report_seconds=1.0,
        min_report_answers=1,
        min_report_chars=5,
    )
    base.update(kwargs)
    return s.SessionInput(**base)


def report_for(answers: list[s.AnswerInput], prior_scores: list[int] | None = None, **kwargs) -> dict:
    return s.evaluate_session_rules(session(answers, **kwargs), prior_scores)


GOOD_ANSWERS = [
    answer(
        index=1,
        question="先简单介绍一下你自己。",
        question_type="self_intro",
        ask_points=["会员增长", "转化率"],
        answer="我做过三年 SaaS 产品，主要负责会员增长，把转化率从 8% 提到 12%。",
        duration_s=40.0,
        metrics={"speech_ms": 35000, "latency_ms": 1800, "long_pause_count": 1, "f0_std_st": 2.4, "rms_cv": 0.35},
    ),
    answer(
        index=2,
        question="讲一个你最有成就感的项目。",
        ask_points=["会员增长", "转化率"],
        answer="我负责会员增长项目，推动定价和付费墙重做，结果转化率从 8% 提升到 12%。",
        duration_s=96.2,
        time_budget_s=75,
        metrics={"speech_ms": 90000, "latency_ms": 6200},
    ),
    answer(
        index=3,
        question="你和研发意见不一致的时候，一般怎么处理？",
        question_type="collaboration",
        ask_points=["双方立场", "你的动作"],
        answer="我先说双方立场：他要稳定，我要速度；我的动作是拉了两套成本，最后按期上线。",
        duration_s=70.0,
    ),
]


class StubLLM:
    """Duck-typed stand-in for app.llm.LLM.chat_json."""

    def __init__(
        self,
        answer_payload: dict | None = None,
        session_payload: dict | None = None,
        delay: float = 0.0,
        garbage: bool = False,
    ) -> None:
        self.enabled = True
        self.answer_payload = answer_payload
        self.session_payload = session_payload
        self.delay = delay
        self.garbage = garbage
        self.calls: list[str] = []

    async def chat_json(self, system: str, user: str, temperature: float = 0.4, max_tokens: int = 900):
        self.calls.append(system)
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.garbage:
            return {"unexpected": ["shape"]}
        if "复盘" in system:
            return self.session_payload or {}
        return self.answer_payload or {}


VALID_ANSWER_PAYLOAD = {
    "relevance": {
        "value": "on_topic",
        "what_asked": "题目要点",
        "what_answered": "正面回答了要点",
        "missing": [],
        "parts": [{"ask": "会员增长", "value": "on_topic"}],
        "evidence": "我负责会员增长",
    },
    "first_sentence": {"verdict": "direct", "text": "我负责会员增长。"},
    "clue_usage": {"used": 1},
    "correction": {"verdict": "not_applicable"},
    "closing": {"ending": "judgment"},
    "follow_up": {"verdict": "not_applicable"},
    "structure": {"conclusion_first": "yes"},
    "pressure_recovery": {"verdict": "not_applicable"},
    "information_density": {"score": 80},
    "anchor": {"text": "更好的回答：先说结论，再给一个数字。", "must_cover": ["结论"], "avoid": ["铺垫"]},
}

VALID_SESSION_PAYLOAD = {
    "contradictions": [],
    "summary": "LLM 总结：先回答问题再展开。",
    "next_focus": {"title": "先给结论", "why": "第一句在铺垫", "drill": "练 3 题", "evidence": ["Q1"]},
}


# ---------------------------------------------------------------------------
# Constants, bands, training line
# ---------------------------------------------------------------------------
def test_constants() -> None:
    section("schema: constants and contract")
    check("schema/version", s.SCHEMA_VERSION == 2 and s.SCORING_VERSION == "2.0", f"{s.SCHEMA_VERSION}/{s.SCORING_VERSION}")
    weights = dict(s.BLOCK_WEIGHTS)
    check(
        "blocks/weights-45-40-15",
        weights == {"got_it": 0.45, "said_it_clearly": 0.40, "held_up": 0.15},
        str(weights),
    )
    check("blocks/names", [s.BLOCK_NAMES[key] for key in ("got_it", "said_it_clearly", "held_up")] == ["答对没", "说清没", "说住没"])
    for block, dims in s.DIM_WEIGHTS.items():
        check(f"dims/sum/{block}", abs(sum(dims.values()) - 1.0) < 1e-9, str(round(sum(dims.values()), 6)))
    check("constants/banned", s.BANNED_PHRASES == ("我只是", "我没法", "我不记得", "我不是开发"), str(s.BANNED_PHRASES))
    check("constants/timeup", s.TIMEUP_PENALTY == 0 and s.TIME_CUTOFF_MS == 90_000)


def test_bands() -> None:
    section("baseline: bands and training line")
    expected = {
        0: "not_ready",
        54: "not_ready",
        55: "needs_practice",
        64: "needs_practice",
        65: "approaching",
        74: "approaching",
        75: "solid",
        84: "solid",
        85: "strong",
        100: "strong",
    }
    for score, key in expected.items():
        band = s.score_band(score)
        check(f"band/{score}", band is not None and band["key"] == key, str(band))
        if band is not None:
            check(f"band/{score}/in-range", band["lo"] <= score <= band["hi"], str(band))
    check("band/none", s.score_band(None) is None)
    lines = [s.training_line(value)["line"] for value in range(1, 6)]
    check("training/scale", lines == [62, 66, 70, 74, 78], str(lines))
    check("training/unknown", s.training_line(None) == {"line": 70, "source": "default"})


# ---------------------------------------------------------------------------
# Rule evaluators
# ---------------------------------------------------------------------------
def test_relevance() -> None:
    section("rules: relevance (both parts, severity precedence)")
    item = answer(ask_points=["会员增长", "转化率"], answer="我负责会员增长，把转化率从 8% 提到 12%。")
    ev = s.evaluate_relevance(item)
    check("relevance/on-topic", ev["value"] == "on_topic", ev["value"])
    check("relevance/parts", len(ev["parts"]) == 2 and all(part["value"] == "on_topic" for part in ev["parts"]), str(ev["parts"]))
    check("relevance/what-asked", "会员增长" in ev["what_asked"] and "转化率" in ev["what_asked"], ev["what_asked"])
    check("relevance/what-answered", bool(ev["what_answered"]), ev["what_answered"])

    ev = s.evaluate_relevance(answer(ask_points=["会员增长", "团队管理"], answer="我负责会员增长，把转化率从 8% 提到 12%。"))
    check("relevance/partial", ev["value"] == "partial", ev["value"])
    check("relevance/missing", ev["missing"] == ["团队管理"], str(ev["missing"]))

    ev = s.evaluate_relevance(
        answer(
            ask_points=["增长实验", "A/B 测试"],
            answer="我平时很注意团队氛围，经常组织团建，大家关系都很好。",
        )
    )
    check("relevance/off-topic", ev["value"] == "off_topic", ev["value"])

    ev = s.evaluate_relevance(
        answer(
            question="如果资源减半，你会先砍哪块？为什么？",
            ask_points=["先砍掉什么", "判断依据"],
            answer="我之前负责会员增长，把需求拆成两阶段，最后按期上线，转化率提升了。",
        )
    )
    check("relevance/off-topic-action-words", ev["value"] == "off_topic", ev["value"])

    ev = s.evaluate_relevance(
        answer(
            question="如果 48 小时内要上线，你先砍掉什么，保什么？",
            ask_points=["先砍掉什么", "保付费链路"],
            clues=["48 小时"],
            answer="我会先砍掉非核心需求，只保付费链路和退款流程。",
        )
    )
    check("relevance/missed-clue", ev["value"] == "missed_clue", ev["value"])

    ev = s.evaluate_relevance(
        answer(question_type="closing", question="你还有什么想问我的？", answer="我想问这个岗位最重要的目标是什么？")
    )
    check("relevance/closing-question", ev["value"] == "on_topic", ev["value"])
    ev = s.evaluate_relevance(answer(question_type="closing", question="你还有什么想问我的？", answer="没有了，谢谢。"))
    check("relevance/closing-none", ev["value"] == "partial", ev["value"])


def test_first_sentence() -> None:
    section("rules: first sentence (latency and directness are separate)")
    item = answer(answer="嗯，我先说一下我的经历吧。我做过三年产品。", metrics={"latency_ms": 1800})
    ev = s.evaluate_first_sentence(item)
    check("first/onset", ev["onset_ms"] == 1800 and ev["within_5s"] is True, str(ev))
    check("first/hedged", ev["verdict"] == "hedged", ev["verdict"])
    hedged_score = s._dim_scores(item, {"first_sentence": ev}, None)["first_sentence"]
    check("first/hedged-low", hedged_score < 70, str(hedged_score))

    item = answer(answer="我认为应该先做埋点，因为数据不准。", metrics={})
    ev = s.evaluate_first_sentence(item)
    check("first/unknown-onset", ev["onset_ms"] is None and ev["within_5s"] is None, str(ev))
    direct_score = s._dim_scores(item, {"first_sentence": ev}, None)["first_sentence"]
    check("first/unknown-no-penalty", direct_score == 88, str(direct_score))

    item = answer(answer="我认为应该先做埋点，因为数据不准。", metrics={"latency_ms": 6200})
    ev = s.evaluate_first_sentence(item)
    slow_score = s._dim_scores(item, {"first_sentence": ev}, None)["first_sentence"]
    check("first/slow-direct", ev["within_5s"] is False and 70 < slow_score < direct_score, f"{slow_score} vs {direct_score}")

    item = answer(duration_s=30, metrics={"speech_ms": 20000})
    ev = s.evaluate_first_sentence(item)
    check("first/onset-from-duration", ev["onset_ms"] == 10000 and ev["within_5s"] is False, str(ev["onset_ms"]))


def test_duration_timeup() -> None:
    section("rules: duration and independent timeup penalty")
    item = answer(duration_s=96.0, time_budget_s=75)
    ev = s.evaluate_duration(item)
    check("duration/over-budget", ev["over_budget"] is True and ev["ratio"] == 1.28 and ev["penalty"] == 12, str(ev))

    timed = answer(duration_s=90.0, time_budget_s=75, timed_out=True)
    ev = s.evaluate_duration(timed)
    check("duration/timed-out-no-length-penalty", ev["penalty"] == 0 and ev["timed_out"] is True, str(ev))
    dims = s._dim_scores(timed, {"duration": ev}, None)
    check("duration/timed-out-excluded", dims["duration"] is None, str(dims["duration"]))
    check("duration/timeup-dim", dims["timeup"] == s.TIMEUP_DIM_SCORE, str(dims["timeup"]))
    check("duration/timeup-penalty-metadata", s._timeup_block([], "completed")["penalty"] == 0)

    interrupted = answer(duration_s=96.0, time_budget_s=75, interrupted=True)
    ev = s.evaluate_duration(interrupted)
    check("duration/interrupted-exempt", ev["penalty"] == 0, str(ev))
    check("duration/interrupted-dim", s._dim_scores(interrupted, {"duration": ev}, None)["duration"] == 94)


def test_clue_usage() -> None:
    section("rules: clue usage")
    item = answer(clues=["48 小时", "两个研发", "回滚", "灰度"], answer="48 小时里我和研发先把灰度发了。")
    ev = s.evaluate_clue_usage(item)
    check("clue/half-used", ev["used"] == 2 and ev["total"] == 4 and ev["rate"] == 0.5, str(ev))
    check("clue/empty-na", s.evaluate_clue_usage(answer())["rate"] is None)


def test_correction() -> None:
    section("rules: correction of a false premise")
    premise = "听起来你只是参与，是不是没主导过？"
    corrected = answer(
        question_type="stress",
        question=premise,
        false_premise=premise,
        answer="不是，其实我主导了定价，准确说是牵头做的。",
    )
    ev = s.evaluate_correction(corrected)
    check("correction/corrected", ev["verdict"] == "corrected" and ev["positive"] is True, str(ev))
    check("correction/score", s._dim_scores(corrected, {"correction": ev}, None)["correction"] == 92)

    accepted = answer(question_type="stress", question=premise, false_premise=premise, answer="是的，我确实只是参与。")
    ev = s.evaluate_correction(accepted)
    check("correction/accepted", ev["verdict"] == "accepted_false" and ev["positive"] is False, str(ev))
    check("correction/never-off-topic", s.evaluate_relevance(accepted)["value"] != "off_topic")
    check("correction/not-applicable", s.evaluate_correction(answer(question_type="project"))["verdict"] == "not_applicable")


def test_closing() -> None:
    section("rules: closing quality")
    cases = {
        "judgment": "所以我认为应该先做埋点。",
        "summary": "总结一下，我做了三件事。",
        "trailing": "然后我就去开会了，然后",
        "repeat": "我负责定价和付费墙，把转化率从 8% 提到 12%。我负责定价和付费墙，把转化率从 8% 提到 12%。",
    }
    for expected, text in cases.items():
        ev = s.evaluate_closing(answer(answer=text))
        check(f"closing/{expected}", ev["ending"] == expected, str(ev))
    report = report_for(
        [
            answer(
                index=1,
                question="今天先到这里，你有什么想问我的？",
                question_type="closing",
                answer="我想问这个岗位前三个月最重要的目标是什么？",
                duration_s=12.0,
            )
        ]
    )
    check("closing/prompt-quality", report["closing_question"]["quality"] == "good", str(report["closing_question"]["quality"]))
    check("closing/prompt-asked", report["closing_question"]["asked"] is True)
    check("closing/absent", report_for([answer(answer="我负责会员增长。")])["closing_question"]["asked"] is False)


def test_banned_phrases() -> None:
    section("rules: banned phrases (filler never counted)")
    ev = s.scan_banned_phrases(answer(index=2, answer="我只是参与，我没法决定。"))
    check("banned/hits", ev["count"] == 2 and {hit["phrase"] for hit in ev["hits"]} == {"我只是", "我没法"}, str(ev))
    check("banned/question-index", all(hit["question"] == 2 for hit in ev["hits"]), str(ev["hits"]))

    ev = s.scan_banned_phrases(answer(answer="然后我就去了，嗯，那个就是。"))
    check("banned/filler-not-banned", ev["count"] == 0, str(ev))

    ev = s.scan_banned_phrases(answer(question_type="stress", answer="我不记得了，但我只是参与。"))
    check("banned/stress-soft-allowed", {hit["phrase"] for hit in ev["hits"]} == {"我只是"}, str(ev["hits"]))


def test_follow_up() -> None:
    section("rules: follow-up resistance")
    parent = "我负责会员增长项目，把转化率从 8% 提到 12%。"
    ev = s.evaluate_follow_up(
        answer(layer=2, parent_index=1, parent_answer=parent, answer="具体是我牵头做的三档套餐，付费率提升了 4 个百分点。")
    )
    check("follow/adds-depth", ev["verdict"] == "adds_depth" and ev["adds_depth"] is True, str(ev))
    ev = s.evaluate_follow_up(answer(layer=2, parent_index=1, parent_answer=parent, answer=parent))
    check("follow/repeats", ev["verdict"] == "repeats", str(ev))
    check("follow/layer0-na", s.evaluate_follow_up(answer())["verdict"] == "not_applicable")


def test_fact_consistency() -> None:
    section("rules: cross-answer fact consistency")
    fact = s.evaluate_fact_consistency(
        [answer(index=1, answer="我做过三年 SaaS 产品。"), answer(index=2, answer="我其实有五年经验。")]
    )
    check("fact/major", fact["status"] == "major", str(fact["status"]))
    check("fact/contradiction", bool(fact["contradictions"]), str(fact["contradictions"]))
    if fact["contradictions"]:
        row = fact["contradictions"][0]
        check(
            "fact/contradiction-shape",
            row["topic"] == "工作年限" and row["first"]["question"] == 1 and row["later"]["question"] == 2,
            str(row),
        )
        check("fact/contradiction-text", row["first"]["text"] == "三年" and row["later"]["text"] == "五年", str(row))
    warnings = s.fact_warnings(fact)
    check("fact/warning", bool(warnings) and warnings[0]["code"] == "fact_contradiction" and warnings[0]["severity"] == "major", str(warnings))

    fact = s.evaluate_fact_consistency([answer(index=1, answer="转化率从 8% 到 12%。")])
    check("fact/range-not-contradiction", not fact["contradictions"] and fact["status"] != "major", str(fact))

    fact = s.evaluate_fact_consistency(
        [answer(index=1, answer="我从 8% 提到 12%。"), answer(index=2, answer="从 8% 做到 12%。")]
    )
    check("fact/from-to-not-contradiction", not fact["contradictions"], str(fact["contradictions"]))

    fact = s.evaluate_fact_consistency([answer(index=1, answer="我负责会员增长。")])
    check("fact/unknown", fact["status"] == "unknown" and s.fact_consistency_score(fact) is None)


def test_density_expression() -> None:
    section("rules: information density and reference-only expression")
    item = answer(answer="我负责会员增长，把转化率从 8% 提到 12%，团队 5 个人。", duration_s=60, metrics={"speech_ms": 55000})
    density = s.evaluate_information_density(item)
    check(
        "density/fields",
        density is not None and density["chars_per_min"] > 0 and density["facts"] >= 3 and 0 <= density["score"] <= 100,
        str(density),
    )
    with_audio = [
        answer(index=1, answer="我负责会员增长，转化率 8% 到 12%。", metrics={"speech_ms": 6000, "f0_std_st": 2.4, "rms_cv": 0.35, "latency_ms": 900, "long_pause_count": 1}),
        answer(index=2, answer="我带 5 个人的团队，做过定价。", metrics={"speech_ms": 4000, "f0_std_st": 2.0, "rms_cv": 0.3, "latency_ms": 1200, "long_pause_count": 1}),
    ]
    expr = s.expression_reference(with_audio)
    check("expression/reference-only", expr is not None and expr["reference_only"] is True and expr["scored"] is False, str(expr))
    check("expression/weight-zero", expr is not None and expr["weight"] == 0)
    check("expression/raw-pitch-volume", expr is not None and expr["f0_std_st"] is not None and expr["rms_cv"] is not None)
    check("expression/none-without-metrics", s.expression_reference([answer(answer="我负责会员增长。")]) is None)


# ---------------------------------------------------------------------------
# Aggregation and attempts
# ---------------------------------------------------------------------------
def test_aggregation() -> None:
    section("aggregate: three blocks, overall score, legacy projection")
    report = report_for(GOOD_ANSWERS)
    check("report/schema", report["schema_version"] == 2 and report["insufficient"] is False)
    check("report/blocks", [block["name"] for block in report["blocks"]] == ["答对没", "说清没", "说住没"], str([b["name"] for b in report["blocks"]]))
    check("report/block-weights", [block["weight"] for block in report["blocks"]] == [0.45, 0.40, 0.15])
    check("report/score", isinstance(report["score"], int) and 0 <= report["score"] <= 100, str(report["score"]))
    expected = round(sum(block["score"] * block["weight"] for block in report["blocks"]))
    check("report/overall-formula", abs(report["score"] - expected) <= 1, f"{report['score']} vs {expected}")
    band = report["score_band"]
    check("report/band", band is not None and band["lo"] <= report["score"] <= band["hi"], str(band))
    check("report/expression-not-scored", report["expression"] is not None and report["expression"]["weight"] == 0, str(report["expression"]))
    names = [dim["name"] for dim in report["dimensions"]]
    check("report/legacy-dims", names[:3] == ["答对没", "说清没", "说住没"] and "表达" in names, str(names))
    check("report/legacy-expression-reference", any(dim.get("reference_only") for dim in report["dimensions"] if dim["name"] == "表达"))
    check("report/qa-rows", len(report["qa"]) == 3 and all(row.get("question") for row in report["qa"]), str(len(report["qa"])))
    check("report/per-question", len(report["per_question"]) == 3 and all(row["anchor"]["text"] for row in report["per_question"]))
    check("report/json", bool(json.dumps(report, ensure_ascii=False, allow_nan=False)))

    no_audio = report_for([answer(answer="我负责会员增长，转化率从 8% 提到 12%。", duration_s=60)])
    names = [dim["name"] for dim in no_audio["dimensions"]]
    check("report/no-expression-dim", "表达" not in names and bool(no_audio["unscored_note"]), str(names))
    check("report/dimension-count", len(no_audio["dimensions"]) >= 3, str(len(no_audio["dimensions"])))

    mixed = report_for(
        [
            answer(index=1, answer="我负责会员增长，转化率从 8% 提到 12%。", duration_s=50),
            answer(index=2, answer="", duration_s=0.0, question="讲一个你和研发协作的例子。", question_type="collaboration"),
        ]
    )
    empty_entry = mixed["per_question"][1]
    check(
        "aggregate/unanswered",
        empty_entry["score"] is None and empty_entry["insufficient"] is True and empty_entry["problems"] == ["未回答"],
        str(empty_entry["problems"]),
    )
    check("aggregate/unanswered-anchor", bool(empty_entry["anchor"]["text"]) and empty_entry["attempts"] == [])
    check("aggregate/unanswered-blocks", len(mixed["blocks"]) == 3, str(len(mixed["blocks"])))


def test_schema_keys() -> None:
    section("schema: every key the plan pins")
    report = report_for(GOOD_ANSWERS)
    top = {
        "schema_version",
        "scoring_version",
        "generated_at",
        "insufficient",
        "reason",
        "source",
        "source_detail",
        "score",
        "score_band",
        "duration_sec",
        "end_reason",
        "questions_asked",
        "answers",
        "total_chars",
        "filler_total",
        "filler_rate",
        "filler_detail",
        "baseline",
        "blocks",
        "fact_consistency",
        "banned_phrases",
        "timeup",
        "closing_question",
        "expression",
        "information_density",
        "per_question",
        "dimensions",
        "qa",
        "events",
        "transcript",
        "summary",
        "next_focus",
        "warnings",
        "unscored_note",
        "disclaimer",
    }
    check("schema/top-level", top <= set(report), str(sorted(top - set(report))))
    entry = report["per_question"][0]
    question_keys = {
        "index",
        "parent_index",
        "layer",
        "attempt",
        "attempts_count",
        "primary_attempt",
        "question",
        "asked_text",
        "question_type",
        "question_difficulty",
        "ask_points",
        "clues",
        "time_budget_s",
        "duration_s",
        "timed_out",
        "interrupted",
        "insufficient",
        "score",
        "problems",
        "evaluation",
        "anchor",
        "attempts",
    }
    check("schema/per-question", question_keys <= set(entry), str(sorted(question_keys - set(entry))))
    evaluation_keys = {
        "relevance",
        "first_sentence",
        "duration",
        "clue_usage",
        "correction",
        "closing",
        "banned_phrases",
        "follow_up",
        "structure",
        "pressure_recovery",
        "information_density",
    }
    check("schema/evaluation", evaluation_keys <= set(entry["evaluation"]), str(sorted(evaluation_keys - set(entry["evaluation"]))))
    block_keys = {"key", "name", "score", "weight", "one_liner", "dims"}
    check("schema/block", block_keys <= set(report["blocks"][0]), str(sorted(block_keys - set(report["blocks"][0]))))
    dim_keys = {"key", "name", "score", "weight", "comment"}
    check("schema/dim", dim_keys <= set(report["blocks"][0]["dims"][0]), str(sorted(dim_keys - set(report["blocks"][0]["dims"][0]))))
    baseline_keys = {
        "difficulty",
        "difficulty_scale",
        "difficulty_source",
        "difficulty_note",
        "target",
        "training_line",
        "training_line_source",
        "personal",
        "delta_vs_personal",
        "delta_vs_training_line",
    }
    check("schema/baseline", baseline_keys <= set(report["baseline"]), str(sorted(baseline_keys - set(report["baseline"]))))
    check("schema/personal", {"median", "samples", "window", "sufficient", "note"} <= set(report["baseline"]["personal"]))
    check("schema/band", {"key", "label", "lo", "hi"} <= set(report["score_band"]))
    check("schema/source-detail", {"per_question", "session_pass", "fallback_fields", "llm_calls", "llm_failures"} <= set(report["source_detail"]))
    check("schema/timeup", {"session_end", "count", "questions", "penalty", "note"} <= set(report["timeup"]))
    check("schema/qa", {"question", "answer", "duration_ms", "relevance", "score", "advice", "anchor"} <= set(report["qa"][0]))


def test_attempts() -> None:
    section("aggregate: first answer vs retry")
    report = report_for(
        [
            answer(index=1, attempt=1, answer="我负责增长，转化率从 8% 到 12%。", duration_s=80),
            answer(index=1, attempt=2, answer="我负责会员增长，把转化率从 8% 提升到 12%，做到 4 个百分点。", duration_s=30),
        ]
    )
    entry = report["per_question"][0]
    check("attempts/count", entry["attempts_count"] == 2, str(entry["attempts_count"]))
    check("attempts/primary", entry["attempt"] == 1 and entry["primary_attempt"] == 1)
    check("attempts/kinds", [row["kind"] for row in entry["attempts"]] == ["first", "retry"], str([row["kind"] for row in entry["attempts"]]))
    check("attempts/retry-delta", isinstance(entry["attempts"][1]["delta"], int), str(entry["attempts"][1]["delta"]))
    check("attempts/primary-not-replaced", entry["score"] == entry["attempts"][0]["score"], f"{entry['score']} vs {entry['attempts'][0]['score']}")
    check("attempts/both-evaluated", all(row["evaluation"] for row in entry["attempts"]))


# ---------------------------------------------------------------------------
# Baseline
# ---------------------------------------------------------------------------
def test_baseline() -> None:
    section("baseline: difficulty, training line, personal median")
    info = s.difficulty_from_target({"city": "一线", "years": "3-5", "salary_k": "30-40"})
    check("baseline/difficulty-computed", info["difficulty"] == 4 and info["line"] == 74 and info["source"] == "computed", str(info))
    info = s.difficulty_from_target(None)
    check("baseline/difficulty-unknown", info["difficulty"] == 3 and info["source"] == "unknown", str(info))
    check("baseline/unknown-note", "未填写" in info["note"], info["note"])
    check("baseline/unknown-line-default", info["line_source"] == "default", str(info["line_source"]))
    info = s.difficulty_from_target({"city": "一线", "years": "3-5", "salary_k": "30-40", "difficulty": 5})
    check("baseline/manual-wins", info["difficulty"] == 5 and info["source"] == "manual", str(info))

    check("baseline/median-odd", s.personal_baseline([50, 60, 70])["median"] == 60, str(s.personal_baseline([50, 60, 70])))
    check("baseline/median-even", s.personal_baseline([50, 60, 70, 80])["median"] == 65)
    check("baseline/window", s.personal_baseline([10, 20, 30, 40, 50, 90])["samples"] == 5)
    cold = s.personal_baseline([])
    check("baseline/cold-start", cold["sufficient"] is False and cold["note"] == "本场建立基线", str(cold))

    report = report_for(GOOD_ANSWERS, target={"city": "一线", "years": "3-5", "salary_k": "30-40"}, prior_scores=[50, 60, 70])
    baseline = report["baseline"]
    check("baseline/report-difficulty", baseline["difficulty"] == 4 and baseline["training_line"] == 74, str(baseline))
    check("baseline/report-personal", baseline["personal"]["median"] == 60 and baseline["personal"]["samples"] == 3)
    check("baseline/delta-personal", baseline["delta_vs_personal"] == report["score"] - 60, str(baseline["delta_vs_personal"]))
    check("baseline/delta-line", baseline["delta_vs_training_line"] == report["score"] - 74, str(baseline["delta_vs_training_line"]))


def test_insufficient() -> None:
    section("schema: insufficient variant")
    ctx = s.SessionInput(
        session_id=9,
        duration_s=12.0,
        end_reason="hangup",
        answers=[answer(answer="", duration_s=0.0)],
        turns=[{"role": "agent", "text": "先简单介绍一下你自己。"}],
        min_report_seconds=90.0,
        min_report_answers=2,
        min_report_chars=80,
    )
    report = s.evaluate_session_rules(ctx)
    check("insufficient/flag", report["insufficient"] is True and report["score"] is None and report["score_band"] is None)
    check("insufficient/blocks", report["blocks"] == [] and report["dimensions"] == [])
    check("insufficient/reason", "12" in report["reason"] and "0 个问题" in report["reason"], report["reason"])
    check("insufficient/source", report["source"] == "none")
    check("insufficient/anchor", bool(report["per_question"]) and bool(report["per_question"][0]["anchor"]["text"]))
    check("insufficient/baseline", report["baseline"]["training_line"] == 70 and report["baseline"]["personal"]["samples"] == 0)
    check("insufficient/warning", any(row["code"] == "insufficient_signal" for row in report["warnings"]))
    check("insufficient/json", bool(json.dumps(report, ensure_ascii=False, allow_nan=False)))


# ---------------------------------------------------------------------------
# Read model and trend
# ---------------------------------------------------------------------------
def test_content_gate() -> None:
    section("content gate: off-topic text cannot earn a score")
    garbage = [
        answer(
            index=1,
            question="先简单介绍一下你自己。",
            question_type="self_intro",
            ask_points=["当前身份", "相关经验"],
            answer="Bot、Cursor、炸语言，重复这一串没有回答问题的内容。" * 8,
            duration_s=81.0,
        ),
        answer(
            index=2,
            question="讲一个你最有成就感的项目。",
            ask_points=["项目", "结果"],
            answer="Bot Cursor 炸语言，重复这一串没有回答问题的内容。" * 8,
            duration_s=62.0,
        ),
    ]
    garbage_report = s._build_report(
        session(garbage),
        llm_answers={
            1: {"relevance": {"value": "off_topic"}},
            2: {"relevance": {"value": "off_topic"}},
        },
        meta={},
    )
    check(
        "content/all-off-topic-insufficient",
        garbage_report["insufficient"] is True
        and garbage_report["score"] is None
        and "偏题" in (garbage_report.get("reason") or ""),
        json.dumps({k: garbage_report.get(k) for k in ("insufficient", "score", "reason")}, ensure_ascii=False),
    )
    mixed = GOOD_ANSWERS + [
        answer(
            index=4,
            question="你还有什么想问我的？",
            question_type="closing",
            ask_points=["反问"],
            answer="Bot Cursor 炸语言，这一串不构成反问。" * 6,
            duration_s=50.0,
        )
    ]
    filler_answer = answer(
        question="先简单说说你自己，重点讲为什么从游戏美术转 AI 产品。",
        question_type="motivation",
        ask_points=["转行触发点", "对 AI 产品岗的理解", "差距与补法"],
        answer="啊，是这样的，我有着 4.5 年的游戏原画经验。项目组裁撤后我意识到 AI 对原画的冲击，所以转产品；我用半年开发了小场面，拿到约千名用户和 12 个版本迭代。",
    )
    filler_dims = {"relevance": 62, "information_density": 74, "structure": 68, "duration": 94}
    check(
        "content/filler-opening-is-not-zero",
        s._answer_quality_cap(filler_answer, 72, filler_dims) > 0,
        str(s._answer_quality_cap(filler_answer, 72, filler_dims)),
    )
    mixed_report = s._build_report(
        session(mixed),
        llm_answers={4: {"relevance": {"value": "off_topic"}}},
        meta={},
    )
    off_entry = next((q for q in mixed_report["per_question"] if q["index"] == 4), None)
    check("content/off-topic-entry-zero", off_entry is not None and off_entry["score"] == 0, str(off_entry and off_entry.get("score")))
    check("content/mixed-capped", mixed_report["score"] is not None and mixed_report["score"] <= 75, str(mixed_report.get("score")))


def test_llm_malformed_payload() -> None:
    section("llm: malformed relevance cannot crash the report")
    report = s._build_report(
        session(GOOD_ANSWERS),
        llm_answers={1: {"relevance": "not-an-object"}},
        meta={},
    )
    check(
        "llm/malformed-payload-safe",
        report.get("score") is not None and report.get("per_question"),
        json.dumps({"score": report.get("score"), "kind": report.get("insufficient")}, ensure_ascii=False),
    )


def test_normalize() -> None:
    section("read model: legacy v1 normalization")
    v1 = {
        "insufficient": False,
        "score": 59,
        "dimensions": [
            {"name": "内容", "score": 60, "comment": "ok"},
            {"name": "结构", "score": 58, "comment": "ok"},
            {"name": "流畅", "score": 62, "comment": "ok"},
            {"name": "表达", "score": 61, "comment": "参考"},
        ],
        "expression": {"speed_cpm": 246},
        "summary": "旧报告",
        "source": "llm",
        "qa": [{"question": "q", "answer": "a", "duration_ms": 1000}],
        "unscored_note": None,
    }
    view = s.normalize_report(v1)
    check("normalize/legacy-flag", view["is_legacy"] is True and view["schema_version"] == 1, str(view["schema_version"]))
    check("normalize/legacy-score", view["score"] == 59 and view["band"]["key"] == "needs_practice", str(view["band"]))
    check("normalize/legacy-dims", len(view["legacy_dimensions"]) == 4 and view["blocks"] == [])
    check("normalize/legacy-idempotent", s.normalize_report(view) == view)
    check("normalize/malformed", s.normalize_report(None)["score"] is None and s.normalize_report({"score": "bad"})["score"] is None)
    check("normalize/malformed-safe", s.normalize_report({"dimensions": "nope"})["legacy_dimensions"] == [])

    v2 = report_for(GOOD_ANSWERS)
    view = s.normalize_report(v2)
    check("normalize/v2", view["is_legacy"] is False and view["score"] == v2["score"] and len(view["blocks"]) == 3)
    check("normalize/v2-per-question", len(view["per_question"]) == 3 and view["per_question"][0]["anchor"])

    def render(view: dict) -> str:
        return json.dumps(view, ensure_ascii=False, sort_keys=True)

    check("normalize/v2-idempotent", render(s.normalize_report(view)) == render(view))


def test_trend() -> None:
    section("read model: trend series (mixed versions)")
    v2_report = report_for(GOOD_ANSWERS)
    rows = [
        {"id": 3, "created_at": 3.0, "report": v2_report},
        {"id": 2, "created_at": 2.0, "report": {"insufficient": False, "score": 80, "dimensions": [{"name": "内容", "score": 80}]}},
        {"id": 1, "created_at": 1.0, "report": {**v2_report, "score": 60}},
    ]
    series = s.trend_series(rows)
    check("trend/points", len(series["points"]) == 3, str(len(series["points"])))
    check("trend/chronological", [point["session_id"] for point in series["points"]] == [1, 2, 3], str(series["points"]))
    check("trend/has-legacy", series["has_legacy"] is True)
    expected_median = int(statistics.median([60, v2_report["score"]]) + 0.5)
    check("trend/median-v2-only", series["median"] == expected_median, f"{series['median']} vs {expected_median}")
    check("trend/latest", series["latest"]["session_id"] == 3 and series["latest"]["schema_version"] == 2)
    check("trend/blocks", set(series["points"][-1]["blocks"]) == {"got_it", "said_it_clearly", "held_up"})
    check("trend/legacy-excluded", series["median"] is not None and series["median"] != 80, str(series["median"]))
    check("trend/empty", s.trend_series([])["points"] == [] and s.trend_series([])["median"] is None)


# ---------------------------------------------------------------------------
# DB migration and read helper
# ---------------------------------------------------------------------------
def test_db() -> None:
    section("db: additive report_version and recent_report_rows")
    db.init()
    db.init()  # idempotent
    with db.connect() as conn:
        columns = [row["name"] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()]
    check("db/report-version-column", "report_version" in columns, str(columns))

    legacy_sid = db.create_session("产品经理", "背景", "JD", {"target": {"city": "一线"}}, "yunyang")
    db.finish_session(legacy_sid, 120.0, "completed", {"insufficient": False, "score": 60, "dimensions": []})
    rows = {row["id"]: row for row in db.recent_report_rows(50)}
    check("db/legacy-version-null", rows[legacy_sid]["report_version"] is None, str(rows[legacy_sid]["report_version"]))
    check("db/legacy-report-parsed", rows[legacy_sid]["report"]["score"] == 60)

    v2_sid = db.create_session("产品经理", "背景", "JD", {}, "yunyang")
    db.finish_session(v2_sid, 300.0, "completed", {"schema_version": 2, "insufficient": True, "score": None}, report_version=2)
    rows = {row["id"]: row for row in db.recent_report_rows(50)}
    check("db/v2-version", rows[v2_sid]["report_version"] == 2, str(rows[v2_sid]["report_version"]))

    with db.connect() as conn:
        conn.execute("UPDATE sessions SET report=? WHERE id=?", ("{not json", legacy_sid))
    rows = {row["id"]: row for row in db.recent_report_rows(50)}
    check("db/malformed-report-safe", rows[legacy_sid]["report"] is None)


# ---------------------------------------------------------------------------
# LLM layer (stub only)
# ---------------------------------------------------------------------------
async def test_llm_valid() -> None:
    section("llm: valid stub payloads")
    stub = StubLLM(answer_payload=VALID_ANSWER_PAYLOAD, session_payload=VALID_SESSION_PAYLOAD)
    report = await s.evaluate_session(session(GOOD_ANSWERS), stub)
    check("llm/source", report["source"] == "llm", report["source"])
    check("llm/per-question", report["source_detail"]["per_question"] == "llm", str(report["source_detail"]))
    check("llm/session-pass", report["source_detail"]["session_pass"] == "llm", str(report["source_detail"]))
    check("llm/calls", report["source_detail"]["llm_calls"] == len(GOOD_ANSWERS) + 1, str(report["source_detail"]["llm_calls"]))
    check("llm/failures", report["source_detail"]["llm_failures"] == 0, str(report["source_detail"]))
    check("llm/summary", report["summary"] == VALID_SESSION_PAYLOAD["summary"], report["summary"])
    check("llm/next-focus", report["next_focus"]["title"] == "先给结论", str(report["next_focus"]))
    check("llm/relevance-used", report["per_question"][0]["evaluation"]["relevance"]["value"] == "on_topic")
    check("llm/anchor-used", report["per_question"][0]["anchor"]["source"] == "llm", str(report["per_question"][0]["anchor"]))
    check("llm/complete-report", bool(report["blocks"]) and report["score"] is not None)


async def test_llm_garbage() -> None:
    section("llm: garbage payload falls back to rules")
    stub = StubLLM(garbage=True)
    report = await s.evaluate_session(session(GOOD_ANSWERS), stub)
    check("llm-garbage/source", report["source"] == "rules", report["source"])
    check("llm-garbage/per-question", report["source_detail"]["per_question"] == "rules", str(report["source_detail"]))
    check("llm-garbage/failures", report["source_detail"]["llm_failures"] > 0, str(report["source_detail"]))
    check("llm-garbage/complete", report["score"] is not None and len(report["blocks"]) == 3)
    check("llm-garbage/rule-summary", bool(report["summary"]))


async def test_llm_timeout() -> None:
    section("llm: timeout is bounded and never raises")
    stub = StubLLM(answer_payload=VALID_ANSWER_PAYLOAD, session_payload=VALID_SESSION_PAYLOAD, delay=0.4)
    started = time.monotonic()
    report = await s.evaluate_session(session(GOOD_ANSWERS), stub, timeout_s=0.2)
    elapsed = time.monotonic() - started
    check("llm-timeout/bounded", elapsed < 2.0, f"{elapsed:.2f}s")
    check("llm-timeout/source", report["source"] == "rules", report["source"])
    check("llm-timeout/complete", report["score"] is not None and bool(report["per_question"]))


async def test_llm_partial_timeout_preserves_completed() -> None:
    section("llm: partial timeout keeps completed answers")

    class PartialSlowLLM:
        enabled = True

        async def chat_json(self, system: str, user: str, temperature: float = 0.4, max_tokens: int = 900):
            if "复盘" in system:
                return VALID_SESSION_PAYLOAD
            if GOOD_ANSWERS[2].question in user:
                await asyncio.sleep(2.0)
                return VALID_ANSWER_PAYLOAD
            await asyncio.sleep(0.02)
            return VALID_ANSWER_PAYLOAD

    started = time.monotonic()
    report = await s.evaluate_session(session(GOOD_ANSWERS), PartialSlowLLM(), timeout_s=0.4)
    elapsed = time.monotonic() - started
    check("llm-partial/bounded", elapsed < 1.5, f"{elapsed:.2f}s")
    check("llm-partial/source-llm", report["source"] == "llm", report["source"])
    check("llm-partial/mixed", report["source_detail"]["per_question"] == "mixed", str(report["source_detail"]))
    check(
        "llm-partial/q1-q2-kept",
        report["per_question"][0]["evaluation"]["relevance"]["source"] == "llm"
        and report["per_question"][1]["evaluation"]["relevance"]["source"] == "llm",
    )


def test_deepseek_wav_passthrough() -> None:
    section("asr: 16k mono PCM WAV passthrough")
    import io
    import wave
    from app import deepseek_asr

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 1600)
    check("deepseek-wav/valid-16k", deepseek_asr._is_16k_mono_pcm_wav(buf.getvalue()) is True)

    buf8 = io.BytesIO()
    with wave.open(buf8, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(8000)
        wf.writeframes(b"\x00\x00" * 800)
    check("deepseek-wav/reject-8k", deepseek_asr._is_16k_mono_pcm_wav(buf8.getvalue()) is False)
    check("deepseek-wav/reject-garbage", deepseek_asr._is_16k_mono_pcm_wav(b"not-a-wav") is False)


async def test_llm_disabled() -> None:
    section("llm: rules-only path")
    report = await s.evaluate_session(session(GOOD_ANSWERS), None)
    check("rules-only/source", report["source"] == "rules")
    check("rules-only/per-question", report["source_detail"]["per_question"] == "rules")
    check("rules-only/complete", report["score"] is not None and len(report["blocks"]) == 3)
    report = await s.evaluate_session(session(GOOD_ANSWERS), StubLLM(), rules_only=True)
    check("rules-only/flag", report["source"] == "rules" and report["source_detail"]["llm_calls"] == 0)


# ---------------------------------------------------------------------------
# T01 adapter
# ---------------------------------------------------------------------------
def test_adapter() -> None:
    section("adapter: T01 QA metadata and missing-field fallback")
    rows = [
        {
            "question": "先简单介绍一下你自己。",
            "type": "self_intro",
            "ask_points": ["当前身份", "相关经历"],
            "followups": ["你具体负责什么？"],
            "answer_turns": [
                {"text": "我做过三年产品。", "duration_ms": 40000, "depth": 0},
                {"text": "我负责会员增长。", "duration_ms": 20000, "depth": 1},
            ],
        }
    ]
    answers = s.answers_from_qa(rows)
    check("adapter/layers", len(answers) == 2, str(len(answers)))
    check("adapter/followup-entry", answers[1].layer == 1 and answers[1].parent_index == 1 and answers[1].question == "你具体负责什么？", str(answers[1]))
    check("adapter/followup-parent-answer", answers[1].parent_answer == "我做过三年产品。", answers[1].parent_answer)
    check("adapter/ask-points", answers[0].ask_points == ["当前身份", "相关经历"])

    rows = [
        {
            "question": "讲个项目。",
            "type": "project",
            "answer_turns": [
                {"text": "第一个回答，先说结论。", "duration_ms": 1000, "depth": 0},
                {"text": "第二个回答，重说一遍。", "duration_ms": 1000, "depth": 0},
            ],
        }
    ]
    answers = s.answers_from_qa(rows)
    check("adapter/retry-attempt", len(answers) == 2 and answers[1].attempt == 2 and answers[0].index == answers[1].index)

    missing = s.answers_from_qa([{"question": "随便聊聊。"}])
    check("adapter/missing-fields", len(missing) == 1 and missing[0].answer == "" and missing[0].time_budget_s == 75, str(missing))

    class QA:
        question = "听起来你只是参与，是不是没主导过？"
        type = "stress"
        ask_points = ["是否稳住"]
        followups = []
        difficulty = 3
        time_budget_s = 60
        timeup = False
        parent_qa_index = None
        asked_at = 0.0
        events = ["stress"]
        turns: list = []

        @property
        def interrupted(self):  # mirrors Engine.QA
            return False

    answers = s.answers_from_qa([QA()])
    check("adapter/object-qa", len(answers) == 1 and answers[0].question_type == "stress", str(answers[0].question_type))
    check("adapter/false-premise", bool(answers[0].false_premise), answers[0].false_premise)
    check("adapter/read-meta-alias", s.read_meta({"type": "trap"}, "question_type") == "trap")
    check("adapter/read-meta-default", s.read_meta({}, "question_difficulty", 2) == 2)


# ---------------------------------------------------------------------------
# Engine integration
# ---------------------------------------------------------------------------
def _new_engine(sid: int, cfg: dict | None = None) -> eng_mod.Engine:
    base = {
        "role": "产品经理",
        "background": "三年 SaaS 产品经验，负责会员增长。",
        "jd": "负责商业化产品规划与落地。",
        "min_report_seconds": 1,
        "min_report_answers": 1,
        "min_report_chars": 10,
        "params": {"target": {"city": "一线", "years": "3-5", "salary_k": "30-40"}},
        "rng_seed": 7,
    }
    if cfg:
        base.update(cfg)
    return eng_mod.Engine(sid, base, None)


def _fill_engine(engine: eng_mod.Engine) -> None:
    engine.started = time.time() - 300
    engine.end_reason = "completed"
    engine.closing_reason = "completed"
    intro = eng_mod.QA(
        question="先简单介绍一下你自己。",
        type="self_intro",
        ask_points=["当前身份", "相关经历"],
        time_budget_s=75,
        followups=["你个人具体负责哪部分？"],
    )
    intro.add_turn(
        eng_mod.AnswerTurn(
            text="我做过三年 SaaS 产品，主要负责会员增长，把转化率从 8% 提到 12%。",
            duration_ms=40000,
            depth=0,
            metrics={"speech_ms": 35000, "latency_ms": 1800, "long_pause_count": 1, "f0_std_st": 2.4, "rms_cv": 0.35},
        )
    )
    intro.add_turn(eng_mod.AnswerTurn(text="我负责定价和付费墙，把付费率提升了 4 个百分点。", duration_ms=20000, depth=1))
    project = eng_mod.QA(
        question="讲一个你最有成就感的项目。",
        type="project",
        ask_points=["你做了什么", "结果如何"],
        time_budget_s=75,
    )
    project.add_turn(
        eng_mod.AnswerTurn(
            text="我负责会员增长项目，推动定价和付费墙重做，结果转化率从 8% 提升到 12%。",
            duration_ms=96000,
            depth=0,
            metrics={"speech_ms": 90000, "latency_ms": 6200},
        )
    )
    project.add_turn(
        eng_mod.AnswerTurn(
            text="我负责会员增长项目，推动定价和付费墙重做，结果转化率从 8% 提升到 12%。",
            duration_ms=30000,
            depth=0,
        )
    )
    project.timeup = True
    closing = eng_mod.QA(
        question="今天先到这里，你有什么想问我的？",
        type="reverse",
        ask_points=["问了什么", "体现什么理解"],
        time_budget_s=60,
    )
    closing.add_turn(eng_mod.AnswerTurn(text="我想问这个岗位前三个月最重要的目标是什么？", duration_ms=12000, depth=0))
    engine.qa = [intro, project, closing]
    engine.turns = [
        {"role": "agent", "text": "你好，我是今天的面试官。"},
        {"role": "user", "text": intro.turns[0].text},
        {"role": "user", "text": intro.turns[1].text},
        {"role": "user", "text": project.turns[0].text},
        {"role": "user", "text": project.turns[1].text},
        {"role": "user", "text": closing.turns[0].text},
    ]


async def test_engine() -> None:
    section("engine: build_report delegates to scoring v2 and persists")
    cfg = {"min_report_seconds": 1, "min_report_answers": 1, "min_report_chars": 10}
    sid = db.create_session("产品经理", "背景", "JD", {"target": {"city": "一线", "years": "3-5", "salary_k": "30-40"}}, "yunyang")
    engine = _new_engine(sid, cfg)
    _fill_engine(engine)
    report = await engine.build_report()
    check("engine/schema", report["schema_version"] == 2 and report["insufficient"] is False, str(report.get("schema_version")))
    check("engine/blocks", [block["name"] for block in report["blocks"]] == ["答对没", "说清没", "说住没"])
    check("engine/dimensions", len(report["dimensions"]) >= 3 and "表达" in [dim["name"] for dim in report["dimensions"]])
    check("engine/followup-entry", any(row["layer"] == 1 and row["parent_index"] == 1 for row in report["per_question"]))
    project_entry = next(row for row in report["per_question"] if row["question"].startswith("讲一个"))
    check("engine/attempts", project_entry["attempts_count"] == 2 and project_entry["attempts"][1]["kind"] == "retry", str(project_entry["attempts_count"]))
    check("engine/timeup", project_entry["timed_out"] is True and report["timeup"]["count"] == 1 and report["timeup"]["penalty"] == 0, str(report["timeup"]))
    check("engine/baseline", report["baseline"]["difficulty"] == 4 and report["baseline"]["training_line"] == 74, str(report["baseline"]))
    check("engine/qa-rich", report["qa"][0]["answer_turns"] and "relevance" in report["qa"][0], str(sorted(report["qa"][0])[:6]))
    check("engine/anchor-every-question", all(row["anchor"] and row["anchor"]["text"] for row in report["per_question"]))
    check("engine/summary", bool(report["summary"]) and bool(report["next_focus"]))

    row = db.get_session(sid)
    check("engine/persisted", bool(row and row["report"]))
    stored = json.loads(row["report"]) if row and row["report"] else {}
    check("engine/persisted-v2", stored.get("schema_version") == 2)
    rows = {item["id"]: item for item in db.recent_report_rows(50)}
    check("engine/report-version", rows[sid]["report_version"] == 2, str(rows[sid]["report_version"]))

    # A second session must baseline on the first v2 score (D-24: v2 only).
    sid2 = db.create_session("产品经理", "背景", "JD", {}, "yunyang")
    engine2 = _new_engine(sid2, cfg)
    engine2.started = time.time() - 200
    qa = eng_mod.QA(question="讲一个你最有成就感的项目。", type="project", ask_points=["会员增长"], time_budget_s=75)
    qa.add_turn(eng_mod.AnswerTurn(text="我负责会员增长，转化率从 8% 提到 12%。", duration_ms=50000, depth=0))
    engine2.qa = [qa]
    engine2.turns = [{"role": "user", "text": qa.turns[0].text}]
    engine2.end_reason = "completed"
    report2 = await engine2.build_report()
    personal = report2["baseline"]["personal"]
    check("engine/prior-baseline", personal["samples"] >= 1 and personal["median"] == report["score"], str(personal))
    check("engine/delta-personal", report2["baseline"]["delta_vs_personal"] == report2["score"] - personal["median"])

    # Insufficient sessions still return a schema-valid report and persist.
    sid3 = db.create_session("产品经理", "背景", "JD", {}, "yunyang")
    engine3 = _new_engine(sid3, {"min_report_seconds": 9999, "min_report_answers": 2, "min_report_chars": 80})
    engine3.started = time.time() - 12
    qa = eng_mod.QA(question="先简单介绍一下你自己。", type="self_intro", ask_points=["当前身份"])
    engine3.qa = [qa]
    engine3.turns = [{"role": "agent", "text": qa.question}]
    engine3.end_reason = "hangup"
    report3 = await engine3.build_report()
    check("engine/insufficient", report3["insufficient"] is True and report3["score"] is None)
    check("engine/insufficient-anchor", bool(report3["per_question"]) and bool(report3["per_question"][0]["anchor"]["text"]))
    check("engine/insufficient-persisted", bool(db.get_session(sid3)["report"]))


# ---------------------------------------------------------------------------
# Runner
# ---------------------------------------------------------------------------
async def async_main() -> None:
    await test_llm_valid()
    await test_llm_garbage()
    await test_llm_timeout()
    await test_llm_partial_timeout_preserves_completed()
    await test_llm_disabled()
    await test_engine()


def main() -> int:
    db.init()
    test_constants()
    test_bands()
    test_relevance()
    test_first_sentence()
    test_duration_timeup()
    test_clue_usage()
    test_correction()
    test_closing()
    test_banned_phrases()
    test_follow_up()
    test_fact_consistency()
    test_density_expression()
    test_aggregation()
    test_schema_keys()
    test_attempts()
    test_baseline()
    test_insufficient()
    test_content_gate()
    test_llm_malformed_payload()
    test_normalize()
    test_trend()
    test_db()
    test_adapter()
    test_deepseek_wav_passthrough()
    asyncio.run(async_main())

    passed = sum(1 for _, ok, _ in RESULTS if ok)
    failed = [name for name, ok, _ in RESULTS if not ok]
    print("\n" + "=" * 60)
    print(f"{passed}/{len(RESULTS)} checks passed, {len(failed)} failed")
    for name in failed:
        print(f"  FAILED: {name}")
    shutil.rmtree(_DATA_DIR, ignore_errors=True)
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
