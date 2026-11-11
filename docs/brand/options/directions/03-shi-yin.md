# 03 — 试音 (Shìyīn)

**Status:** Option 03 of 05 — not chosen, not the final name.
**Chinese name:** 试音
**Pinyin:** Shìyīn
**English co-name:** Soundcheck (audio tools already use it; Chinese-first lockup, `SHIYIN` as the Latin layer)
**Category descriptor:** AI 语音模拟面试
**Slogan:** 先试个音，再上场。
**Alternate slogan:** 声音对了，人就稳了。

## Positioning

上场前的那一次试音：AI 面试官先听你说，追问你的答案，再告诉你哪一句虚了、哪一句可以更稳。它像调音师，不像评委——不给你下结论，只把你的声音调到能上场。

## Target user

- 声音容易发抖、语速失控、口头禅多的人；
- 销售、教师、咨询、主播、客户成功等靠说话吃饭的岗位；
- 复试/终面候选人：内容已经够了，差的是“说出来像不像”。

## Tone

专业、清爽、后台感。像调音师，不像评委；不夸，也不吓人。

- **可以说：**「再试一遍，这次慢一点。」「这一句，稳了。」
- **不要说：**「你的声音不合格」「你表达有问题」。

## Why it fits

1. **The product is voice-first.** 试音 is the real ritual before any performance — mic, level, one line, then go.
2. **It gives the UI a native visual language**: level meters, sound arcs, waveforms, a needle at 0 — all drawable in CSS with the existing palette.
3. **Professional without being cold.** It can carry a pro/tool tier and B2B training without changing the name.
4. **The report becomes a “试音单”**, which is a natural home for pace, fillers, pauses, and pronunciation — the report's existing expression metrics.

## Route fit

Primary: **Route A (functional tool)** with a professional variant. Secondary: Route B (voice-heavy roles), Route C (a “试音档案”).

## Icon / mascot idea

A VU-meter arc with a needle resting just left of centre, plus three sound arcs. Mascot option: a small microphone whose level meter doubles as a face — keep it abstract; the meter is the mark.

## Risks / association checks

- **Class 41 collision risk is real.** 【民谣在路上 试音间】 is registered in class 41; 快试音 and 海星试唱 are audio apps. The bare word 试音 was not observed in class 9/42, but the compound in class 41 is a warning. A professional search is required before T08 publishes it.
- **Could be read as “mic test only”.** Always attach the descriptor and a value line (“把你的声音调到能上场”).
- **Audio-app crowding** in app-store search; the category descriptor must do the disambiguating.
- **English “Soundcheck”** is used by audio tools; do not lead with it.

## Alternates

- **试音间** — warmer and more place-like, but collides with the class 41 mark above; avoid as a product name.
- **调音** — accurate but cold and technical.
- **开麦** — younger and punchier, but reads as livestream; keep as a campaign word if needed.

## Sample UI copy

| Surface | Copy |
|---|---|
| Header lockup | `试音` + descriptor `AI 语音模拟面试` |
| Start button | `开始试音` |
| Mic check | `说一句话，试试麦。` |
| Empty history | `还没有试音记录。` |
| In-call status | `电平正常 · 面试官在听` |
| End card | `试音结束。听听刚才的自己。` + `训练参考，不是能力判定` |
| Report masthead | `试音 · 面试复盘` |
| Report next line | `语速 246 字/分；下一遍压到 220 试试。` |
| Share footer | `试音 · AI 语音模拟面试` |

## Board

`boards/shi-yin.html` / `boards/shi-yin.png` — full board. Score 3.95 in `naming-criteria.md`.
