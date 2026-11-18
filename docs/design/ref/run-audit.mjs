/**
 * run-audit.mjs —— 像素验收跑批
 *
 * 用法：
 *   node docs/design/ref/run-audit.mjs http://127.0.0.1:8765/
 *   node docs/design/ref/run-audit.mjs http://127.0.0.1:8905/start-page.html --out docs/design/visuals/audit --prefix ref
 *
 * 做的事：起一个无头 Edge → 在 1440×900 / 1280×800 / 390×844 分别打开页面
 *        → 注入 docs/design/ui-audit.js → 跑 uiAudit() → 存截图 + audit.json
 * 退出码：任一视口 fail > 0 时为 1（可直接当 CI 门禁）
 */
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const AUDIT = path.resolve(HERE, "..", "ui-audit.js");

const args = process.argv.slice(2);
const url = args[0];
if (!url) {
  console.error("用法: node run-audit.mjs <url> [--out <dir>] [--prefix <name>] [--selector <sel>]");
  process.exit(2);
}
const opt = (name, fallback) => {
  const i = args.indexOf(`--${name}`);
  return i > -1 && args[i + 1] ? args[i + 1] : fallback;
};
const OUT = path.resolve(process.cwd(), opt("out", "docs/design/visuals/audit"));
const PREFIX = opt("prefix", "audit");
const SELECTOR = opt("selector", "");
const PORT = 9500 + Math.floor(Math.random() * 300);
const WIDTHS = [
  { w: 1440, h: 900 },
  { w: 1280, h: 800 },
  { w: 390, h: 844 }
];

const EDGE = process.env.EDGE_PATH ||
  "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
if (!fs.existsSync(EDGE)) {
  console.error("找不到 Edge：" + EDGE + "（用 EDGE_PATH 指定路径）");
  process.exit(2);
}

fs.mkdirSync(OUT, { recursive: true });
const profile = path.join(process.env.TEMP || ".", "yf-audit-" + Date.now());

const browser = spawn(EDGE, [
  "--headless=new", "--disable-gpu", "--hide-scrollbars",
  "--force-device-scale-factor=1", "--no-first-run", "--no-default-browser-check",
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`, "about:blank"
], { stdio: "ignore" });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForBrowser() {
  for (let i = 0; i < 60; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${PORT}/json/version`);
      if (r.ok) return;
    } catch {}
    await sleep(250);
  }
  throw new Error("浏览器没有起来（端口 " + PORT + "）");
}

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
  await new Promise((res, rej) => {
    ws.addEventListener("open", res);
    ws.addEventListener("error", rej);
  });
  const send = (method, params = {}) =>
    new Promise((res, rej) => {
      const mid = ++id;
      pending.set(mid, { resolve: res, reject: rej });
      ws.send(JSON.stringify({ id: mid, method, params }));
    });
  const ev = async (expression) => {
    const r = await send("Runtime.evaluate", {
      expression, returnByValue: true, awaitPromise: true, userGesture: true
    });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails).slice(0, 800));
    return r.result.value;
  };

  await send("Page.enable");
  await send("Runtime.enable");

  const auditSrc = fs.readFileSync(AUDIT, "utf8");
  const report = { url, at: new Date().toISOString(), viewports: {}, summary: { fail: 0, warn: 0 } };

  for (const { w, h } of WIDTHS) {
    await send("Emulation.setDeviceMetricsOverride", {
      width: w, height: h, deviceScaleFactor: 1, mobile: w < 500
    });
    await send("Page.navigate", { url });
    await sleep(1200);
    await ev(auditSrc);

    const result = await ev(
      `(() => {
        const r = uiAudit(${JSON.stringify(SELECTOR)});
        return {
          fail: r.stats.fail,
          warn: r.stats.warn,
          sizes: r.stats.sizes,
          textNodes: r.stats.textNodes,
          docH: document.documentElement.scrollHeight,
          overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
          fails: r.fail.slice(0, 30),
          warns: r.warn.slice(0, 15)
        };
      })()`
    );

    const shotName = `${PREFIX}-${w}.png`;
    const shot = await send("Page.captureScreenshot", { format: "png", fromSurface: true });
    fs.writeFileSync(path.join(OUT, shotName), Buffer.from(shot.data, "base64"));

    report.viewports[w] = { ...result, screenshot: path.join(OUT, shotName) };
    report.summary.fail += result.fail;
    report.summary.warn += result.warn;

    console.log(
      `${w}×${h}  fail=${result.fail}  warn=${result.warn}  ` +
      `字号=${result.sizes}  页面高=${result.docH}  横向溢出=${result.overflowX}`
    );
    (result.fails || []).slice(0, 10).forEach((f) =>
      console.log(`   ✗ ${f.code} ${f.value || ""} ${f.el ? "." + f.el : ""} ${String(f.text || "").slice(0, 30)}`)
    );
  }

  const jsonPath = path.join(OUT, `${PREFIX}-audit.json`);
  fs.writeFileSync(jsonPath, JSON.stringify(report, null, 2));
  console.log(`\n报告: ${jsonPath}`);
  console.log(`截图: ${OUT}\\${PREFIX}-{1440,1280,390}.png`);
  ws.close();
  browser.kill();
  process.exit(report.summary.fail > 0 ? 1 : 0);
}

main().catch((e) => {
  console.error(e.message || e);
  try { browser.kill(); } catch {}
  process.exit(2);
});
