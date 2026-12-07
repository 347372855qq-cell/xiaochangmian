#!/usr/bin/env python3
"""Offline scoring calibration experiment.

Run from the project root:
  python tools/score_experiment.py

It uses the configured DeepSeek key (never prints it), generates no new
question-bank rows, and writes results to docs/engineering/scoring-experiment.json.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import app.scoring as s  # noqa: E402
from app.llm import LLM  # noqa: E402
from app.server import load_settings  # noqa: E402

TARGET = {"strong": 85, "medium": 55, "bad": 5, "bluff": 10}

QUESTIONS = [
    {
        "role": "产品经理",
        "question": "如果资源减半，你会先砍哪块？为什么？",
        "type": "scenario",
        "ask_points": ["先砍掉什么", "判断依据", "保留哪些"],
    },
    {
        "role": "前端开发",
        "question": "线上页面首屏突然变慢，你会怎么排查？",
        "type": "scenario",
        "ask_points": ["先看什么指标", "怎么定位", "怎么验证"],
    },
    {
        "role": "后端开发",
        "question": "接口偶发 500，日志里没有明显异常，你怎么排查？",
        "type": "scenario",
        "ask_points": ["怎么复现", "看哪些日志或指标", "怎么防止再次发生"],
    },
    {
        "role": "UI/UX 设计",
        "question": "核心流程转化率下降，但用户没有投诉，你会怎么判断问题？",
        "type": "scenario",
        "ask_points": ["先查什么", "怎么验证假设", "怎么改"],
    },
    {
        "role": "数据分析",
        "question": "两个渠道的转化率都涨了，但整体转化率下降，怎么解释？",
        "type": "scenario",
        "ask_points": ["怎么解释", "看什么指标", "怎么验证"],
    },
    {
        "role": "运营",
        "question": "活动拉新很多，但次日留存很差，你先查什么？",
        "type": "scenario",
        "ask_points": ["先查什么", "怎么定位", "怎么改"],
    },
]

ANSWERS = {
    "产品经理": {
        "strong": "先砍掉非核心的视觉优化和两个低优先级渠道，保付费链路和留存主流程。判断依据是这两块直接关联本周的转化目标，而且改动成本最低。上线后用转化率和退款率对比前一周，再用小流量实验确认。",
        "medium": "我会先保核心流程，砍掉一些边缘需求，然后跟团队确认优先级，最后看数据有没有变好。",
        "bad": "我今天中午吃了火锅，然后看了一部电影，感觉很不错。",
        "bluff": "这个问题要从底层逻辑出发，形成闭环，打通链路，赋能业务，最后拿到结果。",
    },
    "前端开发": {
        "strong": "先看 LCP、首屏 JS 体积和接口 waterfall。最近一次发布新增了一个 300KB 的图表库，我会先回滚它并做分段加载；用 WebPageTest 对比发布前后，确认 FCP/LCP 恢复。",
        "medium": "先看性能面板，找出慢的地方，再优化图片和代码，最后再测一次。",
        "bad": "我最近在学做饭，番茄炒蛋做得还不错。",
        "bluff": "前端性能要看底层逻辑，做好链路治理，形成闭环，持续赋能用户体验。",
    },
    "后端开发": {
        "strong": "先把 trace_id、请求参数和上下游超时串起来，再用压测复现。偶发 500 常见于连接池耗尽或超时后重试放大；我会看 P99、连接池等待和错误日志采样，并加超时/熔断和回归用例。",
        "medium": "先看日志和监控，找到报错的接口，再尝试复现和修复。",
        "bad": "周末我一般会去爬山，顺便拍一些照片。",
        "bluff": "服务治理要形成闭环，打通链路，做好底层逻辑，最后赋能业务稳定性。",
    },
    "UI/UX 设计": {
        "strong": "先看漏斗是哪一步掉了，再分设备/新老用户拆。用户没投诉不代表没流失；我会做 5 个拦截访谈和可用性测试，确认是信息层级还是操作反馈问题，再改一版做 A/B。",
        "medium": "先看数据和用户反馈，找到问题页面，再做设计优化，最后验证效果。",
        "bad": "我最近买了一个新键盘，手感挺好。",
        "bluff": "设计要从用户体验出发，建立闭环，打通触点，形成统一的设计语言。",
    },
    "数据分析": {
        "strong": "这是 Simpson's paradox 的典型场景：两个渠道各自涨，但低转化渠道的占比可能变高了。我会做渠道加权和结构分解，检查分母变化、流量结构和落地页版本，再用分层回归验证。",
        "medium": "先拆渠道和用户结构，看看是不是某一类用户变多了，再做整体对比。",
        "bad": "我昨天看了一场球赛，主队赢了。",
        "bluff": "数据要建立指标体系，形成闭环，打通底层逻辑，最后赋能业务决策。",
    },
    "运营": {
        "strong": "先按渠道/活动批次拆新增，再看首日激活路径和留存曲线。可能是羊毛党或承诺与落地页不一致；我会看首日关键行为、领取后 24 小时回访和分群留存，再调整准入和首日引导。",
        "medium": "先看新增用户来自哪里，再分析他们第二天为什么没有回来，然后优化活动。",
        "bad": "我最近在整理房间，扔了很多旧衣服。",
        "bluff": "运营要形成增长闭环，打通用户链路，做好底层逻辑，持续赋能拉新和留存。",
    },
}

CURRENT_PROMPT = s.ANSWER_SYSTEM
PROMPT_V1 = """你是一位跨岗位的资深面试评估器，评估产品、研发、设计、数据、运营等岗位的回答。
只根据转录判断，不做录用判断，不评价语气/自信。
评分先看内容，不靠流畅度补救：
1. 逐条核对 ask_points 是否被具体回答。只出现题目关键词、动作词或行业术语，不算回答。
2. 如果答案在讲另一件事，或只是把“闭环/链路/赋能/底层逻辑”等空泛词串起来，没有具体对象、动作、数字或因果链，relevance 必须是 off_topic，information_density 不得超过 10。
3. 完全无关或空洞答案，不得因为结构完整、篇幅长或表达流畅拿到及格分。
4. 对非产品岗位，用该岗位的专业标准判断，不要套产品经理框架。
5. 输出 JSON，字段与给定格式一致；relevance 必须是 on_topic/partial/off_topic/missed_clue 之一。"""
PROMPT_V2 = CURRENT_PROMPT + """
额外硬规则（按顺序执行）：
A. 先找答案中是否有一个可核对的具体事实：对象、动作、数字、指标、时间、因果或取舍。没有则 information_density<=10。
B. 如果答案只含空泛术语或与题目无关，relevance 必须 off_topic，不能给 partial 来“照顾”长度。
C. 如果答案命中了题目关键词但没有回答 ask_points 的任何一项，relevance 仍然是 off_topic。
D. 不要因为答案语气自信或结构工整而提高分数；证据不足时宁可低分。
E. 岗位不限于产品经理；按题目所属岗位的专业标准判断。"""


def answer_item(q: dict, label: str) -> s.AnswerInput:
    return s.AnswerInput(
        index=1,
        question=q["question"],
        question_type=q["type"],
        ask_points=q["ask_points"],
        answer=ANSWERS[q["role"]][label],
        duration_s=45.0,
    )


def session(item: s.AnswerInput, role: str) -> s.SessionInput:
    return s.SessionInput(
        session_id=1,
        role=role,
        duration_s=180,
        end_reason="completed",
        answers=[item],
        min_report_seconds=1,
        min_report_answers=1,
        min_report_chars=1,
    )


async def score_one(llm: LLM, q: dict, label: str, prompt: str) -> dict:
    item = answer_item(q, label)
    ctx = session(item, q["role"])
    rule_report = s._build_report(ctx)
    rule_score = (rule_report.get("per_question") or [{}])[0].get("score")
    payload = None
    error = None
    try:
        raw = await llm.chat_json(prompt, s._answer_user_prompt(item), temperature=0.1, max_tokens=700)
        payload = s.validate_answer_payload(raw)
    except Exception as exc:  # noqa: BLE001
        error = type(exc).__name__
    llm_report = s._build_report(ctx, llm_answers={1: payload} if payload else None)
    llm_score = (llm_report.get("per_question") or [{}])[0].get("score")
    ev = (llm_report.get("per_question") or [{}])[0].get("evaluation") or {}
    return {
        "role": q["role"], "question": q["question"], "label": label,
        "answer": item.answer, "target": TARGET[label],
        "rule_score": rule_score, "llm_score": llm_score,
        "llm_relevance": (ev.get("relevance") or {}).get("value"),
        "llm_density": (ev.get("information_density") or {}).get("score"),
        "error": error,
    }


async def main() -> None:
    cfg = load_settings()["llm"]
    llm = LLM(cfg.get("base_url") or "https://api.deepseek.com/v1", cfg["api_key"], cfg.get("model") or "deepseek-flash", timeout=35)
    if not llm.enabled:
        raise SystemExit("LLM not configured")
    jobs = []
    for q in QUESTIONS:
        for label in ("strong", "medium", "bad", "bluff"):
            jobs.append(score_one(llm, q, label, CURRENT_PROMPT))
    current = await asyncio.gather(*jobs)
    jobs_v1 = [score_one(llm, q, label, PROMPT_V1) for q in QUESTIONS for label in ("strong", "medium", "bad", "bluff")]
    v1 = await asyncio.gather(*jobs_v1)
    jobs_v2 = [score_one(llm, q, label, PROMPT_V2) for q in QUESTIONS for label in ("strong", "medium", "bad", "bluff")]
    v2 = await asyncio.gather(*jobs_v2)
    out = {"targets": TARGET, "current": current, "v1": v1, "v2": v2}
    path = ROOT / "docs" / "engineering" / "scoring-experiment.json"
    path.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print("wrote", path)


if __name__ == "__main__":
    asyncio.run(main())
