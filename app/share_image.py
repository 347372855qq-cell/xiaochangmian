"""Local share image renderer.

The share card is generated on this machine and never uploaded. Keeping it out
of the browser means the result is a real PNG that can be sent through chat,
email, or a folder — not a localhost URL that only works on the interviewer's
own computer.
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


def _font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = FONT_BOLD if bold else FONT_REG
    try:
        return ImageFont.truetype(path, size)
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


def render_share_image(report: dict[str, Any], session: dict[str, Any], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    W, H = 1200, 1600
    img = Image.new("RGB", (W, H), PAPER)
    d = ImageDraw.Draw(img)
    margin = 84
    inner = W - margin * 2

    # header
    d.text((margin, 66), "小场面", font=_font(30, True), fill=INK)
    d.text((margin + 112, 76), "面试复盘", font=_font(18), fill=MUTED)
    d.line((margin, 124, W - margin, 124), fill=LINE, width=1)
    role = str(session.get("role") or "AI 产品经理")
    d.text((margin, 154), role, font=_font(34, True), fill=INK)
    try:
        when = datetime.fromtimestamp(float(session.get("created_at") or 0)).strftime("%Y.%m.%d")
    except (OSError, OverflowError, ValueError):
        when = datetime.now().strftime("%Y.%m.%d")
    d.text((margin, 202), f"{when} · 本地记录", font=_font(18), fill=MUTED)

    # next focus card
    focus = report.get("next_focus") if isinstance(report.get("next_focus"), dict) else {}
    card_top = 260
    d.rounded_rectangle((margin, card_top, W - margin, card_top + 300), radius=24, fill=INK)
    d.text((margin + 34, card_top + 30), "下一场只练一件事", font=_font(18, True), fill="#F0B79C")
    title_lines = _fit_text(d, focus.get("title") or "先把一件经历说清楚", inner - 68, 40, True, 2)
    y = card_top + 76
    for line in title_lines:
        d.text((margin + 34, y), line, font=_font(40, True), fill=SURFACE)
        y += 50
    why = str(focus.get("why") or focus.get("drill") or "")
    for line in _fit_text(d, why, inner - 68, 20, False, 2):
        d.text((margin + 34, y), line, font=_font(20), fill="#D9DED7")
        y += 32

    # score
    score_top = 610
    d.text((margin, score_top), "这一场", font=_font(18, True), fill=MUTED)
    score = report.get("score")
    if score is None:
        d.text((margin, score_top + 34), "—", font=_font(86, True), fill=INK)
        d.text((margin + 130, score_top + 74), "样本不足，本次不评分", font=_font(24), fill=MUTED)
    else:
        d.text((margin, score_top + 24), str(int(score)), font=_font(86, True), fill=INK)
        band = (report.get("score_band") or {}).get("label") or ""
        if band:
            d.text((margin + 150, score_top + 64), band, font=_font(22, True), fill=ACCENT)
        d.text((margin + 150, score_top + 104), "结果仅作参考", font=_font(18), fill=MUTED)

    # dimensions
    dim_top = 790
    blocks = [b for b in report.get("blocks") or [] if isinstance(b, dict)][:3]
    for i, block in enumerate(blocks):
        top = dim_top + i * 92
        d.text((margin, top), str(block.get("name") or block.get("key") or ""), font=_font(20, True), fill=INK)
        s = block.get("score")
        if isinstance(s, (int, float)):
            d.rounded_rectangle((margin + 250, top + 9, W - margin - 80, top + 21), radius=6, fill="#E7E2D6")
            d.rounded_rectangle((margin + 250, top + 9, margin + 250 + int((W - margin - 80 - margin - 250) * max(0, min(100, s)) / 100), top + 21), radius=6, fill=ACCENT)
            d.text((W - margin - 64, top), str(int(s)), font=_font(24, True), fill=INK)
        d.text((margin, top + 36), str(block.get("one_liner") or ""), font=_font(16), fill=MUTED)

    # footer
    d.line((margin, H - 150, W - margin, H - 150), fill=LINE, width=1)
    d.text((margin, H - 112), "练过了，都是小场面。", font=_font(24, True), fill=INK)
    d.text((margin, H - 76), "复盘只保存在生成它的那台电脑；这张图由本机生成。", font=_font(16), fill=MUTED)
    img.save(out_path, "PNG", optimize=True)
    return out_path
