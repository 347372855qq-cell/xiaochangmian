"""Local share image renderer.

The card is generated on this machine and never uploaded. A preview page
passes a small options object so the user decides which parts leave the app.
"""
from __future__ import annotations

from pathlib import Path
from datetime import datetime
from typing import Any

from PIL import Image, ImageDraw, ImageFont

PAPER = "#F4F3EE"
SURFACE = "#FBFAF6"
INK = "#17352B"
MUTED = "#54645A"
ACCENT = "#BE4315"
LINE = "#D8D0C3"
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
SCALE = 1.5

DEFAULT_OPTIONS = {
    "role": True,
    "meta": True,
    "score": False,
    "dimensions": False,
    "questions": False,
}


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REG
    try:
        return ImageFont.truetype(path, max(12, int(size * SCALE)))
    except OSError:
        return ImageFont.load_default()


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, width: int) -> list[str]:
    lines: list[str] = []
    for raw in str(text or "").splitlines() or [""]:
        current = ""
        for char in raw:
            if draw.textlength(current + char, font=font) <= width:
                current += char
            else:
                if current:
                    lines.append(current)
                current = char
        lines.append(current)
    return lines


def _fit_text(draw: ImageDraw.ImageDraw, text: str, width: int, size: int, bold: bool, max_lines: int) -> list[str]:
    for candidate in range(size, 12, -2):
        lines = _wrap(draw, text, _font(candidate, bold), width)
        if len(lines) <= max_lines:
            return lines
    return _wrap(draw, text, _font(12, bold), width)[:max_lines]


def _enabled(options: dict[str, Any] | None, key: str) -> bool:
    if not isinstance(options, dict):
        return bool(DEFAULT_OPTIONS.get(key, False))
    return bool(options.get(key, DEFAULT_OPTIONS.get(key, False)))


