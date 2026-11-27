# 小场面重构计划（记录，不立即执行）

状态：**Deferred；2026-11-27 记录，避免以后忘记**
原则：不做大爆炸重写；等公开版稳定后，按可回归的垂直切片整理。  
关联：[roadmap-2026-11-27.md](../product/roadmap-2026-11-27.md)、[ToA research](../product/toa-research-2026-11-27.md)

## 1. 为什么记录

用户担心持续“加一点功能”会让项目变得繁复、冗长、性能低。当前不是运行时性能瓶颈，而是**维护复杂度**：

- `web/app.js` 约 216KB，单文件同时负责采集、ASR、面试状态、报告、设置、分享；
- `web/style.css` 约 47KB + `web/practice.css` 约 58KB，后者是覆盖层；
- `app/server.py` 约 39KB、`app/engine.py` 约 88KB、`app/scoring.py` 约 140KB；
- 页面保留测试兼容节点/旧入口；
- 开发数据和客户端数据目录曾分叉；
- 新功能（分享预览、反馈、ToA）若继续堆进现有文件，会加速恶化。

## 2. 不做什么

- 不重写产品/框架；
- 不为了“看起来干净”改动用户行为；
- 不把重构和功能开发混在同一提交；
- 不在公开版发布前做大规模状态机/评分重构；
- 不删除测试兼容节点，直到对应测试和规格同步更新。

## 3. 建议顺序（公开版稳定后）

### 切片 R1：前端采集/ASR 模块

- 从 `app.js` 抽出 audio capture、VAD、ASR 传输、恢复/看门狗；
- 保留现有 window 级调试接口供测试；
- 不改变协议和 UI；
- 验收：ASR UI、regression、e2e 全绿，真实一场。

### 切片 R2：面试/报告/设置模块

- 抽 interview controller、report renderer、settings/share；
- P1 新增的分享预览/反馈尽量从独立模块开始，不再塞进主文件；
- 验收：flow/scoring/history/brand/e2e 全绿。

### 切片 R3：CSS 合并

- `style.css` + `practice.css` 收敛为 token + 组件；
- 删除旧布局死规则；
- 同步清理测试兼容隐藏节点（需改测试/规格）；
- 验收：三档 audit 0 fail/0 warn，截图一致。

### 切片 R4：服务端与数据路径

- `server.py` 按 route 模块拆：settings/profile/feedback/sessions/share/asr/ws；
- 统一数据目录：开发/测试显式 `MIRROR_DATA_DIR`，客户端只用 LocalAppData；
- 不在重构期迁移用户数据；先做只读兼容/备份；
- 验收：全量 backend/history/e2e。

### 切片 R5：引擎/评分（最后）

- 只在有足够回归和真实样本时做；
- 先抽 session/plan 接口，不动评分公式；
- 评分逻辑拆分必须单独 PRD/评审。

## 4. 触发条件

满足任一才开始：

- 公开版发布后，同类 UI/语音回归连续出现；
- `app.js` 在新增分享/反馈/ToA 后继续膨胀，且测试维护成本上升；
- 需要 ToA/无 UI 服务化，现有单体无法提供领域接口；
- 真实用户反馈显示维护/发布速度成为瓶颈。

## 5. ToA 预留边界

- 领域服务应独立于 UI：`prepare_practice`、`score_answer`、`review_session`、`get_progress`；
- 未来 MCP/Skill 只调用领域层，不调用 DOM/浏览器逻辑；
- 不在重构时实现 ToA；只保证边界可抽。

## 6. 回归门槛

每个切片：

- 全量 10 套测试；
- 三档 UI audit；
- 冷启动 + 单实例；
- 用户可见行为不变；有变化必须单独 PRD；
- 保留旧版本备份/回滚点。

**结论：现在先做 P1/P2，不重构；发布后按 R1→R5 逐片进行，不一次性重写。**
