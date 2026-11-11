#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Generate the Round-1 test -> modification plan map (SVG), then render PNG with Edge."""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_SVG = ROOT / "docs" / "user-testing" / "round1-solution-map.svg"
OUT_PNG = ROOT / "docs" / "user-testing" / "round1-solution-map.png"

W, H = 1600, 1120
BG = "#0b0f17"
PANEL = "#11161f"
PANEL2 = "#0e131b"
LINE = "#232b3d"
TEXT = "#e9edf7"
DIM = "#8b93a7"
FAINT = "#5d6577"
ACCENT = "#7c9bff"
MINT = "#3ee0c0"
AMBER = "#ffb454"
RED = "#ff6b7a"
FONT = "'Microsoft YaHei','PingFang SC','Segoe UI',sans-serif"
MONO = "'Consolas','Cascadia Code',monospace"


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size=14, color=TEXT, weight="normal", anchor="start", op=1.0, mono=False):
    return (
        f'<text x="{x}" y="{y}" font-size="{size}" fill="{color}" fill-opacity="{op}" '
        f'font-weight="{weight}" text-anchor="{anchor}" font-family="{MONO if mono else FONT}">{esc(s)}</text>'
    )


def rect(x, y, w, h, fill=PANEL, stroke=LINE, r=12, op=1.0, sw=1):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" fill-opacity="{op}" stroke="{stroke}" stroke-width="{sw}"/>'


def chip(x, y, label, color):
    w = 34 if len(label) <= 2 else 44
    return (
        rect(x, y - 13, w, 20, fill=color, stroke=color, r=6, op=0.14)
        + text(x + w / 2, y + 1, label, 11, color, "bold", "middle")
    )


def card(x, y, w, title, body_lines, badge=None, color=ACCENT, h=None):
    h = h or (36 + 20 * len(body_lines))
    out = [rect(x, y, w, h, fill=PANEL2, stroke=LINE, r=10)]
    if badge:
        out.append(chip(x + 12, y + 18, badge, color))
        tx = x + 12 + (40 if len(badge) > 2 else 40)
    else:
        tx = x + 14
    out.append(text(tx, y + 23, title, 13.5, TEXT, "bold"))
    for i, line in enumerate(body_lines):
        out.append(text(x + 14, y + 45 + i * 19, line, 12.5, DIM))
    return "".join(out), h


