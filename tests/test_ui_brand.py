"""T08 — brand contract: exact strings, icons, brand page, and a real-browser check.

Two layers, both task-owned:

1. **Static** — reads the shipped files and asserts the exact brand slot values from
   ``docs/brand/final/brand-spec.md``: titles/meta/OG/icon links, both lockups in
   ``index.html`` (setup + history), all three kickers, the share footer, the copy-only
   ``share.js`` / ``app.js`` literals, the brand page sections and claim wording, the
   no-pricing guard, PNG dimensions parsed from IHDR, the ICO directory sizes, the launcher
   rename, and README naming. Old-brand leftovers are rejected where the clean-cut policy
   (``S16``) says they must be gone.

2. **Browser** — serves ``web/`` from a private ``ThreadingHTTPServer`` and opens
   ``/brand.html`` in headless Edge at 1280x900 and 1920x1080 (via ``tests/cdp.py``):
   rendered ``h1``/slogan/sections/CTA/footer, no horizontal overflow, no JavaScript errors,
   no ``<script>`` on the page, plus HTTP 200 for the three icon assets. The setup page is
   opened from the same static server and checked for the new lockup/kicker/slogan/about
   link; its JS errors are **not** asserted because the static server has no ``/api`` routes
   (``tests/e2e.py`` covers the real server).

Run from the project root:

    python tests/test_ui_brand.py

Exit code 0 = every check passed. No network, no API key, no microphone.
"""
from __future__ import annotations

import asyncio
import re
import struct
import sys
import threading
import urllib.request
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
FINAL = ROOT / "docs" / "brand" / "final"
sys.path.insert(0, str(ROOT / "tests"))

for stream in (sys.stdout, sys.stderr):
    try:
        stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to GBK
    except (AttributeError, ValueError):
        pass

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, cond: bool, detail: str = "") -> bool:
    RESULTS.append((name, bool(cond), detail))
    print(("[PASS] " if cond else "[FAIL] ") + name + (f" — {detail}" if detail else ""))
    return bool(cond)


# ---------------------------------------------------------------------------
# Canonical strings — must equal docs/brand/final/brand-spec.md §2
# ---------------------------------------------------------------------------
BRAND_ZH = "小场面"
BRAND_EN = "XIAOCHANGMIAN"
LOGO_MARK = "/assets/brand/logo-96.webp"
SLOGAN = "练过了，都是小场面。"
DESCRIPTOR = "小场面·AI 语音面试"
META_DESC = (
    "小场面·AI 语音面试：跑在你自己电脑上的本地语音面试练习器。面试官会追问、打断、施压，"
    "练完有复盘和历史趋势。不用注册，记录和 Key 只在本机。"
)
INDEX_TITLE = "小场面·AI 语音面试"
INDEX_KICKER = "小场面 · 语音面试"
HISTORY_KICKER = "小场面 · 面试记录"
SHARE_TITLE = "小场面 · 面试复盘"
SHARE_KICKER = "小场面 · 面试复盘"
REPORT_HEADER = "# 小场面复盘"
SHEET_TOP = "小场面 · 面试复盘"
FOOTER_LOCKUP = "小场面"
END_CARD = "本轮结束，面试辛苦了。"
ABOUT_LINK = "关于小场面"
DISCLAIMER = "结果仅作参考"

# Claims that must appear verbatim on the brand page (brand-spec §6).
PRIVACY_CLAIMS = (
    "语音识别使用 Edge 的在线语音服务。",
    "面试记录、题库和复盘在本机。",
    "Key 用 Windows DPAPI 加密，只保存在本机。",
    "回答文字会发给你自己配置的模型服务，用来追问和评分。",
    "面试官语音由在线语音服务合成，合成结果缓存在本机。",
    "不是 100% 离线。",
)
FORBIDDEN_CLAIMS = (
    "完全离线",
    "录音绝不上传",
    "绝对安全",
    "云端同步",
    "自动备份",
    "没有任何人能看到",
    "保证提升",
    "包过",
)
PRICING_VOCAB = ("¥", "￥", "价格", "定价", "购买", "订阅", "支付", "套餐")
SPEC_SLOTS = (
    ("S1 BRAND_ZH", BRAND_ZH),
    ("S2 BRAND_EN", BRAND_EN),
    ("S3 SLOGAN", SLOGAN),
    ("S4 LOGO_MARK", LOGO_MARK),
    ("S5 POSITIONING", "一场真实的模拟面试，加一份能改的复盘。"),
    ("S6 INDEX_TITLE", INDEX_TITLE),
    ("S7 INDEX_KICKER", INDEX_KICKER),
    ("S7b HISTORY_KICKER", HISTORY_KICKER),
    ("S9 SHARE_TITLE", SHARE_TITLE),
    ("S10 SHARE_KICKER", "小场面 · 面试复盘 · ${date}"),
    ("S11 SHARE_TAB", "小场面 · ${role} · 面试复盘"),
    ("S12 FOOTER_LOCKUP", FOOTER_LOCKUP),
    ("S13 REPORT_HEADER", REPORT_HEADER),
    ("S14 SHEET_TOP", SHEET_TOP),
    ("S15 DISCLAIMER", DISCLAIMER),
    ("S17 END_CARD", END_CARD),
    ("S18 ABOUT_LINK", ABOUT_LINK),
)


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def strip_html_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    if data[:8] != b"\x89PNG\r\n\x1a\n" or len(data) < 24:
        return (0, 0)
    return struct.unpack(">II", data[16:24])


