(() => {
  const $ = (id) => document.getElementById(id);
  const KIND = { bug: "问题", idea: "建议", content: "题目反馈" };
  let appVersion = "";

  fetch("/api/health").then((r) => r.json()).then((d) => {
    if (d && d.version) appVersion = String(d.version);
  }).catch(() => {});

  // Back to the previous level, not always the product start page.
  // `from=ended&session=N` restores the ended screen with that report.
  (function wireBack() {
    const params = new URLSearchParams(location.search);
    const from = params.get("from") || "";
    const sid = params.get("session") || "";
    const back = $("fb-back");
    if (!back) return;
    if (from === "ended" && sid) {
      back.href = `/?return=ended&session=${encodeURIComponent(sid)}`;
      back.textContent = "← 返回上一级";
    } else if (from === "start") {
      back.href = "/";
    } else if (document.referrer && document.referrer.startsWith(location.origin) && history.length > 1) {
      back.href = "#";
      back.addEventListener("click", (event) => {
        event.preventDefault();
        history.back();
      });
    }
  })();

  function escapeHtml(text) {
    return String(text || "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
    }[c]));
  }

  function fmt(ts) {
    try {
      return new Date(ts * 1000).toLocaleString("zh-CN", {
        month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
      });
    } catch (e) {
      return "";
    }
  }

  async function loadSummary() {
    const summary = $("fb-summary");
    const recent = $("fb-recent");
    try {
      const data = await (await fetch("/api/feedback/summary")).json();
      const tags = data.by_tag || {};
      const labels = data.tag_labels || {};
      const parts = [];
      const tagText = Object.entries(tags)
        .filter(([, n]) => Number(n) > 0)
        .map(([key, n]) => `${labels[key] || key}×${n}`)
        .join("、");
      if (tagText) parts.push("题目反馈：" + tagText);
      if (data.questions) parts.push(`${data.questions} 道题有标签`);
      if (data.entries) parts.push(`${data.entries} 条文字反馈`);
      summary.textContent = parts.length ? parts.join(" · ") : "还没有反馈";
      recent.innerHTML = "";
      (data.recent || []).forEach((item) => {
        const li = document.createElement("li");
        li.innerHTML = `<b>${escapeHtml(KIND[item.kind] || item.kind)}</b><span>${escapeHtml(item.text).slice(0, 120)}</span> <time>${escapeHtml(fmt(item.created_at))}</time>`;
        recent.appendChild(li);
      });
      if (!(data.recent || []).length) {
        recent.innerHTML = "<li>暂无文字反馈</li>";
      }
    } catch (e) {
      summary.textContent = "暂时读不到本机反馈（服务未启动？）";
      recent.innerHTML = "";
    }
  }

  async function relayWeb3Forms(entry) {
    try {
      const cfgResp = await fetch("/api/feedback/config");
      const cfg = await cfgResp.json();
      if (!cfgResp.ok || !cfg.ok || !cfg.access_key) return false;
      const body = {
        access_key: cfg.access_key,
        subject: "小场面 · 用户反馈",
        from_name: "小场面",
        type: entry.kind,
        content: entry.text,
        page: entry.page || "feedback.html",
        app_version: entry.app_version || "",
        created_at: new Date().toISOString(),
      };
      const resp = await fetch("https://api.web3forms.com/submit", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify(body),
      });
      const result = await resp.json().catch(() => null);
      return !!(resp.ok && result && (result.success === true || result.success === "true"));
    } catch (e) {
      return false;
    }
  }

  async function save() {
    const text = $("fb-text").value.trim();
    const status = $("fb-status");
    if (!text) {
      status.textContent = "先写点内容";
      return;
    }
    status.textContent = "保存中…";
    try {
      const resp = await fetch("/api/feedback/entry", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: $("fb-kind").value,
          text,
          page: "feedback.html",
          app_version: appVersion,
        }),
      });
      const data = await resp.json();
      if (!resp.ok || !data.ok) {
        status.textContent = data.message || "保存失败";
        return;
      }
      $("fb-text").value = "";
      if (data.delivered) {
        status.textContent = "已提交，谢谢";
      } else if (data.delivery === "queued") {
        status.textContent = "已保存在本机，正在发送…";
        const sent = await relayWeb3Forms({
          kind: $("fb-kind").value,
          text,
          page: "feedback.html",
          app_version: appVersion,
        });
        status.textContent = sent ? "已发送，谢谢" : "已保存在本机，尚未发送";
      } else {
        status.textContent = "已提交";
      }
      if (!$("recent").hidden) await loadSummary();
    } catch (e) {
      status.textContent = "保存失败（服务未启动？）";
    }
  }

  $("fb-save").addEventListener("click", save);
  const recordsBtn = $("btn-feedback-records");
  if (recordsBtn) {
    recordsBtn.addEventListener("click", async () => {
      const section = $("recent");
      section.hidden = !section.hidden;
      if (!section.hidden) await loadSummary();
    });
  }
})();
