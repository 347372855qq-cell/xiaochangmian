/* 界面验收脚本（设计侧）
 * 用法：在 http://127.0.0.1:8765 的页面控制台粘贴本文件，运行 uiAudit()。
 * 只读，不改 DOM、不发请求。
 * 输出：{fail[], warn[], stats}；也可 console.table(uiAudit().rows)。
 */
(function () {
  const SCALE = [12, 13, 14, 16, 17, 20, 22, 26, 29, 34, 38, 42, 46, 54, 58, 72];
  const MIN_HIT = 44;

  const px = (v) => parseFloat(v) || 0;
  const rgb = (s) => {
    const m = String(s).match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(",").map((x) => parseFloat(x));
    return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
  };
  const lum = (c) => {
    const f = (v) => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    };
    return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
  };
  const blend = (top, bottom) => ({
    r: top.r * top.a + bottom.r * (1 - top.a),
    g: top.g * top.a + bottom.g * (1 - top.a),
    b: top.b * top.a + bottom.b * (1 - top.a),
    a: 1,
  });
  const ratio = (a, b) => {
    const la = lum(a), lb = lum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const bgOf = (el) => {
    let n = el, acc = null;
    while (n && n !== document.documentElement) {
      const c = rgb(getComputedStyle(n).backgroundColor);
      if (c && c.a > 0) {
        acc = acc ? blend(acc, c) : c;
        if (acc.a >= 1) return acc;
      }
      n = n.parentElement;
    }
    return acc && acc.a >= 1 ? acc : { r: 255, g: 255, b: 255, a: 1 };
  };
  const textEls = (root) =>
    [...root.querySelectorAll("*")].filter((e) => {
      if (["SCRIPT", "STYLE", "svg", "path"].includes(e.tagName)) return false;
      const cs = getComputedStyle(e);
      if (cs.display === "none" || cs.visibility === "hidden" || px(cs.opacity) === 0) return false;
      if (![...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) return false;
      const r = e.getBoundingClientRect();
      return r.width > 0 && r.height > 0;
    });

  function uiAudit(selector) {
    const root = document.querySelector(selector || ".screen.active") || document.body;
    const fail = [], warn = [], rows = [];
    const add = (level, code, el, msg, value) => {
      const rec = { level, code, msg, value, el: el ? (el.className || el.tagName).toString().slice(0, 40) : "", text: el ? el.textContent.trim().slice(0, 28) : "" };
      rows.push(rec);
      (level === "fail" ? fail : warn).push(rec);
    };

    // 1. 字号
    const sizes = {};
    textEls(root).forEach((e) => {
      const fs = px(getComputedStyle(e).fontSize);
      sizes[fs] = (sizes[fs] || 0) + 1;
      if (fs < 12) add("fail", "FS_MIN", e, "字号小于 12px", fs + "px");
      else if (!SCALE.includes(fs)) add("warn", "FS_SCALE", e, "字号不在五级表内", fs + "px");
    });
    const distinct = Object.keys(sizes).map(Number).sort((a, b) => a - b);
    if (distinct.length > 8) add("warn", "FS_COUNT", null, "同一屏字号种类过多", distinct.length + " 种");

    // 2. 可点区域
    root.querySelectorAll("button, a[href], [role=button], input[type=checkbox], select").forEach((e) => {
      const cs = getComputedStyle(e);
      if (cs.display === "none" || cs.visibility === "hidden") return;
      const r = e.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return;
      if (cs.position === "absolute" && r.width < 2) return;
      if (r.height < MIN_HIT - 0.5 || r.width < MIN_HIT - 0.5) {
        add("fail", "HIT", e, "可点区域小于 44×44", Math.round(r.width) + "×" + Math.round(r.height));
      }
    });

    // 3. 横向溢出
    const de = document.documentElement;
    if (de.scrollWidth > de.clientWidth + 1) add("fail", "OVERFLOW_X", null, "页面横向溢出", de.scrollWidth + ">" + de.clientWidth);
    root.querySelectorAll("*").forEach((e) => {
      const cs = getComputedStyle(e);
      if (cs.overflowX === "auto" || cs.overflowX === "scroll") return;
      if (e.scrollWidth > e.clientWidth + 2 && e.clientWidth > 0) add("warn", "CLIP_X", e, "内容被裁切", e.scrollWidth + ">" + e.clientWidth);
    });

    // 4. 空列（两栏以上网格里，一列内容高度远小于容器）
    root.querySelectorAll("*").forEach((e) => {
      const cs = getComputedStyle(e);
      if (!cs.display.includes("grid")) return;
      const cols = cs.gridTemplateColumns.split(" ").filter(Boolean);
      if (cols.length < 2 || cols.includes("repeat")) return;
      const box = e.getBoundingClientRect();
      if (box.height < 320) return;
      const kids = [...e.children].filter((c) => getComputedStyle(c).display !== "none");
      if (kids.length < 2) return;
      const hs = kids.map((c) => c.getBoundingClientRect().height);
      const minH = Math.min(...hs), maxH = Math.max(...hs);
      if (maxH > 0 && minH / maxH < 0.4) add("fail", "EMPTY_COL", e, "并列栏高度差过大（出现空洞）", Math.round(minH) + "/" + Math.round(maxH));
    });

    // 5. 对比度（近似：取最近的不透明背景）
    textEls(root).forEach((e) => {
      const cs = getComputedStyle(e);
      const fg = rgb(cs.color);
      if (!fg) return;
      const fgc = fg.a < 1 ? blend(fg, bgOf(e)) : fg;
      const bgc = bgOf(e);
      const fs = px(cs.fontSize), bold = parseInt(cs.fontWeight, 10) >= 700;
      const large = fs >= 24 || (fs >= 18.66 && bold);
      const need = large ? 3 : 4.5;
      const r = ratio(fgc, bgc);
      if (r < need) add("fail", "CONTRAST", e, "对比度不足（需 " + need + ":1）", r.toFixed(2) + ":1");
    });

    // 6. 同一屏主标题重复
    const heads = [...root.querySelectorAll("h1")].map((h) => h.textContent.trim());
    if (heads.length > 1) add("warn", "H1", null, "同屏多个 h1", heads.join(" / ").slice(0, 40));

    const stats = {
      root: root.id || root.className,
      sizes: distinct.map((s) => s + "px×" + sizes[s]).join(" "),
      textNodes: textEls(root).length,
      fail: fail.length,
      warn: warn.length,
    };
    return { stats, fail, warn, rows };
  }

  window.uiAudit = uiAudit;
  console.log("uiAudit() 已就绪。示例：uiAudit(); uiAudit('#drawer-report')");
})();
