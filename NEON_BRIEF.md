# Neon 整体审查与改进任务书

工作区：`C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview-neon`

分支：`neon/overall-review`

你（Neon）的定位：**独立的高级工程/产品审查者 + 实现者**。不是只写意见，也不是只改一个点：先给整体判断，再把其中安全、可验收的部分直接做进当前分支，交回 Lead 审核合并。

## 必须遵守

1. 只在 `mirror-interview-neon` 工作区、`neon/overall-review` 分支改动；不要碰主工作区 `mirror-interview` 的 working tree，不要改 `main`，不要 force push。
2. 不访问、不修改、不导出用户数据：
   - `%LOCALAPPDATA%\Youpu\data` 及任何 `data.sealed-*`；
   - `D:\小场面`；
   - `C:\Users\Admin\Documents\Youpu-sealed`；
   - API Key、`settings.json` 里的密钥。
   测试只用临时测试数据（参考 `tests/` 里的隔离 Server/Browser 模式）。
3. 不接外部付费服务、不新增云依赖、不改隐私口径和遥测范围；涉及服务器/隐私/账号的改动只写建议，不实施。
4. 不弱化测试：不得删除断言、放宽阈值、跳过失败测试来制造绿灯；如果基线本来失败，原样记录。
5. 不改品牌名「小场面」，不推翻现有文案风格；改文案保持精简，一段 1–2 句，不做解释性长段落。
6. 提交前跑可执行的检查并记录真实结果；没有证据的结论标“待验证”。

## 当前真实基线（2026-12-17）

- 0.1.2 内测候选；便携 ZIP 可启动；安装器被 SmartScreen 拦截、未签名；无外部用户。
- 旧 112 场数据已封存；当前干净环境只有 2 场自测（session 1 失败、session 2 正常结束）。
- TTS 已串行化；session 2 的 8 条语音全部 `ready`；最新“空转写/语音失败后停止采集、手动开始”代码已部署，但**没有新会话复验**。
- session 2 报告 `source=rules`、58 分；LLM 评分失败仍静默走规则分（PRD-032 Draft）。
- 全量门禁：`test_ui_history_report.py` 的 `report/fact-section=0` 失败；UI ASR 84/84；scoring 222/222。
- PRD-031（语音状态一致性）、PRD-032（评分失败不静默规则兜底）都是 Draft。
- 发版状态：`docs/product/beta-go-no-go-2026-12-15.md` 结论 No-Go，等待 A/B/C 决策。

## 你的任务

### 第一段：整体审查

通读 `AGENTS.md`、`docs/engineering/current-state.md`、`docs/product/iteration-log.md` 最近两周、`docs/product/delivery-plan.md`、`PRD-031`、`PRD-032`、打包/测试脚本。

从整体层面检查，至少覆盖：

1. **代码架构**：`app/` 的模块边界；`web/app.js` 过大、状态机耦合、重复模板；隐藏耦合和单点。
2. **资源与版本管理**：`APP_VERSION`、安装器 `MyAppVersion`、`latest.json`、发布说明、SHA、构建产物，是否重复/漂移；构建流程是否可重复。
3. **前端效果**：首页信息层级、设置区、错题页、复盘页、分享页、响应式/可读性/可访问性；是否有布局跳动和状态不一致。
4. **交互逻辑**：录音/TTS/ASR/手动恢复/重点卡死路径；空态、错误态、失败恢复；首次路径。
5. **发布与支持**：便携/安装器/签名/SmartScreen/诊断/备份；Beta 前哪些是真实阻断，哪些不应阻塞。
6. **测试体系**：哪些测试是假绿；缺哪些同路径回归；如何用最少测试覆盖最高风险。

产出：`docs/reviews/NEON-REVIEW-2026-12-18.md`

要求：

- 每条发现必须带证据：`file:line`、命令输出/日志片段或可复现步骤；
- 标 P0/P1/P2；
- 写“建议改法、风险、是否已在本分支实现（commit）”；
- 给出“如果只能做三件事，应该做哪三件”的排序；
- 不要泛泛而谈“加强测试/优化架构”，要能落到具体文件和验收。

### 第二段：直接实现

在 `neon/overall-review` 分支实现你认为值得做的 P0/P1 改进；不要等 Lead 二次分配。要求：

- 按主题拆 commit（例如：版本单一来源、fact-section 修复、状态机测试、前端层级修复）；
- 每项都带可执行验证，优先修当前真实故障；
- 不顺手大重构主评分/隐私/网络协议；如果认为必须重构，先写进 review，不直接做；
- 改完跑相关测试，记录命令和结果；
- 保留历史数据与兼容行为；不要用迁移/清理脚本碰真实数据。

### 第三段：交接

产出：`docs/reviews/NEON-HANDOFF-2026-12-18.md`

必须包含：

- 分支、commit 列表（每个 commit 的主题和涉及文件）；
- 已实现项与验收证据；
- 未实现项、风险、需要 Lead 决定的事项；
- 测试命令与实际结果（原始输出摘要）；
- 明确列出“不要合并”的 commit（如果有实验性改动）。

完成后不要合并 main。由 Lead 审 diff、跑全量/回归、挑选 commit 合并；用户保留最终产品决定权。

## 交付边界

可以改：`app/`、`web/`、`tests/`、`tools/`、`packaging/`、`docs/`（不碰封存数据与 Key）。

不要改：`D:\小场面`、`%LOCALAPPDATA%\Youpu`、`Documents\Youpu-sealed`、远端 main、发布 Release、签名。

## 本任务不做什么

- 不把项目改成云服务；
- 不做付费签名/购买服务；
- 不新拉外部用户；
- 不把“测试绿”写成“用户验证通过”；
- 不删除旧失败记录。