def build() -> str:
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">']
    s.append(f'<rect width="{W}" height="{H}" fill="{BG}"/>')
    # background glow
    s.append('<defs><radialGradient id="g" cx="70%" cy="0%" r="70%">'
             f'<stop offset="0%" stop-color="#1a2440" stop-opacity="0.9"/><stop offset="100%" stop-color="{BG}" stop-opacity="0"/>'
             '</radialGradient></defs>')
    s.append(f'<rect width="{W}" height="{H}" fill="url(#g)"/>')

    # header
    s.append(text(60, 66, "面镜 Mirror Interview", 16, MINT, "bold"))
    s.append(text(60, 108, "第 1 轮用户测试 → 修改方案图", 34, TEXT, "bold"))
    s.append(text(60, 140, "3 个虚拟人设的桌面走查（非真实用户）· 3 条主线的共同痛点 · P0/P1/P2 实施顺序", 15, DIM))
    # legend
    lx = 1080
    for i, (lab, col) in enumerate([("P0 立即", RED), ("P1 一周", AMBER), ("P2 later", FAINT)]):
        s.append(chip(lx + i * 110, 96, lab, col))
    s.append(text(lx, 132, "P0 立即 / P1 一周 / P2 后续", 12, FAINT))

    # journey stages
    stages = [
        ("01", "首次打开 / 配置", [
            ("问题", ["API Key 要自己注册充值", "页面不说多少钱、多久", "「未配置」不像可点入口"]),
            ("改后", [
                ("P0", "首屏一句话：约 6–15 分钟 + 自带 Key"),
                ("P0", "「未配置」做成明显按钮 + 费用估算"),
                ("P1", "首次进入的 3 步配置引导"),
            ]),
        ]),
        ("02", "面试设置", [
            ("问题", ["压力 15% 是什么的 15%？", "默认 25% 意外偏吵", "背景/JD 需 ≥10 字但提示没写"]),
            ("改后", [
                ("P0", "三档预设：温和 / 标准 / 压力面"),
                ("P0", "每根滑杆一句人话示例"),
                ("P0", "必填提示改成「至少 10 个字」"),
                ("P1", "训练目标 + 面试官角色预设"),
            ]),
        ]),
        ("03", "通话中", [
            ("问题", ["不知道要撑多久", "卡顿/突然结束分不清真假", "「说完了」和语音暗号难发现"]),
            ("改后", [
                ("P0", "开始前预告 6–15 分钟 + 结束原因"),
                ("P1", "意外事件轻提示（可关）"),
                ("P1", "首次通话一行操作提示"),
                ("P2", "暂停 / 重答"),
            ]),
        ]),
        ("04", "复盘", [
            ("问题", ["只说哪差，不说怎么改", "62 分像能力判定、无参照", "不能导出 / 复制"]),
            ("改后", [
                ("P0", "逐题：一句改法 + 示范开头"),
                ("P0", "维度附原话 + 时间戳证据"),
                ("P0", "规则/模型标签 + 参考区间"),
                ("P0", "一键复制 Markdown"),
            ]),
        ]),
        ("05", "持续使用", [
            ("问题", ["练完看不到进步", "无历史/同题对比", "教练拿不走报告"]),
            ("改后", [
                ("P1", "历史趋势 + 同题对比"),
                ("P1", "隐私说明 + 一键删除数据"),
                ("P2", "导出 PDF / 教练视角"),
                ("P2", "英文面试 / 群面"),
            ]),
        ]),
    ]
    x0, col_w, gap = 60, 284, 20
    top = 180
    for i, (num, title, blocks) in enumerate(stages):
        x = x0 + i * (col_w + gap)
        s.append(rect(x, top, col_w, 520, fill=PANEL, stroke=LINE, r=14))
        s.append(text(x + 16, top + 34, num, 13, ACCENT, "bold", mono=True))
        s.append(text(x + 46, top + 34, title, 17, TEXT, "bold"))
        s.append(f'<line x1="{x+16}" y1="{top+50}" x2="{x+col_w-16}" y2="{top+50}" stroke="{LINE}"/>')
        y = top + 72
        # problems
        s.append(text(x + 16, y, "测试发现", 12, RED, "bold"))
        y += 10
        for line in blocks[0][1]:
            s.append(rect(x + 16, y + 4, 4, 14, fill=RED, stroke=RED, r=2, op=0.75))
            s.append(text(x + 28, y + 16, line, 12.5, DIM))
            y += 26
        y += 8
        s.append(text(x + 16, y, "改后体验", 12, MINT, "bold"))
        y += 14
        for badge, line in blocks[1][1]:
            col = RED if badge == "P0" else (AMBER if badge == "P1" else FAINT)
            wrap = [line[i : i + 17] for i in range(0, max(1, len(line)), 17)]
            row_h = 12 + 18 * len(wrap)
            s.append(rect(x + 12, y, col_w - 24, row_h, fill=PANEL2, stroke=LINE, r=8))
            s.append(chip(x + 20, y + 14, badge, col))
            for j, ln in enumerate(wrap):
                s.append(text(x + 62, y + 16 + j * 18, ln, 12, TEXT))
            y += row_h + 8
    # stage bottom note
    s.append(text(60, 732, "共同结论：入口要透明、过程要有预期、复盘要能直接改下一遍；声音/打断/评分的真实质量必须留给真人测试。", 13.5, DIM))

    # bottom: priority matrix
    mx, my, mw, mh = 60, 760, 620, 300
    s.append(rect(mx, my, mw, mh, fill=PANEL, stroke=LINE, r=14))
    s.append(text(mx + 20, my + 30, "优先级矩阵（影响 × 成本）", 15, TEXT, "bold"))
    s.append(f'<line x1="{mx+60}" y1="{my+250}" x2="{mx+mw-30}" y2="{my+250}" stroke="{LINE}"/>')
    s.append(f'<line x1="{mx+60}" y1="{my+60}" x2="{mx+60}" y2="{my+250}" stroke="{LINE}"/>')
    s.append(text(mx + 20, my + 70, "高影响", 11, DIM))
    s.append(text(mx + mw - 90, my + 268, "高成本", 11, DIM))
    s.append(text(mx + 150, my + 80, "先做", 12, MINT, "bold"))
    s.append(text(mx + 430, my + 80, "规划", 12, AMBER, "bold"))
    s.append(text(mx + 150, my + 230, "顺手", 12, DIM, "bold"))
    s.append(text(mx + 430, my + 230, "延后", 12, FAINT, "bold"))
    items = [
        (mx + 110, my + 115, "P0 首屏预期/费用", RED),
        (mx + 270, my + 150, "P0 复盘逐题改法", RED),
        (mx + 160, my + 195, "P0 压力预设", RED),
        (mx + 380, my + 120, "P1 历史趋势", AMBER),
        (mx + 500, my + 170, "P1 训练目标/角色", AMBER),
        (mx + 420, my + 225, "P2 教练视角/PDF", FAINT),
    ]
    for px, py, lab, col in items:
        s.append(f'<circle cx="{px-14}" cy="{py-4}" r="4" fill="{col}"/>')
        s.append(text(px, py, lab, 11.5, DIM))

    # bottom middle: keep
    kx, ky, kw, kh = 710, 760, 380, 300
    s.append(rect(kx, ky, kw, kh, fill=PANEL, stroke=LINE, r=14))
    s.append(text(kx + 20, ky + 30, "不动的优势（别改坏）", 15, MINT, "bold"))
    keep = [
        "通话式界面 + 面试官决定结束",
        "样本不足不评分",
        "填充词 / 逐题秒数 / 逐字稿证据链",
        "压力 / 打断可调",
        "无账号、数据留本机",
    ]
    for i, line in enumerate(keep):
        s.append(text(kx + 24, ky + 66 + i * 34, "✓", 14, MINT, "bold"))
        s.append(text(kx + 46, ky + 66 + i * 34, line, 13, TEXT))
    s.append(text(kx + 20, ky + 260, "原则：真实性优先于「好看」，克制优先于堆功能。", 12, FAINT))

    # bottom right: acceptance
    ax, ay, aw, ah = 1120, 760, 420, 300
    s.append(rect(ax, ay, aw, ah, fill=PANEL, stroke=LINE, r=14))
    s.append(text(ax + 20, ay + 30, "验收指标（P0 完成后）", 15, ACCENT, "bold"))
    acc = [
        ("配置完成率", "≥ 70%（从打开到开始第一场）"),
        ("首场完成率", "≥ 65%（进入面试到出复盘）"),
        ("报告操作率", "≥ 40%（复制 / 导出 / 展开证据）"),
        ("7 日复练率", "≥ 30%"),
        ("真实测试", "本人 2 场 + 3 位真人（脱敏）"),
    ]
    for i, (k, v) in enumerate(acc):
        s.append(text(ax + 24, ay + 68 + i * 42, k, 12.5, DIM))
        s.append(text(ax + 150, ay + 68 + i * 42, v, 12.5, TEXT))
    s.append(text(ax + 24, ay + 278, "未达标先别加功能，先修 P0。", 12, AMBER))

    s.append(text(60, 1092, "面镜 Mirror Interview · 第 1 轮模拟用户测试修改方案 · 2026-11-09 · 详细报告见 round1-modification-report.md", 11.5, FAINT))
    s.append("</svg>")
    return "\n".join(s)


def main() -> None:
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(build(), "utf-8")
    print("svg:", OUT_SVG)
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    if Path(edge).exists():
        subprocess.run(
            [
                edge,
                "--headless=new",
                "--disable-gpu",
                "--hide-scrollbars",
                "--no-first-run",
                f"--user-data-dir={ROOT / '.tmp-edge-map'}",
                f"--window-size={W},{H}",
                f"--screenshot={OUT_PNG}",
                OUT_SVG.as_uri(),
            ],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print("png:", OUT_PNG, "exists:", OUT_PNG.exists())
    else:
        print("Edge not found; svg only")


if __name__ == "__main__":
    main()
