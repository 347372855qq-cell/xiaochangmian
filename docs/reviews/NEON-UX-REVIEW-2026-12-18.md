# 小场面（0.1.2）整体交互与布局审查报告（Neon Round 2 · 2026-12-18）

> **审查范围**：`web/index.html`、`web/practice.css`、`web/style.css`、`web/app.js`、`web/share.js`、`web/feedback.html`、`web/guide-api-key.html`、`web/privacy.html` 及 headless Edge `1440×900` 实测几何数据。  
> **结论先看**：整体视觉语言（「温润纸面 + 墨绿正文 + 赤陶主行动」）一致、克制、可读性好，但存在 **3 个明显信任与效率断点**：（1）录音/预览失败状态反咬用户，曾清空右侧实时预览且主按钮四态外观混同；（2）开始页在 `1440×900` 首屏被 5 个垂直卡片切碎（总高 `1471px`），「面试记录 / 题库」藏在设置抽屉底部；（3）布局细节存在几处“拼装痕迹”（5 列网格配 4 个按钮、空置的 `.yf-settings-col`、隐藏的 `#mic-meter`、非对称 `.yf-qcard` 外边距）。

---

## 一、如果只改 3 件事

1. **保住语音失败时的候选人上下文（P0 · 已实现）**：`recordMode` 转写失败或未采到 WAV 时保留 `#asr-partial` 实时预览并标注「未提交」，按动作语义（`finish`/`start`/`skip`）区分 `#btn-finish` 样式，避免误点。
2. **收拢开始页首屏并把「历史 / 错题」提成顶栏轻量入口（P1 · 部分实现，顶栏调整待 Lead 决策）**：减少垂直堆叠 2 层（折叠非紧急项/合并卡片），让「当前目标 + 开始条件 + 麦测 + 最近趋势」落进一屏 `900px` 内。
3. **清掉布局拼装残留与状态冗余（P1 · 已实现 4 项）**：修齐 `#screen-call .yf-call-bar` 4 列网格、删除空 `.yf-settings-col`、恢复 `#mic-meter` 实时电平条、复盘逐题卡片左右对齐与桌面端操作卡吸顶。

---

## 二、已实现 vs 留给 Lead 决策（对照清单）

| 项目 | 优先级 | 状态 | 证据 / Commit |
|---|---|---|---|
| `recordMode` 失败/无音保留右侧实时预览（`.cap-unsubmitted` 标签） | P0 | **已直接实现** | `c849ffd`, `3507a88` (`web/app.js`, `web/practice.css`) |
| `#btn-finish` 四态语义化视觉区分（`data-action`: `finish` / `start` / `skip`） | P0 | **已直接实现** | `3507a88` (`web/app.js`, `web/practice.css`) |
| `#screen-call .yf-call-bar` 修复 5 列配 4 按钮的右端空列 | P1 | **已直接实现** | `3507a88` (`web/practice.css`) |
| 恢复麦测卡片 `#mic-meter` 实时音量条（`display:block; 5px`） | P1 | **已直接实现** | `3507a88` (`web/practice.css`) |
| 清理 `moveMicGroupToCalibrationRow()` 遗留的空 `.yf-settings-col`（减少 24px 死间距） | P1 | **已直接实现** | `3507a88` (`web/app.js`) |
| 复盘逐题卡 `.yf-qcard` 去除 `18px/6px` 非对称外边距 + 左侧操作卡 `sticky` | P1 | **已直接实现** | `3507a88` (`web/practice.css`) |
| 移除用户可见「事实一致性」板块/徽章/Markdown 段落 | 用户决策 | **已直接实现** | `2f3ebcf` (`web/app.js`, `web/share.js`) |
| 开始页信息架构重排（「面试记录」提至顶栏、折叠高级滑块/收拢首屏） | P1 | **留给 Lead 决策** | 涉及 `test_ui_brand.py` 与首屏习惯，下文给具体方案 |
| 首次使用 Onboarding → Setup 状态条双确认去重 | P1 | **留给 Lead 决策** | 需结合 PRD-005 首次体验路径评审 |
| 通话页三重状态行（`#call-sub` / `#recording-indicator` / `#asr-status`）归一为单条 | P2 | **留给 Lead 决策** | 需同步调整依赖文字状态的静态/E2E 断言 |

