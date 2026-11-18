# 给开发的落地提示词（可整段复制）

> 用法：把下面 `---` 之间的内容整段发给执行的开发会话。一次只发一个切片（默认 S1）。

---

## 任务

把 `练习场 v3` 的开始页按设计侧给的参考实现落地。上一轮交付的问题是：功能都在，但结构没换——旧的「左表单 + 右开始卡」两栏还留着，只叠了一层覆盖 CSS，结果页面出现 482px 空洞、14 种字号、趋势条 0 高度。

这一轮不要「再调一调样式」。按参考实现替换结构。

## 你在哪

1. 仓库：`mirror-interview`，服务已在 `http://127.0.0.1:8765` 运行（`/api/health` 返回 ok）。
2. 相关文件：`web/index.html`（结构）、`web/style.css`（旧样式，47KB，不要删）、`web/practice.css`（上一轮新增的覆盖层，本轮要逐步替换掉）、`web/app.js`（逻辑，只改事件绑定，不改业务）。
3. 参考实现：`docs/design/ref/start-page.html`（单文件，双击可开）。先把它在浏览器里打开，对着看一遍再动手。
4. 验收工具：`docs/design/ref/run-audit.mjs` + `docs/design/ui-audit.js`。

## 硬约束（违反任一条即判不合格）

1. **新结构用新 class。** 开始页的根容器换成 `.yf-setup`，内部全部新 class（`yf-focus` / `yf-brief` / `yf-trend` / `yf-bar`）。不要给 `.setup-layout`、`.start-card`、`.start-trend-bars` 继续打补丁。
2. **不再新增 `!important`。** `practice.css` 现有 1 处，本轮只能减不能增。
3. **字号只允许 12 / 13 / 16 / 20 / 26 / 34 / 46 / 72。** 不许出现 10.5 / 11 / 11.5 / 12.5 / 13.5。旧样式里这些值要通过「旧 class 只作用于旧页面」隔离，不是逐个覆盖。
4. **可点区域 ≥ 44×44。** 包括品牌 lockup、图标按钮、抽屉底部链接。
5. **不许删功能。** 麦克风测试、三道检查清单、模型 Key 状态、历史、隐私、反馈、音效开关、报告失败态、`/api/focus` 全部保留。设置字段一个都不能少（岗位 / 背景 / JD / 城市 / 年限 / 薪资 / 声音 / 压力四项 / 停顿时长 / 麦克风）。
6. **不许编数据。** 趋势条、目标卡、分数都来自接口；接口没有就显示空态，不要写死演示值。

## 参考实现怎么用

1. 打开 `docs/design/ref/start-page.html`，右上角「演示」可切 6 场 / 1 场 / 0 场，三种状态都要对着做完。
2. 抄结构：`header.topbar` → `main` 里的 `.focus` / `.brief` / `.trend` → `footer.actionbar`（`position:fixed`）。
3. 抄 token：`:root` 里的颜色、字号、间距、圆角、按钮尺寸整块搬进 `web/practice.css` 顶部，只留这一份。上一轮 `practice.css` 里重复定义的变量删掉。
4. DOM id 与现有实现一致（`btn-start` `btn-history` `btn-bank` `btn-settings` `f-role` `f-jd` `p-interrupt` `f-endsilence` `f-mic` …），现有 JS 取值不用改。
5. 设置表单进右侧抽屉（`aside[role=dialog]`），不要再用 `<details>` 折叠在主区里。
6. 参考实现里的 `.demo` 整块删除。

## 验收（每片交付前必须自己跑）

```bash
node docs/design/ref/run-audit.mjs http://127.0.0.1:8765/ --prefix <切片名>
```

1. 三个视口（1440×900 / 1280×800 / 390×844）**fail 必须为 0**。
2. 字号种类 ≤ 6；`<12px` 为 0；可点区 `<44` 为 0；横向溢出为 false。
3. 1440 下开始页 `docH` 应 ≈ 900（一屏放得下）；1280 下允许 ~900。
4. 截图落在 `docs/design/visuals/audit/`，命名 `<切片名>-1440.png` 等，一起提交。
5. 现有测试必须仍然全绿：`interview flow` / `scoring` / `brand` / `history` / `regression` / `settings`。**不许改测试断言来通过。**

