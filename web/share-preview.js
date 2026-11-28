(function () {
  const $ = (id) => document.getElementById(id);
  const params = new URLSearchParams(location.search);
  const sid = params.get("session") || "";
  let detail = null;

  function esc(value) {
    return String(value == null ? "" : value).replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function opts() {
    const out = {};
    document.querySelectorAll("[data-opt]").forEach((el) => { out[el.dataset.opt] = !!el.checked; });
    return out;
  }

  function render() {
    if (!detail) return;
    const report = detail.report || {};
    const session = detail.session || {};
    const o = opts();
    const focus = report.next_focus || {};
    $("sp-date").textContent = `${o.role ? (session.role || "面试复盘") : "面试复盘"} · ${new Date((session.created_at || Date.now() / 1000) * 1000).toLocaleDateString("zh-CN")}`;
    $("sp-focus").textContent = focus.title || "先把一件经历说清楚";
    $("sp-why").textContent = focus.why || focus.drill || "";
    $("sp-meta").hidden = !o.meta;
    if (o.meta) {
      const qa = Array.isArray(report.qa) ? report.qa : [];
      const answered = qa.filter((q) => String(q && q.answer || "").trim()).length;
      const minutes = Math.max(1, Math.round(Number(report.duration_sec || session.duration_sec || 0) / 60));
      $("sp-meta").textContent = `本场 ${minutes} 分钟 · ${qa.length} 题 · ${answered} 题有回答`;
    }
    $("sp-score").hidden = !o.score;
    if (o.score) {
      const score = report.score;
      $("sp-score").innerHTML = score == null
        ? "<b>—</b><span>样本不足，本次不评分</span>"
        : `<b>${esc(score)}</b><span>${esc((report.score_band || {}).label || "")} · 结果仅作参考</span>`;
    }
    $("sp-dims").hidden = !o.dimensions;
    if (o.dimensions) {
      const blocks = Array.isArray(report.blocks) ? report.blocks.slice(0, 3) : [];
      $("sp-dims").innerHTML = blocks.map((b) => {
        const score = Math.max(0, Math.min(100, Number(b.score) || 0));
        return `<div class="sp-dim"><span>${esc(b.name || b.key || "")}</span><i><b style="width:${score}%"></b></i><strong>${b.score == null ? "—" : esc(b.score)}</strong></div>`;
      }).join("") || "<span>暂无维度分数</span>";
    }
    $("sp-questions").hidden = !o.questions;
    if (o.questions) {
      const qa = Array.isArray(report.qa) ? report.qa.slice(0, 3) : [];
      $("sp-questions").innerHTML = `<b>逐题摘要</b>${qa.map((q, i) => {
        const answer = String(q.answer || "").replace(/\s+/g, " ").slice(0, 70);
        return `<div class="sp-q">Q${i + 1} ${esc(q.question || "")}<br>${esc(answer || "（未回答）")}</div>`;
      }).join("") || "<div>暂无逐题内容</div>"}`;
    }
  }

  async function load() {
    if (!sid) { $("sp-status").textContent = "缺少复盘编号"; return; }
    try {
      const resp = await fetch(`/api/sessions/${encodeURIComponent(sid)}/report`, { cache: "no-store" });
      const data = await resp.json();
      if (!resp.ok || !data.ok || !data.report) throw new Error(data.message || "没有可分享的复盘");
      detail = data;
      render();
      scheduleExactPreview();
    } catch (e) {
      $("sp-status").textContent = "读取失败：" + (e.message || "请稍后重试");
    }
  }

  let previewTimer = null;
  let previewBusy = false;
  let previewAgain = false;

  async function refreshExactPreview() {
    if (!sid) return;
    if (previewBusy) { previewAgain = true; return; }
    previewBusy = true;
    try {
      const resp = await fetch(`/api/sessions/${encodeURIComponent(sid)}/share-image`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(opts()),
      });
      const data = await resp.json();
      if (resp.ok && data.ok) {
        const img = $("sp-output");
        img.src = data.url + "?t=" + Date.now();
        img.hidden = false;
        $("sp-paper").hidden = true;
      }
    } catch (e) { /* keep the approximate preview if generation fails */ }
    finally {
      previewBusy = false;
      if (previewAgain) { previewAgain = false; refreshExactPreview(); }
    }
  }

  function scheduleExactPreview() {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(refreshExactPreview, 180);
  }

  async function generate() {
    if (!sid) return;
    const btn = $("sp-generate");
    btn.disabled = true;
    btn.textContent = "正在生成…";
    $("sp-status").textContent = "";
    try {
      const resp = await fetch(`/api/sessions/${encodeURIComponent(sid)}/share-image`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(opts()),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) throw new Error(data.message || "生成失败");
      const dl = $("sp-download");
      dl.href = data.url;
      dl.download = `小场面-面试复盘-${sid}.png`;
      dl.hidden = false;
      dl.textContent = "下载 PNG";
      const img = $("sp-output");
      if (img) { img.src = data.url + "?t=" + Date.now(); img.hidden = false; $("sp-paper").hidden = true; }
      $("sp-status").textContent = "已生成，可下载。原图仍只在本机。";
    } catch (e) {
      $("sp-status").textContent = "生成失败：" + (e.message || "请重试");
    } finally {
      btn.disabled = false;
      btn.textContent = "重新生成";
    }
  }

  document.querySelectorAll("[data-opt]").forEach((el) => el.addEventListener("change", () => { render(); scheduleExactPreview(); }));
  $("sp-generate").addEventListener("click", generate);
  $("sp-back").addEventListener("click", (e) => {
    e.preventDefault();
    if (params.get("embedded") === "1" && window.parent !== window) {
      window.parent.postMessage({ type: "xcm-share-close" }, location.origin);
    } else {
      history.back();
    }
  });
  load();
})();
