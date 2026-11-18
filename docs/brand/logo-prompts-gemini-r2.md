# 小场面 · logo / App 图标提示词（第二轮：加锚点）

日期：2026-11-18
针对第一轮反馈：结果太抽象、缺锚点、不像一个完整的 App 图标。

## 这一轮改了什么

1. **加一个必须先被认出的实物**：话筒 / 台词卡 / 小舞台。不允许「一笔弧线」这种没有指涉的形状。
2. **分两层交付**：App 图标（有层次、有光影、可有一层微渐变）+ 平面 mark（两色、可印、可缩到 16px）。第一轮把两者混成一个要求，结果两边都不够。
3. **给「完成度」下定义**：背景层 + 主体层 + 阴影层 + 一个强调色。有这四层就是完整图标，缺一层就显得空。
4. **给「锚点」下定义**：96px 下至少能看清对象的两个部件（话筒头 + 支架 / 卡片的折角 + 一条字线 / 幕布 + 台面）。

## 一条取舍

具体程度和可缩小性是反比。所以固定成两件东西：

1. 图标用「具体版」，装在 1024 / 512 / 180 / 96。
2. 页头字标旁的 28–40px 位置用「平面 mark 版」，由具体版简化而来。

不要指望一张图同时干这两件事。

---

## 0. 先跑这张校准表（选平衡点）

一次生成 4 档，指哪档就照哪档往下做。这一步能省掉三轮来回。

```
One image, 2×2 grid, four versions of the same app icon concept, same colors and
same composition, differing only in level of detail:

Top-left: ultra minimal — the subject reduced to one flat silhouette, no interior
detail.
Top-right: minimal — silhouette plus one interior line.
Bottom-left: medium — silhouette plus grille lines and a base, three layers.
Bottom-right: rich — full detail: capsule head with three grille lines, U-shaped
yoke on both sides, stem, round base, stage arch behind with five curtain folds,
one small orange dot as a record light.

Subject: a vintage studio microphone standing in front of a shallow stage arch.
Colors: deep forest green #17352B background, paper white #F4F3EE subject, burnt
orange #E4612B accent. Flat vector, soft single shadow per layer, no 3D render,
no gloss, no text.

Even grid, thin white gutters, each tile labeled only by position — no words.
```

选完告诉我编号，我按那一档出定稿提示词。

---

## 1. 方向 A：立式话筒 + 幕布拱（主推）

**为什么是它**：话筒是这类产品唯一不需要解释的锚点；幕布拱把它从「录音工具」拉回「面试现场」；两件东西都是几何形状，缩到 96px 仍成立。

### A1 App 图标（具体版）

```
A modern flat-illustration app icon, square 1024×1024.

Subject, instantly recognizable: a vintage studio microphone standing centered on
a small round base. The mic head is a vertical rounded capsule with three thin
horizontal grille lines near its top. A U-shaped yoke grips the capsule on both
sides; a short straight stem connects the yoke to a circular base. Behind the
microphone stands a shallow stage arch — a curtain proscenium — spanning 78% of
the width, with five soft vertical folds. One small burnt-orange dot floats at the
upper right, like a record light.

Composition: the microphone is 46% of the canvas height and sits on an implied
floor line at 78% height; the arch sits behind it and is cropped at the left and
right edges; 14% clear margin on all sides; nothing touches the edge.

Color: background deep forest green #17352B with a very subtle vertical gradient
to #1E4133; microphone in paper white #F4F3EE with a darker green #143027 on its
shadow side; arch in #22493A; accent dot #E4612B.

Depth: flat vector with exactly two soft shadows — one soft shadow behind the
microphone, one soft contact shadow under the base. No bevel, no gloss, no
highlight rim, no 3D render, no photorealism, no noise, no texture.

Style: contemporary editorial iconography, confident geometry, crisp edges,
print-quality, generous negative space.

No text, no letters, no numbers, no watermark, no device mockup, no frame.
```

