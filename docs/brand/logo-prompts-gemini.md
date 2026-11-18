# 小场面 · 新 logo 提示词（Gemini 生图 / Nano Banana）

日期：2026-11-18
用途：替换 `docs/brand/final/source/youpu-logo.png`（现为 3D loop），与新界面（练习场 v3）配套。
色彩：墨绿 `#17352B`、橙 `#E4612B`、纸白 `#F4F3EE`。

---

## 0. 先定一条原则

**让 Gemini 只画符号，不要让它写中文。**

现役中文字标是衬线体（思源宋 / Songti），生图模型写汉字必然出现多笔、错字、字距乱。正确做法是：AI 出 mark，字标用真实字体排，两者在代码里组合（`<svg> + <b>小场面</b>`）。

只有在需要看整体气质时，才用第 4 节的 lockup 提示词，且结果只当情绪板，不当成品。

---

## 1. 主推方向 A：收口（一句说完，画个句号）

**概念**：一笔从粗到细的弧线，收成一个实心点。读作「话说完了，收住」——正好对上「练过了，都是小场面」。

**Prompt（1:1）**

```
Design a flat vector logo mark for a Chinese voice-interview practice app.

Concept: a single confident brush-like stroke that starts thick on the left, sweeps
down and to the right, and resolves into one solid dot. It should read as "one
sentence, closed with a period" — completion, not aggression.

Style: geometric, minimal, editorial. Flat 2D only. Two colors maximum: deep
forest green #17352B for the stroke and dot; background transparent or warm paper
#F4F3EE. Optional single accent: the dot may be burnt orange #E4612B instead of
green.

Hard constraints:
- No text, no letters, no Chinese characters, no numbers.
- No gradient, no glow, no shadow, no 3D, no bevel, no texture, no outline.
- One continuous stroke plus one dot. Nothing else.
- Monoline weight variation is welcome (thick to thin), but the dot must be a
  clean circle, not a blob.
- Must stay recognizable when scaled to 16×16 pixels: keep the stroke at least
  8 units thick in a 100-unit grid, and leave 12% clear space on all sides.
- Centered composition, generous negative space, no frame, no background scene.

Output: a single mark on a plain background, centered, square canvas.
```

**为什么是它**：一形一义（收口）、两色可印、16px 不糊、和「小场面」的自嘲语气同频，而且不会撞上常见的「声波柱状图」。

---

## 2. 备选方向 B：印章（把大场面盖小）

```
Design a flat vector logo mark for a Chinese voice-interview practice app.

Concept: a small rounded-square seal, slightly rotated (about -6 degrees), with
one corner open — a notch cut out of the lower right — and a single dot sitting
just outside the opening. It reads as "a stamp pressed on something big, made
small". Seal energy, not literal Chinese seal script.

Style: flat 2D, geometric, warm editorial. Deep forest green #17352B outline,
burnt orange #E4612B dot, transparent or paper #F4F3EE background.

Hard constraints:
- No text, no characters, no letters, no numbers, no fake seal script.
- No gradient, no 3D, no shadow, no emboss, no grunge texture, no paper grain.
- Two colors only. Uniform stroke weight. Rounded corners, not sharp.
- Must read at 16×16: stroke thick enough to survive, notch wide enough to see.
- Centered, 12% clear space, square canvas, plain background.
```

---

## 3. 备选方向 C：一条上扬的声线

```
Design a flat vector logo mark for a Chinese voice-interview practice app.

Concept: three short horizontal strokes stacked like a voice level meter, but
drawn as one continuous hand-set line rather than bars — the strokes step upward
left to right, and the top stroke ends in a small dot. Reads as "voice, going up".

Style: flat 2D, editorial, slightly warm. Deep forest green #17352B strokes,
burnt orange #E4612B dot, transparent or paper #F4F3EE background.

Hard constraints:
- No text, no letters, no numbers.
- No gradient, no glow, no shadow, no 3D, no rounded "app icon" gloss.
- Exactly three strokes plus one dot. Even spacing.
- Must survive 16×16: minimum stroke gap equals stroke weight.
- Centered, 12% clear space, square canvas, plain background.
```

**注意**：这个方向最容易撞「音频/播客 App」，所以第 8 节的查重必须做。

---

## 4. 横版 lockup（只看气质，不当成品）

