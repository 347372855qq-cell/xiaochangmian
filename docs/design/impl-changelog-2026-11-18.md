# 练习场 v3 落地变更清单（2026-11-18）

执行：界面体验设计师（无人值守切片）
仓库：`C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview`
服务：`http://127.0.0.1:8765`（`/api/health` = ok）
验收脚本：`docs/design/ref/run-audit.mjs`（1440×900 / 1280×800 / 390×844）

## 0. 结果先看

| 切片 | 1440 fail/warn | 1280 fail/warn | 390 fail/warn | 字号种类 | docH（1440/1280/390） |
| --- | --- | --- | --- | --- | --- |
| S1 开始页 | 0 / 0 | 0 / 0 | 0 / 0 | 5 | 900 / 800 / 940 |
| S2 通话页 | 0 / 0 | 0 / 0 | 0 / 0 | 4 | 900 / 800 / 844 |
| S3 复盘（抽屉） | 0 / 0 | 0 / 0 | 0 / 0 | 7 | 1163 / 1063 / 844 |
| S3 复盘（结束页整屏） | 0 / 0 | 0 / 0 | 0 / 0 | 3 | 924 / 824 / 844 |

截图目录：`docs/design/visuals/audit/`

- S1：`s1-1440.png`、`s1-1280.png`、`s1-390.png`，JSON `s1-audit.json`
- S2：`s2-1440.png`、`s2-1280.png`、`s2-390.png`，JSON `s2-audit.json`
- S3：`s3-1440.png`、`s3-1280.png`、`s3-390.png`，JSON `s3-audit.json`
- S3 结束页：`s3-ended-1440.png` 等，JSON `s3-ended-audit.json`
- S4 六态：`s4-0.png`、`s4-1.png`、`s4-loading.png`、`s4-error.png`、`s4-no-llm.png`、`s4-mic-denied.png`

## 1. 改动范围

本次只改三个文件：`web/index.html`、`web/practice.css`、`web/app.js`。`web/style.css` 未改（无必要）。没有新增 `!important`，没有删功能，没有改测试断言。

`git diff --stat -- web`：

```
web/app.js       | 107 +++++++++++++++++++++++++----------------
web/index.html   |  41 +++++++++++++++------
web/practice.css | 157 +++++++++++++++++++++++++++++++++++++++++++++++++++++++
3 files changed, 244 insertions(+), 61 deletions(-)
```

### 1.1 S1 开始页

状态：上一提交 `06352a6 feat: land practice-field start page S1` 已完成结构替换；本轮复验并保持 0 fail。本轮未再改 S1 结构，只在全局 CSS 末尾追加 S2/S3，避免影响 S1。

已落地内容（对应参考实现 `docs/design/ref/start-page.html`）：

- 单列 `.yf-page`，`max-width:1080px`；顶栏 `.yf-topbar` 三个入口（面试记录 / 题库 / 设置）+ `.yf-badge`。
- 目标卡 `.yf-focus` → 资料摘要 `.yf-brief` → 趋势 `.yf-trend` → `position:fixed` 动作条 `.yf-actionbar`。
- 设置进右侧 `.yf-drawer`（`#drawer-profile`），岗位 / 背景 / JD / 城市 / 年限 / 薪资 / 声音 / 压力四项 / 停顿时长 / 麦克风全部保留。
- 趋势：≥2 场画 `.yf-bar`；1 场显示「再练 1 场就能看到趋势」；0 场显示引导语；不再出现 0 高度柱。
- 「刷新目标」44 高次按钮，在目标卡右下。

### 1.2 S2 通话页

文件与区块：

- `web/index.html`
  - L217-L219：`.call-main` 内新增 `.yf-cut#call-cut`（`role=status`，默认 `hidden`）。
  - L240：底部按钮组加 `.yf-call-bar`。
  - L206 左右：`.call-stage` / `.call-main` / `.captions` 加 `.yf-call-stage` / `.yf-call-main` / `.yf-captions`。
- `web/practice.css`
  - L401-L435：S2 新块。`#screen-call .call-top`、`.call-progress`、`.yf-call-stage`、`.yf-captions`、`.yf-cut`、`.yf-feedback`、`.yf-call-bar`。
- `web/app.js`
  - L1122-L1136：`addCaption` 输出 `.yf-cap` / `.yf-who`（保留 `.cap` / `.me` 供测试）。
  - L1137-L1147：新增 `setCutState(on, autoHideMs)`。
  - L3100 左右：`line` 消息 `kind=interrupt` 时调用 `setCutState(true)`；新问题到达时 `setCutState(true, 4000)`，普通行 `setCutState(false)`。

改前 → 改后 → 为什么：