### A2 平面 mark（同一概念的简化版，给页头用）

```
Reduce the attached microphone-and-arch icon to a flat two-color logo mark.

Keep: the capsule head, the U-shaped yoke, the base, and the arch as a single
shallow arc. Remove: grille lines, folds, shadows, gradient, the accent dot's
glow. Use only #17352B and #F4F3EE, plus optionally the dot in #E4612B.

Geometry must be simplified, not redrawn: same proportions, same optical center,
same silhouette family. Uniform edge weight where possible. Transparent
background, centered, 12% clear space, 1:1 canvas.

No text, no letters, no numbers, no gradient, no shadow, no 3D, no outline.
```

### A3 单色 / 反白

```
Using the attached flat mark, produce two side-by-side variants, equal size, plain
background: left, the whole mark in solid #17352B on #F4F3EE; right, the whole
mark in #F4F3EE on solid #17352B. Geometry identical between both. No second
color, no opacity, no shadow, no outline. Both must remain legible at 16×16.
```

---

## 2. 方向 B：台词卡（折角纸片）

**为什么**：锚点是「纸」和「折角」，一眼是「准备稿」，比话筒更安静，也更贴「小场面」的自嘲。

```
A modern flat-illustration app icon, square 1024×1024.

Subject, instantly recognizable: a stack of two cue cards, the top one slightly
rotated (about -5 degrees) with a folded corner at its lower right. On the top card
sit two thick horizontal text lines, the lower one shorter, ending in a small
burnt-orange dot. A thin orange edge peeks out from under the top card, showing
the second card beneath.

Composition: the card stack fills 62% of the canvas width, centered, sitting on an
implied surface at 74% height; 16% clear margin; nothing touches the edge.

Color: background deep forest green #17352B with a subtle vertical gradient to
#1E4133; top card in paper white #F4F3EE; text lines in #17352B; second card edge
in #E4612B at 85% opacity; folded corner in #DCD8CB so the fold reads as a
triangle.

Depth: flat vector, one soft shadow under the card stack, one thin darker edge on
the fold. No bevel, no gloss, no 3D render, no paper texture, no noise.

Style: contemporary editorial iconography, geometric, confident, print-quality.
No text, no real letters, no numbers, no watermark, no mockup.
```

改平面 mark 时保留：折角三角 + 两条字线 + 小圆点；去掉渐变、阴影、第二张卡的厚度。

---

## 3. 方向 C：小舞台（幕布 + 一束光 + 一把椅子）

**风险最高**：三个元素，96px 下容易糊。只在你想要「最具体、最有故事」时用。

```
A modern flat-illustration app icon, square 1024×1024.

Subject, instantly recognizable: a tiny stage seen from the front. A proscenium
arch with five soft curtain folds frames the scene; a warm diagonal spotlight falls
from the upper left onto a single simple chair standing at center on a low round
platform. The chair is a plain silhouette: backrest, seat, four straight legs.

Composition: arch spans 80% of the width and is cropped left and right; chair is
32% of the canvas height and sits on the platform at 76% height; the light beam is
a soft-edged translucent triangle at 18% opacity.

Color: background #17352B; curtains #22493A; platform #1B3C31; chair and arch edge
in #F4F3EE; spotlight in #F4F3EE at low opacity; one #E4612B dot at the upper
right as a record light.

Depth: flat vector, one soft shadow under the platform, no bevel, no gloss, no 3D
render, no texture, no photorealism.

Style: contemporary editorial iconography, generous negative space, print-quality.
No text, no letters, no numbers, no watermark, no mockup, no people.
```

---

## 4. 直接追加在任意提示词末尾的「防抽象」句

```
Legibility requirement: at 96 pixels the silhouette must still show at least two
distinct parts of the object (capsule head and yoke, or card and folded corner, or
curtain and platform). Do not reduce the subject to a single abstract stroke or an
ambiguous blob. If a detail would disappear below 96px, remove it rather than let
it turn to mush.
```

