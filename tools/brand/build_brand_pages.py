"""Build the T03 brand board, concept card, and comparison HTML pages.

The HTML is generated from one template so the three boards and two cards cannot
drift apart. `assets/brand-board.css` is inlined so every board HTML is a single
self-contained file. Run from the repository root:

    python tools/brand/build_brand_pages.py
"""
from __future__ import annotations

import html
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
DOCS = ROOT / "docs" / "brand" / "options"
CSS_PATH = DOCS / "assets" / "brand-board.css"

PALETTE = [("#f3efe7", "PAPER"), ("#181512", "INK"), ("#a33f2f", "ACCENT"),
           ("#f0e2d7", "SOFT"), ("#d8ccba", "RULE"), ("#6f675c", "MUTED")]

TYPE_NOTE = ("<b>SERIF</b> Noto Serif SC / Songti SC<br>"
             "<b>MONO</b> IBM Plex Mono / Consolas<br>"
             "<b>SANS</b> Inter / Microsoft YaHei")

CSS = CSS_PATH.read_text(encoding="utf-8")

DIRECTIONS = [
    {
        "num": "01", "slug": "diqi", "name": "底气", "pinyin": "Dǐqì",
        "en": "Poise", "en_kicker": "POISE", "en_note": "（英文副名，不单独使用）",
        "accent": "deep", "score": "4.05",
        "slogan": "底气，是练出来的。",
        "alt": "心里有底，上场不慌。",
        "positioning": "面试里的底气，不是临场硬撑出来的。AI 面试官会追问、会打断、会压时间；你把每一场练到熟，底气就跟着你走进真的那间会议室。它不替你答题，它让你答得更像你自己。",
        "target": ["24–35 岁跳槽、转行、空窗期后重新面试的人",
                   "面试前「心里没底」、答完反复回想的人",
                   "需要向机构或学校交付训练证据的人"],
        "tone_do": ["先练一场，心里有底。", "这句可以再具体一点。"],
        "tone_dont": ["你这就是不自信。", "面试必胜。"],
        "why": ["底气是这件事的情绪结果：产品不卖答案，卖的是稳。",
                "两个字，立刻能说出口；做报头、复盘封面、分享页脚都成立。",
                "能一路长到校园、机构、付费冲刺，不用改名。",
                "悄悄本地：底气是自己攒的，不是从云上租的。"],
        "risks": ["通用词，裸词商标弱；已观察到 3/7/30/43 类，未见 9/41/42 类。",
                  "检索噪音大：面试题库内容已经在用「底气」描述。",
                  "英文 Poise 被消费品牌占用，别单独用英文。"],
        "route": "主：B 教练 / 机构；副：A 工具。适合付费冲刺、校园与 B2B。",
        "mark": {"kind": "seal", "glyph": "底", "label": "SEAL / 方印「底」"},
        "mock": {
            "setup": {"glyph": "底", "name": "底气", "kicker": "POISE · 语音模拟面试"},
            "report": {"name": "底气", "date": "2026/11/11", "score": "62",
                       "band": "参考区间 56–68", "dims": [("内容", 68), ("结构", 57), ("表达", 71)],
                       "next": "下一遍：先给结论，再讲过程。"},
            "share": {"name": "底气", "q": "第 3 题 · 你最大的失败是什么？",
                      "a": "去年那个项目，我判断错了优先级……"},
        },
        "card_why": "情绪结果最准：不卖答案，卖稳。能长到机构与付费冲刺。",
        "card_risk": "通用词、裸词弱；检索噪音大；英文副名不可用。",
    },
    {
        "num": "02", "slug": "xiao-chang-mian", "name": "小场面", "pinyin": "Xiǎo Chǎngmiàn",
        "en": "No Big Deal", "en_kicker": "NO BIG DEAL", "en_note": "（英文只做口号）",
        "accent": "", "score": "4.15",
        "slogan": "练过了，都是小场面。",
        "alt": "先练小场面，再上大场面。",
        "positioning": "面试吓人，多半是因为你只见过它一次。追问、打断、冷场、被压时间，都在这里先见过一遍；多练几场，它就只是个小场面。这个 App 不负责让你自信，它负责让面试变小。",
        "target": ["22–28 岁校招、实习转正、初级岗位的第一次面试",
                   "容易紧张、习惯自嘲、愿意把练习发出来的年轻人",
                   "面了几次都卡在同一类追问上的人"],
        "tone_do": ["这场，小场面。", "见过一次，就不怕第二次。"],
        "tone_dont": ["面试不过就是垃圾。", "你怎么还没上岸。"],
        "why": ["它把威胁变小：见过，就不怕——这是真的减压方法，不只是玩笑。",
                "三个字，好笑、好记、好转述；名字自己会传播。",
                "小舞台是杂志语言里原生的一页：两片幕布、一束追光，纯 CSS 就能画。",
                "留下老名字「场面」的那点机灵，但不留镜子。"],
        "risks": ["可能显得看轻一场真的面试；永远和「练过了」一起出现。",
                  "通用短语，裸词弱；已观察到 16/33/43 类，41 类要专门查。",
                  "「小」会压低付费感；价格放在题包/冲刺上，不放在名字上。"],
        "route": "主：A 工具；副：B 冲刺的对外语气、C 的期号（第 12 个小场面）。",
        "mark": {"kind": "stage", "glyph": "场", "label": "STAGE / 小舞台"},
        "mock": {
            "setup": {"glyph": "场", "name": "小场面", "kicker": "NO BIG DEAL · 语音模拟面试"},
            "report": {"name": "小场面", "date": "2026/11/11", "score": "64",
                       "band": "参考区间 58–70", "dims": [("内容", 66), ("结构", 62), ("表达", 70)],
                       "next": "下一场：把追问接住，别急着解释。"},
            "share": {"name": "小场面", "q": "第 5 题 · 为什么离开上一份工作？",
                      "a": "上一份做到了瓶颈，我想去更靠近用户的地方……"},
        },
        "card_why": "最好记、最好转述；把面试变小，情绪价值最直接。",
        "card_risk": "通用短语；可能显得看轻面试；「小」压低付费感。",
    },
    {
        "num": "03", "slug": "shi-yin", "name": "试音", "pinyin": "Shìyīn",
        "en": "Soundcheck", "en_kicker": "SHIYIN", "en_note": "（英文只做说明）",
        "accent": "green", "score": "3.95",
        "slogan": "先试个音，再上场。",
        "alt": "声音对了，人就稳了。",
        "positioning": "上场前的那一次试音：AI 面试官先听你说，追问你的答案，再告诉你哪一句虚了、哪一句可以更稳。它像调音师，不像评委——不给你下结论，只把你的声音调到能上场。",
        "target": ["声音容易发抖、语速失控、口头禅多的人",
                   "销售、教师、咨询、主播等靠说话吃饭的岗位",
                   "复试 / 终面候选人：内容够了，差「说出来像不像」"],
        "tone_do": ["再试一遍，这次慢一点。", "这一句，稳了。"],
        "tone_dont": ["你的声音不合格。", "你表达有问题。"],
        "why": ["产品本来就是声音的：试音是上场前真实的仪式。",
                "给界面一套原生的视觉语言：电平、声波、指针，都是 CSS。",
                "专业但不冷；能扛专业版、B2B 训练，不用改名。",
                "复盘顺势变成「试音单」：语速、停顿、口头禅都有地方放。"],
        "risks": ["类 41 有近似标：民谣在路上「试音间」已注册；语音类 App 也在用。",
                  "容易被读成「只测麦」；必须和「AI 语音模拟面试」同屏。",
                  "英文 Soundcheck 被音频工具占用，别单独用。"],
        "route": "主：A 工具的专业版；副：B 的声音岗位、C 的试音档案。",
        "mark": {"kind": "meter", "glyph": "音", "label": "METER / 电平表"},
        "mock": {
            "setup": {"glyph": "音", "name": "试音", "kicker": "SHIYIN · 语音模拟面试"},
            "report": {"name": "试音", "date": "2026/11/11", "score": "66",
                       "band": "参考区间 60–72", "dims": [("内容", 64), ("结构", 61), ("表达", 74)],
                       "next": "语速 246 字/分；下一遍压到 220。"},
            "share": {"name": "试音", "q": "第 2 题 · 介绍一下你自己。",
                      "a": "我做 SaaS 产品三年，主要在做会员增长……"},
        },
        "card_why": "最像产品本身：声音、节奏、状态；专业感最强。",
        "card_risk": "41 类有「试音间」近似标；易被读成只测麦。",
    },
    {
        "num": "04", "slug": "hua-da-zi", "name": "话搭子", "pinyin": "Huà dāzi",
        "en": "Talk Mate", "en_kicker": "TALK MATE", "en_note": "（英文商标拥挤，不用）",
        "accent": "", "score": "3.55",
        "slogan": "找个话搭子，把面试聊顺。",
        "alt": "面试这件事，得有人陪你说。",
        "positioning": "一个随时在线的 AI 话搭子：你练，它接话；你卡住，它追问；练完，它记得你上次卡在哪。它不教你「标准答案」，它陪你把话聊顺。",
        "target": ["一个人练习会尴尬、需要「有人在」的人",
                   "社恐但想练、不想被人看见在练的人",
                   "异地求职、留学生、身边没有同行的人"],
        "tone_do": ["我在，你慢慢说。", "上次你卡在这，这次过了。"],
        "tone_dont": ["宝宝。", "你必须。"],
        "why": ["搭子文化是年轻人的母语：它命名的是一段关系，不是一个工具。",
                "一个字解释 AI：它是陪聊的搭子，不是考官。",
                "给教练路线一个人格：有名字、有记忆、有回来的理由。",
                "五个方向里最暖，最可能被用户转述给朋友。"],
        "risks": ["「话搭子」三字已有 35/45 类注册；「搭子」整体很挤。",
                  "可能被当成社交 / 交友 App；必须同屏出现面试语境。",
                  "流行词有保质期；适合作为暖选项，不适合十年品牌。"],
        "route": "主：B 教练 / 社群；副：A 的「找个搭子练一场」入口。",
        "mark": {"kind": "bubbles", "glyph": "话", "label": "BUBBLES / 两个气泡"},
        "mock": {
            "setup": {"glyph": "话", "name": "话搭子", "kicker": "TALK MATE · 语音模拟面试"},
            "report": {"name": "话搭子", "date": "2026/11/11", "score": "60",
                       "band": "参考区间 54–66", "dims": [("内容", 62), ("结构", 58), ("表达", 64)],
                       "next": "下次先说结论，搭子好接。"},
            "share": {"name": "话搭子", "q": "第 4 题 · 你怎么处理冲突？",
                      "a": "我先单独聊，把彼此的顾虑摊开……"},
        },
        "card_why": "最暖、最像关系；给教练路线一个人格和记忆。",
        "card_risk": "35/45 类已被注册；「搭子」拥挤；流行词会过时。",
    },
    {
        "num": "05", "slug": "you-pu", "name": "有谱", "pinyin": "Yǒupǔ",
        "en": "", "en_kicker": "YOUPU", "en_note": "（不做英文品牌，用拼音）",
        "accent": "", "score": "3.50",
        "slogan": "心里有谱，上场不慌。",
        "alt": "一场一场，练成有谱。",
        "positioning": "把你的面试练成一份谱子：常被问的、你答得顺的、还差一口气的，都在谱上；下一场照着练。它把复盘从一次性报告，变成越练越厚的个人档案。",
        "target": ["爱复盘、爱做笔记、把面试当项目做的人",
                   "长线求职者：秋招、转岗、在职看机会",
                   "需要向导师、教练或学校展示进度的人"],
        "tone_do": ["这一句，还没在谱上。", "谱越来越厚了。"],
        "tone_dont": ["你的能力不行。", "练了也没用。"],
        "why": ["谱是乐谱，也是「有谱」：一个词同时说了记录和靠谱。",
                "档案变成字面意思：历史与趋势就是「你的谱」。",
                "给复盘一套版面：谱线、音符、反复记号，全是 CSS。",
                "五个方向里最「收藏感」，适合付费报告与年度档案。"],
        "risks": ["类 42 已有「有谱」注册，且「有谱云办公」在 42 类公告。",
                  "音乐联想会误导，可能被当成唱歌 / 音频 App。",
                  "稍微文气，需要一拍才懂；不适合大众首发。"],
        "route": "主：C 档案 / 复盘；副：B 的进度证据、A 的报告模板。",
        "mark": {"kind": "staff", "glyph": "谱", "label": "STAFF / 五线谱"},
        "mock": {
            "setup": {"glyph": "谱", "name": "有谱", "kicker": "YOUPU · 语音模拟面试"},
            "report": {"name": "有谱", "date": "2026/11/11", "score": "63",
                       "band": "参考区间 57–69", "dims": [("内容", 65), ("结构", 60), ("表达", 66)],
                       "next": "这一句，还没在谱上：下次补一个结果。"},
            "share": {"name": "有谱", "q": "第 6 题 · 你还有什么想问的？",
                      "a": "我想知道这个岗位半年内最重要的一个目标……"},
        },
        "card_why": "一个词说清记录与靠谱；档案路线最自然。",
        "card_risk": "42 类已有注册；音乐联想误导；偏文气。",
    },
]