## 任务切片（一次只做一个）

### S1 开始页（本轮唯一目标）

做：
1. 删掉 `.setup-layout` 两栏，改单列 `max-width:1080px` 居中。
2. 目标卡 → 资料摘要一行 → 趋势 → 底部固定动作条，顺序不能变。
3. 设置表单搬进右侧抽屉，抽屉里保留全部字段。
4. 趋势条重写：≥2 场画柱状；1 场显示「再练 1 场就能看到趋势」；0 场显示引导语；任何情况都不许出现 0 高度柱子。
5. 「刷新目标」改成 44 高的次按钮，放进目标卡右下，不要单独一行。
6. 顶栏 7 个入口收成 3 个（面试记录 / 题库 / 设置），隐私、反馈、音效进抽屉底部，模型状态用 `badge`。

验收：`node docs/design/ref/run-audit.mjs http://127.0.0.1:8765/ --prefix s1` → 0 fail。

不要做：通话页、复盘、后端字段。

### S2 通话页

1. 四个容器统一到 1200：反馈条、舞台、问题、底部按钮组同一个左边界。
2. 底部按钮等宽：主 196、次 120、次 120、危险 96，同高 58。
3. 左侧问题区与右侧字幕区等高分栏，不许出现 350px 空白。
4. 加「被打断」状态：舞台内显示明确的打断提示，不只是一行小字。
5. 阶段胶囊 ≥44 高，或改成纯文字 + 下划线。

### S3 复盘

1. 从 780 抽屉改成整屏页（优先），或抽屉加宽到 980 且内部单列。
2. 顺序：下一场练一件事 → 证据 → 分数 → 维度 → 逐题。
3. 逐题卡不许再用 8.5 / 9px；`ask-k`（问/答）对比度必须 ≥4.5:1。
4. 维度行不要 `60px 657px 38px` 的三段式，改成「标签 + 条 + 分」在一条视觉线上。
5. 抽屉 `body` 不能 `padding:0`，卡片不许贴边。

### S4 状态与边界

0 场 / 1 场 / 加载 / 接口失败 / 麦克风拒绝 / 模型未配置，六个态各一张截图。

### S5 收尾

1. 删掉 `practice.css` 里已无引用的覆盖规则，统计行数（目标 < 600 行）。
2. 更新 README 的截图与说明。
3. 重打安装包。

## 已知坑（上一轮踩过）

1. `.trend-bars` 是 `display:grid`，会盖掉 `hidden` 属性 → 空态里多一个白框。全局加 `[hidden]{display:none!important}`。
2. 底部动作条用 `position:fixed`。`sticky bottom` 在内容不足一屏时不贴底。
3. 内容区要给动作条留 `padding-bottom`，否则最后一块被盖住。
4. 1 场数据时按 `flex:1` 撑满会让柱子高度算成 0 → 必须走空态分支。
5. 抽屉关闭后焦点要回到触发按钮（`lastFocus`），`Esc` 也要能关。

## 交付回报格式

```
切片：S1
改了：web/index.html（开始页区块）、web/practice.css（重写 token 与组件）、web/app.js（bindFocus / renderTrend 事件）
新增/删除：删 .setup-layout 两栏；删 #setup-details；新增 #drawer
验收：s1-1440 fail=0 warn=0；s1-1280 fail=0；s1-390 fail=0
截图：docs/design/visuals/audit/s1-{1440,1280,390}.png
测试：interview 155/155、scoring 219/219、brand 245/245、history 124/124、regression 32/32、settings 16/16
未解决：<如实写，没有就写「无」>
```

没跑 `run-audit.mjs` 的提交，状态只能写「Implemented，未验收」。

---

## 一句话

结构照参考实现替换，样式只从 token 取值，每片跑 `run-audit.mjs` 到 0 fail 再交下一片。
