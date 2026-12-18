# Neon 审查与修复交接单（2026-12-18 · Round 1 + Round 2）

- **工作区**：`mirror-interview-neon`
- **分支**：`neon/overall-review`（基于 `2ba378b`）
- **状态**：Round 1（8 commits）与 Round 2（5 commits）计划内 P0/P1 修复、事实一致性清理、UX 改进、回归测试与审查文档已全部提交；**未合并 `main`，未推远端，未发布，未修改用户数据/封存数据/Key，未提交临时 `NEON_BRIEF_ROUND2.md`**。

---

## 一、Commit 清单（共 13 个原子提交）

> [!CAUTION]
> **不要单独 cherry-pick `b6c906f`！**  
> Round 1 提交 `b6c906f` 恢复了「事实一致性」前端区块；Round 2 根据用户明确决策（删除所有用户可见入口），已在 **`2f3ebcf`** 中彻底移除该 UI 并由 **`a4f625d`** 更新断言为“不展示”。整分支合入没问题；若按单 commit 挑选，必须跳过 `b6c906f`（或连同 `2f3ebcf` 一起合）。

### Round 2（本次新增 · 按产品 / 测试 / 文档严格拆分）

| Commit | 类别 | 主题 | 涉及文件 |
|---|---|---|---|
| `c849ffd` | Product · P0 | 修复 8766 本地 Token 端口串扰与过期 403、AudioWorklet 跨会话复用失败、`recordMode` 预览覆盖与失败吞字，补充非文本状态日志 | `app/server.py`, `web/app.js` |
| `2f3ebcf` | Product · 用户决策 | 删除报告页、分享页、逐题徽章、Markdown 复制中的所有用户可见「事实一致性」UI（保留 `app/scoring.py` 后端字段兼容历史库） | `web/app.js`, `web/share.js` |
| `3507a88` | Product · UX/UI | 修复通话栏 5 列网格右端空列、`#btn-finish` 四态视觉语义（`finish`/`start`/`skip`）、未提交预览卡片标签、恢复 `#mic-meter` 实时电平条、清理空 `.yf-settings-col`、修齐复盘逐题卡外边距与操作卡吸顶 | `web/app.js`, `web/practice.css` |
| `a4f625d` | Tests · 严格分离 | 更新 `test_app_contract.py` 与 `test_ui_history_report.py` 断言事实一致性 UI 已移除（用户决策）；在 `test_ui_asr.py` 与 `regression.py` 新增真实路径回归 | `tests/test_app_contract.py`, `tests/test_ui_history_report.py`, `tests/regression.py`, `tests/test_ui_asr.py` |
| `HEAD`（本提交） | Docs | 新增 UX 审查报告 `NEON-UX-REVIEW-2026-12-18.md`，更新 Round 2 交接单 | `docs/reviews/NEON-UX-REVIEW-2026-12-18.md`, `docs/reviews/NEON-HANDOFF-2026-12-18.md` |

### Round 1（基线审查修复）

| Commit | 类别 | 主题 | 备注 |
|---|---|---|---|
| `e3d6637` | Product · P0 | 缓存 `httpx` SSL 上下文、保留部分超时 LLM 评分结果、16k WAV 直传 | `app/llm.py`, `app/deepseek_asr.py`, `app/tts.py`, `app/server.py`, `app/scoring.py` |
| `b6c906f` | Product · ~~P0~~ | ~~恢复 v2 复盘页「事实一致性」区块~~ | **已被 `2f3ebcf` 替代（勿单独挑选）** |
| `ef8de55` | Product · P0 | 修复语音播放失败自动开麦与 ASR 失败「跳过本题」按钮错乱 | `web/app.js` |
| `546df33` | Product · P1 | 新增 `VERSION` 单一版本源，修复版本漂移与更新检查 | `VERSION`, `app/version.py`, `tools/check_version_sync.py`, `packaging/xiaochangmian-server.spec`, `app/server.py`, `web/app.js`, `web/feedback.js`, `docs/RELEASING.md` |
| `9762d29` | Product · P1 | `/ws/interview`、`/ws/asr` 补齐本机 Host/Origin 守卫，加固 SQLite `busy_timeout` | `app/local_guard.py`, `app/server.py`, `app/asr.py`, `app/db.py` |
| `a16bc2d` | Product · P1 | 修复错题恢复误弹删除反馈框、HTML 多余闭合标签、ARIA/`Escape` 关弹窗、结束页按钮主次 | `web/app.js`, `web/index.html`, `web/practice.css` |
| `7605ba0` | Tests · P0/P1 | 补齐生产 `recordMode`、部分超时评分、WS 跨域拦截、版本同步回归 | `tests/test_app_contract.py`, `tests/test_scoring_v2.py`, `tests/test_ui_asr.py`, `tests/regression.py`, `tests/e2e.py` |
| `1bde7f6` | Docs | Round 1 审查报告、交接单与发布文档勘误 | `docs/reviews/NEON-REVIEW-2026-12-18.md` 等 |

