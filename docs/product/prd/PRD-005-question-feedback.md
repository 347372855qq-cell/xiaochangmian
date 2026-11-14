# PRD-005：本地题库反馈闭环

状态：**Draft，等待确认**  
日期：2026-11-14  
关联：[Delivery Plan](../delivery-plan.md)、[PRD-004](PRD-004-dpapi-key-encryption.md)

## 1. 一句话

让用户每题一键标记「真实 / 太泛 / 重复 / 太难」，反馈只存本机，可查看汇总和导出。

## 2. 问题

- 题库现在的列表只能看和删，无法判断题目质量；
- 题目是模型生成的，难免空泛、重复或不符合岗位；
- 没有反馈数据，后续调题/质量分没有依据；
- 当前阶段不做服务器，所以反馈必须先本地可用。

## 3. 目标 / 非目标

### 目标

- 题库抽屉每题四个一键反馈标签；
- 本地 SQLite 保存，重启后还在；
- 显示反馈汇总；
- 可导出 Markdown，方便人工整理；
- 删除题目时同步删除反馈。

### 非目标

- 产品级反馈入口（FB-001，单独做）；
- 服务器/匿名同步；
- 自由文本备注；
- 自动质量分/自动调题；
- 面试进行中弹反馈。

## 4. 用户流程

```text
打开「题库」
  -> 看到每题 + 四个标签
  -> 点「太泛」
  -> 标签高亮，汇总数字 +1
  -> 再点一次可取消
  -> 点「导出反馈」下载 Markdown
```

## 5. 功能需求

### 5.1 标签（P0）

固定四个：

| tag | 显示 | 含义 |
|---|---|---|
| `realistic` | 真实 | 像目标岗位会问的 |
| `generic` | 太泛 | 太通用，没区分度 |
| `duplicate` | 重复 | 和已有题重复 |
| `hard` | 太难 | 超出目标岗位/年限 |

- 一题可同时选多个标签；
- 再点一次取消；
- 不允许自由输入。

### 5.2 题库抽屉（P0）

- 每题下方显示四个小标签；
- 已选标签高亮；
- 抽屉顶部显示汇总，例如：
  `已反馈 12 题 · 太泛 5 · 重复 2`
- 顶部有「导出反馈」按钮；
- 保留现有删除题目按钮。

### 5.3 本地存储（P0）

新增表：

```sql
CREATE TABLE IF NOT EXISTS question_feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  question_id INTEGER NOT NULL,
  tag TEXT NOT NULL,
  created_at REAL NOT NULL,
  UNIQUE(question_id, tag)
);
CREATE INDEX IF NOT EXISTS idx_feedback_question ON question_feedback(question_id);
```

- 只存 question_id、tag、时间；
- 不存录音、逐字稿、Key；
- 删除题目时删除对应反馈。

### 5.4 API（P0）

- `POST /api/bank/{qid}/feedback`，body `{"tag":"generic"}`，toggle；
- `GET /api/bank` 返回每题 `feedback_tags`；
- `GET /api/bank/feedback/summary` 返回总数和标签计数；
- `GET /api/bank/feedback/export` 返回 Markdown 下载；
- 非法 tag 返回 400。

### 5.5 导出（P1）

Markdown 内容：

```markdown
# 有谱题库反馈

- 题目：讲一个你最有成就感的项目。
- 岗位：产品经理
- 标签：太泛、重复
- 时间：2026-11-14 20:00
```

只导出本地数据，不上传；文件建议名 `youpu-question-feedback.md`。

## 6. 隐私 / 数据

- 全部本地，无网络请求；
- 不采集用户身份、录音、逐字稿、Key；
- 删除 `data/` 会一起删除反馈；
- 导出前用户自己决定是否分享；
- 不做遥测。

## 7. 验收标准

- 点标签 → SQLite 有记录；再点一次 → 记录删除；
- 刷新/重启后标签仍高亮，汇总正确；
- 多标签可同时存在；
- 删除题目后反馈不残留；
- 导出 Markdown 包含题目、岗位、标签、时间；
- 非法 tag 400；
- 无网络请求、无 JS 错误；
- 现有 regression/E2E/UI 测试通过。

## 8. 测试计划

- DB 单测：add/toggle/list/delete cascade；
- API 单测：toggle、summary、export、非法 tag；
- 浏览器：题库抽屉四个标签、点击高亮、汇总变化、导出链接；
- 手动：反馈后重启应用确认还在。

## 9. 风险

| 风险 | 应对 |
|---|---|
| 标签语义不清 | 抽屉内用短标签，加一行“反馈只存本机” |
| 反馈噪声 | 先人工看导出，不做自动质量分 |
| 题目删除留下孤儿 | 删除时同事务清理 |
| 用户误以为会上传 | 明确“只存本机”，隐私页不变 |

## 10. 工作量

- DB + API：2–3 小时；
- 题库抽屉 UI：2–3 小时；
- 导出/测试：1–2 小时；
- 合计约半天到一天。

## 11. 开放问题

1. 四个标签是否够？推荐先固定四个，等真实反馈再扩展。
2. 是否需要自由文本备注？推荐首版不做，避免敏感内容和噪音。
3. 导出 Markdown 还是 JSON？推荐 Markdown，方便人读；后续可加 JSON。

## 12. 批准记录

- [ ] 用户确认范围
- [ ] 确认四个标签
- [ ] 确认只做本地、不接服务器
- [ ] 进入实现