COPY = {
    "01": {"start": "开始练一场", "empty": "还没有记录。第一场，先练个底。",
           "ended": "这场练完了。", "share": "底气 · AI 语音模拟面试"},
    "02": {"start": "开场", "empty": "还没有小场面。先来一场？",
           "ended": "这场，小场面。", "share": "小场面 · 面试练习"},
    "03": {"start": "开始试音", "empty": "还没有试音记录。",
           "ended": "试音结束。", "share": "试音 · AI 语音模拟面试"},
    "04": {"start": "找话搭子", "empty": "还没有搭子记录。",
           "ended": "今天聊完了。", "share": "话搭子 · 面试陪练"},
    "05": {"start": "开始一场", "empty": "谱上还是空的。",
           "ended": "这一场，记在谱上了。", "share": "有谱 · 面试复盘"},
}

EXTRA = {
    "01": {"read": ["读音　Dǐqì · 两个字", "检索　底气 面试 / 底气 AI", "变体　有底（备选）"],
           "usage": ["首次出现：底气 · AI 语音模拟面试。",
                     "小字用拼音 DIQI；英文副名 Poise 不单独出现。",
                     "可以说「练底气」，不说「给你底气」。"]},
    "02": {"read": ["读音　Xiǎo Chǎngmiàn · 三个字", "检索　小场面 面试 / 小场面 AI",
                    "变体　小场面练习室（副标题）"],
           "usage": ["首次出现：小场面 · AI 语音模拟面试。",
                     "小字用拼音；英文 No Big Deal 只做口号。",
                     "永远和「练过了」一起出现。"]},
    "03": {"read": ["读音　Shìyīn · 两个字", "检索　试音 面试 / 试音 AI", "变体　开麦（campaign）"],
           "usage": ["首次出现：试音 · AI 语音模拟面试。",
                     "小字用拼音 SHIYIN；英文 Soundcheck 不单独出现。",
                     "可以说「试个音」，不说「测你的声音」。"]},
    "04": {"read": ["读音　Huà dāzi · 三个字", "检索　话搭子 面试 / 陪练",
                    "变体　面试搭子（更清楚，也更长）"],
           "usage": ["首次出现：话搭子 · AI 语音模拟面试。",
                     "小字用拼音；不做英文品牌。",
                     "可以说「找个搭子练一场」，不要社交化。"]},
    "05": {"read": ["读音　Yǒupǔ · 两个字", "检索　有谱 面试 / 有谱 复盘", "变体　有谱了（更口语）"],
           "usage": ["首次出现：有谱 · AI 语音模拟面试。",
                     "拼音 YOUPU；不做英文品牌。",
                     "可以说「记在谱上」，不要音乐化。"]},
}