---

## 二、Round 2 核心根因与修复总结

### 1. P0：8766 预览第一题实时预览有字但提交为空、日志缺 `Recorded finish` 与 DeepSeek ASR
根据 `%TEMP%\xcm-neon-preview-data\logs\server.log`（session 3 发生于 `05:57:05` 启动后 `9h22m`，`15:19:18`；session 4 发生于 `15:21:56`）及代码审计，确认是一组叠加故障：
1. **Local Token 跨端口碰撞 + 8h 过期 + 静默 403（主因）**：浏览器在同域不同端口（`8765` vs `8766`）共享同 `Host` Cookie，彼此覆盖 `xcm_local_token`，且原 `max_age=8*3600` 在长驻标签页超时；`_local_api_guard` 直接返回 `403 {"ok":false,"message":"local token missing"}` 且无任何日志，导致 `/api/client-log`（`ASR input`、`ASR session`、`Recorded finish`）和 `/api/asr/deepseek` 全部 403 静默失败，最后触发 `clearPartial()` 把用户看到的预览一并抹空。
   - **修复**：Cookie 按端口隔离 `xcm_local_token_{port}`、TTL 延至 7 天、`/api/health` 同步刷新、每次 403 写入 `logger.warning("local_guard: rejected ...")`；前端新增 `refreshLocalToken()`，在 `startInterview()` 刷新，并在 `deepseekTranscribe()` / `clientLog()` 遇 403 自动刷新重试一次。
2. **`workletModulePromise` 全局缓存跨 `AudioContext` 失效 + 降级未接通 tap**：原 `workletModulePromise` 为全局单实例而非按 `AudioContext` 隔离，第 2 次创建新 `AudioContext` 时跳过 `addModule()` 抛出 `InvalidStateError`，进入 `finishWithScript()` 后又漏调 `setTapEnabled(true)`，导致 `recoveryPcm` 始终为空。
   - **修复**：改为 `WeakMap` 按 `ctx` 缓存模块加载状态，并在 `finishWithScript()` 内在 `c.active` 时立即调用 `setTapEnabled(true)`。
3. **`recordMode` 下 `previewOnly` 覆盖运输态 + 吞掉阶段句 + 失败清空预览**：
   - **修复**：`startOnlineRecognition()` 在 `recordMode` 下不再改写 `S.asr.transport = "online"`；`rec.onresult` 允许 `previewOnly` 累积 `finalText`；`finishRecordedAnswer()` 提交前刷入 `preroll`/`carry` 尾帧并补充非文本状态日志；任何失败路径只要存在预览文本，不再调用 `clearPartial()`，而是标注 `.cap-unsubmitted`（`未采到录音 · 未提交` / `转写失败 · 未提交`），且点「跳过本题」绝不把未核验预览当作回答发出。

