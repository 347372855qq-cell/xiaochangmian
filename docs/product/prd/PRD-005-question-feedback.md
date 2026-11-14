# PRD-005：反馈闭环（Phase A：本机标签 + 自由文本）

状态：**Implemented，待用户手测（2026-11-14）**
日期：2026-11-14
关联：[数据飞轮设计](../data-flywheel.md)、[PRD-004](PRD-004-dpapi-key-encryption.md)

## 1. 一句话

答题时给四个一键标签，另有一个自由文本反馈页；首版全部存本机，服务器上传只做设计、不实现。

## 2. 问题

- 题目质量只能靠口头说，没有结构化信号；
- 用户遇到问题/想建议时没有入口；
- 直接上服务器会改变隐私边界，当前阶段不该默认上传。

## 3. 目标 / 非目标

### 目标

- 答题位置出现四个标签：真实 / 太泛 / 重复 / 太难；
- 独立自由文本反馈页；
- 反馈存本机 SQLite，可查看、导出；
- 明确“不上传”，本地模式完整可用。

### 非目标

- 服务器上传/账号/后台（Phase B，见数据飞轮设计；需单独 PRD-006）；Phase B 只做一次设置开关，不逐条确认；
- 自动质量分/自动调题；
- 录音、逐字稿、回答内容入库；
- 在面试中弹窗打断；
- 产品级匿名反馈服务。

## 4. 用户流程

```text
面试答题
  -> 题下出现四个标签
  -> 点「太泛」，高亮；再点取消
  -> 可选：打开「反馈」写自由文本
  -> 保存到本机
  -> 反馈页/题库页查看，或导出 Markdown
```

## 5. 功能需求

### 5.1 答题位置四标签（P0）

- 位置：面试通话页，当前问题下方，字幕区域附近；
- 四个固定标签：`真实`、`太泛`、`重复`、`太难`；
- 点击 toggle，不弹窗、不阻塞答题；
- 记录：session_id、question_index、question_text、tag、created_at；
- 一题可多选；
- 重开应用后仍保留。

### 5.2 自由文本反馈页（P0）

- 独立页面 `/feedback.html`；
- 入口：顶部栏「反馈」；面试结束页也放一个文字链接；
- 字段：
  - 类型：问题 / 建议 / 题目反馈；
  - 正文（必填，限 1000 字）；
  - 可选“页面/版本”自动记录；
- 保存到本机，不自动上传；
- 保存后显示“已保存在本机”；
- 提供「导出本机反馈」按钮。

### 5.3 本机存储（P0）

```sql
CREATE TABLE IF NOT EXISTS question_feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id INTEGER,
  question_index INTEGER,
  question_text TEXT NOT NULL,
  tag TEXT NOT NULL,
  created_at REAL NOT NULL,
  UNIQUE(session_id, question_index, tag)
);
CREATE TABLE IF NOT EXISTS feedback_entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  page TEXT,
  app_version TEXT,
  created_at REAL NOT NULL,
  upload_state TEXT DEFAULT 'local'
);
```

- 不存答案、录音、逐字稿、Key；
- 删除 session / data 目录时一并删除；
- `upload_state` 只作为未来上传预留，本阶段不改变。

### 5.4 本机查看 / 导出（P1）

- 反馈页显示本机反馈数量和最近几条；
- `GET /api/feedback/export` 下载 Markdown；
- 导出内容含题目/标签/自由文本/时间，不含任何回答。

### 5.5 API（P0）

- `POST /api/feedback/question`：toggle 标签；
- `POST /api/feedback/entry`：保存自由文本；
- `GET /api/feedback/summary`：本机计数；
- `GET /api/feedback/export`：Markdown；
- 全部只访问本机服务，无外部请求。

## 6. 隐私 / 数据

- 首版本地闭环，不新增外部网络；
- 自由文本可能含用户主动填写的个人信息，页面提示“只存本机”；
- 不上传、不埋点；
- 未来上传在设置里一次同意（开关默认关），不逐条弹窗；见数据飞轮设计；
- 隐私页增加一句“反馈默认只存本机”；
- 删除方式沿用本机数据删除。

## 7. 验收标准

- 答题页出现四个标签；点击高亮，再点取消；
- 多标签、多题可分别记录；
- 重启后标签仍保留；
- 自由文本页可保存，刷新后仍在；
- 导出 Markdown 内容正确，不含回答/逐字稿；
- 无外部网络请求、无 JS 错误；
- 现有 regression/E2E/UI 测试通过。

## 8. 测试计划

- DB：标签 toggle、唯一约束、删除 session 清理；
- API：toggle、entry、summary、export；
- 浏览器：答题页标签、反馈页保存、导出链接；
- 手动：答题打标 → 重启 → 标签还在。

## 9. 风险

| 风险 | 应对 |
|---|---|
| 标签打断答题 | 小号、非阻塞、放在题下 |
| 自由文本含敏感信息 | 提示只存本机，导出由用户决定 |
| 以后上传破坏信任 | Phase B 必须显式同意，不默认上传 |
| 本地存储膨胀 | 限 1000 字；只存必要字段 |

## 10. 工作量

- DB/API：2–3 小时；
- 答题标签：2–3 小时；
- 反馈页/导出：2–3 小时；
- 测试：1–2 小时；
- 约 1 天。

## 11. 开放问题

1. 标签放在题下、字幕旁还是「说完了」按钮附近？推荐题下、字幕上方。
2. 自由文本页入口只放顶部栏，还是结束页也放？推荐两者。
3. 首版是否收集联系方式？推荐不收集。
4. Phase B 上传：设置里一次开关「同意上传题库优化反馈」，默认关；不再逐条确认。

## 12. 批准记录

- [x] 标签位置：答题页题下（2026-11-14 用户确认）
- [x] 自由文本页入口：顶部栏 + 结束页（2026-11-14 用户确认）
- [x] 首版本地、不接服务器（2026-11-14 用户确认）
- [x] 进入实现（2026-11-14）
- [ ] 用户手测

## 13. 实现记录 / 验收证据

- 新增 `question_feedback` / `feedback_entries` 表和本地 API；
- 答题页新增四个可选标签（真实/太泛/重复/太难），不阻塞答题；
- 新增 `/feedback.html` 自由文本页，顶部栏和结束页有入口；
- 本机汇总、最近反馈、Markdown 导出；
- 不上传、不接服务器；
- 自动化：品牌/UI **246/246**、regression **32/32**、E2E **35/35**、ASR UI **63/63**、storage **16/16**；后端/评分/历史全绿；
- 反馈页 1280 无横向溢出；反馈 API/落库/导出/浏览器保存均已验证；
- 截图：`docs/shots/feedback.png`。
- 结论：范围内完成；用户按「本轮你应该测什么」手测后改 Done。