def esc(text: str) -> str:
    return html.escape(text, quote=False)


def mark_art(kind: str, glyph: str) -> str:
    if kind == "seal":
        return f'<div class="seal">{esc(glyph)}</div>'
    if kind == "stage":
        return '<div class="stage"><i class="l"></i><i class="r"></i><b></b></div>'
    if kind == "meter":
        bars = "".join("<i></i>" for _ in range(8))
        return f'<div class="meter"><div class="arc"></div><div class="needle"></div><div class="bars">{bars}</div></div>'
    if kind == "bubbles":
        return '<div class="bubbles"><i class="a"></i><i class="b"></i></div>'
    if kind == "staff":
        lines = "".join("<i></i>" for _ in range(5))
        return f'<div class="staff">{lines}<b></b></div>'
    raise ValueError(kind)


def palette_html(accent_hex: str | None = None) -> str:
    chips = []
    for hexv, label in PALETTE:
        if accent_hex and label == "ACCENT":
            hexv = accent_hex
        chips.append(f'<div class="pchip"><i style="background:{hexv}"></i><span>{hexv} {label}</span></div>')
    return "".join(chips)


def mock_setup(d: dict) -> str:
    s = d["mock"]["setup"]
    chips = '<span>题库 0</span><span>模型设置</span><span class="on">本机</span>'
    return f'''
    <div class="mock">
      <div class="mock-label">01 · 启动页</div>
      <div class="mk-top">
        <div class="mk-lock"><span class="mk-dot">{esc(s["glyph"])}</span><b>{esc(s["name"])}</b></div>
        <div class="mk-chips">{chips}</div>
      </div>
      <div class="mk-hero">
        <div class="mk-kick">{esc(s["kicker"])}</div>
        <div class="mk-h1">语音模拟面试</div>
        <div class="mk-rule"></div>
      </div>
      <div class="mk-fields">
        <div class="mk-field"><i></i><i></i><i class="short"></i></div>
        <div class="mk-cta">开始面试<small>约 6–15 分钟</small></div>
      </div>
    </div>'''


