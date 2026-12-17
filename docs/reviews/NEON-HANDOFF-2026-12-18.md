# Neon 审查与修复交接单（2026-12-18）

- **工作区**：`mirror-interview-neon`
- **分支**：`neon/overall-review`（基于 `2ba378b`）
- **状态**：所有计划内 P0/P1 修复与回归测试已提交；**未合并 `main`，未推远端，未发布，未修改用户数据/封存数据/Key**。

---

## 一、Commit 清单（共 8 个原子提交）

| Commit | 类别 | 主题 | 涉及文件 |
|---|---|---|---|
| `e3d6637` | Product · P0 | 缓存 `httpx` SSL 上下文、保留部分超时 LLM 评分结果、16k WAV 直传 | `app/llm.py`, `app/deepseek_asr.py`, `app/tts.py`, `app/server.py`, `app/scoring.py` |
| `b6c906f` | Product · P0 | 恢复 v2 复盘页「事实一致性」区块 | `web/app.js` |
| `ef8de55` | Product · P0 | 修复语音播放失败自动开麦与 ASR 失败「跳过本题」按钮错乱 | `web/app.js` |
| `546df33` | Product · P1 | 新增 `VERSION` 单一版本源，修复 `server.py`/`feedback.js`/`app.js` 漂移与更新检查逻辑 | `VERSION`, `app/version.py`, `tools/check_version_sync.py`, `packaging/xiaochangmian-server.spec`, `app/server.py`, `web/app.js`, `web/feedback.js`, `docs/RELEASING.md` |
| `9762d29` | Product · P1 | 为 `/ws/interview`、`/ws/asr` 补齐本机 Host/Origin 守卫，加固 SQLite `busy_timeout` | `app/local_guard.py`, `app/server.py`, `app/asr.py`, `app/db.py` |
| `a16bc2d` | Product · P1 | 修复错题恢复误弹删除反馈框、HTML 多余闭合标签、ARIA/`Escape` 关弹窗、结束页按钮主次 | `web/app.js`, `web/index.html`, `web/practice.css` |
| `7605ba0` | Tests · P0/P1 | 补齐生产 `recordMode` 语音回归、部分超时评分、WS 跨域拦截、版本同步校验；修正模拟作答时长 | `tests/test_app_contract.py`, `tests/test_scoring_v2.py`, `tests/test_ui_asr.py`, `tests/regression.py`, `tests/e2e.py` |
| `HEAD`（本提交） | Docs | 产出审查报告、交接单，并修正 `BETA-0.1.2.md` / `CODE_SIGNING_POLICY.md` / `beta-go-no-go` 事实与排版错误 | `docs/reviews/NEON-REVIEW-2026-12-18.md`, `docs/reviews/NEON-HANDOFF-2026-12-18.md`, `docs/releases/BETA-0.1.2.md`, `CODE_SIGNING_POLICY.md`, `docs/product/beta-go-no-go-2026-12-15.md` |

---

## 二、已实现项与验收证据

1. **`regression.py` `full-session` 从红变绿（`source=llm`）**
   - 根因：Windows 上每次新建 `httpx.AsyncClient()` 触发 `create_ssl_context()` 阻塞事件循环约 0.9–1.3s，把 3 题并发+汇总拖到 14.5s 触发 15s 预算超时；且 `_gather_answer_calls` 在任一超时时丢弃全部结果。
   - 证据：合入 `e3d6637` 后，相同 `ws_full_session` 在隔离服务中 `source=llm`、`score=87`，`test_scoring_v2.py` 新增 `llm-partial/mixed` 验证 Q3 超时时 Q1/Q2 仍保留 LLM 评分结果（`0.41s` 完成）。
2. **`test_ui_history_report.py` `report/fact-section` 从红变绿**
   - 证据：合入 `b6c906f` 后，`report/fact-section — 1`，全套 124/124 通过。
3. **生产 `recordMode` 语音失败手动恢复闭环**
   - 修复：`playQueue()` 队空时补 `S.lineAudioUnavailable` 拦截；`case "listen"` 统一走 `requireManualAnswer()` 确保 `S.capture.active === false`；`finishRecordedAnswer()` 失败后不再把「跳过本题」覆写回「说完了」。
   - 证据：`test_ui_asr.py` 90/90 通过，新增 `record/empty-stops-capture`、`record/manual-blocks-silent-capture`、`record/manual-resumes-and-submits`、`record/playback-failure-manual-start`、`record/asr-failure-label-matches-skip`、`record/asr-failure-speech-clears-skip`。
4. **版本单一来源与漂移修复**
   - 证据：`tools/check_version_sync.py` 9/9 通过（`VERSION=0.1.2`，`app.version.APP_VERSION=0.1.2`，`web/app.js=0.1.2`，`xiaochangmian.iss=0.1.2`，`latest.json=0.1.2`，`SHA256SUMS.txt=0.1.2`）。
5. **WebSocket 本机守卫与 SQLite 加固**
   - 证据：`regression.py` 新增 `ws/foreign-origin-rejected` 通过（`/ws/interview` 与 `/ws/asr` 拒绝 `Origin: https://evil.example`）；`test_asr_backend.py` 40/40、 `test_history_backend.py` 144/144 通过。
6. **UI 缺陷与可访问性**
   - 证据：`test_ui_brand.py` 247/247、`test_app_contract.py` 54/54、`e2e.py` 35/35 通过。

