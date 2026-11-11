/* 面镜 · 面试复盘分享页（自有实现，MIT）
   Motion: one-shot entrance + scroll reveal; no loops, no scroll-jacking. */
(() => {
  "use strict";

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");

  const DEMO = {
    session: { role: "AI 产品经理", created_at: 0 },
    report: {
      insufficient: false,
      score: 63,
      duration_sec: 676,
      questions_asked: 6,
      answers: 6,
      total_chars: 980,
      filler_total: 14,
      dimensions: [
        { name: "内容", score: 58, comment: "例子偏短；Q2/Q4 没有答到题目问的点。" },
        { name: "结构", score: 68, comment: "结论出现得偏晚，部分题先讲过程。" },
        { name: "流畅", score: 72, comment: "填充词 1.4 次/百字。" },
        { name: "表达", score: 61, comment: "语速 246 字/分；长停顿 1.8 次/分。" },
      ],
      summary: "这场主要问题不是内容深度，是 6 题里 2 题答偏、1 题漏线索。下一场先练：先回答问题，再展开。",
      events: [
        { kind: "interrupt", detail: "候选人说了 28 秒后被打断" },
        { kind: "probe", detail: "追问需求边界" },
        { kind: "end", detail: "面试官结束" },
      ],
      qa: [
        { question: "需求边界怎么定、怎么验收？", answer: "我抓了一个 bug……", duration_ms: 118000 },
        { question: "你怎么和研发对齐？", answer: "我平时会和 AI 对齐……", duration_ms: 86000 },
        { question: "6 条边界是哪 6 条？", answer: "这个我记不清了。", duration_ms: 42000 },
      ],
      transcript: [
        { role: "agent", text: "先简单介绍一下你自己。" },
        { role: "user", text: "我有三年 SaaS 产品经验。" },
      ],
      expression: { speed_cpm: 246, long_pause_per_min: 1.8, f0_std_st: 2.2 },
      source: "rules",
      disclaimer: "训练参考，不是能力判定，也不是录用结论。",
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

  function render(data) {
    const report = data.report || {};
    const session = data.session || {};
    const role = session.role || "模拟面试";
    const insufficient = !!report.insufficient;
    const score = report.score == null ? null : Math.round(report.score);
    const dims = report.dimensions || [];
    const qa = report.qa || [];
    const events = report.events || [];
    const transcript = report.transcript || [];
    const metaBits = [
      role,
      `${report.questions_asked || 0} 个问题`,
      `${report.answers || 0} 次回答`,
      clock(report.duration_sec),
      report.source === "llm" ? "模型评估" : "规则估算",
    ];

    $("#mast-kicker").textContent = `MIRROR INTERVIEW · 面试复盘 · ${dateText(session.created_at)}`;
    $("#report-title").textContent = insufficient ? "面试复盘" : "面试复盘";
    $("#report-dek").textContent = report.summary || (insufficient ? "样本不足，本次不评分。" : "训练参考，不是能力判定。");

    const scoreHtml = insufficient
      ? `<div class="score-line reveal"><div class="score-big">—</div><div class="score-side"><div class="score-band">样本不足 · 不评分</div><div class="score-note">${esc(report.reason || "有效信息不足")}<br>至少完整回答 2 个问题、通话 90 秒以上才会计分。</div></div></div>`
      : `<div class="score-line reveal"><div class="score-big" id="score-big" data-score="${score}">0</div><div class="score-side"><div class="score-band">训练参考 · 不是能力判定</div><div class="score-note">${esc(report.disclaimer || "")}</div></div></div>`;

    const dimsHtml = dims.length
      ? `<div class="dim-list reveal">${dims.map((d, i) => {
          const v = Math.max(0, Math.min(100, Math.round(d.score || 0)));
          return `<div class="dim-row" style="--w:${v}%;--i:${i}"><span class="dim-name">${esc(d.name || "")}</span><div class="dim-track"><i></i></div><span class="dim-score">${v}</span>${d.comment ? `<span class="dim-comment">${esc(d.comment)}</span>` : ""}</div>`;
        }).join("")}</div>`
      : "";

    const qaHtml = qa.length
      ? `<div class="qa-list stagger">${qa.map((q, i) => `<div class="qa-card" style="--i:${i}">
          <div class="qa-top"><div class="qa-q">${i + 1}. ${esc(q.question || "")}</div><div class="qa-time">${q.duration_ms ? Math.round(q.duration_ms / 1000) + " 秒" : ""}</div></div>
          <p class="qa-a">${q.answer ? esc(q.answer) : '<span class="qa-empty">未回答</span>'}</p>
        </div>`).join("")}</div>`
      : '<p class="empty">没有逐题数据。</p>';

    const eventsHtml = events.length
      ? `<ul class="events">${events.map((e) => `<li><b>${esc(evLabel(e.kind))}</b><span>${esc(e.detail || "")}</span></li>`).join("")}</ul>`
      : '<p class="empty">没有记录事件。</p>';

    const transcriptHtml = transcript.length
      ? `<div class="transcript">${transcript.map((t) => `<p><b>${t.role === "agent" ? "面试官" : "我"}：</b>${esc(t.text)}</p>`).join("")}</div>`
      : "";

    const advice = report.summary || "下一场只练一件事：先回答问题，再展开。";
    $("#content").innerHTML = `
      <section class="section">
        <div class="section-head"><span class="section-index">01 / 03</span><h2>这场结论</h2></div>
        ${scoreHtml}
        <div class="score-meta">${metaBits.map((x) => `<span>${esc(x)}</span>`).join("")}</div>
        ${dimsHtml}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">02 / 03</span><h2>逐题诊断</h2></div>
        ${qaHtml}
        <div class="section-head" style="margin-top:28px"><span class="section-index">事件</span><h2>面试现场</h2></div>
        ${eventsHtml}
      </section>
      <section class="section">
        <div class="section-head"><span class="section-index">03 / 03</span><h2>下一场</h2></div>
        <div class="next-card">${report.summary ? `<div class="next-label">NEXT TAKE</div><p>${esc(advice)}</p>` : `<p>${esc(advice)}</p>`}</div>
        ${transcriptHtml ? `<div class="section-head" style="margin-top:28px"><span class="section-index">逐字稿</span><h2>原话</h2></div>${transcriptHtml}` : ""}
      </section>`;

    document.title = `${role} · 面试复盘`;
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

  async function load() {
    const sid = new URLSearchParams(location.search).get("session");
    let data = DEMO;
    if (sid) {
      try {
        const resp = await fetch(`/api/sessions/${encodeURIComponent(sid)}/report`);
        if (!resp.ok) throw new Error("HTTP " + resp.status);
        const body = await resp.json();
        if (!body.report) throw new Error("no report");
        data = { session: body.session || {}, report: body.report };
      } catch (e) {
        // A share page opened from a demo/offline session still renders a sample.
        data = DEMO;
      }
    }
    render(data);
    initMotion();
  }

  document.addEventListener("DOMContentLoaded", load);
})();