## 5. 追加在末尾的「防廉价」句

```
Finish level: a shipping app icon, not a sketch. Exactly three tonal layers
(background, subject, shadow) plus one accent color. Crisp vector edges, even
optical weight, no stray marks, no decorative dots, no fake texture. Centered and
optically balanced.
```

## 6. Negative（这一轮新增的重点）

```
Avoid: abstract single stroke, ambiguous blob, letterform, fake Chinese
characters, gradient mesh, neon glow, glass, chrome, metallic, sticker outline,
drop shadow with large blur, 3D render, clay render, isometric scene, mockup on
phone, business card, hand, multiple icons in one image (except the calibration
grid), speech bubble, podcast microphone with headphones, radio tower, brain,
lightbulb, rocket, puzzle piece.
```

---

## 7. 生成设置

1. 尺寸：图标 1024×1024 一次出；不要先出 512 再放大会糊。
2. 顺序：先跑第 0 节校准表 → 选档 → 跑 A1/B1/C1 → 挑选 → 用编辑模式改（不要重新生成）。
3. 每一版都存：`docs/brand/final/source/icon-v{n}.png`，免得挑花眼后找不回上一版。
4. 定稿再降采样：512 / 180 / 96 / 40，逐档看一眼有没有细节糊成一团。

## 8. 验收（这一轮加了三条）

1. 96px 下能说出「这是话筒 / 卡片 / 舞台」，不需要解释。
2. 单色版成立；反白版边缘不发虚。
3. 三层 + 一强调色齐了，不空。
4. 没有渐变糊、没有多余装饰点、没有假文字。
5. 和 `#17352B` 的界面放在一起，图标不抢标题。
6. 平面 mark 版能缩到 16px 仍可辨。
7. 商标初查仍需人工做，我不替你判断。

---

## 9. 定稿档（校准表第 2–3 档）

你选了 2 和 3：轮廓 + 一条到两条内线 + 底座，三层色调。下面是按这一档写死的提示词。

**锁档的办法是数形状。** 不给形容词，给清单：图标总共 6–7 个形状，多一个都算跑偏。

### A 话筒（主推）

```
A modern flat app icon, square 1024×1024. Deliberately mid-detail: a clear
silhouette plus two interior lines and a base. Nothing more.

Draw exactly these seven shapes, nothing else:
1. Background: deep forest green #17352B, very subtle vertical gradient to #1E4133.
2. Stage arch: one shallow arc band in #22493A, spanning 76% of the width, cropped
   at both left and right edges. No curtain folds, no verticals.
3. Microphone: one solid paper-white #F4F3EE silhouette — a vertical capsule head,
   a U-shaped yoke gripping it on both sides, a short straight stem, all merged into
   a single shape.
4. Two thin horizontal grille lines cut out of the capsule head, evenly spaced,
   showing the background green through them.
5. Base: one flat ellipse under the stem, paper white.
6. Contact shadow: one soft ellipse under the base, 25% opacity, no blur ring.
7. Accent: one small dot #E4612B at the upper right, 6% of canvas width.

Composition: microphone height 48% of the canvas, centered; base sits at 78%
height; 16% clear margin on all sides; nothing touches an edge.

Flat vector. No gradient on the subject, no gloss, no bevel, no rim light, no 3D,
no texture, no extra dots, no extra lines, no folds, no highlights.

No text, no letters, no numbers, no watermark, no mockup, no frame.

If you are unsure whether a detail belongs, remove it. Six shapes done cleanly is
better than nine done loosely.
```

### A·平面版（同一几何，删层）

档位低的好处：图标和 mark 几乎是同一个东西，不需要重画。

