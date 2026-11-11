# Route C — Archive / reflection: “个人面试档案”

**Status:** packaging hypothesis. No payment, storage service, or sharing backend is implemented.
**Lead name:** 有谱 (primary) · 小场面 as the per-issue label
**Category:** 面试复盘 / 个人面试档案
**Date:** 2026-11-12

| Field | Content |
|---|---|
| **Job to be done** | “我想看到自己这几个月的面试在变好，而不是每次都从头开始。” |
| **Promise** | 每一场都留下证据，看到自己的变化。 |
| **Target** | Reflective professionals, career changers, people preparing over months; users who share reports. |
| **Free core** | The current report and history; the archive is a presentation layer, not a data lock. |
| **Paid layers** | Magazine-style report templates; an annual archive; a shareable “分享版”; print/PDF-ready layouts; a premium review. |
| **Price hypothesis 1** | Annual archive ¥99–199. *Hypothesis — not implemented.* |
| **Price hypothesis 2** | Single “issue” ¥19–39. *Hypothesis — not implemented.* |
| **Price hypothesis 3** | Premium review ¥99–199. *Hypothesis — not implemented.* |
| **Channel** | Content and social share, newsletter, career communities. |
| **Proof points** | Trend line; per-question anchors; before/after; “this is my interview history”. |
| **Objections** | “Why keep records?” → evidence of change. “Privacy?” → local storage and export control. |
| **Metrics** | Reports per user, share rate, return rate, archive renewal. |
| **Ops burden** | Medium: report design, redaction, share permissions. |
| **Biggest risk** | Design/content-heavy; users may not pay for a report they can copy; privacy of shared reports. |
| **Name fit** | 有谱 makes the archive literal (“你的谱”); 小场面 works as an issue label (“第 12 个小场面”). 底气 works if the archive is sold as a premium progress record. |
| **Payment changes** | **None.** Paid templates/archive delivered manually or via a licence file; no checkout, no paywall, no feature gating. |

## The report-as-issue idea

- Each session is an “issue”: number, date, role, score, the one line to fix.
- The archive is a contents page: sessions, trend, recurring weaknesses, best answers.
- The share card is a spread from the issue, with the name in the footer and `训练参考，不是能力判定` in small type.
- All of it is CSS/HTML over data already stored locally — no new backend.

## Dependencies and honesty

- Depends on T05/T07 history and trend work for the proof points. If that work is not in the build, the archive is a design concept only.
- Sharing must default to **redacted** (no full transcript, no personal data) and must state what is included.
- “Local archive” must not imply “encrypted” or “backed up”; it is a folder on the user's machine.

## What it must not become

- No forced cloud account, no upload of transcripts, no “sync” that quietly leaves the machine.
- No claim that the archive improves interview outcomes.
- No paywall on the user's own history.