def render_share_image(
    report: dict[str, Any],
    session: dict[str, Any],
    out_path: Path,
    options: dict[str, Any] | None = None,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    k = SCALE
    def p(n: float) -> int:
        return int(round(n * k))

    W, H = p(1200), p(8000)
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    margin = p(84)
    inner = W - margin * 2

    # header always present
    d.text((margin, p(66)), "小场面", font=_font(30, True), fill=INK)
    d.text((margin + p(112), p(76)), "面试复盘", font=_font(18), fill=MUTED)
    d.line((margin, p(124), W - margin, p(124)), fill=LINE, width=max(1, p(1)))
    if _enabled(options, "role"):
        role = str(session.get("role") or "AI 产品经理")
        d.text((margin, p(154)), role, font=_font(26, True), fill=INK)
    try:
        when = datetime.fromtimestamp(float(session.get("created_at") or 0)).strftime("%Y.%m.%d")
    except (OSError, OverflowError, ValueError):
        when = datetime.now().strftime("%Y.%m.%d")
    d.text((margin, p(202)), f"{when} · 本地记录", font=_font(16), fill=MUTED)

    # next action is always on: it is the product's core value.
    focus = report.get("next_focus") if isinstance(report.get("next_focus"), dict) else {}
    card_top = p(260)
    card_h = p(300)
    d.rounded_rectangle((margin, card_top, W - margin, card_top + card_h), radius=p(24), fill=INK)
    d.text((margin + p(34), card_top + p(30)), "下一场只练一件事", font=_font(18, True), fill="#F0B79C")
    title_lines = _fit_text(d, focus.get("title") or "先把一件经历说清楚", inner - p(68), 40, True, 2)
    y = card_top + p(76)
    for line in title_lines:
        d.text((margin + p(34), y), line, font=_font(40, True), fill=SURFACE)
        y += p(50)
    why = str(focus.get("why") or focus.get("drill") or "")
    for line in _fit_text(d, why, inner - p(68), 20, False, 2):
        d.text((margin + p(34), y), line, font=_font(20), fill="#D9DED7")
        y += p(32)

    y = card_top + card_h + p(58)

    if _enabled(options, "meta"):
        duration = report.get("duration_sec") or session.get("duration_sec") or 0
        try:
            minutes = max(1, round(float(duration) / 60))
        except (TypeError, ValueError):
            minutes = 1
        qa = report.get("qa") if isinstance(report.get("qa"), list) else []
        answered = sum(1 for q in qa if isinstance(q, dict) and str(q.get("answer") or "").strip())
        d.text(
            (margin, y),
            f"本场 {minutes} 分钟 · {len(qa)} 题 · {answered} 题有回答",
            font=_font(18), fill=MUTED,
        )
        y += p(52)

    block_top = y
    if _enabled(options, "score"):
        d.text((margin, y), "这一场", font=_font(18, True), fill=MUTED)
        score = report.get("score")
        if score is None:
            d.text((margin, y + p(32)), "—", font=_font(74, True), fill=INK)
            d.text((margin + p(120), y + p(72)), "样本不足，本次不评分", font=_font(22), fill=MUTED)
        else:
            d.text((margin, y + p(18)), str(int(score)), font=_font(74, True), fill=INK)
            band = (report.get("score_band") or {}).get("label") or ""
            if band:
                d.text((margin + p(138), y + p(58)), band, font=_font(22, True), fill=ACCENT)
            d.text((margin + p(138), y + p(98)), "结果仅作参考", font=_font(18), fill=MUTED)
        y += p(175)

    if _enabled(options, "dimensions"):
        blocks = [b for b in report.get("blocks") or [] if isinstance(b, dict)][:3]
        for i, block in enumerate(blocks):
            top = y + i * p(84)
            d.text((margin, top), str(block.get("name") or block.get("key") or ""), font=_font(19, True), fill=INK)
            s = block.get("score")
            if isinstance(s, (int, float)):
                left, right = margin + p(240), W - margin - p(64)
                d.rounded_rectangle((left, top + p(8), right, top + p(20)), radius=p(6), fill="#E7E2D6")
                d.rounded_rectangle(
                    (left, top + p(8), left + int((right - left) * max(0, min(100, s)) / 100), top + p(20)),
                    radius=p(6), fill=ACCENT,
                )
                d.text((W - margin - p(54), top), str(int(s)), font=_font(20, True), fill=INK)
            d.text((margin, top + p(32)), str(block.get("one_liner") or ""), font=_font(15), fill=MUTED)
        y += p(84) * max(1, len(blocks)) + p(26)

    if _enabled(options, "questions"):
        qa = [q for q in report.get("qa") or [] if isinstance(q, dict)]
        d.text((margin, y), "逐题问答与得分", font=_font(18, True), fill=MUTED)
        y += p(38)
        for i, q in enumerate(qa):
            question = str(q.get("question") or "").replace("\n", " ").strip()
            answer = str(q.get("answer") or "").replace("\n", " ").strip()
            q_lines = _wrap(d, question, _font(21, True), inner - p(120)) or ["（题目缺失）"]
            a_lines = _wrap(d, answer or "（未回答）", _font(17), inner - p(28))
            score = q.get("score")
            d.text((margin, y), f"Q{i + 1}", font=_font(18, True), fill=ACCENT)
            if isinstance(score, (int, float)):
                d.text((W - margin - p(90), y), f"{int(score)} 分", font=_font(17, True), fill=INK)
            else:
                d.text((W - margin - p(54), y), "—", font=_font(17, True), fill=MUTED)
            for line in q_lines:
                d.text((margin + p(54), y), line, font=_font(21, True), fill=INK)
                y += p(31)
            y += p(4)
            for line in a_lines:
                d.text((margin + p(54), y), line, font=_font(17), fill=MUTED)
                y += p(27)
            y += p(20)
            if i < len(qa) - 1:
                d.line((margin, y, W - margin, y), fill=LINE, width=max(1, p(1)))
                y += p(20)
        y += p(18)

    # The card grows to fit the selected content; the footer is placed after
    # the real content instead of being pinned to a fixed height.
    footer_y = y + p(28)
    d.line((margin, footer_y, W - margin, footer_y), fill=LINE, width=max(1, p(1)))
    d.text((margin, footer_y + p(34)), "练过了，都是小场面。", font=_font(24, True), fill=INK)
    d.text((margin, footer_y + p(72)), "复盘只保存在生成它的那台电脑；这张图由本机生成。", font=_font(15), fill=MUTED)
    crop_h = min(H, footer_y + p(150))
    img.crop((0, 0, W, crop_h)).save(out_path, "PNG", optimize=True)
    return out_path
