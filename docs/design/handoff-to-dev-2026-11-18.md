# 交给开发 Agent 的接手提示词

> 用法：把下面「提示词正文」整段复制给你的开发 Agent。它自带上下文，不需要它读这份文件的元信息。

---

## 提示词正文

你现在接手「小场面 · 练习场」的界面收尾工作。上一位（设计侧）已经在 `v4` 分支上直接把产品代码改过一轮，你要做的是**接着改，不是重做**。先读完这一份，再动第一行代码。

### 一、现状

仓库：`C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview`

```
7dfd91f docs: v4 changelog test results
876882e v4: nav link styling
390dc8c v4: fix button hierarchy, type scale, call alignment, report/history sizes
af4a3aa checkpoint: v3 landed + new logo (pre-v4 audit)   ← v3 落地态，回滚点
06352a6 feat: land practice-field start page S1
```

文件规模：`web/index.html` 20KB、`web/practice.css` 51KB / 608 行、`web/app.js` 207KB、`web/style.css` 47KB。

改动范围：**只动了 `web/practice.css` 和 `web/index.html`**。`app.js`、`style.css`、`tests/` 一个字没改。所以如果你看到行为问题，先怀疑 JS；看到观感问题，看 `practice.css`。

`web/practice.css` 现在是覆盖层：`style.css` 先加载，它后加载，负责把 v3 的结构拉到目标样式。**不要删 `style.css`**，里面还有大量未迁移的组件规则在生效。

### 二、我改了什么（五组，按重要性排）

#### 1. 按钮为什么"隐蔽"——特异度事故，不是配色问题

根因：`practice.css` 第 300 行原本是

```css
.yf-setup button{font:inherit;color:inherit;background:none;border:0;cursor:pointer}
```

特异度 `0,1,1`（1 class + 1 element），高于组件类 `.yf-primary` 的 `0,1,0`。所以 `background:none` 赢了，橙色主按钮被重置成**透明底 + 墨绿文字**，看起来像超链接；所有次级按钮同理变成没有边界的小字。这是"很多按钮看起来非常隐蔽"的唯一原因。

改成：

```css
.yf-setup :where(button){font:inherit;color:inherit;background:none;border:0;cursor:pointer}
```

`:where()` 贡献 0 特异度，重置降到 `0,0,1`，组件类全部复活。**一行改动，全站按钮同时恢复。**

随后把按钮重建成三级，值取自原型：

| 级别 | 选择器 | 规格 |
| --- | --- | --- |
| 主 | `.yf-primary` / `.pad-btn.primary` | 高 58、圆角 14、17px/800、`#BE4315`、投影 |
| 次 | `.yf-btn` | 高 44、圆角 12、14px/700、白底、1px 边、轻投影 |
| 三级 | `.yf-link` | 13px/700、墨绿、`text-decoration-offset:4px` |
| 禁用 | `.pad-btn.primary[disabled]` | `#E7E2D6` 底 + `#5B564C` 字（6.0:1） |

禁用的对比度特意从 `#7C7668`（3.50:1，不达 AA）提到 `#5B564C`。禁用态也必须可读，否则用户以为是坏了。

#### 2. 字体"不一致"——不是字体族，是字号与字重

字体族自始至终一致：`Source Han Sans SC → Noto Sans SC`，本机装的是 Noto。真正不一致的是字重和字距：

| 位置 | v3 实际 | 原型 | 现在 |
| --- | --- | --- | --- |
| 目标卡标题 | 46px / **600** / `+.01em` | 800 字重、负字距 | 46px / **800** / `-.025em` |
| 语义层级 | `<h2 id="focus-title">` | 页面唯一主标题 | 已改为 `<h1>` |
| 通话问题 | 44.64px（`clamp(30,3.1vw,46)` 实测） | 46 / 38 | 固定 46 / 34 / 26 三档 |
| 复盘标题 | 30px | 34px | 34px |
| 历史统计值 | 31px | 34px | 34px |
| 小字 | 8.5 / 9 / 10.5 / 11 / 11.5 混用 | ≥12 | 全部 12 下限 |

关键决定：**字号只允许七个值** —— 12 / 13 / 16 / 20 / 26 / 34 / 46 / 72。出现第 45 种字号就是设计失控。`clamp()` 产出 44.64 这类非整数会让字重渲染在 44 和 45 之间跳变，所以关键标题改固定档 + 断点。

#### 3. 开始页：品牌出现四遍

旧的大标题块还在 DOM 里渲染（h1 + 「关于小场面」独立一行 + 顶栏 logo + 页脚），同一屏品牌说四遍。处理：`.yf-legacy-brand{display:none}`，把「关于」收进顶栏成为第 4 个入口。**入口没丢，只是不再占一整行。**

顺带：`.yf-nav a.yf-nav-btn` 之前没有 `text-decoration:none`，导航链接带下划线；已修。

#### 4. 通话页：99px 的错位

实测（1440 视口）：舞台 `.yf-call-stage` 的左边界在 **x=223**，而底部按钮组 `.call-bar` 在 **x=124**。差 99px，视觉上就是"内容浮在中间，按钮贴左边"。原因是 `.yf-call-stage` 有 `max-width:1200px` + `margin:auto`，而按钮组没有。