### 测试夹具说明（非弱化）
- Commit `7605ba0` 中，未放宽 `VALID_CFG["min_report_seconds"] = 1` 阈值；由于 `shared_ssl_context()` 消除了每轮 ~14s 的 SSL 建连开销，`ws_full_session`（`0.15s×3`）和 `run_ws_session`（`0.12s×3`）总耗时降到 `0.6s < 1.0s` 触发真实时长不足保护。因此只将测试循环内每题模拟作答 `asyncio.sleep` 调为 `0.4s`（3 题 ≥ `1.2s`），并在恢复真机节奏的同时保留全部门禁断言。

---

## 三、测试命令与实际输出摘要

### 基线（`2ba378b`）
- `python tests/test_app_contract.py` → `50/50 checks passed` (`EXIT=0`)
- `python tests/test_scoring_v2.py` → `222/222 checks passed, 0 failed` (`EXIT=0`)
- `python tests/test_interview_flow.py` → `156/156 checks passed, 0 failed` (`EXIT=0`)
- `python tests/test_settings_storage.py` → `16/16 passed, 0 failed` (`EXIT=0`)
- `python tests/test_ui_asr.py` → `84/84 checks passed, 0 failed` (`EXIT=0`)
- `python tests/test_history_backend.py` → `144/144 checks passed` (`EXIT=0`)
- `python tests/test_asr_backend.py` → `40/40 passed, 0 failed`（1 `[SKIP] real-model`）（`EXIT=0`）
- `python tests/test_ui_brand.py` → `247/247 passed` (`EXIT=0`)
- `python tests/test_ui_history_report.py` → **`123/124 checks passed`（`[FAIL] report/fact-section — 0`）** (`EXIT=1`)
- `python tests/regression.py` → **`31/32 passed, 1 failed`（`[FAIL] full-session`，`source='rules'`, `fallback_fields=['Q4:short', 'Q1:rules', 'Q2:rules', 'Q3:rules', 'session:budget']`）** (`EXIT=1`)

### 提交 `7605ba0` 之后（全量实跑，无删减断言）
- `python tools/check_version_sync.py` → `PASS` 9/9 (`EXIT=0`)
- `powershell -ExecutionPolicy Bypass -File tools/check_quick.ps1` → `QUICK GATE PASSED` (`54/54` + `90/90` + `156/156`, `EXIT=0`)
- `python tests/test_scoring_v2.py` → `229/229 checks passed, 0 failed` (`EXIT=0`)
- `python tests/test_settings_storage.py` → `16/16 passed, 0 failed` (`EXIT=0`)
- `python tests/test_asr_backend.py` → `40/40 passed, 0 failed`（1 `[SKIP] real-model`）（`EXIT=0`)
- `python tests/test_history_backend.py` → `144/144 checks passed in 14.79s` (`EXIT=0`)
- `python tests/test_ui_asr.py` → `90/90 checks passed, 0 failed` (`EXIT=0`)
- `python tests/test_ui_brand.py` → `247/247 passed` (`EXIT=0`)
- `python tests/test_ui_history_report.py` → `124/124 checks passed` (`EXIT=0`)
- `python tests/regression.py` → `33/33 passed, 0 failed`（1 `[SKIP] tts/preview` 因 `MIRROR_TTS=off`）（`EXIT=0`）
- `python tests/e2e.py` → `35/35 passed` (`EXIT=0`)；跑完已执行 `git checkout -- docs/shots/` 还原基线截图。

---

## 四、未实现项、剩余风险与需 Lead / 用户决策事项

1. **真机 5 步语音复验（待用户执行）**：自动化浏览器测试使用 `FAKE_JS` 模拟麦克风和 DeepSeek ASR 接口，不能替代真实 Windows 麦克风 + Edge + 真实 DeepSeek Key 链路。合入后需重建便携包并按 PRD-031 完成 1 场 2–3 题真机手测。
2. **PRD-032（评分失败不静默规则兜底，Draft 待批准）**：本分支未实现新页面/按钮行为，继续遵守 PRD 门禁。建议用户批准 PRD-032，并在 `scoring.py` 中把 `insufficient` 判定前置到 LLM 调用之前（避免短会话浪费 token）。
3. **0.1.2 发版 Go/No-Go（A/B/C）**：见 `docs/product/beta-go-no-go-2026-12-15.md`。建议按 A 执行：合入本分支修复 → 重打便携 ZIP → 真机复验 1 场 → 如批准并实现 PRD-032（或接受当前提示）后发 5–10 人便携内测；安装器/SignPath 签名保持冻结，不阻塞便携内测。
4. **以下项目建议在后续常规窗口安排（未在本分支动手）**：
   - `.github/workflows/build-windows.yml` 增加 `check_version_sync.py`、`check_quick.ps1` 与便携 ZIP 打包；
   - `packaging/launcher/Launcher.cs` 报错信息中文化，及启动前检查端口 8765 版本一致性；
   - `app/db.py` 使用 `contextlib.closing(connect())` 显式释放 SQLite 句柄；
   - 合并后由 Lead 统一追加一条 `docs/product/iteration-log.md` 合并记录（本分支未改 `iteration-log.md` 以减少与主线冲突）。

---

## 五、不要合并的 Commit

**无（0 个实验性 commit）**。所有 8 个 commit 均按主题拆分（产品修复、测试回归、文档审查严格分离），可直接按 `git log main..neon/overall-review` 逐个审阅并合并或挑选。