```
Take the attached icon and flatten it into a two-color logo mark.

Remove: the background gradient, the contact shadow, the arch's tonal difference.
Keep: the microphone silhouette, the two grille lines, the base, the arch as a
single arc, the dot.

Two colors only: #17352B and #F4F3EE, dot in #E4612B. Transparent background.
Geometry identical to the attached icon — scale it, do not redraw it. Centered,
12% clear space, 1:1 canvas.

No gradient, no shadow, no outline, no 3D, no text.
```

### B 台词卡

```
A modern flat app icon, square 1024×1024. Deliberately mid-detail: a clear
silhouette plus two interior lines. Nothing more.

Draw exactly these six shapes, nothing else:
1. Background: deep forest green #17352B, very subtle vertical gradient to #1E4133.
2. Card: one paper-white #F4F3EE rounded rectangle, rotated about -4 degrees,
   filling 60% of the canvas width, centered.
3. Fold: one triangle at the card's lower-right corner, filled #DCD8CB, reading as
   a folded corner.
4. Two thick horizontal lines in #17352B on the card, the upper one full width, the
   lower one about 60% width and ending in a dot.
5. Accent: one #E4612B dot at the end of the lower line, same diameter as the line
   thickness.
6. Contact shadow: one soft shadow under the card, 22% opacity.

Composition: card centered, sitting on an implied surface at 76% height; 16% clear
margin; nothing touches an edge.

Flat vector. No paper texture, no noise, no gloss, no bevel, no 3D, no extra card
edges, no extra text lines, no highlights, no fake letters.

No text, no real letters, no numbers, no watermark, no mockup.

If unsure whether a detail belongs, remove it.
```

### 防跑偏的三句话（每次都贴）

```
Detail budget: six to seven shapes total, including background and shadow. Do not
add folds, highlights, gradients on the subject, extra dots, or decorative lines.
```

```
Consistency: every interior detail must be at least 3% of the canvas wide, so it
survives at 96 pixels. If a line would be thinner than that, delete it instead of
thinning it.
```

```
Silhouette test: fill the whole subject in solid black. It must still read as a
microphone on a base (or a card with a folded corner). If the silhouette is
ambiguous, fix the silhouette — not the details.
```

### 这一档的取舍

1. 96px 能认出话筒，40px 开始只剩「胶囊 + 底座」，16px 只剩剪影。页头用平面版，不要用图标版缩。
2. 三档以下不要再减：再减就回到第一轮那种「一笔弧线」。
3. 四张里如果出现多余折线、第二个点、渐变高光，直接弃用，不要修。

---

## 10. 构图修正（话筒占比太小、太呆板）

问题不在细节，在构图：主体只占 48%、正放居中、四边留白均匀——这是「产品图」的构图，不是 logo 的构图。

### 四条改法

1. **满幅**：话筒高度 48% → **68%**，宽度不再居中放在空地里。
2. **斜一点**：话筒与幕布拱都转 **9°**，方向相反，形成一条对角线。
3. **错位**：话筒中心左移 6%，拱带右侧抬高，强调色点放在右上角对角配重。
4. **切出去**：底座被底边切掉 40%，拱带两端溢出画布——溢出是「图标」的语言，不是缺陷。

占比上限：主体 bbox 不超过 76%，超过就变成头像裁切，反而不好认。

### A1·满幅斜置版（推荐）

