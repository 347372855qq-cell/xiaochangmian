# Route B — Coach / companion: “私人面试教练”

**Status:** packaging hypothesis. No payment, scheduling system, or feature gate is implemented.
**Lead name:** 底气 (product brand) · 话搭子 (companion persona / program name)
**Category:** AI 面试陪练 / 7 天冲刺
**Date:** 2026-11-12

| Field | Content |
|---|---|
| **Job to be done** | “我两周后有一场面试，帮我按计划练到能答。” |
| **Promise** | 7 天，把最常被问的 10 个问题练到能答。 |
| **Target** | Active candidates with interviews in 2–6 weeks; career changers; repeat interviewees who freeze under follow-ups. |
| **Free core** | The app stays free and complete; the sprint is a service layer on top, not a locked build. |
| **Paid layers** | 7-day / 14-day sprint: daily drill (1 role + 3 questions), AI follow-ups, daily report, final mock; optional human review. |
| **Price hypothesis 1** | Self-serve sprint ¥199–299. *Hypothesis — not implemented.* |
| **Price hypothesis 2** | Sprint + one human review ¥399–699. *Hypothesis — not implemented.* |
| **Price hypothesis 3** | Single human review ¥99–199. *Hypothesis — not implemented.* |
| **Channel** | Career coaches, bootcamps, campus career centres, referrals. |
| **Proof points** | Structured reps; before/after report; follow-up resistance; accountability; a finite, dated plan. |
| **Objections** | “AI coach vs human?” → AI for reps and structure, human for judgement. “Will it judge me?” → training reference, not a hiring decision. |
| **Metrics** | Sprint completion, sessions per sprint, report improvement, NPS, human-review conversion. |
| **Ops burden** | Medium: human-review capacity, scheduling, rubric training. |
| **Biggest risk** | Human review does not scale; coach quality varies; promises must stay modest. |
| **Name fit** | 底气 is the adult, premium voice for a paid sprint (“底气，是练出来的”); 话搭子 is the companion persona inside the product (“今天聊哪一场？”). |
| **Payment changes** | **None.** Invoiced offline; manual scheduling; no checkout, no subscription billing, no licence enforcement. |

## The 7-day sprint design (hypothesis)

| Day | Drill | Output |
|---|---|---|
| 1 | 自我介绍 + 目标岗位拆解 | Baseline report, 3 weakest lines |
| 2 | 项目经历（STAR） | Rewritten answer anchors |
| 3 | 追问压力：为什么 / 具体点 / 数据呢 | Follow-up transcript |
| 4 | 失败与冲突题 | Two replacement stories |
| 5 | 岗位专业题（from the role pack） | Score + per-question notes |
| 6 | 全真模拟（完整时长、打断、计时） | Full report |
| 7 | 终面模拟 + 复盘会 | Before/after comparison, next 7 days |

## Capacity assumptions

- One human reviewer can handle roughly 8–12 reviews per week at 30–40 minutes each.
- Human review is a premium add-on, not the default; the self-serve sprint must stand alone.
- Coach training: one rubric session + a written guide; the report is the shared language.

## What it must not become

- No promise of an offer, a pass rate, or “面试通过”.
- No fake urgency (“最后 3 个名额”) and no countdown timers.
- No locked features in the free app to force the sprint.