def mock_report(d: dict) -> str:
    r = d["mock"]["report"]
    dims = "".join(
        f'<div class="mk-dim"><span>{esc(label)}</span>'
        f'<span class="mk-bar"><i style="width:{val}%"></i></span><span>{val}</span></div>'
        for label, val in r["dims"])
    return f'''
    <div class="mock">
      <div class="mock-label">02 · 复盘页</div>
      <div class="mk-sheet-top"><span>{esc(r["name"])} · 面试复盘</span><span>{esc(r["date"])}</span></div>
      <div class="mk-report-grid">
        <div><div class="mk-score">{esc(r["score"])}</div><span class="mk-band">{esc(r["band"])}</span></div>
        <div class="mk-dims">{dims}</div>
      </div>
      <div class="mk-next">{esc(r["next"])}</div>
      <div class="mk-foot">训练参考，不是能力判定</div>
    </div>'''


def mock_share(d: dict) -> str:
    s = d["mock"]["share"]
    return f'''
    <div class="mock">
      <div class="mock-label">03 · 分享页</div>
      <div class="mk-sheet-top"><span>{esc(s["name"])} · 面试复盘</span><span>分享</span></div>
      <div class="mk-qa"><b>{esc(s["q"])}</b><p>{esc(s["a"])}</p></div>
      <div class="mk-share-tags"><span>追问</span><span>打断</span><span>复盘</span></div>
      <div class="mk-foot">{esc(s["name"])} · AI 语音模拟面试 · 训练参考，不是能力判定</div>
    </div>'''