改法：舞台改成 `width:100%; max-width:none; margin:0`，与按钮组共用同一条 40px 内边距基线。现在两者都在 124，内容起点 164，字幕栏 853。

同屏另外三处：

1. `.call-name` 恢复显示（13px/700）。之前 `.avatar-wrap,.call-name{display:none}` 一起藏了，导致左栏上方 250px 全空、不知道谁在说话。
2. `.yf-call-main` 加 `align-items:flex-start;text-align:left`，问题块左对齐而非居中。
3. 左栏 `justify-content:center` 撑满舞台高度，空白上下分摊，不再顶部对齐 + 下方大洞。

#### 5. 复盘抽屉：780 被 100vw 压过

`.drawer.report`（style.css）的宽度规则权重高于 `.yf-report-drawer`，实测抽屉只有 **780px**。780 里塞两列必然逼出 8.5px 字，这就是复盘小字泛滥的根源。

改成 `width:100vw; max-width:100vw; border-left:0`，内容列 980 单列。

复盘内遗留小字（`.fine` `.meta` `.diag-meta` `.ask-k` `.dim-comment` `.attempt-notes` `.sheet-foot` `.band-stamp` `.ref-line` `.legacy-note` `.yf-qmeta` `.yf-dim-note`）统一 12px + `var(--yf-muted)`。`.ask-k` 原本对比度 3.13，现在是 6.27。

#### 6. 历史页：272 处小于 12px

`summary-label` 9px、`summary-sub` 10.5px、`td` 11.5px、`row-date` 10.5px、`status-chip` 8.5px… 共 272 处触发 fail。补了 `#screen-history` 字号下限、`.summary-value` 34px、`.row-score`/`.spark-val` 20px、`svg text` 12px、`.chip-btn{min-height:44px}`，对比度从 `--faint`(4.08) 换 `--yf-muted`(6.27)。

### 三、验收现状（这是你的起点，不是终点）

像素审计三档（1440×900 / 1280×800 / 390×844）：

| 屏 | 1440 | 1280 | 390 |
| --- | --- | --- | --- |
| 开始页 | 0 fail / 1 warn | 0 / 1 | 0 / 1 |
| 通话页 | 0 / 0 | 0 / 0 | 0 / 0 |
| 复盘 | 0 / 0 | 0 / 0 | 0 / 0 |
| 历史 | 0 / 19 | 0 / 18 | 0 / 17 |

功能测试 7 套全绿：settings 16、brand 245、history 124、interview 155、scoring 219、regression 32、ASR UI 76 —— 共 **867 项，0 failed**。

**历史页那 19 个 warn 是 18px 的数字**（行内分数、火花线数值），在七级表之外但可读。你的第一个任务可以就是把它并到 20px，清零。

### 四、你必须守的规矩

1. **不要动 `tests/` 里的断言。** 如果断言和新样式冲突（比如断言某个 class 存在），改实现去兼容，不要改测试。真冲突了，在交付里单独列出来待拍板。
2. **不要删功能。** 麦克风测试、检查清单、历史、隐私、反馈、音效、模型 Key、设置全部字段、报告失败态、`/api/focus` —— 一个都不能少。原型是 PRD 视觉稿，不是重构依据。
3. **新结构用新 class，不要给旧 class 打补丁。** 旧 class（`.setup-layout`、`.start-card`、`.start-trend-bars`）在 `practice.css` 里还有 3 处残留规则，已无 DOM 命中，清理时整段删，不要在上面加 `!important`。
4. **不加 `!important`。** 这个文件已经有特异度问题，再加一层只会更难修。用 `:where()` 降权或提高选择器精度。
5. **不改 `web/style.css`。** 它是旧样式的事实来源，删规则会连环崩。要覆盖就在 `practice.css` 里覆盖。
6. **数据缺就空态，不写死演示值。** 趋势柱 0 场是空态文案，1 场也走空态分支（`flex:1` 撑满会算出 0 高度柱）。
7. **可点区 ≥44×44。** 低于这个数审计直接 fail。
8. **字号只用那七个值。**

### 五、验证命令（每次改完必须跑）

```powershell
# 起服务
cd C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview
python -m http.server 8765 --directory web

# 像素审计（三档，fail 必须 0，否则退出码 1 拦住你）
node docs/design/ref/run-audit.mjs http://127.0.0.1:8765/ --prefix v5

# 功能测试（必须用这个解释器，系统 python 没装 fastapi）
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\test_ui_brand.py
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\test_ui_history_report.py
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\test_interview_flow.py
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\test_ui_asr.py
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\test_settings_storage.py
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\test_scoring_v2.py
& "C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe" tests\regression.py
```

审计脚本检查六项：字号 <12px（fail）、不在七级表（warn）、同屏 >8 种字号（warn）、可点区 <44×44（fail）、横向溢出/裁切、并排栏高度差 <40%（判空洞）、对比度 AA 4.5/3.0、多个 h1。

截图落 `docs/design/visuals/audit/`，命名 `<prefix>-<width>.png`，同时写 `<prefix>-audit.json`。