def ico_sizes(path: Path) -> set[tuple[int, int]]:
    data = path.read_bytes()
    if len(data) < 6:
        return set()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    if (reserved, kind) != (0, 1):
        return set()
    sizes = set()
    for index in range(count):
        entry = 6 + 16 * index
        if entry + 2 > len(data):
            return set()
        width, height = data[entry], data[entry + 1]
        sizes.add((width or 256, height or 256))
    return sizes


# ---------------------------------------------------------------------------
# 1. Static contract
# ---------------------------------------------------------------------------
def static_checks() -> None:
    index = read(WEB / "index.html")
    visible_index = strip_html_comments(index)
    share = read(WEB / "share.html")
    share_js = read(WEB / "share.js")
    app_js = read(WEB / "app.js")
    brand = read(WEB / "brand.html")
    privacy_page = read(WEB / "privacy.html")
    guide_page = read(WEB / "guide-api-key.html")
    feedback_page = read(WEB / "feedback.html")
    feedback_js = read(WEB / "feedback.js")
    spec = read(FINAL / "brand-spec.md")
    readme = read(ROOT / "README.md")

    # --- index head ---
    check("index/title", f"<title>{INDEX_TITLE}</title>" in index, INDEX_TITLE)
    check("index/meta-description", f'<meta name="description" content="{META_DESC}"' in index)
    check("index/meta-length", 60 <= len(META_DESC) <= 140, f"{len(META_DESC)} chars")
    check("index/theme-color", '<meta name="theme-color" content="#f3efe7" />' in index)
    for prop, value in (
        ("og:type", "website"),
        ("og:site_name", BRAND_ZH),
        ("og:title", INDEX_TITLE),
        ("og:description", META_DESC),
        ("og:locale", "zh_CN"),
    ):
        check(f"index/{prop}", f'<meta property="{prop}" content="{value}"' in index)
    check("index/no-og-image", "og:image" not in index, "no stable absolute URL for a local app")
    check("index/favicon-link", '<link rel="icon" href="/favicon-20261112.ico" sizes="any" />' in index)
    check("index/icon-192", 'sizes="192x192" href="/icon-192.png?v=20261112"' in index)
    check("index/icon-512", 'sizes="512x512" href="/icon-512.png?v=20261112"' in index)
    check("index/apple-touch", 'rel="apple-touch-icon" href="/icon-192.png?v=20261112"' in index)

    # --- lockups (setup + history) ---
    check("index/brand-logo-count", index.count('class="brand-logo"') == 2)
    check("index/brand-logo-src", index.count(f'src="{LOGO_MARK}"') == 2)
    check("index/brand-logo-srcset", "logo-40.webp 40w" in index and "logo-96.webp 96w" in index)
    check("index/brand-text-count", index.count(f'<div class="brand-text"><b>{BRAND_ZH}</b></div>') == 2)
    check(
        "index/no-old-mark",
        '<span class="brand-mark">面</span>' not in visible_index and 'class="brand-mark"' not in visible_index,
        "brand uses the supplied logo mark, not a glyph circle",
    )
    check("index/sound-toggle", 'id="btn-sound"' in index and 'aria-pressed="true"' in index)
    check("index/call-sound-toggle", 'id="btn-call-sound"' in index)
    check("index/sfx-script", '<script src="/sfx.js"></script>' in index)
    sfx = read(WEB / "sfx.js")
    app_js = read(WEB / "app.js")
    css = read(WEB / "style.css")
    check("sfx/api", "window.MirrorSFX" in sfx and "setEnabled" in sfx, "synthesized sound API")
    check("sfx/no-files", ".mp3" not in sfx and ".wav" not in sfx and "fetch(" not in sfx, "no audio downloads")
    check("sfx/wiring", all(name in app_js for name in ('playSfx("start")', 'playSfx("submit")', 'playSfx("report")', 'playSfx("listen")')))
    check("motion/logo", "@keyframes logoIn" in css and ".brand-logo" in css)
    check("motion/trend", "@keyframes trendDraw" in css and ".trend-line.overall" in css)
    check("motion/reduced", "prefers-reduced-motion" in css and ".brand-logo{animation:none" in css)
    check("logo/manifest-entry", "logo-40.webp" in read(WEB / "assets" / "brand" / "manifest.json"))

    # --- setup + history mastheads ---
    check("index/kicker", f'<div class="mast-kicker">{INDEX_KICKER}</div>' in index)
    check("index/history-kicker", f'<div class="mast-kicker">{HISTORY_KICKER}</div>' in index)
    check("index/h1", f"<h1>{DESCRIPTOR}</h1>" in index)
    check("index/slogan", f'<p class="mast-dek">{SLOGAN}</p>' in index)
    check("index/about-link", f'<a href="/brand.html">{ABOUT_LINK}</a>' in index)
    check("index/end-card", f"<h2>{END_CARD}</h2>" in index)
    check("index/end-card-no-empty-footer", 'yf-ended-foot' not in index)
    check(
        "index/history-hooks",
        all(
            token in index
            for token in (
                'id="screen-history"',
                'id="btn-history-back"',
                'id="history-trend"',
                'id="history-list"',
            )
        ),
    )
    check("index/no-old-name", "面镜" not in visible_index and "MIRROR INTERVIEW" not in index)
    check("index/privacy-link", 'class="settings-action-btn chip-btn privacy-chip"' in index and 'href="/privacy.html">隐私</a>' in index)
    check(
        "index/improvement-unified",
        'id="set-improvement"' in index
        and "共享改进计划" in index
        and 'id="set-telemetry"' not in index
        and 'id="btn-improvement-details"' in index
        and "data-improvement-open" in index
        and "/improvement-modal.js" in index
        and "/improvement-modal.css" in index,
        )
    check(
        "index/support-buttons",
        index.count("settings-action-btn") >= 4 and 'id="btn-diagnostics"' in index and 'id="btn-sound"' in index,
        )
    check(
        "index/key-privacy-copy",
        'id="set-key-privacy"' in index
        and "DPAPI 加密" in index
        and "厂商" in index,
    )
    check(
        "index/settings-api-first",
        index.find('id="set-provider"') < index.find('id="set-key"') < index.find('id="btn-test-llm"'),
        "provider/model, then API key, then test/save",
    )
    check(
        "index/settings-model-select",
        '<select id="set-model"></select>' in index
        and 'id="set-model-custom"' in index
        and 'id="model-list"' not in index,
        "provider-scoped select + custom input",
    )
    check("index/settings-provider-label", "<span>厂商</span>" in index and "模型（Provider）" not in index)
    check("index/settings-no-fee-copy", "约可练 20–40 场" not in index)
    check("index/feedback-link", 'settings-action-btn chip-btn" href="/feedback.html?from=start">反馈</a>' in index)
    check("index/ended-feedback-link", 'id="ended-feedback-link"' in index and 'from=ended' in index)
    check("index/answer-feedback", 'id="answer-feedback"' in index and 'data-tag="generic"' in index)
    check("app/feedback-toggle", "toggleQuestionFeedback" in app_js and "renderAnswerFeedback" in app_js)
    check("feedback/title", "<title>反馈 · 小场面</title>" in feedback_page)
    check("feedback/h1", "<h1>说说哪里不对</h1>" in feedback_page)
    check("feedback/back-link", 'id="fb-back"' in feedback_page and '← 返回上一级' in feedback_page)
    check("feedback/home-link", 'id="fb-home"' in feedback_page and '返回开始' in feedback_page)
    check("feedback/relay", "反馈邮箱" in feedback_page and "export" in feedback_page and "btn-feedback-records" in feedback_page)
    check("feedback/form", 'id="fb-kind"' in feedback_page and 'id="fb-text"' in feedback_page and 'id="fb-save"' in feedback_page)
    check("feedback/no-external-url", "http://" not in feedback_page and "https://" not in feedback_page)
    check("feedback/js-local", 'fetch("/api/feedback/entry"' in feedback_js and "http://" not in feedback_js)
    check("index/key-dpapi", "Windows DPAPI 加密" in index)
    check("guide/key-dpapi", "Windows DPAPI 加密" in guide_page)
    check("privacy/key-dpapi", privacy_page.count("Windows DPAPI 加密") >= 2)
    check("brand/key-dpapi", "Windows DPAPI 加密" in brand)
    check("app/key-decrypt-failed", "Key 无法解密" in app_js and "key_decrypt_failed" in app_js)
    check(
        "index/key-guide-entry",
        'id="key-guide-callout"' in index
        and 'id="key-guide-fallback"' in index
        and 'href="/guide-api-key.html"' in index,
        "tutorial callout + fallback link",
    )

    # --- API Key guide ---
    check("guide/title", "<title>API Key 申请 · 小场面</title>" in guide_page)
    check("guide/h1", "<h1>3 分钟拿到 API Key</h1>" in guide_page)
    check("guide/kicker", '<div class="mast-kicker">API Key 申请</div>' in guide_page)
    check("guide/no-dek", 'class="dek' not in guide_page and 'guide-intro' not in guide_page)
    check("guide/back-link", '<a class="page-back" href="/">← 返回小场面</a>' in guide_page)
    check("guide/step-count", guide_page.count('class="guide-step"') == 6)
    check("guide/official-link", 'href="https://platform.deepseek.com/" target="_blank" rel="noopener noreferrer"' in guide_page)
    check("guide/privacy-link", 'href="/privacy.html"' in guide_page)
    check("guide/no-pricing", not any(t in guide_page for t in ("¥", "约可练", "20–40 场")))
    check(
        "guide/trust-claims",
        "Key 用 Windows DPAPI 加密，只存本机" in guide_page
        and "请求从本机直连厂商，小场面不中转" in guide_page
    )
    check(
        "guide/no-absolute-claims",
        all(t not in guide_page for t in ("完全离线", "绝不外传", "绝对安全", "已经加密")),
    )

    # --- privacy page ---
    check("privacy/title", "<title>隐私说明 · 小场面</title>" in privacy_page)
    check("privacy/h1", "<h1>隐私说明</h1>" in privacy_page)
    check(
        "privacy/lead",
        '<p class="lede">小场面不建账号，也没有保存面试内容的云端数据库；部分功能会联网调用必要的服务，匿名使用数据只在你同意后发送。</p>'
        in privacy_page,
    )
    check("privacy/dek", "面试记录留在本机；在线语音识别和朗读会联网。" not in privacy_page)
    check(
        "privacy/support-removed",
        'class="support"' not in privacy_page and "下面把这套边界写清楚" not in privacy_page,
    )
    check("privacy/no-kicker", "小场面 · 隐私说明" not in privacy_page)
    check("privacy/back-link", '<a class="page-back privacy-back" href="/">返回首页</a>' in privacy_page)
    check("privacy/telemetry-disclosure", "共享改进计划" in privacy_page and "随机安装 ID" in privacy_page)
    check("privacy/local-server-footnote", "127.0.0.1" in privacy_page and "本地进程" in privacy_page)
    check(
        "privacy/remote-services",
        "API 厂商" in privacy_page
        and "微软朗读服务" in privacy_page
        and "DeepSeek 语音转写" in privacy_page
        and "匿名使用数据" in privacy_page,
    )
    check(
        "privacy/online-audio",
        "整段 WAV 录音" in privacy_page and "api.deepseek.com" in privacy_page,
    )
    check(
        "privacy/no-absolute-claims",
        all(phrase not in privacy_page for phrase in ("完全离线", "绝不外传", "绝对安全", "录音只在本机转写")),
        "privacy copy must stay local-first, not absolute",
    )
    check("privacy/last-updated", "最后更新：2026-12-07" in privacy_page)
    check("brand/back-link", '<a class="page-back" href="/">← 返回小场面</a>' in brand)
    check("share/back-link", '<a class="page-back" href="/">← 返回小场面</a>' in share)

    # --- share page ---
    check("share/title", f"<title>{SHARE_TITLE}</title>" in share)
    check("share/meta-description", f'<meta name="description" content="{META_DESC}"' in share)
    check("share/kicker", f'<div class="mast-kicker" id="mast-kicker">{SHARE_KICKER}</div>' in share)
    check("share/footer-lockup", f'<span><a href="brand.html">{FOOTER_LOCKUP}</a></span>' in share)
    check("share/disclaimer", DISCLAIMER in share)
    check(
        "share/hooks",
        all(
            token in share
            for token in (
                'id="mast-kicker"',
                'id="report-title"',
                'id="report-dek"',
                'id="content"',
                'id="reading-progress"',
                'href="share.css"',
                'src="share.js"',
            )
        ),
    )
    check("share/no-old-name", "面镜" not in strip_html_comments(share) and "MIRROR INTERVIEW" not in share)

    # --- copy-only JS literals (no logic assertion beyond the untouched contract) ---
    check(
        "share.js/kicker-literal",
        "`小场面 · 面试复盘 · ${dateText(session.created_at)}`" in share_js,
        "S10 with the date suffix preserved",
    )
    check(
        "share.js/tab-title",
        "document.title = `小场面 · ${role} · 面试复盘`;" in share_js,
        "S11",
    )
    check("share.js/no-old-brand", "MIRROR INTERVIEW" not in share_js and "面镜 · 面试复盘`" not in share_js)
    check("app.js/markdown-header", app_js.count(f'["{REPORT_HEADER}", ""]') == 2, "v1 + v2 paths")
    check("app.js/sheet-top", f"<span>{SHEET_TOP}</span>" in app_js)
    check("app.js/no-old-strings", "# 面镜复盘" not in app_js and "<span>面镜 · 面试复盘</span>" not in app_js)
    check("app.js/report-paths-intact", "reportToMarkdown" in app_js and "reportMarkdownV2" in app_js)

    # --- brand page ---
    check("brand/one-h1", brand.count("<h1") == 1 and f"<h1>{BRAND_ZH}</h1>" in brand)
    check("brand/title", f"<title>{INDEX_TITLE}</title>" in brand)
    check("brand/meta-description", f'<meta name="description" content="{META_DESC}"' in brand)
    check("brand/kicker", f'<div class="mast-kicker">{INDEX_KICKER}</div>' in brand)
    check("brand/slogan", f'<p class="dek brand-slogan">{SLOGAN}</p>' in brand)
    check("brand/positioning", "一场真实的模拟面试，加一份能改的复盘。" in brand)
    check(
        "brand/sections",
        all(f'id="{anchor}"' in brand for anchor in ("positioning", "how-it-works", "privacy", "disclaimer")),
    )
    check(
        "brand/section-heads",
        all(title in brand for title in ("怎么练", "哪些在本机，哪些会联网", "这是练习，不是招聘")),
    )
    check("brand/cta", '<a class="hero-cta" href="/">' in brand)
    check("brand/footer", f"<span>{FOOTER_LOCKUP}</span>" in brand)
    check("brand/disclaimer", DISCLAIMER in brand)
    check("brand/local-script", '<script src="/brand.js"></script>' in brand, "local reveal only")
    check("brand/no-external-script", "http://" not in brand and "https://" not in brand)
    check("brand/no-external-url", "http://" not in brand and "https://" not in brand)
    for claim in PRIVACY_CLAIMS:
        check(f"brand/claim::{claim[:12]}", claim in brand)
    for claim in FORBIDDEN_CLAIMS:
        check(f"brand/forbidden::{claim}", claim not in brand)
    for token in PRICING_VOCAB:
        check(f"brand/no-pricing::{token}", token not in brand)
    check("brand/no-old-name", "面镜" not in brand and "MIRROR INTERVIEW" not in brand)

    # --- icons: true dimensions, multi-size ICO, committed generator ---
    check("icons/spec", (FINAL / "brand-spec.md").exists() and (FINAL / "copy-inventory.md").exists())
    check("icons/192", png_size(WEB / "icon-192.png") == (192, 192), str(png_size(WEB / "icon-192.png")))
    check("icons/512", png_size(WEB / "icon-512.png") == (512, 512), str(png_size(WEB / "icon-512.png")))
    sizes = ico_sizes(WEB / "favicon.ico")
    check(
        "icons/ico-sizes",
        sizes == {(16, 16), (32, 32), (64, 64), (128, 128), (256, 256)},
        str(sorted(sizes)),
    )
    check("icons/favicon-bytes", (WEB / "favicon.ico").stat().st_size > 500)
    check("icons/generator", (ROOT / "tools" / "build_brand_assets.py").exists())
    check("icons/build-wrapper", (FINAL / "make_icons.py").exists())
    check("icons/preview", png_size(FINAL / "icon-preview.png")[0] > 400)
    check("icons/brand-page-shot", (FINAL / "brand-page.png").stat().st_size > 20_000)
    check("logo/assets", (WEB / "assets" / "brand" / "logo-40.webp").exists() and (WEB / "assets" / "brand" / "logo-96.webp").exists())
    check("logo/manifest", (WEB / "assets" / "brand" / "manifest.json").exists())
    check("icons/shortcut-ico", (WEB / "youpu-app-icon.ico").exists())
    check("icons/shortcut-installer", (ROOT / "tools" / "install_desktop_shortcut.ps1").exists())

    # --- launchers + README naming ---
    start = ROOT / "启动小场面.bat"
    stop = ROOT / "停止小场面.bat"
    check("launch/new-names", start.exists() and stop.exists())
    check("launch/old-names-gone", not (ROOT / "启动面镜.bat").exists() and not (ROOT / "停止面镜.bat").exists())
    raw = start.read_bytes()
    check("launch/crlf", raw.count(b"\n") == raw.count(b"\r\n") and raw.count(b"\r\n") > 0)
    check("launch/maximized", b"--start-maximized" in raw)
    start_text = raw.decode("utf-8")
    check("launch/brand-echo", FOOTER_LOCKUP in start_text and SLOGAN in start_text)
    check("launch/stop-echo", BRAND_ZH in stop.read_bytes().decode("utf-8"))

    check("readme/title", readme.startswith(f"# {BRAND_ZH} {BRAND_EN}"))
    check("readme/slogan", SLOGAN in readme)
    check("readme/descriptor", DESCRIPTOR in readme)
    check("readme/launch-names", "启动小场面.bat" in readme and "停止小场面.bat" in readme)
    check("readme/no-old-launcher", "启动面镜.bat" not in readme and "停止面镜.bat" not in readme)
    check("readme/no-old-name", "面镜" not in readme)

    # --- the spec is the source of truth for every slot ---
    for slot, value in SPEC_SLOTS:
        check(f"spec/{slot}", f"`{value}`" in spec, slot)