def board_html(d: dict) -> str:
    name_class = "brand-name long" if len(d["name"]) >= 3 else "brand-name"
    targets = "".join(f"<li>{esc(t)}</li>" for t in d["target"])
    do = "".join(f"<p>{esc(t)}</p>" for t in d["tone_do"])
    dont = "".join(f"<p>{esc(t)}</p>" for t in d["tone_dont"])
    why = "".join(f"<li>{esc(t)}</li>" for t in d["why"])
    risks = "".join(f"<li>{esc(t)}</li>" for t in d["risks"])
    accent_hex = {"deep": "#7f2f23", "green": "#5f7a5b"}.get(d["accent"])
    c = COPY[d["num"]]
    ex = EXTRA[d["num"]]
    read = "".join(f"<li>{esc(t)}</li>" for t in ex["read"])
    usage = "".join(f"<li>{esc(t)}</li>" for t in ex["usage"])
    return f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{esc(d["name"])} · 品牌方向 {d["num"]} — T03 options only</title>
<style>
{CSS}
.foot-label{{font-family:var(--mono);font-size:6.8px;letter-spacing:.18em;text-transform:uppercase;color:var(--muted);margin-bottom:5px}}
</style>
</head>
<body class="board" data-accent="{d["accent"]}" data-dir="{d["num"]}">
<div class="sheet">
  <div class="kicker-row">
    <div><span class="dir">DIRECTION {d["num"]} / 05</span> &nbsp;·&nbsp; {esc(d["name"])} {esc(d["pinyin"])} &nbsp;·&nbsp; T03 BRAND OPTIONS</div>
    <div>2026-11-12 &nbsp;·&nbsp; OPTIONS ONLY</div>
  </div>

  <div class="brand-row">
    <div>
      <h1 class="{name_class}">{esc(d["name"])}</h1>
      <div class="brand-en">{esc(d["en_kicker"])} <small>{esc(d["en_note"])}</small></div>
      <div class="brand-desc">AI 语音模拟面试 &nbsp;·&nbsp; 桌面端 &nbsp;·&nbsp; 本机运行</div>
    </div>
    <div class="mark-tile">
      <div class="mt-note">MARK</div>
      {mark_art(d["mark"]["kind"], d["mark"]["glyph"])}
      <div class="mt-label">{esc(d["mark"]["label"])}</div>
    </div>
  </div>

  <div class="slogan-band">
    <div class="tag">SLOGAN</div>
    <p class="slogan">{esc(d["slogan"])}</p>
    <div class="slogan-alt">备选：{esc(d["alt"])}</div>
  </div>

  <div class="main">
    <div class="col">
      <div class="block">
        <div class="h"><b>01 定位</b><span>POSITIONING</span></div>
        <p class="p">{esc(d["positioning"])}</p>
      </div>
      <div class="block">
        <div class="h"><b>02 适合谁</b><span>WHO IT IS FOR</span></div>
        <ul class="ul">{targets}</ul>
      </div>
      <div class="block">
        <div class="h"><b>03 声音</b><span>VOICE</span></div>
        <div class="do"><b>可以说</b>{do}</div>
        <div class="dont"><b>不要说</b>{dont}</div>
      </div>
      <div class="block">
        <div class="h"><b>词条</b><span>PRONUNCIATION</span></div>
        <ul class="ul read">{read}</ul>
      </div>
    </div>

    <div class="col">
      <div class="block">
        <div class="h"><b>04 为什么是它</b><span>WHY THIS NAME</span></div>
        <ul class="ul why">{why}</ul>
      </div>
      <div class="block">
        <div class="h"><b>05 要注意的</b><span>WATCH-OUTS</span></div>
        <ul class="ul risk">{risks}</ul>
      </div>
      <div class="block">
        <div class="h"><b>06 走哪条路</b><span>ROUTE FIT</span></div>
        <p class="p">{esc(d["route"])}</p>
      </div>
      <div class="block">
        <div class="h"><b>用法</b><span>USAGE</span></div>
        <ul class="ul usage">{usage}</ul>
      </div>
    </div>

    <div class="col">
      <div class="h"><b>07 在产品里</b><span>IN THE PRODUCT</span></div>
      <div class="mocks">
        {mock_setup(d)}
        {mock_report(d)}
        {mock_share(d)}
      </div>
    </div>
  </div>

  <div class="copy-strip">
    <div class="cs"><b>开始</b><span>{esc(c["start"])}</span></div>
    <div class="cs"><b>空状态</b><span>{esc(c["empty"])}</span></div>
    <div class="cs"><b>结束</b><span>{esc(c["ended"])}</span></div>
    <div class="cs"><b>分享页脚</b><span>{esc(c["share"])}</span></div>
  </div>

  <div class="foot">
    <div>
      <div class="foot-label">COLOUR</div>
      <div class="palette">{palette_html(accent_hex)}</div>
    </div>
    <div>
      <div class="foot-label">TYPE</div>
      <div class="typenote">{TYPE_NOTE}</div>
    </div>
    <div class="legal">
      Direction {d["num"]} / 05 &nbsp;·&nbsp; Options only — not the final name &nbsp;·&nbsp; T03 &nbsp;·&nbsp; 2026-11-12<br>
      Approximate trademark screen, not legal clearance. &nbsp;<span class="train">训练参考，不是能力判定</span>
    </div>
  </div>