1. 四个容器宽度 1192 / 1116 / 877 / 427 → 全部 1200 且同一左右基线（`padding-inline:40px`）。原因：同屏四种左边界，视觉上对不齐。
2. 底部按钮 330 / 254 / 254 / 61 → 196 / 120 / 120 / 96，同高 58。原因：主次只能靠宽度猜；现在宽度即层级。
3. 左栏问题区与右栏字幕区一高一低（约 350px 空白）→ `.yf-call-stage{align-items:stretch}`，`.yf-call-main` / `.yf-captions` 同 `min-height:440px`。原因：消除空洞。
4. 打断只有 ASR 一行小字 → 舞台内 `.yf-cut` 橙色提示块「被打断了」，4 秒后自动收起。原因：打断是通话页的核心状态，必须有独立视觉。
5. 阶段胶囊 11px/44×31 → 12px/≥44 高；音效按钮 42×38 → 44×44。原因：字号与可点区硬约束。

### 1.3 S3 复盘

文件与区块：

- `web/practice.css`
  - L437-L530：S3 新块。`.yf-report-drawer`（整屏 100vw，内容 980 单列）、`.yf-report`、`.yf-next`、`.yf-score`、`.yf-dim`、`.yf-qcard`、`.yf-ask-k`、`.yf-ended`。
- `web/app.js`
  - L3558-L3573：`blockRowsHtml` 输出 `.yf-dim`（标签 + 条 + 分一条线），保留 `.dim-row/.nm/.eq-bar/.sc` 测试钩子。
  - L3694-L3720：`questionHtml` 加 `.yf-qcard/.yf-qhead/.yf-qno/.yf-qtext/.yf-qscore/.yf-qmeta/.yf-qask/.yf-ask-k/.yf-better/.yf-missing`。
  - L3769-L3796：`renderReportV2` 重排为「下一场练一件事 → 证据（事实/事件/逐字稿/表达）→ 分数 → 维度 → 逐题」；逐题标题移出网格，修掉 `EMPTY_COL 27/639`。
  - L3505 左右：`scoreRowHtml` 加 `.yf-score`；L3480 左右：`nextActionHtml` 加 `.yf-next`。
- `web/index.html`
  - L251-L266：结束页改为「300px 摘要栏 + 1fr 复盘」两列，但两列 `align-items:stretch`、左卡 `height:100%`，摘要栏上下分布（顶部结束信息、底部再练/反馈），消除 520px 空洞又保留测试要求的 `.ended-split` 两列契约；`.yf-ended-feedback` 44 高。
  - L320：`#drawer-report` 加 `.yf-report-drawer`。

改前 → 改后 → 为什么：

1. 780px 抽屉、内容高 4973、两列 384px 卡片 → 整屏抽屉（100vw）+ 980px 单列。原因：一场复盘不是「一题详情」，780 塞两列只能把字号压到 8.5。
2. 顺序「一件事 → 分数 → 维度 → 逐题 → 事实/证据」→「一件事 → 证据 → 分数 → 维度 → 逐题」。原因：先看结论和证据，再看分数，符合复盘阅读路径。
3. 8.5 / 9 / 9.5 / 10.5 / 11 / 11.5px 共 121 处 fail → 全部并到 12/13px，0 处 <12。原因：字号五级表。
4. `ask-k` 3.13:1、`attempt-notes` 3.21:1、`dim-comment` 3.67:1 → `#5E6C62` 及以上，audit 0 对比度 fail。原因：正文 4.5:1。
5. 维度行 `60px 657px 38px` 三段式 → `96px 1fr 44px` 一条视觉线，说明文字在条下方第二行。原因：标签、条、分不再各在一个角落。
6. 抽屉 `body padding:0`、卡片贴边 → `padding:32px`、卡片 20px 内边距。原因：贴边不是紧凑，是没做完。
7. 结束页 `300px + 1fr` 左栏 316 / 右栏 836（EMPTY_COL）→ 保留两列但 `align-items:stretch` + 左卡 `height:100%`，两列等高（300/800）。原因：既消除空洞，又不破坏 `test_ui_asr` 对 `.ended-split` 两列的契约（该断言未改）。

### 1.4 S4 状态与边界

新增 `docs/design/ref/state-shots.mjs`：用 CDP 在页面脚本执行前替换 `fetch` / `getUserMedia`，只截界面态，不把演示值写进 `web/`。

- 0 场：`s4-0.png`，趋势区文案「还没有面试记录。跑完一场，这里会出现你的分数趋势。」
- 1 场：`s4-1.png`，文案「再练 1 场就能看到趋势。」
- 加载：`s4-loading.png`，状态「正在检查语音识别… | 正在加载本地配置…」。
- 接口失败：`s4-error.png`，错误条「配置加载失败：本地服务可能刚重启。你的配置仍在本地，正在自动重试…」。
- 模型未配置：`s4-no-llm.png`，badge「未配置」，提示「请先补全：API Key」。
- 麦克风拒绝：`s4-mic-denied.png`，抽屉麦克风区「无法打开麦克风，请允许权限或换一个设备。」