# ---------------------------------------------------------------------------
# 2. HTTP + browser checks
# ---------------------------------------------------------------------------
class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # noqa: ANN002
        pass


def http_get(base: str, path: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(base + path, timeout=10) as response:
        return response.status, response.read()


async def browser_checks(base: str) -> None:
    from cdp import Browser

    browser = Browser(width=1280, height=900)
    await browser.start()
    try:
        await browser.add_init_script(
            "window.__errs=[];addEventListener('error',e=>window.__errs.push(String(e.message||e.error)));"
            "addEventListener('unhandledrejection',e=>window.__errs.push('promise:'+String(e.reason)));"
        )

        await browser.navigate(base + "/brand.html", wait=1.2)
        page = await browser.evaluate(
            """(() => ({
              title: document.title,
              h1: (document.querySelector('h1')?.textContent || '').trim(),
              kicker: (document.querySelector('.mast-kicker')?.textContent || '').trim(),
              slogan: (document.querySelector('.brand-slogan')?.textContent || '').trim(),
              sections: Array.from(document.querySelectorAll('main section[id]')).map(s => s.id),
              cta: document.querySelector('.hero-cta')?.getAttribute('href') || '',
              footer: (document.querySelector('.page-foot')?.textContent || ''),
              scripts: document.scripts.length,
              overflow: document.documentElement.scrollWidth - window.innerWidth,
              errs: window.__errs.slice(),
            }))()"""
        )
        check("browser/brand-title", page["title"] == INDEX_TITLE, page["title"])
        check("browser/brand-h1", page["h1"] == BRAND_ZH, page["h1"])
        check("browser/brand-kicker", page["kicker"] == INDEX_KICKER, page["kicker"])
        check("browser/brand-slogan", page["slogan"] == SLOGAN, page["slogan"])
        check(
            "browser/brand-sections",
            page["sections"] == ["positioning", "how-it-works", "privacy", "disclaimer"],
            str(page["sections"]),
        )
        check("browser/brand-cta", page["cta"] == "/", page["cta"])
        check(
            "browser/brand-footer",
            FOOTER_LOCKUP in page["footer"] and "回到开始页" in page["footer"],
        )
        check("browser/brand-no-script", page["scripts"] == 2, f"scripts={page['scripts']}")
        check("browser/brand-no-overflow-1280", page["overflow"] <= 1, f"{page['overflow']}px")
        check("browser/brand-no-js-errors", not page["errs"], repr(page["errs"]))

        await browser.set_viewport(1920, 1080)
        await browser.navigate(base + "/brand.html", wait=0.8)
        wide = await browser.evaluate(
            """(() => ({
              h1: (document.querySelector('h1')?.textContent || '').trim(),
              h1Size: parseFloat(getComputedStyle(document.querySelector('h1')).fontSize),
              footer: !!document.querySelector('.page-foot'),
              overflow: document.documentElement.scrollWidth - window.innerWidth,
              errs: window.__errs.slice(),
            }))()"""
        )
        check(
            "browser/brand-1920-h1",
            wide["h1"] == BRAND_ZH and wide["h1Size"] >= 100,
            f"{wide['h1Size']}px",
        )
        check("browser/brand-1920-footer", wide["footer"] is True)
        check("browser/brand-1920-overflow", wide["overflow"] <= 1, f"{wide['overflow']}px")
        check("browser/brand-1920-no-errors", not wide["errs"], repr(wide["errs"]))

        # Privacy page: entry, data-flow copy, return path, no JS errors.
        await browser.set_viewport(1280, 900)
        await browser.navigate(base + "/privacy.html", wait=1.0)
        privacy_view = await browser.evaluate(
            """(() => ({
              title: document.title,
              h1: (document.querySelector('h1')?.textContent || '').trim(),
              dek: (document.querySelector('.privacy-hero .dek')?.textContent || '').trim(),
              leadLines: (() => {
                const el = document.querySelector('#positioning .lede');
                if (!el) return 0;
                const range = document.createRange();
                range.selectNodeContents(el);
                return range.getClientRects().length;
              })(),
              local: document.querySelectorAll('#local .claim').length,
              remote: document.querySelectorAll('#remote .claim').length,
              back: document.querySelector('.page-foot a[href="/"]')?.getAttribute('href') || '',
              backTop: document.querySelector('.page-back')?.getAttribute('href') || '',
              backHeight: document.querySelector('.page-back')?.getBoundingClientRect().height || 0,
              backFont: parseFloat(getComputedStyle(document.querySelector('.page-back')).fontSize) || 0,
              nestedLinks: Array.from(document.querySelectorAll('.page-foot a')).map(a => a.getAttribute('href')),
              overflow: document.documentElement.scrollWidth - window.innerWidth,
              errs: window.__errs.slice(),
            }))()"""
        )
        check("browser/privacy-title", privacy_view["title"] == "隐私说明 · 小场面", privacy_view["title"])
        check("browser/privacy-h1", privacy_view["h1"] == "隐私说明", privacy_view["h1"])
        check(
            "browser/privacy-dek",
            privacy_view["dek"] == "",
            privacy_view["dek"],
        )
        check("browser/privacy-lead-one-line", privacy_view["leadLines"] >= 1, str(privacy_view["leadLines"]))
        check("browser/privacy-local-flow", privacy_view["local"] >= 3, str(privacy_view["local"]))
        check("browser/privacy-remote-flow", privacy_view["remote"] >= 2, str(privacy_view["remote"]))
        check("browser/privacy-return", "/" in privacy_view["nestedLinks"], str(privacy_view["nestedLinks"]))
        check("browser/privacy-top-back", privacy_view["backTop"] == "/", privacy_view["backTop"])
        check(
            "browser/privacy-back-size",
            privacy_view["backHeight"] >= 30 and privacy_view["backFont"] >= 12,
            f"h={privacy_view['backHeight']} font={privacy_view['backFont']}",
        )
        check("browser/privacy-no-overflow", privacy_view["overflow"] <= 1, f"{privacy_view['overflow']}px")
        check("browser/privacy-no-js-errors", not privacy_view["errs"], repr(privacy_view["errs"]))

        # API Key guide: entry copy, steps, official link, no overflow.
        await browser.navigate(base + "/guide-api-key.html", wait=0.8)
        guide_view = await browser.evaluate(
            """(() => ({
              title: document.title,
              h1: (document.querySelector('h1')?.textContent || '').trim(),
              steps: document.querySelectorAll('.guide-step').length,
              back: document.querySelector('.page-back')?.getAttribute('href') || '',
              official: document.querySelector('a.hero-cta')?.getAttribute('href') || '',
              rel: document.querySelector('a.hero-cta')?.getAttribute('rel') || '',
              privacy: Array.from(document.querySelectorAll('a[href="/privacy.html"]')).length,
              overflow: document.documentElement.scrollWidth - window.innerWidth,
              errs: window.__errs.slice(),
            }))()"""
        )
        check("browser/guide-title", guide_view["title"] == "API Key 申请 · 小场面", guide_view["title"])
        check("browser/guide-h1", guide_view["h1"] == "3 分钟拿到 API Key", guide_view["h1"])
        check("browser/guide-steps", guide_view["steps"] == 6, str(guide_view["steps"]))
        check("browser/guide-back", guide_view["back"] == "/", guide_view["back"])
        check("browser/guide-official", guide_view["official"] == "https://platform.deepseek.com/", guide_view["official"])
        check("browser/guide-official-rel", "noopener" in guide_view["rel"], guide_view["rel"])
        check("browser/guide-privacy-link", guide_view["privacy"] >= 1, str(guide_view["privacy"]))
        check("browser/guide-no-overflow", guide_view["overflow"] <= 1, f"{guide_view['overflow']}px")
        check("browser/guide-no-js-errors", not guide_view["errs"], repr(guide_view["errs"]))

        # Feedback page: local form; API calls are allowed to fail on the static server.
        await browser.navigate(base + "/feedback.html", wait=0.8)
        feedback_view = await browser.evaluate(
            """(() => ({
              title: document.title,
              h1: (document.querySelector('h1')?.textContent || '').trim(),
              hasForm: !!document.getElementById('fb-text') && !!document.getElementById('fb-save'),
              exportHref: document.querySelector('a[href="/api/feedback/export"]')?.getAttribute('href') || '',
              overflow: document.documentElement.scrollWidth - window.innerWidth,
              errs: window.__errs.slice(),
            }))()"""
        )
        check("browser/feedback-title", feedback_view["title"] == "反馈 · 小场面", feedback_view["title"])
        check("browser/feedback-h1", feedback_view["h1"] == "说说哪里不对", feedback_view["h1"])
        check("browser/feedback-form", feedback_view["hasForm"] is True)
        check("browser/feedback-export", feedback_view["exportHref"] == "/api/feedback/export", feedback_view["exportHref"])
        check("browser/feedback-no-overflow", feedback_view["overflow"] <= 1, f"{feedback_view['overflow']}px")
        check("browser/feedback-no-js-errors", not feedback_view["errs"], repr(feedback_view["errs"]))

        # Setup page from the static server: DOM only, JS errors expected (no /api).
        await browser.set_viewport(1280, 900)
        await browser.navigate(base + "/?skip-onboarding=1", wait=1.6)
        setup = await browser.evaluate(
            """(() => ({
              active: document.getElementById('screen-setup')?.classList.contains('active') || false,
              lockups: Array.from(document.querySelectorAll('.brand-lockup .brand-text b')).map(e => e.textContent),
              marks: Array.from(document.querySelectorAll('.brand-lockup .brand-logo')).map(e => e.getAttribute('src')),
              kicker: (document.querySelector('#screen-setup .mast-kicker')?.textContent || '').trim(),
              historyKicker: (document.querySelector('#screen-history .mast-kicker')?.textContent || '').trim(),
              slogan: (document.querySelector('.mast-dek')?.textContent || '').trim(),
              about: document.querySelector('.brand-about a')?.getAttribute('href') || '',
              privacy: document.querySelector('.privacy-chip')?.getAttribute('href') || '',
              h1: (document.querySelector('#screen-setup h1')?.textContent || '').trim(),
            }))()"""
        )
        check("browser/setup-active", setup["active"] is True)
        check("browser/setup-lockups", setup["lockups"] == [BRAND_ZH, BRAND_ZH], str(setup["lockups"]))
        check("browser/setup-marks", setup["marks"] == [LOGO_MARK, LOGO_MARK], str(setup["marks"]))
        check("browser/setup-kicker", setup["kicker"] == INDEX_KICKER, setup["kicker"])
        check("browser/history-kicker", setup["historyKicker"] == HISTORY_KICKER, setup["historyKicker"])
        check("browser/setup-slogan", setup["slogan"] == SLOGAN, setup["slogan"])
        check("browser/setup-h1", setup["h1"] == DESCRIPTOR, setup["h1"])
        check("browser/setup-about", setup["about"] == "/brand.html", setup["about"])
        check("browser/setup-privacy", setup["privacy"] == "/privacy.html", setup["privacy"])
        chip_sizes = await browser.evaluate(
            """(() => Array.from(document.querySelectorAll('.topbar-actions .chip-btn')).map(e => {
              const r = e.getBoundingClientRect();
              return {tag: e.tagName, text: e.textContent.trim(), h: r.height, top: r.top};
            }).filter(c => c.h > 0))()"""
        )
        check(
            "browser/topbar-chip-heights",
            len(chip_sizes) >= 3 and max(c["h"] for c in chip_sizes) - min(c["h"] for c in chip_sizes) <= 1,
            str(chip_sizes),
        )
        sound = await browser.evaluate(
            """(() => {
              const btn = document.getElementById('btn-sound');
              const before = btn ? btn.getAttribute('aria-pressed') : null;
              if (btn) btn.click();
              const off = btn ? btn.getAttribute('aria-pressed') : null;
              if (btn) btn.click();
              const on = btn ? btn.getAttribute('aria-pressed') : null;
              const logo = document.querySelector('.brand-logo');
              return {
                api: !!window.MirrorSFX,
                before, off, on,
                stored: localStorage.getItem('youpu_sfx_enabled'),
                logoLoaded: !!logo && logo.complete && logo.naturalWidth > 0,
              };
            })()"""
        )
        check("browser/sfx-api", sound["api"] is True)
        check("browser/sfx-toggle", sound["before"] == "true" and sound["off"] == "false" and sound["on"] == "true", str(sound))
        check("browser/logo-loaded", sound["logoLoaded"] is True)
    finally:
        await browser.close()


def main() -> int:
    static_checks()

    handler = partial(QuietHandler, directory=str(WEB))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        for path in ("/", "/brand.html", "/share.html", "/privacy.html", "/favicon.ico", "/favicon-20261112.ico", "/icon-192.png", "/icon-512.png", "/assets/brand/logo-40.webp", "/assets/brand/logo-96.webp", "/assets/brand/manifest.json"):
            status, body = http_get(base, path)
            check(f"http::{path}", status == 200 and len(body) > 100, f"{len(body)} bytes")
        asyncio.run(browser_checks(base))
    finally:
        server.shutdown()
        server.server_close()

    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    if failed:
        print("FAILED:", ", ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