</div>
</body>
</html>
'''


def card_html(d: dict) -> str:
    accent_hex = {"deep": "#7f2f23", "green": "#5f7a5b"}.get(d["accent"])
    do = "".join(f"<p>{esc(t)}</p>" for t in d["tone_do"])
    dont = "".join(f"<p>{esc(t)}</p>" for t in d["tone_dont"])
    c = COPY[d["num"]]
    return f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>{esc(d["name"])} · concept card {d["num"]} — T03 options only</title>
<style>
{CSS}
</style>
</head>
<body class="board" data-accent="{d["accent"]}" data-dir="{d["num"]}">
<div class="card-sheet">
  <div class="card-head">
    <div><span class="dir">CONCEPT CARD {d["num"]} / 05</span> &nbsp;·&nbsp; {esc(d["name"])} {esc(d["pinyin"])} &nbsp;·&nbsp; T03</div>
    <div>NOT BOARDED &nbsp;·&nbsp; OPTIONS ONLY &nbsp;·&nbsp; 2026-11-12</div>
  </div>

  <div class="card-main">
    <div>
      <h1 class="card-name">{esc(d["name"])}</h1>
      <div class="card-en">{esc(d["en_kicker"])} &nbsp;·&nbsp; AI 语音模拟面试</div>
      <p class="card-slogan">{esc(d["slogan"])}</p>
      <p class="card-pos">{esc(d["positioning"])}</p>
      <div class="card-tone">
        <div class="do"><b>可以说</b>{do}</div>
        <div class="dont"><b>不要说</b>{dont}</div>
      </div>
    </div>
    <div class="card-right">
      <div class="card-facts">
        <div class="card-fact"><b>为什么是它</b><p>{esc(d["card_why"])}</p></div>
        <div class="card-fact"><b>最大风险</b><p>{esc(d["card_risk"])}</p></div>
        <div class="card-fact"><b>适合谁</b><p>{esc("；".join(d["target"][:2]))}</p></div>
        <div class="card-fact"><b>路线 / 评分</b><p>{esc(d["route"])}　评分 {d["score"]} / 5</p></div>
      </div>
    </div>
  </div>

  <div class="card-mock">
    <div class="mocks">{mock_report(d)}</div>
  </div>

  <div class="copy-strip card-copy">
    <div class="cs"><b>开始</b><span>{esc(c["start"])}</span></div>
    <div class="cs"><b>空状态</b><span>{esc(c["empty"])}</span></div>
    <div class="cs"><b>结束</b><span>{esc(c["ended"])}</span></div>
    <div class="cs"><b>分享页脚</b><span>{esc(c["share"])}</span></div>
  </div>

  <div class="card-foot">
    <div style="display:flex;gap:5px">{palette_html(accent_hex)}</div>
    <div class="train">训练参考，不是能力判定</div>
    <div style="text-align:right">Options only — not the final name · Approximate trademark screen, not legal clearance.</div>
  </div>
</div>
</body>
</html>
'''


