# 产品规划目录

这组文档用于集中管理有谱的产品想法、服务器/题库方案和产品复盘。不是用户文档，也不是开发任务列表；具体实现要等用户拍板。

| 文档 | 内容 | 当前状态 |
|---|---|---|
| [idea-ledger.md](idea-ledger.md) | 所有零散想法的总账、状态、成本、依赖、优先级 | 2026-11-13 已建立 |
| [feedback-server-design.md](feedback-server-design.md) | 反馈服务器/题库/RAG 的四种阶段、隐私口径、成本、数据模型 | 设计待确认 |
| [product-review-v1.md](product-review-v1.md) | 产品经理视角审计：ICP、JTBD、核心循环、指标、研究、RICE、90 天路线 | 2026-11-13 已建立 |
| [delivery-plan.md](delivery-plan.md) | 未来几天的滚动推进计划、每日推送格式、今天从哪开始 | 2026-11-13 生效，每日调整 |
| [iteration-log.md](iteration-log.md) | 迭代历程、关键决策、失败/未落地原因、面试故事与简历素材 | 2026-11-13 建立，持续更新 |
| [prd/README.md](prd/README.md) | PRD 门禁、三级 PRD、状态流转、模板 | 2026-11-13 起强制 |
| [prd/PRD-001-privacy-page.md](prd/PRD-001-privacy-page.md) | 首页隐私入口与独立隐私页的范围定义 | **Done（由 PRD-002 合并验收）** |
| [prd/PRD-002-ui-consistency-settings.md](prd/PRD-002-ui-consistency-settings.md) | 顶部按钮一致性、返回导航、模型设置重构、隐私文案 | **Done** |
| [prd/PRD-003-api-key-guide.md](prd/PRD-003-api-key-guide.md) | API Key 教程与首次使用路径 | **Done** |
| [prd/PRD-004-dpapi-key-encryption.md](prd/PRD-004-dpapi-key-encryption.md) | DPAPI 加密本机 API Key | **Implemented，待用户手测** |
| [prd/PRD-005-question-feedback.md](prd/PRD-005-question-feedback.md) | 反馈闭环（V2 上传优先改版） | **V2 Draft，待确认** |
| [ux-flows.md](ux-flows.md) | 导航流程与返回矩阵 | **Design Draft** |
| [prototypes/feedback-v2.md](prototypes/feedback-v2.md) | 反馈页低清原型 | **Draft** |

## 当前最重要的三个判断

1. **先做隐私/API Key 教程/激活，不先建服务器。** 用户到不了题库价值，服务器只会增加成本和信任负担。
2. **服务器先做“可选匿名题库反馈 + 题库服务”，不做服务端模型出题。** 面试、转写、LLM 调用保持在本机/用户自己的 Key。
3. **题库飞轮的前提是人工种子题库、面试官评审和评估集**，不是先堆埋点。

## 待用户拍板

1. 服务器：A 匿名反馈+题库 / B 暂不上 / C 服务端模型出题。
2. 数据采集：默认本地、可选匿名同步，是否接受。
3. API Key 是否用 DPAPI 加密。
4. 下一阶段先做隐私/Key/激活，还是先做题库反馈基础设施。

## 归档规则

- 新想法先写进 `idea-ledger.md`，不要直接开做。
- 任何服务器/埋点/隐私口径改动，必须先更新 `feedback-server-design.md` 和用户可见隐私文案。
- 已确认的方向标记 `approved design`；只有代码和验证都完成才标记 `done`。