```
Logo lockup for a Chinese brand, horizontal, on warm paper #F4F3EE.

Left: a flat geometric mark — one thick-to-thin sweep resolving into a solid dot,
deep forest green #17352B with an orange #E4612B dot, about 28px optical size.
Right: the Chinese name 小场面 set in a high-contrast Chinese serif (Songti /
Source Han Serif), 600 weight, tight optical spacing, same green.
Below the name, a small uppercase letterspaced mono kicker: XIAOCHANGMIAN, in
60% opacity green.

Style: editorial, restrained, print-ready. No shadows, no gradients, no 3D, no
gloss, no decorative frame.

Composition: 4:1 horizontal canvas, mark and text optically balanced on the
baseline, 12% clear space.
```

生成后**只用来看比例和气质**：中文大概率写错，字标最终由代码排版。

---

## 5. 单色 / 反白版

```
Take the attached mark and produce two flat variants on one canvas, side by side,
equal size, plain background:

Left: single-color version — the entire mark in solid deep forest green #17352B
on paper white #F4F3EE. No second color, no opacity change.
Right: reversed version — the entire mark in paper white #F4F3EE on solid deep
forest green #17352B.

Keep the geometry byte-identical between the two. No gradient, no shadow, no
outline, no texture. Both must stay legible if reduced to 16×16.
```

单色版是硬指标：logo 一旦靠第二种颜色才成立，印刷、favicon、水印都会崩。

---

## 6. App icon / favicon

```
App icon, 1024×1024, flat.

Background: solid deep forest green #17352B, full bleed, no gradient.
Centered: the attached mark, scaled so its bounding box is 56% of the canvas
width, drawn in paper white #F4F3EE with the dot in burnt orange #E4612B.
No rounded-corner mask drawn by you — the OS applies it. Keep 18% safe margin
inside the canvas.
No text, no shadow, no gloss, no inner glow, no border.
```

---

## 7. 迭代 / 修图（在 Gemini 里用「上传参考图 + 编辑」）

保持几何不变、只改一件事：

```
Using the attached mark as reference, keep the exact same geometry, stroke
weight and proportions. Change only ONE thing: make the dot 20% smaller and move
it 4% closer to the end of the stroke. Everything else pixel-identical. Same two
colors, flat, no new details.
```

```
Using the attached mark as reference, keep the exact geometry. Redraw it at
16×16 and 32×32 pixel grids and show both at 16× actual size on a neutral gray
background, nearest-neighbor scaling, so I can judge whether it survives. Do not
add details to compensate.
```

```
Using the attached mark as reference, keep the exact geometry but correct the
proportions: the stroke should be 15% thicker at its widest, and the dot should be
optically centered on the stroke's end rather than sitting low. Flat, two colors,
no new elements.
```

---

## 8. Negative prompt（Gemini 没有独立字段时，追加在末尾）

```
Avoid: text, letters, Chinese characters, fake seal script, gradient, mesh
gradient, glow, neon, drop shadow, inner shadow, bevel, 3D render, glass,
metallic, chrome, gloss, sticker outline, paper texture, grunge, noise,
watermark, multiple logo variants in one image, mockup scene, laptop, phone,
business card, hand holding logo, speech bubble, microphone, headset, brain,
lightbulb, rocket, puzzle piece.
```

---

## 9. 生成设置

1. 比例：mark 用 1:1；lockup 用 4:1（没有就 16:9 裁）。
2. 一次只跑一个方向，同方向连出 4 张再挑，不要三个方向混着看。
3. 挑中之后**不要重新生成**，改用第 7 节的「编辑」逐步微调——重生成会换掉几何。
4. 定稿导出：1024 PNG 透明底，外加 512 / 96 / 40 三个尺寸。

---

## 10. 验收（六条，全过才算能用）

1. 缩到 16×16 还能认出是「一笔 + 一点」，不是一坨。
2. 单色（全墨绿）成立，不靠橙色也读得懂。
3. 反白（纸白 on 墨绿）成立，边缘不发虚。
4. 没有渐变、阴影、3D，纯平面可印。
5. 和现有 `.brand-lockup` 的 28–40px 光学校正视觉得配，不抢字标。
6. 商标初查：不与「小场面」类目 42 已有注册、以及那个同名音乐 App 的图标混淆。**这一条必须人工做，我不能替你判断。**

---

## 11. 落地时要一起改的地方

1. `docs/brand/final/brand-spec.md`：`S4 LOGO_MARK` 现在写的是「3D loop」，换成新 mark 的说明与源文件。
2. `docs/brand/final/source/youpu-logo.png` → 新的 `logo-source.png`。
3. `web/assets/brand/`：`logo-96.webp`、`logo-40.webp` 重新导出。
4. `docs/design/ref/start-page.html` 里的内联 SVG 占位换成新 mark。
5. favicon / apple-touch-icon 同步。
