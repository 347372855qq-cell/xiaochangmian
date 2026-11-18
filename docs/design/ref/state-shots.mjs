/**
 * state-shots.mjs —— S4 六个边界态截图
 *
 * 用法：node docs/design/ref/state-shots.mjs http://127.0.0.1:8765/
 *
 * 只截「界面状态」，不改产品代码。0 场 / 1 场 / 加载 / 接口失败 / 模型未配置
 * 通过 CDP 在页面脚本执行前替换 fetch 返回值得到；麦克风拒绝通过替换
 * getUserMedia 得到。演示数据不写进 web/，只存在于本次截图进程。
 */
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const OUT = path.resolve(HERE, "..", "visuals", "audit");
const BASE = (process.argv[2] || "http://127.0.0.1:8765/").replace(/\/?$/, "/");
const PORT = 9800 + Math.floor(Math.random() * 150);
const EDGE = process.env.EDGE_PATH || "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";

if (!fs.existsSync(EDGE)) {
  console.error("找不到 Edge：" + EDGE);
  process.exit(2);
}
fs.mkdirSync(OUT, { recursive: true });
const profile = path.join(process.env.TEMP || ".", "yf-state-" + Date.now());
const browser = spawn(EDGE, [
  "--headless=new", "--disable-gpu", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--no-first-run", "--no-default-browser-check",
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "about:blank"
], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForBrowser() {
  for (let i = 0; i < 80; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return;
    } catch {}
    await sleep(250);
  }
  throw new Error("浏览器没有起来");
}

const now = Math.floor(Date.now() / 1000);
const one = {
  id: 9001, created_at: now - 86400, role: "产品经理", duration_sec: 720,
  end_reason: "completed", status: "scored", report_available: true,
  report_version: 2, legacy: false, score: 66,
  score_band: { key: "close", label: "接近要求", lo: 65, hi: 74 },
  blocks: [{ key: "got_it", name: "答对没", score: 62 }],
  training_line: 70, difficulty: 3, source: "rules", insufficient: false, delta: 4
};

const stub = (body) => `(() => {
  const real = window.fetch.bind(window);
  const json = (v) => Promise.resolve(new Response(JSON.stringify(v), { headers: { "Content-Type": "application/json" } }));
  window.fetch = (input, init) => {
    const u = String(input && input.url ? input.url : input);
    ${body}
    return real(input, init);
  };
})();`;