### 2. 用户决策：删除「事实一致性」全部用户可见入口
- **改动**：从 `web/app.js`（v2 复盘区块、逐题诊断徽章、Markdown 复制 `## 事实一致性`）与 `web/share.js`（分享页结论区块、逐题徽章）全面移除；`app/share_image.py` 已确认无任何输出。
- **兼容性边界说明**：有意保留后端 `app/scoring.py` 中的 `fact_consistency` 数据字段（不更改数据结构，也不削弱 `test_scoring_v2.py` 的 229 条契约检查）。若未来彻底移除后端字段，需同步处理历史 DB 中旧 `report` JSON 的反序列化以及 `_FOCUS_RULES` 中 `fact_consistency` 维度的评分权重再分配。

### 3. 整体交互与布局审查（见 [NEON-UX-REVIEW-2026-12-18.md](./NEON-UX-REVIEW-2026-12-18.md)）
- 已直接落盘 6 项高价值零风险修复（通话栏 4 列网格、主按钮四态语义样式、`cap-unsubmitted` 状态视觉、恢复 `#mic-meter`、清理空 `.yf-settings-col`、复盘逐题卡对齐与操作卡吸顶）；开始页顶栏/折叠结构、Onboarding 去重等留给 Lead 评审决策。

---

## 三、全量自动化验证结果（`HEAD` 之前最后一轮实跑，零弱化）

| 验证命令 | 结果 | 关键验证点 |
|---|---|---|
| `python tools/check_version_sync.py` | **9/9 PASS** (`EXIT=0`) | `VERSION` / JS / `.iss` / `latest.json` / `SHA256SUMS` 一致（`0.1.2`） |
| `powershell -ExecutionPolicy Bypass -File tools/check_quick.ps1` | **QUICK GATE PASSED** (`EXIT=0`) | `test_app_contract` **57/57** + `test_ui_asr` **94/94** + `test_interview_flow` **156/156** |
| `python tests/test_scoring_v2.py` | **229/229 checks passed** (`EXIT=0`) | 评分核心 + LLM 部分超时保留 + 向后兼容 |
| `python tests/test_ui_history_report.py` | **124/124 checks passed** (`EXIT=0`) | 历史趋势 + 复盘/分享页零 `.fact-section`/`.fact-block`/`.fact-row` 且无 `fact` 徽章 |
| `python tests/test_ui_brand.py` | **247/247 passed** (`EXIT=0`) | 小场面品牌文案、图标、安全/本地声明完整 |
| `python tests/test_history_backend.py` | **144/144 checks passed** (`EXIT=0`, 16.36s) | DB / 历史 / 复盘导出端到端契约 |
| `python tests/test_asr_backend.py` | **40/40 passed** (`1 [SKIP] real-model`, `EXIT=0`) | ASR HTTP / WS / 隐私日志守卫 |
| `python tests/test_settings_storage.py` | **16/16 passed** (`EXIT=0`) | DPAPI 加密 / 迁移 / 失败不丢配置 |
| `python tests/regression.py` | **34/34 passed** (`1 [SKIP] tts/preview`, `EXIT=0`) | 新增 `auth/token-port-scoped-403-logged` 验证跨端口 Cookie、403 日志、刷新重试；`full-session` `source=llm` |
| `python tests/e2e.py` | **35/35 passed** (`EXIT=0`) | 全流程端到端 + 分享页（跑后已执行 `git checkout -- docs/shots/` 恢复基线截图） |

---

## 四、自动化未覆盖项与真机手测边界

- `tests/test_ui_asr.py` 全套仍使用 `FAKE_JS` 注入的模拟麦克风、`MediaRecorder`、`SpeechRecognition` 与本地 DeepSeek 桩（证明状态机、Worklet 跨上下文切换、403 自动刷新、预览保留与跳过隔离逻辑成立，**不代表真实硬件链路已过**）。
- 真实 Windows 麦克风 + Edge 原生 `AudioWorklet` + `webkitSpeechRecognition` + 真实 DeepSeek ASR API 链路：**标记为「待真机手测」**。
- 待后续常规窗口处理项（同 Round 1 未动项）：CI 工作流补 `check_version_sync`/`check_quick`、`.NET Launcher` 中文提示与版本探活、`app/db.py` `closing()` 资源释放、`NEON-UX-REVIEW-2026-12-18.md` 中留给 Lead 决策的 4 项 IA/首屏优化。
