# AI 协作规则（Lead + Neon）

更新：2026-12-18
适用：小场面 / `mirror-interview`

## 目标

让 Neon 以“高级审查者 + 独立实现者”的身份参与整体审查和代码改进，同时避免两个代理/两个工作区互相覆盖文件、篡改测试或污染用户数据。

## 角色

| 角色 | 职责 | 不做什么 |
|---|---|---|
| 用户 | 产品负责人；批准 PRD、接受风险、最终验收 | 不直接编辑代码 |
| Lead（本 Agent） | 集成、跑回归、审查 diff、合并、发布、数据与 Key 管理 | 不在 Neon 分支上并发改文件 |
| Neon | 独立 worktree 中审查、实现、测试、写 handoff | 不碰 main、数据、Key、发布、签名 |

## 工作区与分支

```text
主工作区：        mirror-interview          (main，Lead 管理)
Neon 工作区：     mirror-interview-neon     (neon/overall-review)
用户数据：        %LOCALAPPDATA%\Youpu\data （任何 AI 不直接改）
封存数据：        Documents\Youpu-sealed    （任何 AI 不直接改）
```

- Neon 必须在独立 worktree 中工作，不能和 Lead 共用同一个 working tree。
- 一个任务一个分支；分支名 `neon/<topic>`。
- Neon 不直接 push main；有 GitHub 权限时也只能 push 自己的 `neon/*` 分支，开 PR。
- 禁用 force push；禁用改写已有 commit；禁用删除 main 分支。

## 同步

1. 开始前 `git fetch origin`，基于最新 main 建分支；
2. 工作期间每天 `git fetch origin`，必要时 rebase 到最新 main；
3. 发现 main 已改同一文件：停下，在 handoff 里说明，由 Lead 决定是 rebase 还是拆任务；
4. 合并前 Lead 检查 `git log main..neon/<todo>` 与完整 diff。

## 任务契约

每个任务必须写清：

```text
目标：
允许修改的文件/目录：
验收标准：
必须跑的测试：
不做什么：
```

没有已批准 PRD 的新功能，只能写 PRD/审查，不写产品代码。

## 合并流程

```text
Neon 分支提交
  → 写 review + handoff
  → Lead 按 commit 审 diff
  → Lead 跑 check_quick / 相关 UI / 关键路径
  → Lead 挑选/合并 commit
  → 用户手测
  → 状态从 Implemented 改 Done
```

Lead 可以：

- cherry-pick 其中安全的一批 commit；
- 要求拆 commit；
- 退回有测试弱化、数据风险、越权改动的改动。

## 防篡改

- 测试只可新增/修正为新契约；删除断言、放宽阈值、skip 失败测试必须在 handoff 显式列出并说明理由，Lead 逐条审。
- 产品改动和测试改动分开 commit，便于审查“是不是为了过测试改测试”。
- 禁止读取、打印、提交 `settings.json`、`.bak`、API Key、用户录音、逐字稿、面试数据库。
- 禁止修改 `%LOCALAPPDATA%\Youpu`、`D:\小场面`、`Documents\Youpu-sealed`。
- 禁止改 `TELEMETRY_ENDPOINT`、隐私页口径、Cloudflare Worker 配置。
- 禁止新增外部付费/云依赖；如认为需要，先写方案。
- 所有验证以本机实际命令输出为准；没有证据的结论标“待验证”。

## 数据与测试隔离

- 测试使用 `tests/` 的隔离 Server/Browser 临时目录；
- 需要手工测试时，只使用临时 data 目录，不用真实用户数据；
- 不要用 `RESTORE-DATA.ps1`、不要操作封存 ZIP。

## 改动边界

Neon 可以直接改：`app/`、`web/`、`tests/`、`tools/`、`packaging/`、`docs/`。

Neon 不直接做：安装器签名、Release 上传、版本发布、用户数据恢复、Key 配置、付费服务、隐私口径变更。

## 交付物

- `docs/reviews/NEON-REVIEW-YYYY-MM-DD.md`
- `docs/reviews/NEON-HANDOFF-YYYY-MM-DD.md`
- `neon/*` 分支上的若干原子 commit

## 当前任务

见根目录 `NEON_BRIEF.md`（2026-12-18 整体审查 + 实现）。