说明：这六张是「状态截图」，数据由截图进程注入，不进入产品代码；0 场 / 1 场 / 接口失败 / 模型未配置走的是产品真实分支（`/api/bootstrap`、`/api/sessions`、`/api/focus` 返回值替换），麦克风拒绝走真实 `getUserMedia` 拒绝分支。

## 2. 现有测试

使用运行服务的 Python：`C:\Users\Admin\AppData\Local\Programs\Python\Python311\python.exe`（系统默认 `python` 缺 fastapi，不能用）。

| 测试 | 结果 |
| --- | --- |
| `tests/test_settings_storage.py` | 16 / 16 passed，0 failed |
| `tests/test_ui_brand.py` | 245 / 245 passed |
| `tests/test_ui_history_report.py` | 124 / 124 passed |
| `tests/test_interview_flow.py` | 155 / 155 passed，0 failed |
| `tests/test_scoring_v2.py` | 219 / 219 passed，0 failed |
| `tests/regression.py` | 32 / 32 passed，0 failed |
| `tests/test_ui_asr.py` | 76 / 76 passed，0 failed |

ASR 说明：第一次跑出 `ended-auto-report` 1 项失败，原因是结束页被我改成单列后 `.ended-split` 只剩 1 个 grid track，测试断言 `len(cols.split()) == 2` 失败。按「不改测试断言」的约束，改为保留两列但让两列等高（`align-items:stretch` + 左卡 `height:100%`），复跑 76/76 通过。

原始输出：`.cowork-temp/tests-2026-11-18.log`、`.cowork-temp/tests-asr-2026-11-18.log`。

## 3. 未做的 / 做不了的 / 需要拍板

1. **S5 未做**：本轮任务只要求 S1-S4。`practice.css` 仍保留上一轮的旧页面覆盖段（约 400 行），未删；README 截图与安装包未重打。目标「<600 行」未执行。
2. **复盘没有独立路由**：选择「整屏抽屉」（100vw + 980 内容列），没有新增 `/report/<id>` 页面。若产品要可分享/可刷新的独立复盘页，需要后端路由与权限设计，需拍板。
3. **通话页「被打断」只做了视觉态**：服务端 `interrupt` 消息到达时显示 4 秒；没有新增「被打断次数」统计或复盘字段，因为这属于业务逻辑，任务限定不改。
4. **S4 截图是状态注入**：本机数据库已有 51 场，无法自然得到 0 场/1 场；用 CDP 替换接口返回值截取真实分支。截图能证明样式，不证明后端分页边界。
5. **麦克风拒绝**：用 `getUserMedia` 拒绝模拟，真实设备权限弹窗未在本机复现。
6. **对比度**：audit 为近似算法（取最近不透明背景），0 fail 不等于 WCAG 全量通过；渐变/半透明背景仍需人工复核。

## 4. 回滚方式

备份目录：`.cowork-temp/backup-2026-11-18/`

| 备份文件 | 覆盖回 | 说明 |
| --- | --- | --- |
| `web/index.html` | `web/index.html` | 恢复两栏开始页、旧通话页、旧结束页、780 复盘抽屉 |
| `web/practice.css` | `web/practice.css` | 去掉 S2/S3 追加块（L401 之后），恢复上一轮 S1 覆盖层 |
| `web/app.js` | `web/app.js` | 去掉 `setCutState`、`.yf-*` 输出与复盘重排 |
| `web/style.css` | `web/style.css` | 本轮未改，备份仅作保险 |

回滚命令（PowerShell）：

```powershell
cd C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview
Copy-Item .cowork-temp\backup-2026-11-18\index.html web\index.html -Force
Copy-Item .cowork-temp\backup-2026-11-18\practice.css web\practice.css -Force
Copy-Item .cowork-temp\backup-2026-11-18\app.js web\app.js -Force
Copy-Item .cowork-temp\backup-2026-11-18\style.css web\style.css -Force
```

回滚后需要重启本地服务（静态文件有缓存时按 Ctrl+F5）。

## 5. 验收命令

```bash
node docs/design/ref/run-audit.mjs http://127.0.0.1:8765/ --prefix s1
node docs/design/ref/run-audit.mjs "http://127.0.0.1:8765/#preview-call" --prefix s2
node docs/design/ref/run-audit.mjs "http://127.0.0.1:8765/#preview-report" --prefix s3 --selector "#drawer-report"
node docs/design/ref/state-shots.mjs http://127.0.0.1:8765/
```

三档 `fail=0` 是本清单的交付门槛；任何一档非 0，状态只能写「Implemented，未验收」。