---

## 三、分维度审查（8 个域）

### 1. 开始页信息层级、首屏负担、入口优先级（P1）
- **实测证据**：headless Edge `1440×900` 下，`scrollH=1471px`，顶栏 `64px` + 底部固定 `.yf-actionbar` `91px` 后实际可视窗仅 `745px`。首屏从上到下依次堆了 `#focus-card`（`249px`）、`#review-invite`（`117px`）、`.yf-brief`（`78px`）、`.yf-cal-row`（`146px`），紧接着 `#yf-settings`（原 `520px`，现 `496px`）在视口底部截断，`#start-trend` 完全掉出首屏（`y=1279`）。
- **已修**：移除空 `.yf-settings-col`（`#yf-settings` 高度 `520→496px`）；恢复 `#mic-meter` 实时条（`w=463`）。
- **建议（留 Lead）**：
  - 顶栏导航当前仅有「设置与配置 + 状态胶囊」，而高频入口「面试记录 `#btn-history`」与「题库 `#btn-bank`」被埋在设置抽屉第 4 节（`web/index.html:479-484`）。建议把「面试记录」提回顶栏右侧，「设置与配置」聚焦配置与诊断。
  - 首屏 `#yf-settings` 4 个滑块（打断/严厉/压测/意外）在已有「温和 / 标准 / 压力面」预设的前提下日常不必全部展开，可收进 `<details>`「微调参数」，把首屏高度压回 `~900px` 内。

### 2. 首次进入路径（Onboarding → Setup → 首次练习）（P1）
- **问题定位**：`#screen-onboarding` 填完 3 步（岗位 → 背景/JD → Key，见 `web/index.html:46-71`）并点「完成，开始第一场」进入首页后，首页仍出现「`.first-run-check` 3 张就绪卡」和「底部 `.yf-actionbar` 4 个状态点」同时确认同一件事（资料/Key/麦克风）。而首次用户最常卡住的「麦测」反而与「校准题库」并排，引导不够聚焦。
- **建议（留 Lead）**：首次 Onboarding 完成若已具备资料+Key，进入首页只保留「测试一下麦克风 → 开始第一场」单卡，减少重复校验带来的犹豫。

### 3. 面试页操控台、字幕区、状态提示、按钮反馈与长回答（P0/P1）
- **问题定位**：
  1. **P0 失败吞字**：此前 `recordMode` 下 `deepseekTranscribe()` 失败或未采到 WAV 会调用 `clearPartial()` 清空右侧实时预览，用户说完 1 分钟看到字幕忽然消失且无法核对发生了什么。**已修（`c849ffd`, `3507a88`）**。
  2. **P0 主按钮语义混乱**：`#btn-finish` 承载 4 种截然不同含义（`说完了` 提交、`开始回答`/`开始答题` 开麦、`跳过本题` 放弃），此前全部套用同款赤陶实心底。**已修（`3507a88`）**：按 `data-action` 分为赤陶主色（提交）、墨绿深底（开麦）、白底描边（跳过）。
  3. **P1 控制栏空列**：`.yf-call-bar` 定义 5 列却只有 4 个按钮，最右端空出一整列。**已修（`3507a88`）**。
  4. **P2 三重状态叠加**：答题阶段 `#call-sub`（"说完后停顿 3.5 秒…"）、`#recording-indicator`（"正在录音"）与 `#asr-status`（"录音中，说完后自动转写"）在左侧竖向叠放三行近似信息（`web/index.html:324,340,344`）。建议后续合并为「主操作提示（固定 1 行）+ 动态录制态（1 行）」。
  5. **长回答体验**：`@media(min-width:641px)` 已用 `height:100vh; overflow:hidden` 固定操作栏，但右栏 `#captions` 在历史内容较多时无「回到底部」指示；`captions` 若长句未分段，连续讲话视觉密度较高，可后续按段落停顿自动分气泡。