const scenarios = [
  {
    name: "s4-0",
    label: "0 场",
    script: stub(`if (u.includes("/api/sessions?limit=6")) return json({ ok: true, items: [], total: 0, block_defs: [] });
    if (u.includes("/api/sessions?limit=1")) return json({ ok: true, items: [], total: 0, block_defs: [] });
    if (u.includes("/api/focus")) return json({ ok: true, latest: null });`),
    after: async (ev) => ev(`document.querySelector('#start-trend-empty').textContent`)
  },
  {
    name: "s4-1",
    label: "1 场",
    script: stub(`if (u.includes("/api/sessions?limit=6")) return json({ ok: true, items: [${JSON.stringify(one)}], total: 1, block_defs: [] });
    if (u.includes("/api/sessions?limit=1")) return json({ ok: true, items: [${JSON.stringify(one)}], total: 1, block_defs: [] });
    if (u.includes("/api/focus")) return json({ ok: true, latest: { focus: { title: "先把一件经历说清楚", why: "回答时先给结论，再展开过程。" }, session: { created_at: ${one.created_at} } } });`),
    after: async (ev) => ev(`document.querySelector('#start-trend-empty').textContent`)
  },
  {
    name: "s4-loading",
    label: "加载",
    script: stub(`if (u.includes("/api/bootstrap")) return new Promise(() => {});
    if (u.includes("/api/sessions?limit=6")) return new Promise(() => {});
    if (u.includes("/api/sessions?limit=1")) return new Promise(() => {});
    if (u.includes("/api/focus")) return new Promise(() => {});`),
    after: async (ev) => ev(`document.querySelector('#asr-ready-text').textContent + " | " + document.querySelector('#start-hint').textContent`)
  },
  {
    name: "s4-error",
    label: "接口失败",
    script: stub(`if (u.includes("/api/bootstrap")) return Promise.reject(new Error("offline"));
    if (u.includes("/api/settings")) return Promise.reject(new Error("offline"));
    if (u.includes("/api/profile")) return Promise.reject(new Error("offline"));
    if (u.includes("/api/health")) return Promise.reject(new Error("offline"));
    if (u.includes("/api/sessions")) return Promise.reject(new Error("offline"));
    if (u.includes("/api/focus")) return Promise.reject(new Error("offline"));`),
    after: async (ev) => ev(`(document.querySelector('#error-banner').className + " | " + document.querySelector('#error-msg').textContent)`)
  },
  {
    name: "s4-no-llm",
    label: "模型未配置",
    script: stub(`if (u.includes("/api/bootstrap")) return real(input, init).then(async (r) => {
      const d = await r.clone().json();
      if (d && d.settings && d.settings.llm) { d.settings.llm.has_key = false; d.settings.llm.api_key = ""; }
      return new Response(JSON.stringify(d), { headers: { "Content-Type": "application/json" } });
    });`),
    after: async (ev) => ev(`document.querySelector('#llm-badge').textContent + " | " + document.querySelector('#start-hint').textContent`)
  },
  {
    name: "s4-mic-denied",
    label: "麦克风拒绝",
    script: `(() => {
      const deny = () => Promise.reject(new DOMException("Permission denied", "NotAllowedError"));
      if (navigator.mediaDevices) {
        navigator.mediaDevices.getUserMedia = deny;
        navigator.mediaDevices.enumerateDevices = () => Promise.resolve([]);
      }
    })();`,
    after: async (ev) => {
      await ev(`document.querySelector('#btn-setup').click()`);
      await sleep(400);
      await ev(`document.querySelector('#btn-mic-test').click()`);
      await sleep(900);
      return ev(`document.querySelector('#mic-hint').textContent`);
    }
  }
];

async function main() {
  await waitForBrowser();
  const list = await (await fetch(`http://127.0.0.1:${PORT}/json/list`)).json();
  const page = list.find((t) => t.type === "page");
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  let id = 0;
  const pending = new Map();
  ws.addEventListener("message", (e) => {
    const m = JSON.parse(e.data);
    if (!m.id || !pending.has(m.id)) return;
    const p = pending.get(m.id);
    pending.delete(m.id);
    m.error ? p.reject(new Error(JSON.stringify(m.error))) : p.resolve(m.result);
  });
  await new Promise((res, rej) => { ws.addEventListener("open", res); ws.addEventListener("error", rej); });
  const send = (method, params = {}) => new Promise((res, rej) => {
    const mid = ++id;
    pending.set(mid, { resolve: res, reject: rej });
    ws.send(JSON.stringify({ id: mid, method, params }));
  });
  const ev = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true, userGesture: true });
    if (r.exceptionDetails) return "JS_ERROR " + JSON.stringify(r.exceptionDetails).slice(0, 200);
    return r.result.value;
  };
  await send("Page.enable");
  await send("Runtime.enable");
  await send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

  for (const s of scenarios) {
    const added = await send("Page.addScriptToEvaluateOnNewDocument", { source: s.script });
    await send("Page.navigate", { url: BASE });
    await sleep(1400);
    const detail = await s.after(ev);
    const shot = await send("Page.captureScreenshot", { format: "png", fromSurface: true });
    fs.writeFileSync(path.join(OUT, `${s.name}.png`), Buffer.from(shot.data, "base64"));
    console.log(`${s.label} -> ${s.name}.png | ${detail}`);
    await send("Page.removeScriptToEvaluateOnNewDocument", { identifier: added.identifier });
  }
  ws.close();
  browser.kill();
  process.exit(0);
}

main().catch((e) => {
  console.error(e.message || e);
  try { browser.kill(); } catch {}
  process.exit(2);
});
