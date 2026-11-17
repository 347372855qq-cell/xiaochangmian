/* 面镜 · 面试复盘分享页（自有实现，MIT）
   Motion: one-shot entrance + scroll reveal; no loops, no scroll-jacking. */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  const DEMO = {
    session: { role: "AI 产品经理", created_at: 1762833600 },
    report: {
      schema_version: 2,
      scoring_version: "2.0",
      insufficient: false,
      score: 63,
      score_band: { key: "needs_practice", label: "需重练", lo: 55, hi: 64 },
      duration_sec: 676,
      questions_asked: 3,
      answers: 4,
      total_chars: 980,
      source: "rules",
      summary: "3 题里 1 题答偏、1 题漏线索。主要问题不是内容深度，是没答到点上。",
      blocks: [
        { key: "got_it", name: "答对没", score: 58, weight: 0.45, one_liner: "3 题里 1 题答偏、1 题漏线索。" },
        { key: "said_it_clearly", name: "说清没", score: 66, weight: 0.4, one_liner: "结论出现得偏晚，有 1 题先讲过程。" },
        { key: "held_up", name: "说住没", score: 72, weight: 0.15, one_liner: "被打断后有一次没拉回结论。" },
      ],
      baseline: {
        difficulty: 4,
        difficulty_scale: 5,
        difficulty_source: "computed",
        training_line: 74,
        training_line_source: "computed",
        personal: { median: 61, samples: 4, window: 5, sufficient: true, note: null },
        delta_vs_personal: 2,
        delta_vs_training_line: -11,
      },
      next_focus: {
        title: "先回答问题，再展开",
        why: "「答对没」是当前最弱的一块（58 分）。",
        drill: "练 3 题：每题第一句必须是「我认为……因为……」，说完再看计时器。",
        evidence: ["Q2", "Q3"],
      },
      fact_consistency: {
        status: "major",
        contradictions: [{ topic: "工作年限", unit: "年", first: { question: 1, text: "3 年" }, later: { question: 3, text: "5 年" }, severity: "major" }],
      },
      per_question: [
        {
          index: 1,
          question: "先简单介绍一下你自己。",
          duration_s: 96,
          time_budget_s: 75,
          timed_out: false,
          score: 64,
          evaluation: {
            relevance: { value: "on_topic", label: "切题", what_asked: "会员增长 / 转化率", what_answered: "三年 SaaS 产品，负责会员增长，转化率 8%→12%", missing: [] },
            first_sentence: { verdict: "direct", text: "我做过三年 SaaS 产品。" },
            duration: { seconds: 96, budget_s: 75, over_budget: true, timed_out: false },
            correction: { verdict: "not_applicable" },
          },
          attempts: [{ attempt: 1, kind: "first", answer: "我做过三年 SaaS 产品，主要负责会员增长，把转化率从 8% 提到 12%。", duration_s: 96, score: 64 }],
          anchor: { text: "更好的回答：第一句先说「我最相关的是会员增长这段，我负责定价和付费墙」，再用一个数字说清结果。", must_cover: ["会员增长", "转化率"], avoid: ["从大学经历讲起"] },
          advice: "说到 75 秒就自己收住。",
        },
        {
          index: 2,
          question: "需求边界怎么定、怎么验收？",
          duration_s: 118,
          time_budget_s: 75,
          timed_out: true,
          score: 52,
          evaluation: {
            relevance: { value: "off_topic", label: "偏题", what_asked: "需求边界怎么定 / 谁来验收", what_answered: "我抓了一个 bug，后来让研发改了", missing: ["边界怎么定", "谁来验收", "验收标准"] },
            first_sentence: { verdict: "hedged", text: "这个问题我觉得可以先看一下背景。" },
            duration: { seconds: 118, budget_s: 75, over_budget: true, timed_out: true },
            correction: { verdict: "not_applicable" },
          },
          attempts: [
            { attempt: 1, kind: "first", answer: "这个问题我觉得可以先看一下背景，当时的情况比较特殊……", duration_s: 118, score: 52 },
            { attempt: 2, kind: "retry", answer: "边界我先用一句话定：只做付费链路的支付失败重试，验收由我拉研发和客服一起看 3 个指标。", duration_s: 68, score: 71, delta: 19 },
          ],
          anchor: { text: "更好的回答：第一句先回答「边界怎么定」，再用一个数字或结果收住。别漏掉「谁来验收」。", must_cover: ["边界怎么定", "谁来验收"], avoid: ["超过 75 秒还在铺垫", "答成另一件事"] },
          advice: "先复述题目问的那件事，再展开。",
        },
        {
          index: 3,
          question: "你和研发意见不一致的时候，一般怎么处理？",
          duration_s: 70,
          time_budget_s: 75,
          timed_out: false,
          score: 70,
          evaluation: {
            relevance: { value: "missed_clue", label: "漏了题目线索", what_asked: "双方立场 / 你的动作", what_answered: "我先说双方立场，再讲我拉了两套成本", missing: [] },
            first_sentence: { verdict: "direct", text: "我先说双方立场。" },
            duration: { seconds: 70, budget_s: 75, over_budget: false, timed_out: false },
            correction: { verdict: "partial", premise: "你是不是只会执行？" },
          },
          attempts: [{ attempt: 1, kind: "first", answer: "我先说双方立场：他要稳定，我要速度；我的动作是拉了两套成本，最后按期上线。", duration_s: 70, score: 70 }],
          anchor: { text: "更好的回答：第一句先说结论「我先把双方立场摆出来」，再用一个具体冲突收住。", must_cover: ["双方立场", "你的动作"], avoid: ["结尾拖成「然后」"] },
          advice: "结论出现得太晚，前两句先说结论。",
        },
      ],
      expression: { reference_only: true, scored: false, weight: 0, score: 68, speed_cpm: 246, long_pause_per_min: 1.8, f0_std_st: 2.2, rms_cv: 0.34, answers_used: 3, note: "仅参考，不计分；音高/音量权重为 0。" },
      events: [
        { kind: "interrupt", detail: "候选人说了 28 秒后被打断" },
        { kind: "probe", detail: "追问需求边界" },
        { kind: "end", detail: "面试官结束" },
      ],
      transcript: [
        { role: "agent", text: "先简单介绍一下你自己。" },
        { role: "user", text: "我做过三年 SaaS 产品。" },
      ],
      disclaimer: "结果仅作参考，也不是录用结论。",
    },
  };

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const clock = (sec) => {
    const s = Math.round(Number(sec) || 0);
    return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  };
  const dateText = (ts) => {
    const d = ts ? new Date(ts * 1000) : new Date();
    return `${d.getFullYear()}.${String(d.getMonth() + 1).padStart(2, "0")}.${String(d.getDate()).padStart(2, "0")}`;
  };
  const evLabel = (kind) => ({
    interrupt: "打断", probe: "追问", stress: "压力测试", phone: "接电话",
    network: "网络卡顿", silence: "沉默", abrupt_end: "突然结束", end: "结束", barge_in: "被打断",
  }[kind] || kind);

  // Same read model as web/app.js (duplicated on purpose: this page must work
  // from file:// with the demo fixture and must not depend on app.js).
  const BADGE_LABELS = {
    relevance: { on_topic: "答到点上", partial: "部分偏题", off_topic: "跑题", missed_clue: "漏线索" },
    first: { direct: "答", hedged: "半答", no: "没答" },
    correction: { corrected: "纠正了错误前提", accepted_false: "接受了错误前提", partial: "未纠正前提" },
  };

  const numOrNull = (v) => (typeof v === "number" && isFinite(v) ? v : null);
  const intOrNull = (v) => (numOrNull(v) === null ? null : Math.round(numOrNull(v)));
  const signed = (v) => {
    const n = intOrNull(v);
    if (n === null) return "—";
    return n > 0 ? `+${n}` : n < 0 ? `−${Math.abs(n)}` : "0";
  };

  function reportKind(report) {
    if (!report || typeof report !== "object" || Array.isArray(report)) return "unknown";
    const schema = Number(report.schema_version);
    const hasBlocks = Array.isArray(report.blocks) && report.blocks.some((b) => b && typeof b === "object");
    if ((Number.isFinite(schema) && schema >= 2) || hasBlocks) return report.insufficient ? "insufficient" : "v2";
    if (report.insufficient) return "insufficient";
    if (Array.isArray(report.dimensions) || Array.isArray(report.qa)) return "legacy";
    return "unknown";
  }

  function sourceLabel(source) {
    if (source === "llm") return "模型评估";
    if (source === "rules") return "规则估算";
    return "";
  }

  function referenceLine(report) {
    if (reportKind(report) === "legacy") return "";
    const b = report.baseline && typeof report.baseline === "object" ? report.baseline : {};
    const parts = [];
    if (b.training_line != null) parts.push(`训练线 ${intOrNull(b.training_line)}`);
    const personal = b.personal && typeof b.personal === "object" ? b.personal : {};
    if (personal.median != null) parts.push(`个人中位 ${intOrNull(personal.median)}${personal.sufficient === false ? "（临时）" : ""}`);
    else if (personal.note) parts.push(String(personal.note));
    if (b.delta_vs_personal != null) parts.push(`本场较基线 ${signed(b.delta_vs_personal)}`);
    return parts.length ? `<div class="ref-line">${esc(parts.join(" · "))}</div>` : "";
  }

  function scoreLineHtml(report, insufficient) {
    if (insufficient) {
      return `<div class="score-line reveal"><div class="score-big">—</div><div class="score-side"><div class="score-band">样本不足 · 不评分</div><div class="score-note">${esc(report.reason || "有效信息不足")}<br>至少完整回答 2 个问题、通话 90 秒以上才会计分。</div></div></div>`;
    }
    const band = report.score_band && report.score_band.label ? report.score_band.label : "训练参考 · 不是能力判定";
    const score = intOrNull(report.score);
    return `<div class="score-line reveal"><div class="score-big" id="score-big" data-score="${score === null ? 0 : score}">0</div><div class="score-side"><div class="score-band">${esc(band)}</div>${referenceLine(report)}<div class="score-note">${esc(report.disclaimer || "")}</div></div></div>`;
  }

  function blockListHtml(blocks) {
    const rows = (blocks || []).filter((b) => b && typeof b === "object");
    if (!rows.length) return "";
    return `<div class="dim-list reveal">${rows.map((b, i) => {
      const v = Math.max(0, Math.min(100, Math.round(numOrNull(b.score) === null ? 0 : b.score)));
      return `<div class="dim-row block-row" data-block-key="${esc(b.key || "")}" style="--w:${v}%;--i:${i}"><span class="dim-name">${esc(b.name || b.key || "")}</span><div class="dim-track"><i></i></div><span class="dim-score">${v}</span>${b.one_liner ? `<span class="dim-comment">${esc(b.one_liner)}</span>` : ""}</div>`;
    }).join("")}</div>`;
  }

  function factLines(report) {
    const fact = report.fact_consistency && typeof report.fact_consistency === "object" ? report.fact_consistency : null;
    if (!fact || !fact.status || fact.status === "unknown") return "";
    const label = fact.status === "ok" ? "一致" : fact.status === "major" ? "与前面矛盾" : "有小出入";
    const rows = (fact.contradictions || []).map((c) => {
      const first = c.first || {};
      const later = c.later || {};
      return `<p class="fact-row">${esc(c.topic || "说法")}：Q${esc(first.question != null ? first.question : "?")} 说 ${esc(first.text || "—")}，Q${esc(later.question != null ? later.question : "?")} 说 ${esc(later.text || "—")}</p>`;
    }).join("");
    return `<div class="fact-block reveal"><span class="diag-badge" data-kind="fact" data-value="${esc(fact.status)}"><b>事实</b>${esc(label)}</span>${rows}</div>`;
  }

  function factBadge(question, report) {
    const fact = report.fact_consistency && typeof report.fact_consistency === "object" ? report.fact_consistency : null;
    if (!fact || !Array.isArray(fact.contradictions) || !fact.contradictions.length) return null;
    const involved = fact.contradictions.some((c) => c && ((c.first && c.first.question === question.index) || (c.later && c.later.question === question.index)));
    return involved ? { kind: "fact", label: "事实", value: "与前面矛盾", raw: "contradiction" } : null;
  }

  function diagBadges(question, report) {
    const ev = question.evaluation && typeof question.evaluation === "object" ? question.evaluation : {};
    const out = [];
    const rel = ev.relevance && typeof ev.relevance === "object" ? ev.relevance : null;
    if (rel && rel.value) out.push({ kind: "relevance", label: "切题", value: BADGE_LABELS.relevance[rel.value] || String(rel.value), raw: rel.value });
    const first = ev.first_sentence && typeof ev.first_sentence === "object" ? ev.first_sentence : null;
    if (first && first.verdict) out.push({ kind: "first", label: "第一句", value: BADGE_LABELS.first[first.verdict] || String(first.verdict), raw: first.verdict });
    const duration = ev.duration && typeof ev.duration === "object" ? ev.duration : null;
    const seconds = duration ? numOrNull(duration.seconds) : null;
    if (seconds !== null) {
      const suffix = duration.timed_out ? " · 超时" : duration.over_budget ? " · 超预算" : "";
      out.push({ kind: "duration", label: "时长", value: `${Math.round(seconds)} 秒${suffix}`, raw: duration.timed_out || duration.over_budget ? "over" : "ok" });
    }
    const fact = factBadge(question, report);
    if (fact) out.push(fact);
    const correction = ev.correction && typeof ev.correction === "object" ? ev.correction : null;
    if (correction && correction.verdict && correction.verdict !== "not_applicable") {
      out.push({ kind: "correction", label: "前提", value: BADGE_LABELS.correction[correction.verdict] || String(correction.verdict), raw: correction.verdict });
    }
    const retry = (question.attempts || []).find((a) => a && a.kind === "retry");
    if (retry) out.push({ kind: "retry", label: "重答", value: retry.score != null && question.score != null ? signed(retry.score - question.score) : "已重答", raw: "retry" });
    return out;
  }

  function badgesHtml(badges) {
    return badges.map((b) => `<span class="diag-badge" data-kind="${esc(b.kind)}" data-value="${esc(b.raw)}"><b>${esc(b.label)}</b>${esc(b.value)}</span>`).join("");
  }

  function attemptsHtml(question) {
    const attempts = (question.attempts || []).filter((a) => a && typeof a === "object");
    if (!attempts.length) return '<p class="qa-a"><span class="qa-empty">未作答</span></p>';
    return `<div class="attempt-grid">${attempts.map((a) => {
      const kind = a.kind === "retry" ? "retry" : "first";
      return `<div class="attempt" data-kind="${kind}">
        <div class="attempt-head"><span class="attempt-label">${kind === "retry" ? "重答" : "首答"}</span><span class="attempt-score">${a.score != null ? esc(a.score) : "—"}</span>${kind === "retry" && a.delta != null ? `<span class="attempt-delta">${signed(a.delta)}</span>` : ""}</div>
        <p class="attempt-text">${a.answer ? esc(a.answer) : "—"}</p>
      </div>`;
    }).join("")}</div>`;
  }

  function anchorHtml(question) {
    const anchor = question.anchor && typeof question.anchor === "object" ? question.anchor : null;
    if (!anchor || !anchor.text) return "";
    const cover = Array.isArray(anchor.must_cover) ? anchor.must_cover.filter(Boolean).slice(0, 3) : [];
    return `<div class="better-answer"><div class="ba-label">更好的答法</div><p>${esc(anchor.text)}</p>${cover.length ? `<div class="anchor-list"><span>要点</span>${cover.map((c) => `<em>${esc(c)}</em>`).join("")}</div>` : ""}</div>`;
  }

  function qaCardsHtml(report) {
    const questions = (report.per_question || []).filter((q) => q && typeof q === "object");
    if (!questions.length) return '<p class="empty">没有逐题数据。</p>';
    return `<div class="qa-list stagger">${questions.map((q, i) => {
      const index = q.index != null ? q.index : i + 1;
      const ev = q.evaluation && typeof q.evaluation === "object" ? q.evaluation : {};
      const rel = ev.relevance && typeof ev.relevance === "object" ? ev.relevance : {};
      const badges = diagBadges(q, report);
      const missing = Array.isArray(rel.missing) ? rel.missing.filter(Boolean) : [];
      const seconds = numOrNull(q.duration_s);
      return `<div class="qa-card" data-index="${esc(index)}" style="--i:${i}">
        <div class="qa-top"><div class="qa-q">${esc(index)}. ${esc(q.question || "")}</div><div class="qa-time">${seconds === null ? "" : `${Math.round(seconds)} 秒`}</div></div>
        ${badges.length ? `<div class="diag-badges">${badgesHtml(badges)}</div>` : ""}
        ${rel.what_asked || rel.what_answered ? `<div class="diag-ask">${rel.what_asked ? `<span class="ask-k">问</span>${esc(rel.what_asked)}` : ""}${rel.what_answered ? `<span class="ask-k">答</span>${esc(rel.what_answered)}` : ""}</div>` : ""}
        ${attemptsHtml(q)}
        ${anchorHtml(q)}
        ${missing.length ? `<div class="missing-points"><b>缺：</b>${missing.map((m) => esc(m)).join("、")}</div>` : ""}
        ${q.advice ? `<div class="diag-advice">${esc(q.advice)}</div>` : ""}
      </div>`;
    }).join("")}</div>`;
  }

  function legacyQaHtml(report) {
    const qa = (report.qa || []).filter((q) => q && typeof q === "object");
    if (!qa.length) return '<p class="empty">没有逐题数据。</p>';
    return `<div class="qa-list stagger">${qa.map((q, i) => `<div class="qa-card" style="--i:${i}">
      <div class="qa-top"><div class="qa-q">${i + 1}. ${esc(q.question || "")}</div><div class="qa-time">${q.duration_ms ? `${Math.round(q.duration_ms / 1000)} 秒` : ""}</div></div>
      <p class="qa-a">${q.answer ? esc(q.answer) : '<span class="qa-empty">未回答</span>'}</p>
    </div>`).join("")}</div>`;
  }

  function legacyDimsHtml(report) {
    const dims = (report.dimensions || []).filter((d) => d && typeof d === "object");
    if (!dims.length) return "";
    return `<div class="dim-list reveal">${dims.map((d, i) => {
      const v = Math.max(0, Math.min(100, Math.round(numOrNull(d.score) === null ? 0 : d.score)));
      return `<div class="dim-row" style="--w:${v}%;--i:${i}"><span class="dim-name">${esc(d.name || "")}</span><div class="dim-track"><i></i></div><span class="dim-score">${v}</span>${d.comment ? `<span class="dim-comment">${esc(d.comment)}${d.reference_only ? " · 仅参考" : ""}</span>` : ""}</div>`;
    }).join("")}</div>`;
  }

  function eventsHtml(report) {
    const events = (report.events || []).filter((e) => e && typeof e === "object");
    return events.length
      ? `<ul class="events">${events.map((e) => `<li><b>${esc(evLabel(e.kind))}</b><span>${esc(e.detail || "")}</span></li>`).join("")}</ul>`
      : '<p class="empty">没有记录事件。</p>';
  }

  function transcriptHtml(report) {
    const transcript = (report.transcript || []).filter((t) => t && typeof t === "object");
    return transcript.length
      ? `<div class="transcript">${transcript.map((t) => `<p><b>${t.role === "agent" ? "面试官" : "我"}：</b>${esc(t.text)}</p>`).join("")}</div>`
      : "";
  }

  function expressionHtml(report) {
    const e = report.expression;
    if (!e || typeof e !== "object") return "";
    const parts = [];
    if (e.speed_cpm) parts.push(`语速 ${e.speed_cpm} 字/分`);
    if (e.long_pause_per_min != null) parts.push(`长停顿 ${e.long_pause_per_min} 次/分`);
    if (e.f0_std_st) parts.push(`音高波动 ${e.f0_std_st} 半音`);
    if (e.rms_cv != null) parts.push(`音量波动 ${e.rms_cv}`);
    if (!parts.length) return "";
    return `<p class="empty">${esc(parts.join(" · "))}（仅参考，不计分）</p>`;
  }

  function nextCardHtml(report) {
    const focus = report.next_focus && typeof report.next_focus === "object" ? report.next_focus : null;
    if (!focus || (!focus.title && !focus.drill)) {
      return `<div class="next-card"><p>${esc(report.summary || "先把结论说在前面，再展开。")}</p></div>`;
    }
    const evidence = Array.isArray(focus.evidence) ? focus.evidence.filter(Boolean).slice(0, 3) : [];
    return `<div class="next-card">
      <div class="next-label">下一场只练一件事</div>
      ${focus.title ? `<h3>${esc(focus.title)}</h3>` : ""}
      ${focus.why ? `<p>${esc(focus.why)}</p>` : ""}
      ${focus.drill ? `<p class="next-drill">${esc(focus.drill)}</p>` : ""}
      ${evidence.length ? `<div class="next-evidence">${evidence.map((e) => `<span>${esc(e)}</span>`).join("")}</div>` : ""}
    </div>`;
  }

  function metaBits(report, role) {
    return [
      role,
      report.questions_asked ? `${report.questions_asked} 个问题` : "",
      report.answers ? `${report.answers} 次回答` : "",
      report.duration_sec ? clock(report.duration_sec) : "",
      sourceLabel(report.source),
    ].filter(Boolean);
  }

  function renderV2(report, session, role) {
    $("#content").innerHTML = `
      <section class="section">
        <div class="section-head"><span class="section-index">01 / 03</span><h2>这场结论</h2></div>
        ${scoreLineHtml(report, false)}
        <div class="score-meta">${metaBits(report, role).map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        ${blockListHtml(report.blocks)}
        ${factLines(report)}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">02 / 03</span><h2>逐题诊断</h2></div>
        ${qaCardsHtml(report)}
        <div class="section-head" style="margin-top:28px"><span class="section-index">事件</span><h2>面试现场</h2></div>
        ${eventsHtml(report)}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">03 / 03</span><h2>下一场</h2></div>
        ${nextCardHtml(report)}
        ${transcriptHtml(report) ? `<div class="section-head" style="margin-top:28px"><span class="section-index">逐字稿</span><h2>原话</h2></div>${transcriptHtml(report)}` : ""}
        ${expressionHtml(report) ? `<div class="section-head" style="margin-top:28px"><span class="section-index">声音</span><h2>参考</h2></div>${expressionHtml(report)}` : ""}
      </section>`;
  }

  function renderLegacy(report, session, role) {
    document.title = `小场面 · ${role} · 面试复盘`;
    $("#content").innerHTML = `
      <section class="section">
        <div class="section-head"><span class="section-index">01 / 03</span><h2>这场结论</h2></div>
        <div class="legacy-stamp">旧版复盘 · 评分标准已更新</div>
        <p class="legacy-note">这份复盘来自旧版评分（内容 / 结构 / 流畅 / 表达），仅作历史记录，不与新版分数比较。</p>
        ${scoreLineHtml(report, false)}
        <div class="score-meta">${metaBits(report, role).map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        ${legacyDimsHtml(report)}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">02 / 03</span><h2>逐题</h2></div>
        ${legacyQaHtml(report)}
        <div class="section-head" style="margin-top:28px"><span class="section-index">事件</span><h2>面试现场</h2></div>
        ${eventsHtml(report)}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">03 / 03</span><h2>说明</h2></div>
        <div class="next-card"><p>${esc(report.summary || "旧版复盘仅作历史记录。")}</p></div>
        ${transcriptHtml(report) ? `<div class="section-head" style="margin-top:28px"><span class="section-index">逐字稿</span><h2>原话</h2></div>${transcriptHtml(report)}` : ""}
        ${expressionHtml(report) ? `<div class="section-head" style="margin-top:28px"><span class="section-index">声音</span><h2>参考</h2></div>${expressionHtml(report)}` : ""}
      </section>`;
  }

  function renderInsufficient(report, session, role) {
    const anchors = (report.per_question || []).filter((q) => q && typeof q === "object" && q.anchor && q.anchor.text);
    $("#content").innerHTML = `
      <section class="section">
        <div class="section-head"><span class="section-index">01 / 03</span><h2>这场结论</h2></div>
        ${scoreLineHtml(report, true)}
        <div class="score-meta">${metaBits(report, role).map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        ${anchors.length ? `<div class="section-head" style="margin-top:26px"><span class="section-index">先看</span><h2>这几题</h2></div>${anchors.map((q, i) => `<div class="qa-card reveal"><div class="qa-top"><div class="qa-q">${esc(q.index != null ? q.index : i + 1)}. ${esc(q.question || "")}</div></div>${anchorHtml(q)}</div>`).join("")}` : ""}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">02 / 03</span><h2>逐题</h2></div>
        ${legacyQaHtml(report)}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">03 / 03</span><h2>下一场</h2></div>
        <div class="next-card"><p>先完整回答 2–3 个问题，再跑一场就能看到分数。</p></div>
      </section>`;
  }

  function renderUnknown(report, session, role) {
    $("#content").innerHTML = `
      <section class="section">
        <div class="section-head"><span class="section-index">—</span><h2>无法读取这份复盘</h2></div>
        <p class="empty">这场记录还在，但复盘内容没有保存在本机，或已经损坏。${report && report.score != null ? `原始分数：${esc(report.score)}` : ""}</p>
      </section>`;
  }

  function render(data) {
    const report = data.report || {};
    const session = data.session || {};
    const role = session.role || "模拟面试";
    const kind = reportKind(report);
    $("#mast-kicker").textContent = `小场面 · 面试复盘 · ${dateText(session.created_at)}`;
    $("#report-title").textContent = "面试复盘";
    $("#report-dek").textContent = report.summary || (kind === "insufficient" ? "样本不足，本次不评分。" : "结果仅作参考。");
    if (kind === "v2") renderV2(report, session, role);
    else if (kind === "insufficient") renderInsufficient(report, session, role);
    else if (kind === "legacy") renderLegacy(report, session, role);
    else renderUnknown(report, session, role);
    document.title = `小场面 · ${role} · 面试复盘`;
  }

  let scoreStarted = false;

  function animateScore() {
    const el = $("#score-big");
    if (!el || scoreStarted) return;
    scoreStarted = true;
    const target = Number(el.dataset.score) || 0;
    if (reduced.matches) { el.textContent = String(target); el.classList.add("in"); return; }
    el.classList.add("in");
    const start = performance.now();
    const dur = 900;
    const tick = (now) => {
      const p = Math.min(1, (now - start) / dur);
      const eased = 1 - Math.pow(1 - p, 3);
      el.textContent = String(Math.round(target * eased));
      if (p < 1) requestAnimationFrame(tick);
      else el.textContent = String(target);
    };
    requestAnimationFrame(tick);
  }

  function initMotion() {
    const revealEls = $$(".reveal, .stagger, .dim-row, .next-card");
    if (reduced.matches) {
      revealEls.forEach((el) => el.classList.add("in"));
      $$(".dim-row").forEach((el) => el.classList.add("in"));
      animateScore();
    } else if ("IntersectionObserver" in window) {
      const io = new IntersectionObserver((entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) return;
          const el = entry.target;
          el.classList.add("in");
          if (el.classList.contains("score-line") || el.querySelector("#score-big")) animateScore();
          io.unobserve(el);
        });
      }, { threshold: 0.14, rootMargin: "0px 0px -6% 0px" });
      revealEls.forEach((el) => io.observe(el));
      // score may be above the fold / already visible
      const score = $("#score-big");
      if (score) {
        const r = score.getBoundingClientRect();
        if (r.top < window.innerHeight * 0.9) animateScore();
      }
    } else {
      revealEls.forEach((el) => el.classList.add("in"));
      animateScore();
    }

    const progress = $("#reading-progress");
    const onScroll = () => {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      const p = max > 0 ? window.scrollY / max : 0;
      progress.style.width = `${Math.min(100, Math.max(0, p * 100))}%`;
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    onScroll();
  }

  function renderShareError(message) {
    $("#mast-kicker").textContent = "小场面 · 面试复盘";
    $("#report-title").textContent = "这份复盘不在这台电脑上";
    $("#report-dek").textContent = message;
    $("#content").innerHTML = `
      <section class="share-empty">
        <p class="share-empty-kicker">本地优先</p>
        <h2>复盘只保存在生成它的那台电脑</h2>
        <p>这条分享链接没有对应的本机记录，或记录已被删除。请回到小场面查看历史，或重新生成分享链接。</p>
        <p><a class="quiet-link" href="/">← 返回小场面</a></p>
      </section>`;
  }

  async function load() {
    const params = new URLSearchParams(location.search);
    const sid = params.get("session");
    const demo = params.get("demo") === "1";
    if (!sid) {
      if (demo) {
        render(DEMO);
        $("#report-dek").textContent = "演示数据，不是真实面试记录。";
        $("#mast-kicker").textContent = "小场面 · 演示复盘";
        initMotion();
        return;
      }
      renderShareError("没有指定面试记录。");
      return;
    }
    try {
      const resp = await fetch(`/api/sessions/${encodeURIComponent(sid)}/report`);
      if (!resp.ok) throw new Error("HTTP " + resp.status);
      const body = await resp.json();
      if (!body.report) throw new Error("no report");
      render({ session: body.session || {}, report: body.report });
      initMotion();
    } catch (e) {
      renderShareError("没有找到这条本地记录，或本地服务没有启动。");
    }
  }

  document.addEventListener("DOMContentLoaded", load);
})();
