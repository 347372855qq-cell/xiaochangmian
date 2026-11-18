# 开始页参考实现（给开发照着落）

文件：`docs/design/ref/start-page.html`
单文件、无依赖、无后端，双击即可打开；也可 `python -m http.server` 起静态服务看。

这不是产品最终代码，是**结构样板**：DOM 骨架、token、组件状态、空态都齐，开发照它替换 `web/index.html` 的开始页区块，然后把 JS 事件接回真实数据。

---

## 1. 为什么给这一屏

三个最严重的问题都在开始页，而且同源：

1. 482px 空洞 —— 旧两栏栅格没拆。
2. 顺序错 —— 「开始」在资料完整性之前。
3. 趋势条 0 高度 —— 组件没做空态。

这一屏对齐之后，通话页和复盘照同一套组件拼即可。

## 2. 结构对照

| 原型 | 参考实现 DOM | 对应现有实现 |
| --- | --- | --- |
| 顶栏（品牌 + 3 入口 + 状态） | `.topbar` / `.lockup` / `.nav` | `.studio-top`（7 个 chip 收进 3 个） |
| 目标卡 | `.focus` + `.quote` + `.chips` | `#focus-card`（保留，去掉两栏） |
| 资料摘要 | `.brief` | 原 `.start-card` 里的清单 + 麦克风 |
| 趋势 | `.trend` / `#trend-bars` / `#trend-empty` | `#start-trend`（重写，加空态） |
| 底部动作条 | `.actionbar`（fixed） | 原 `.start-btn` 在右栏内 |
| 设置抽屉 | `#drawer` + `.drawer-body` | `<details id="setup-details">` |

关键 DOM id 与现有实现一致，可直接复用现有 JS 取值：`f-role` `f-background` `f-jd` `f-city` `f-years` `f-salary` `f-voice` `p-interrupt` `p-harsh` `p-stress` `p-event` `f-endsilence` `f-mic` `preset-gentle` `preset-standard` `preset-pressure` `btn-preview` `btn-mic-test` `btn-start` `btn-history` `btn-bank` `btn-settings`。

## 3. 实测数据（本机 Edge 157，无头）

| 视口 | 字号种类 | <12px | 可点区 <44 | 横向溢出 | 页面高 |
| --- | --- | --- | --- | --- | --- |
| 1440×900 | 5（12/13/16/20/46） | 0 | 0 | 无 | 900（正好一屏） |
| 1280×800 | 5 | 0 | 0 | 无 | 891 |
| 390×844 | 5（46→34） | 0 | 0 | 无 | 1306 |
| 抽屉 1440 | 4（12/13/16/20） | 0 | 0 | 无 | 内容 1471 / 可视 738 |

`uiAudit()` 三档均 **0 fail / 0 warn**。

## 4. 三种演示状态

右上角「演示」可切换，落地时整块删除：

1. 6 场：柱状趋势 + 均分；最后一根用 `--accent`。
2. 1 场：柱子隐藏，改成「再练 1 场就能看到趋势」。
3. 0 场：目标卡不显示上一场原话（不编造），趋势区显示引导语。

**这三条是这次最重要的修复。** 1 场时渲染 0 高度柱子比不渲染更糟。

## 5. 抄的时候注意

1. 只抄结构与 token，不要抄 `.demo`、不要抄假文案里的具体分数。
2. `[hidden]{display:none!important}` 必须保留：`.trend-bars` 是 `display:grid`，会盖掉 `hidden` 属性，这就是空态里那层白框的来源。
3. 底部动作条用 `position:fixed`，不是 `sticky bottom`。`sticky` 在内容不足一屏时不会贴底。
4. 页面 `padding-bottom` 要给动作条留位：`calc(58px + 48px + 8px)`，窄屏另算。
5. 字号只从 `--fs-*` 取；`@media (max-width:900px)` 里改的是 token 值，不是各处硬编码。
6. 抽屉是 `<aside role="dialog">` 自绘，不用 `<dialog>`：现有焦点归还逻辑（`lastFocus`）好接。
7. 每个可点元素最小 44×44 —— 品牌 lockup 也算可点，`min-height:var(--tap)`。

## 6. 还没做

1. 真数据接入（`/api/focus`、`/api/sessions`）：参考实现里 `DATA` 是写死的演示数组。
2. 加载 / 失败 / 无麦克风权限三态：只做了 0/1/6 场。
3. 音效：`btn-sound` 只切文案。
4. 1280×800 下仍需滚动约 90px 才能看到趋势整块；动作条固定，CTA 始终可见。
