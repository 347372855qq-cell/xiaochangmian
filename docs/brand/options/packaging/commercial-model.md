# Commercial Model — T03

**Status:** planning hypothesis. **No payment, checkout, paywall, licence enforcement, or feature gate is implemented in this round.**
**Date:** 2026-11-12

---

## 1. The model in one screen

| Layer | What it is | Price | Implemented? |
|---|---|---|---|
| Free core | The complete desktop app: interview, report, history, question bank, BYO key | ¥0 | yes (today) |
| Role packs | Curated question sets + “what a better answer looks like” anchors | ¥39–69 one-time (hypothesis) | no |
| Guided sprint | 7/14-day plan with daily drills and a final mock | ¥199–299 (hypothesis) | no |
| Human review | One 30–40 min review with notes | ¥99–199 (hypothesis) | no |
| Annual archive | Magazine-style report/archive templates | ¥99–199/year (hypothesis) | no |
| Campus/team licence | Install + setup + support on lab/staff machines | ¥2,000–10,000/year (hypothesis) | no |

Every number is a **hypothesis to validate with 5–8 target users**, not a quote.

## 2. Principles

1. **The free app stays free and complete.** MIT code, no feature gates, no account, no paywall. A user can use the product forever without paying.
2. **Money buys curation, accountability, human time, and deployment — not tokens.** The user brings their own key and pays the model vendor directly (~¥0.2–0.5/session).
3. **Fulfilment is offline.** Invoice/transfer, manual licence file or email, manual scheduling for human review. No checkout, no payment SDK, no subscription billing in code.
4. **No licence enforcement.** If a paid pack is a file, it can be copied; that is the MIT reality, stated plainly.
5. **No urgency theatre.** No countdowns, no “last 3 spots”, no fake scarcity.

## 3. Unit economics sketch

| Item | Value | Note |
|---|---|---|
| Model cost per session | ¥0.2–0.5 | paid by the user to their model vendor; already noted in `web/index.html:190` |
| Cost of a role pack to produce | 3–6 hours of curation | priced against time, not tokens |
| Cost of a human review | 30–40 min reviewer time | the reason review is the premium item |
| Cost of a campus install | 1–2 hours setup + support | priced per site, not per seat |
| Gross margin | high on packs and archive, medium on sprints, low on human review | human review is a service, not a product |

## 4. MIT reality

The code is MIT. Paid packs, templates, and reports can be copied by anyone who receives them. The defensible value is:

- **curation** — someone did the work of choosing the right questions and writing the anchors;
- **accountability** — a dated plan and a person expecting you to show up;
- **human review** — judgement a model should not pretend to have;
- **deployment and support** — installing, training, and fixing a campus lab.

Say this plainly. It is more credible than pretending the files are locked.

## 5. Validation plan (before any price is printed on a landing page)

1. Recruit 5–8 target users (2 campus, 2 career changers, 2 working professionals, 1–2 coaches).
2. Show three offers: role pack, sprint, archive. Ask what they would pay and what they would compare it to.
3. Test one price per offer, not a range.
4. Record objections verbatim; the top three objections become the first FAQ.
5. Only then write a price into a public page — and label it as an offer, not a guarantee.

## 6. What T08 may not do

- Add a pricing page with checkout, a paywall, a licence check, or feature gating.
- Use “立即购买” unless the user explicitly approves a separate payment module (out of scope for this round).
- Claim a discount, a guarantee, or a pass rate.
- Put a price on a brand board. Boards show the packaging route; prices stay in the route sheets.

## 7. Open commercial questions for the user

1. Which route first: A (tool), B (coach), or C (archive)?
2. Is there appetite to run human reviews, or must everything be self-serve?
3. Is the campus/team channel real, or is it a thought experiment?
4. Should the free app ever mention paid packs, or stay completely quiet?