def comparison_html() -> str:
    rows = []
    route_short = {"01": "B 教练 / 机构", "02": "A 功能工具", "03": "A 工具 / 专业",
                   "04": "B 陪练 / 社群", "05": "C 档案 / 复盘"}
    risk_short = {"01": "通用词、裸词弱", "02": "通用短语、41 类待查", "03": "41 类有近似标",
                  "04": "35/45 类已注册", "05": "42 类已注册"}
    one_line = {"01": "面试的底气，是练出来的。", "02": "练过了，都是小场面。",
                "03": "先试个音，再上场。", "04": "找个话搭子，把面试聊顺。",
                "05": "心里有谱，上场不慌。"}
    for d in DIRECTIONS:
        rows.append(
            f'<tr><td class="n">{esc(d["name"])}</td><td>{esc(d["en"] or "—")}</td>'
            f'<td>{esc(one_line[d["num"]])}</td><td>{esc(route_short[d["num"]])}</td>'
            f'<td>{esc(risk_short[d["num"]])}</td><td class="num">{d["score"]}</td></tr>')
    return f'''<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>T03 · 五个名字，三条生意 — 品牌方向方案</title>
<style>
{CSS}
</style>
</head>
<body>
<div class="cmp">
  <div class="cmp-kicker">
    <div><span class="dir">T03 · BRAND OPTIONS</span> &nbsp;·&nbsp; 面镜之后 &nbsp;·&nbsp; 2026-11-12</div>
    <div>OPTIONS ONLY · NO NAME CHOSEN</div>
  </div>

  <h1>五个名字，三条生意</h1>
  <p class="lede">面镜之后，我们准备了 5 个方向、3 张整版、2 张概念卡。名字可以更长、可以更暖、也可以不提“面试”。这一页只做一件事：让你看清选哪个、为什么、以及选完会发生什么。</p>

  <div class="cmp-status">
    <b>当前状态</b>
    <p>选项阶段，还没有选名字。产品没有改名，没有任何产品代码改动；T08 在你选定之前不会动手。所有商标与域名只做了粗略检索，<b>不构成法律意见</b>；所有价格都是假设，产品里没有任何支付改动。</p>
  </div>

  <h2>一、五个方向 <span>THE FIVE</span></h2>
  <p class="sub">评分是 5 个维度加权后的 1–5 分，只是决策辅助，不是结论。最大风险那一列，是真正要先解决的问题。</p>
  <table>
    <thead><tr><th>名字</th><th>英文</th><th>一句话</th><th>最适合</th><th>最大风险</th><th style="text-align:right">评分</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
  <p class="note">为什么不是「镜子」「第二遍」「彩排间」「校样」「私面」：上一轮已经讨论过，这几个方向要么被 HiringMirror 一类产品占着，要么太像「面试工具」。这一轮刻意换了五块地——攒底气、把场面变小、试个音、找个搭子、练成有谱。</p>

  <h2>二、三张整版 <span>BOARDS</span></h2>
  <p class="sub">整版 = 完整的一页品牌世界：定位、适合谁、声音、为什么是它、风险、产品里的三个界面、字标与色板。</p>
  <div class="thumb-grid">
    <div class="thumb"><img src="boards/xiao-chang-mian.png" alt="小场面 board"><div class="cap"><b>02 小场面</b><span>NO BIG DEAL · 4.15</span></div></div>
    <div class="thumb"><img src="boards/diqi.png" alt="底气 board"><div class="cap"><b>01 底气</b><span>POISE · 4.05</span></div></div>
    <div class="thumb"><img src="boards/shi-yin.png" alt="试音 board"><div class="cap"><b>03 试音</b><span>SHIYIN · 3.95</span></div></div>
  </div>

  <h2>三、两张概念卡 <span>CONCEPT CARDS</span></h2>
  <p class="sub">概念卡 = 没有做成整版，但值得你看一眼的两个方向；选中任意一张，T08 就从那张卡的文案和色板开始。</p>
  <div class="cards-grid">
    <div><img src="concept-cards/hua-da-zi.png" alt="话搭子 card"><div class="cap"><b>04 话搭子</b><span>TALK MATE · 3.55 · 最暖</span></div></div>
    <div><img src="concept-cards/you-pu.png" alt="有谱 card"><div class="cap"><b>05 有谱</b><span>YOUPU · 3.50 · 最像档案</span></div></div>
  </div>

  <h2>四、推荐组合 <span>NOT A WINNER</span></h2>
  <p class="sub">下面不是“我们建议 X”，而是“如果你想要 X，就先看 Y”。最后仍然是你选。</p>
  <div class="recommend">
    <div>
      <h3>三种口味</h3>
      <ul>
        <li><b>要最好记、最好转述</b> → 小场面（玩、暖、把面试变小）。</li>
        <li><b>要最稳、最好卖给机构</b> → 底气（成熟、能长到付费冲刺和校园）。</li>
        <li><b>要最像产品本身</b> → 试音（声音、节奏、专业感）。</li>
      </ul>
    </div>
    <div>
      <h3>先等等，或者都不选</h3>
      <ul>
        <li><b>最暖、但词太挤</b> → 话搭子：35/45 类已有注册，适合当陪练人格，不适合当唯一品牌。</li>
        <li><b>最像档案、但有 42 类</b> → 有谱：适合复盘/年度档案，先要解决商标。</li>
        <li><b>都不喜欢</b> → 直接说，我们换一个方向再出一轮；这一包不是“只能五选一”。</li>
      </ul>
    </div>
  </div>

  <h2>五、三条包装路线 <span>PACKAGING</span></h2>
  <p class="sub">价格全部是假设，没有实现；没有结账页、没有付费墙、没有功能锁。</p>
  <div class="routes">
    <div class="route"><b>A · 功能工具</b><div class="price">角色题包 ¥39–69（假设）</div>
      <p>免费把整场练完：真实追问、压力节奏、能改的复盘。付费买的是策展，不是 token。</p>
      <p class="no">推荐先走 · 零新增人力</p></div>
    <div class="route"><b>B · 教练 / 陪练</b><div class="price">7 天冲刺 ¥199–299（假设）</div>
      <p>按天练、按天报，最后一场全真模拟；人工复盘另计。适合面试在 2–6 周内的人。</p>
      <p class="no">上限最高 · 需要人力</p></div>
    <div class="route"><b>C · 档案 / 复盘</b><div class="price">年度档案 ¥99–199（假设）</div>
      <p>每一场是一期，趋势是目录；适合长线求职和愿意分享报告的人。</p>
      <p class="no">留存最好 · 设计重</p></div>
  </div>

  <h2>六、本机能说什么，不能说什么 <span>LOCAL-FIRST</span></h2>
  <p class="sub">这是最容易说错的一段。下面每一条都可以被代码验证，别为了好听改强。</p>
  <div class="claims">
    <div class="claim"><b>现在就能说</b><p>不用注册，没有云端账号；Key 只保存在本机；面试记录存在本机，随时可以导出；模型用你自己的 Key，费用直接付给模型服务商。</p></div>
    <div class="claim bad"><b>现在不能说</b><p>“录音不上传”——当前转写走浏览器的语音服务，等本机 Whisper 落地后才成立。“完全离线”永远不成立：回答文字会发给你配置的模型服务，面试官语音由在线语音服务合成（缓存在本机）。</p></div>
  </div>

  <h2>七、需要你决定的五件事 <span>DECIDE</span></h2>
  <ol class="checklist">
    <li>五个方向里，你最想把哪个放到桌面上？还是都不选？</li>
    <li>语气要更稳（底气），还是更暖更可爱（小场面 / 话搭子）？</li>
    <li>包装先走哪条：A 工具、B 教练、C 档案？</li>
    <li>英文 / 拼音要不要出现在启动页的小字里？</li>
    <li>要不要先给 3–5 个目标用户看一轮，再定？</li>
  </ol>

  <div class="cmp-foot">
    <div>T03 · 品牌方向方案 · 选项阶段 · 无产品代码改动</div>
    <div>Approximate trademark screen, not legal clearance · 训练参考，不是能力判定</div>
  </div>
</div>
</body>
</html>
'''


def main() -> int:
    (DOCS / "boards").mkdir(parents=True, exist_ok=True)
    (DOCS / "concept-cards").mkdir(parents=True, exist_ok=True)
    for d in DIRECTIONS:
        if d["num"] in {"01", "02", "03"}:
            path = DOCS / "boards" / f"{d['slug']}.html"
            path.write_text(board_html(d), encoding="utf-8")
            print(f"board  {path.relative_to(ROOT)}  {path.stat().st_size} bytes")
        else:
            path = DOCS / "concept-cards" / f"{d['slug']}.html"
            path.write_text(card_html(d), encoding="utf-8")
            print(f"card   {path.relative_to(ROOT)}  {path.stat().st_size} bytes")
    cmp_path = DOCS / "comparison.html"
    cmp_path.write_text(comparison_html(), encoding="utf-8")
    print(f"page   {cmp_path.relative_to(ROOT)}  {cmp_path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
