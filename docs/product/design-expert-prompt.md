# 小场面 / AI 语音面试 — 前端与产品设计专家任务提示词

> 把下面整段提示词复制给「前端 + 产品设计专家套组」。
> 项目根目录：`C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview`
> 当前日期：2026-11-17

---

你是一个由以下角色组成的产品设计专家套组，请从四个视角分别审视，再给出一份统一建议：

- **产品策略 / 用户链路**：用户为什么来、第一次怎么成功、什么时候得到价值、为什么会回来。
- **UX / 信息架构**：页面层级、入口、返回、状态、错误、空状态、中断恢复。
- **UI / 设计系统**：排版、色彩、组件、动效、桌面布局、可访问性、文案一致性。
- **前端架构**：在没有框架、单页原生 JS 的前提下，如何组织状态、组件、事件、模板和测试。

## 1. 项目是什么

**小场面**（内部代码名仍使用 `youpu` / `mirror-interview`）是一个 Windows 桌面端、AI 语音模拟面试产品。

用户填写目标岗位、背景、JD，选择压力参数，与 AI 面试官进行一场有追问、打断、时间压力的语音面试；结束后自动生成复盘，包含分数、逐题诊断、逐字稿、下一场建议和历史趋势。

核心卖点：

1. **真实对话感**：不是固定题单，面试官会接上一句、追问、打断；
2. **本地优先**：没有账号、没有云端数据库；记录、设置、API Key 在本机；
3. **可行动复盘**：告诉用户下一场具体改哪里，而不是只给一个分数；
4. **低激活门槛**：用户自带模型 Key，不依赖我们的服务器。

当前阶段：

- 功能已经较完整，但**没有外部用户数据和留存验证**；
- 正在从「有谱」切换到新品牌「小场面」；
- 已有 Windows 安装包和快捷方式；
- 语音识别当前以 Edge 在线语音识别为主，本地 Whisper 备用；
- 反馈上传、DeepSeek 最终文本校准仍在推进中。

## 2. 必须知道的产品目标

### 北极星方向

**每周完成并打开复盘的有效面试场次。**

不是“注册数”“打开次数”“生成报告数”。

### 当前优先级

1. 首次使用能顺利走通：API Key → 麦克风 → 开始面试；
2. 面试中用户能感到“像真人”：追问、打断、转场自然；
3. 结束立刻看到复盘，不需要多点一次；
4. 复盘能解释“下一场改什么”；
5. 历史记录让用户看到进步；
6. 隐私/数据流向可核对，不做绝对化承诺。

### 不要建议的方向

- 不要建议引入账号、云端数据库、埋点平台或服务端模型；
- 不要默认引入 React/Vue/构建链，除非能明确说明为何原生 JS 不够；
- 不要做纯视觉重设计而不改信息架构；
- 不要建议增加大量题库、排行榜、社交、游戏化；
- 不要用“提升留存 X%”这类没有数据的承诺。

## 3. 项目文件位置

项目根目录：

`C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview`

先读这些文件，再给意见：

- `README.md`
- `docs/product/delivery-plan.md`
- `docs/product/prd/README.md`
- `docs/product/iteration-log.md`
- `docs/product/ux-flows.md`
- `docs/product/question-bank-audit.md`
- `docs/brand/final/brand-spec.md`
- `docs/shots/` 下的截图（setup / call / report / share）
- `web/index.html`
- `web/app.js`
- `web/style.css`
- `web/share.css`、`web/share.html`、`web/share.js`
- `web/feedback.html`、`web/feedback.js`
- `app/server.py`
- `app/engine.py`
- `app/scoring.py`
- `app/db.py`
- `tests/test_ui_brand.py`、`tests/test_ui_asr.py`、`tests/e2e.py`

注意：文档可能略滞后于代码；以当前代码和实际页面为准，并在报告中指出不一致。

## 4. 当前架构

### 前端

- **没有框架**：原生 HTML + CSS + JavaScript；
- `web/index.html` 是主单页，包含 setup / call / ended / history 等 screen；
- `web/app.js` 是一个大的状态控制器：`S` 状态对象、页面切换、WebSocket、ASR、TTS 播放、报告渲染、历史、反馈标签；
- `web/style.css` 是主设计系统；`web/share.css` 用于分享页/独立说明页；
- 分享页和反馈页是独立静态页，有自己的 JS；
- 没有构建步骤、没有组件库、没有前端路由库；
- 运行在 Edge app 窗口，页面只和本机 `127.0.0.1:8765` 通信。

### 后端