```
A modern flat app icon, square 1024×1024. Bold, logo-like composition: close crop,
a slight tilt, one clear diagonal. Mid-detail: silhouette plus two interior lines
and a base.

Draw exactly these seven shapes, nothing else:
1. Background: deep forest green #17352B, subtle vertical gradient to #1E4133.
2. Stage arch: one shallow arc band in #22493A, rotated 9 degrees clockwise,
   spanning 120% of the canvas width so both ends bleed past the left and right
   edges. No folds, no verticals.
3. Microphone: one solid paper-white #F4F3EE silhouette — vertical capsule head,
   U-shaped yoke on both sides, short straight stem, merged into a single shape.
   Rotate the whole microphone 9 degrees counter-clockwise so it leans against the
   arch's diagonal. Height 68% of the canvas. Optical center at 46% width, 54%
   height — deliberately off-center.
4. Two thin grille lines cut out of the capsule head, parallel to the capsule's
   short axis, evenly spaced, showing background green through them.
5. Base: one flat ellipse under the stem, paper white, cropped by the bottom edge —
   about 40% of it sits below the frame.
6. Shadow: one soft band under the base, 25% opacity, fading into the bottom edge.
7. Accent: one small dot #E4612B at 78% width, 18% height — it counterweights the
   low-left mass.

The microphone head must break at least 6% above the arch band, so the two shapes
overlap and read as depth rather than as a flat diagram.

Composition rules: no symmetrical, upright, centered arrangement. Exactly one
diagonal. Two intentional crops (arch sides, base bottom). Clear margin 10% on the
uncropped sides only.

Flat vector. No gradient on the subject, no gloss, no bevel, no rim light, no 3D,
no texture, no extra dots, no extra lines, no folds.

No text, no letters, no numbers, no watermark, no mockup, no frame.

If unsure whether a detail belongs, remove it.
```

### A2·极近特写版（更激进，先当备选）

不带底座、只留话筒头与支架，上下都切——最像图标，但会丢掉「立式话筒」的完整指涉。

```
A modern flat app icon, square 1024×1024. Extreme close crop of a vintage studio
microphone, tilted, filling the frame.

Draw exactly these five shapes, nothing else:
1. Background: deep forest green #17352B, subtle vertical gradient to #1E4133.
2. Microphone head: a large paper-white #F4F3EE vertical capsule, rotated 12
   degrees counter-clockwise, cropped by the top edge and occupying 82% of the
   canvas height. Its lower end merges into a short stem that runs out of the
   bottom edge.
3. Two thin grille lines cut out of the capsule, parallel to its short axis,
   evenly spaced.
4. Yoke: one U-shaped paper-white bracket gripping the capsule's lower third on
   both sides, its arms cropped by the left and right edges.
5. Accent: one small #E4612B dot at 24% width, 70% height, sitting in the negative
   space under the yoke's left arm.

No base, no arch, no shadow, no extra elements. The crop itself is the composition:
three edges are broken on purpose.

Flat vector, two colors plus the dot. No gradient on the subject, no gloss, no
bevel, no 3D, no texture.

No text, no letters, no numbers, no watermark, no mockup.
```

### A·平面 mark（保留斜率）

logo 的性格靠角度，不靠细节。平面版必须同样斜 9°，否则页头和图标是两个牌子。

```
Take the attached icon and flatten it into a two-color logo mark.

Remove: background, gradient, contact shadow, arch tonal difference, the accent dot
(when the mark sits next to small text).
Keep: the microphone silhouette at the same 9-degree lean, the two grille lines,
the base, and the arch as a single arc at the same angle.

Two colors only: #17352B and #F4F3EE. Transparent background. Geometry identical to
the attached icon — scale and rotate as one unit, do not redraw upright.
Centered optically, 10% clear space, 1:1 canvas.

No gradient, no shadow, no outline, no 3D, no text.
```

### 追加的三句

```
Anti-stiffness: the subject must not sit upright and centered with equal margins on
all four sides. Use one rotation and one intentional crop.
```

```
Scale: the subject's bounding box should be 66–74% of the canvas height. It should
feel slightly too big for the frame.
```

```
Logo test: at 40 pixels, the tilted silhouette should still read as a microphone
leaning against an arch, not as an upright object in the middle of a square.
```

### 取舍提醒

1. 9° 是上限。再斜就变成「贴纸」，96px 下会歪得像失误。
2. 极近特写版很好看，但没有底座，小尺寸只剩一个圆角矩形；它适合做 App 图标，不适合做页头 mark。
3. 两个版本都不要加第四个元素；满幅之后空间已经很紧。