### 4. 错题复习与错题库体验（P1）
- **问题定位**：错题同时存在首页 `#review-invite` 入口、全屏练习 `#screen-review` 与侧滑抽屉 `#drawer-review` / `#drawer-review-bank` 两套交互路径。抽屉内卡片（`.review-card`）与全屏双栏（`.review-call-stage`）文案和评分展示风格接近，但部分场景下用户从「错题库」点入重练后关闭回到首页，视觉切换较生硬。
- **建议（留 Lead）**：统一把「错题重练」收口到全屏 `#screen-review`，`#drawer-review-bank` 仅做选集/筛选/移除，减少功能重叠。

### 5. 复盘页与分享页的信息架构与阅读节奏（P1）
- **问题定位**：
  - 此前复盘页/分享页保留的「事实一致性」板块与用户当前定位冲突，且在只有规则兜底或短对话时容易给出噪声判断。**已移除全部用户可见入口（`2f3ebcf`）**，视觉上「下一场只练一件事 → 总分 → 三维度 → 逐题诊断」主线更干净。
  - `.ended-split`（`300px minmax(0,1fr)`）在长复盘滚动时左侧操作卡会滚出视野，且 `#ended-report-body .yf-qcard` 左 18px / 右 6px 导致双列不齐。**已修（`3507a88`）**。
- **建议（留 Lead）**：分享页 `share.html` 的 `01 / 02 / 03` 编号与抽屉页「下一场前置」顺序略有差异，建议后续统一成「核心结论（下一件事）→ 本场总分 → 逐题明细」，让用户从复盘点进分享时不觉得像两个页面。

### 6. 设置抽屉与排障入口（P2）
- **问题定位**：`#drawer-settings`（`440px` 宽）垂直排列 4 节（模型连接 / 面试偏好 / 数据与隐私 / 记录与支持）。连接失败时「测试结果 / Key 提示 / 申请教程 / 模型列表自定义」都在同一节堆积。
- **建议（留 Lead）**：将「诊断导出 + 反馈 + 音效 + 版本」与「面试记录 / 题库」视觉分层，模型测试成功后自动折叠教程提示，降低表单视觉长度。

### 7. 响应式、焦点、可访问性、低视觉负担（P2）
- **正向证据**：所有交互元素保留 `:focus-visible` `3px solid var(--accent)` 焦点环；`prefers-reduced-motion: reduce` 覆盖全局与报告页；抽屉支持 `Escape` 关闭并还原焦点；字体最低 `12px`，对比度达标。
- **需注意**：`<760px` 下 `#screen-call .yf-call-bar` 改为两列并把 `#btn-finish` 放到首行全宽，`btn-hangup` 的 `justify-self:end` 在小屏会造成窄按钮孤立，**已在 `3507a88` 中为 `max-width:760px` 补回 `justify-self:stretch`**。

### 8. 动效与即时反馈（P1/P2）
- **问题定位与修复**：
  - 麦测点击「测试」原本因 `#mic-meter` 被 `display:none!important` 隐藏，导致有文字无电平变化，削弱用户对硬件通路的信心。**已恢复 `5px` 电平条（`3507a88`）**。
  - `refreshLocalToken()` 与 403 自动重试消除跨端口/跨夜后的无声卡死；当转写确实失败时，结合 status 提示 + unsubmitted 预览卡片 + skip 按钮变色形成闭环反馈。

---

## 四、P0 / P1 / P2 完整优先级表

| 优先级 | 问题 | 状态 |
|---|---|---|
| P0 | 录音/预览态提交失败时清空右侧实时预览 | **已修** |
| P0 | `#btn-finish` 提交/开麦/跳过四态视觉同质易误触 | **已修** |
| P1 | `#screen-call .yf-call-bar` 5 列网格右端空列 | **已修** |
| P1 | 麦测卡片 `#mic-meter` 被全局 `display:none` 屏蔽 | **已修** |
| P1 | `.yf-settings-col` 空容器占用底部死间距 | **已修** |
| P1 | 复盘逐题卡不对称外边距与左侧操作卡不随滚动吸顶 | **已修** |
| P1 | 开始页「面试记录 / 题库」藏于设置抽屉且首屏滑块过长 | 待 Lead 决策 |
| P1 | 首次 Onboarding 与首页状态重复确认 | 待 Lead 决策 |
| P2 | 通话页三行状态提示语义重叠 | 待 Lead 决策 |
| P2 | 复盘抽屉与分享页区块排序小差异 | 待 Lead 决策 |