### 六、四个坑，我踩过了，你别再踩

1. **`.trend-bars` 是 `display:grid`，会盖掉 `hidden` 属性。** 全局必须有 `[hidden]{display:none!important}`，否则空态和图表会同时显示。
2. **底部动作条必须 `position:fixed`。** `sticky bottom` 在内容不足一屏时不贴底。内容区要留 `padding-bottom: calc(58px + 48px + 8px)`，窄屏另算 + `env(safe-area-inset-bottom)`。
3. **`apply_patch` 这个项目不可用**（sandbox root 限制会报 "Path escapes sandbox root"），一律用 `edit`，且 old text 必须精确匹配、多个 edit 不能重叠。
4. **`file://` 直接被拒。** 预览和截图必须走本地 HTTP + 无头 Edge（`--headless=new --disable-gpu --hide-scrollbars --force-device-scale-factor=1`），截图脚本在 `.cowork-temp/audit/harness.mjs`。

### 七、需要产品拍板的四件事（先别自己决定）

1. **复盘「事件」区把调试字段直接给用户看**：`at 28003ms`、`interrupt_ack · stopped`、`追问 · layer 1`。这是数据层泄漏，样式修不了。三个选项：删掉 / 折叠成「技术详情」/ 翻译成人话。建议第二个。
2. **通话页顶部右侧那个「开场」和左边阶段胶囊重复了。** 那里该显示题号、阶段、还是删掉？
3. **结束页 `#screen-ended` 这轮只做了继承性适配，没逐屏重排。** 它被测试覆盖结构但视觉没核对过，建议专门过一遍。
4. **`practice.css` 还有约 15 条死规则**（旧 class 已无 DOM）。清理后能从 608 行回到 700 以内（含新增），但清理有风险，建议放在所有视觉验收之后单独一次提交。

### 八、建议的下一步顺序

1. 历史页 18px → 20px，把 19 个 warn 清零（最小、最安全）。
2. 结束页逐屏核对，补三档截图。
3. 四件事里的 1、2 拿到产品答复后改。
4. **动画对齐原型** —— 这是目前差距最大的一块，见下。
5. 清死规则，单独提交。

### 九、动画：这是目前最大的欠账

我这轮**一条动效都没加**。原型里的这些都在，产品里丢了或弱化了，需要补回：

1. 切屏过渡（setup → call → ended），原型是淡入 + 轻微上移，`--ease: cubic-bezier(.22,1,.36,1)`，180–240ms。
2. 按钮 hover / active：主按钮 hover 提亮 6%、active 下沉 1px；次级按钮 hover 边框加深。
3. 抽屉开合：右侧滑入 + 遮罩淡入，同一条 `--ease`，260ms。**必须保留 `lastFocus` 焦点归还和 Esc 关闭。**
4. 字幕逐条入场：新字幕从下方 8px 淡入，120ms。
5. 分数计数：复盘分数从 0 滚到目标值，约 600ms，`ease-out`。
6. 聚焦态：`outline: 3px solid var(--yf-accent)` + `outline-offset: 2px`，不能用 `box-shadow` 代替（高对比模式下 box-shadow 会消失）。
7. **所有动画必须包在 `@media (prefers-reduced-motion: reduce)` 里降级为无动画。**

### 十、交付要求

改完写一份 `docs/design/impl-changelog-<date>.md`，格式照 `docs/design/v4-changelog-2026-11-18.md`，必须含：

1. 逐条：改了哪个文件、哪个选择器/函数、行区间、改前改后、**为什么**。
2. 三档审计的 fail/warn 数、字号种类数、docH、截图路径。
3. 全套测试结果（套件名 + 通过数）。
4. 未做 / 做不了 / 待拍板，分开列。
5. 回滚方式：备份目录路径 + 逐文件说明。

### 十一、回滚

```bash
# 整份回到 v3 落地态
git checkout af4a3aa -- web/practice.css web/index.html

# 回到我这轮的终态
git checkout 7dfd91f -- web/practice.css web/index.html
```

我这轮改动前的快照在 `.cowork-temp/backup-2026-11-18/`（4 个文件）。

### 十二、先读这三份

1. `docs/design/v4-changelog-2026-11-18.md` —— 我这轮的完整记录。
2. `docs/design/ref/start-page.html` —— 开始页的**结构样板**。只抄结构和 token，不抄 `.demo`、不抄演示分数。
3. `docs/design/ref/README.md` —— 设计取舍，尤其"1280 下仍要滚 90px 才看到趋势"这条是有意为之。

---

## 使用提示（不属于提示词，给你自己看）

这段提示词刻意分成"事实 / 规矩 / 待定"三层：

1. **事实部分**给了行号和实测数字，开发 Agent 不需要重新测量就能定位。
2. **规矩部分**全部是否定句，因为接手最容易犯的错是"顺手重构"。
3. **待定部分**明确写了"先别自己决定"，避免它把产品决策当技术决策做掉。

如果你的开发 Agent 上下文窗口不大，可以只给第一到第五节（现状 + 改动 + 验收 + 规矩 + 验证），其余等它做完第一轮再给。