- Python 3.11 + FastAPI + Uvicorn，仅监听本机；
- `app/server.py`：HTTP API + `/ws/interview` + `/ws/asr`；
- `app/engine.py`：面试状态机、出题、追问、打断、事件、计时；
- `app/scoring.py`：评分 v2、逐题诊断、报告；
- `app/db.py`：SQLite（`data/youpu.db`）会话、turn、event、题库、反馈；
- `app/tts.py`：Edge TTS；
- `app/llm.py`：OpenAI 兼容模型客户端；
- `app/asr.py`：本地 Whisper 备用；
- 当前在线 ASR 由浏览器 `SpeechRecognition` 完成，最终文本可能再走 DeepSeek ASR 校准；
- 打包：PyInstaller onedir + Inno Setup；数据目录 `%LOCALAPPDATA%\Youpu`，内部名保留以兼容历史数据。

### 关键产品链路

```text
启动
  -> 开始页（岗位/背景/JD、参数、麦克风、模型设置）
  -> 通话页（面试官、实时字幕、说完了、挂断）
  -> 结束页（左栏结束卡 + 右栏自动复盘）
  -> 历史/分享/反馈
```

当前已有：

- 自动复盘（不需要再点“查看复盘”）；
- 打断前转录片段保留；
- Q1 计时修复；
- 反馈记录默认隐藏；
- 品牌切换、安装包和快捷方式已做。

## 5. 请你交付什么

### 交付物 A：设计评审报告

写入：

`docs/product/design-expert-review.md`

必须包含：

1. **执行摘要**：最关键的 3 个问题、3 个建议；
2. **当前信息架构 / 用户链路**：画出现状 flow，标出断点；
3. **至少 8 条按优先级排序的建议**（P0/P1/P2）：
   - 问题与证据（引用文件/截图/页面路径）；
   - 用户影响；
   - 建议方案；
   - 预计工作量（S/M/L）；
   - 风险/取舍；
4. **前端架构建议**：
   - 在不引入框架的前提下，如何拆状态、页面、事件、渲染函数；
   - 哪些模块应该从 `app.js` 中抽离；
   - 如何避免 screen 之间状态泄漏；
   - 如何组织 WebSocket / ASR / TTS / 面试状态机；
   - 如何写可回归的 DOM/事件测试；
5. **信息架构 / 返回矩阵**：
   - setup / call / ended / report / history / feedback / privacy / brand / share 的入口、主操作、返回；
   - 明确“返回上一级”和“返回开始”的区别；
6. **UI / 设计系统建议**：
   - 排版、层级、间距、色彩、按钮、状态、空/错/加载；
   - 桌面 1280/1440/1920 的布局；
   - 可访问性与键盘操作；
7. **产品链路 / 指标建议**：
   - 首次激活漏斗；
   - 哪些事件值得本地记录（不接第三方埋点）；
   - 3 个最值得验证的实验；
8. **不要做什么**：明确列出你建议本轮不做的改动；
9. **开放问题**：需要产品负责人拍板的事项。

### 交付物 B：独立原型 / 流程图

写入：

`docs/product/prototypes/design-expert-proposal.html`

要求：

- 单文件、可直接用浏览器打开；
- 不依赖网络、不调用 `/api`、不包含真实数据/API Key；
- 用低到中保真展示你最关键的 2–3 个页面或流程；
- 必须能看出**入口 → 主操作 → 返回**；
- 不要修改现有产品页面来“顺便实现”原型。

## 6. 硬性边界

- **不要直接修改任何现有文件**：不改 `web/`、`app/`、`tests/`、`docs/` 下已有文件；
- 只允许创建上面两个新文件；
- 不要运行会改动数据的命令；不要写数据库、不要清理/覆盖 `data/`、不要改 `settings.json`；
- 不要执行 git commit / push / 删除文件；
- 不要调用需要用户 API Key 的外部服务；
- 不要打印或复制 API Key、录音、逐字稿；
- 不要新增依赖、不要安装包、不要重构代码。

## 7. 输出质量要求

- 先给结论，再给依据；不要写泛泛的“优化体验”；
- 每条建议都要能回答“改哪里、为什么、怎么验收”；
- 区分“必须改”和“可以以后做”；
- 如果证据不足，明确写“假设”，不要编造用户数据；
- 尊重现有品牌语气：轻松、克制、不卖焦虑、不承诺 offer；
- 文案建议尽量精简，避免解释性小字堆叠。

## 8. 完成标准

完成时，你应能在 `docs/product/design-expert-review.md` 中让产品负责人直接做决策，并在 `docs/product/prototypes/design-expert-proposal.html` 中看到可打开的原型。
