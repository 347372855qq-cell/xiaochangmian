# 小场面 0.1.2 内测候选 · 整体工程与产品审查（2026-12-18）

审查范围：`mirror-interview-neon`（`neon/overall-review`，基线 `2ba378b`）
结论：**基线不可直接发 Beta**（`regression.py` 与 `test_ui_history_report.py` 门禁均红，且存在真实 SSL 事件循环阻塞与状态机不一致）；在本分支落盘 P0/P1 修复后，**便携 ZIP 可进入 5–10 人小范围内测准备**，但仍缺 PRD-031 真机 5 步复验与 PRD-032 拍板。

---

## 如果只能做三件事，应该做哪三件

1. **做一次真机 5 步语音复验并批准 PRD-031**
   - 目标：验证当前已修复的生产 `recordMode` 状态机在真实 Windows + Edge + 麦克风下「空转写 / 播放失败时停止采集、`开始回答` 不偷录、ASR 失败显示 `跳过本题`」。
   - 验收：按 [PRD-031](../product/prd/PRD-031-voice-recovery.md) 第 45–51 行走完 2–3 题，第二题未点击前 `S.capture.active === false` 且 `server.log` 无额外 `/api/asr/deepseek` 请求。
2. **修掉报告主路径假失败与门禁红灯（已在本分支实现）**
   - 根因：`app/llm.py` 每次请求重建 `httpx` SSL 上下文阻塞事件循环约 0.9–1.3s，叠加 `_gather_answer_calls` 全有或全无取消，导致真实并发与 `regression.py` 超时走 `source=rules`；同时 `web/app.js` `renderReportV2` 漏拼 `factSectionHtml(report)` 导致 `report/fact-section=0`。
   - 验收：`test_scoring_v2.py` 229/229、`regression.py` 33/33（`ws/full-session-thinking-disabled` 返回 `source=llm`）、`test_ui_history_report.py` 124/124（`report/fact-section=1`）。
3. **批准并落地 PRD-032（评分失败显式暴露，不静默规则兜底）**
   - 目标：消除 session 2 这类「LLM 评分失败却静默输出 58 分规则报告」的信任失真。
   - 验收：全部 LLM 重试失败时，单题/整场显示「评分失败」与「重新评分」入口，不再生成看似正常的 `source=rules` 报告（除非显式离线模式）。

---

## 一、代码架构

### 1.1 [P0] `httpx.AsyncClient` 未缓存 SSL 上下文导致事件循环阻塞与假超时
- **证据**：`app/llm.py:91,153`、`app/tts.py:262`、`app/deepseek_asr.py:57`、`app/server.py:946` 每次请求新建 `httpx.AsyncClient()`；Windows 本机实测单次 `httpx.create_ssl_context()` 耗时 `0.922s–1.312s`（缓存 `ssl.SSLContext` 后后续创建 `0.0s`）。基线 `regression.py` 中 `ws_full_session` 因反复建上下文耗时 `14.5s`，触发 `LLM_TOTAL_BUDGET_S=15.0` 回退 `source=rules`。
- **建议改法**：在 `app/llm.py` 暴露 `shared_ssl_context()` 单例缓存，四处 `AsyncClient` 复用 `verify=shared_ssl_context()`。
- **风险**：低（只读默认系统 CA 证书上下文，跨请求共享安全）。
- **分支状态**：**已实现**（commit `e3d6637`）。

### 1.2 [P0] `scoring.py` 超时全有或全无清空，且超时/重试后空等
- **证据**：`app/scoring.py:3055-3082`（基线）使用 `asyncio.wait_for(asyncio.gather(...))`，任一题目超时即取消整批并返回 `[None for _ in tasks]`，丢弃已完成的 Q1/Q2 结果；`_call_answer` 在第 3 次失败后仍 `await asyncio.sleep(3.0)`；`LLM_CALL_TIMEOUT_S=8.0 / LLM_TOTAL_BUDGET_S=15.0` 偏紧且无任何失败日志。
- **建议改法**：改用 `asyncio.wait(..., timeout=total_timeout)` 保留已完成题目的 LLM 结果；放宽至 `15.0s / 35.0s`；移除最后一次尝试后的 sleep；记录结构化 `logger.warning/info`（不含逐字稿）。
- **风险**：低；保留 `timeout_s` 参数严格上界（`call_timeout = max(0.05, ...)`），不影响单元测试超时边界。
- **分支状态**：**已实现**（commit `e3d6637`）。

### 1.3 [P1] `deepseek_asr.transcribe()` 对已是 16kHz PCM WAV 仍强依赖 PyAV
- **证据**：`app/deepseek_asr.py:19-55` 无论输入是否为浏览器 `pcm16ToWavBlob()` 产出的标准 16kHz 单声道 16-bit WAV，一律 `import av` 解码重采样；而 `packaging/xiaochangmian-server.spec` 与 `requirements.txt` 不含完整本地 ASR 栈。
- **建议改法**：增加 `_is_16k_mono_pcm_wav()`，校验通过则直传，避免无谓解码失败与依赖。
- **风险**：低；异常 WAV 仍回落到 `decode_to_wav()`。
- **分支状态**：**已实现**（commit `e3d6637`）。

### 1.4 [P1] 本地 WebSocket 端点缺失 Host/Origin 守卫
- **证据**：`app/server.py:115-128` 仅对 HTTP 请求校验 `local_guard.allowed_host` / `allowed_origin`，而 `app/server.py:1280`（`/ws/interview`）与 `app/asr.py:1908`（`/ws/asr`）直接 `await websocket.accept()`，任意网页可跨站连入本机 WS。
- **建议改法**：在 `app/local_guard.py` 增加 `allowed_ws_headers(host, origin, client_host)`，握手前拒绝非法 Host 或非本机 Origin（`close(code=1008)`），兼容 ASGI `TestClient` 内部传输。
- **风险**：极低；本机 Python/CLI 客户端无 `Origin` 时仍放行。
- **分支状态**：**已实现**（commit `9762d29`）。

### 1.5 [P1] `app/db.py` 缺失 busy_timeout 且每次查询重复设置 WAL
- **证据**：`app/db.py:47-51`（基线）每次 `connect()` 无 `timeout`、无 `PRAGMA busy_timeout`，且每条连接重复执行 `PRAGMA journal_mode=WAL`；同时全文件 30+ 处 `with connect() as c:` 依赖 GC 关闭连接（Python `sqlite3` 上下文管理器只提交/回滚事务，不关闭连接）。
- **建议改法**：本次先补 `timeout=10.0`、`PRAGMA busy_timeout=10000` 并按 `DB_PATH` 去重 WAL 初始化；后续可在低风险窗口引入 `closing(connect())` 上下文。
- **风险**：低。
- **分支状态**：**部分已实现**（timeout/busy_timeout/WAL 去重已合入 `9762d29`；`closing()` 连接关闭留待后续）。

### 1.6 [P1] `scoring.py` 在判断 `insufficient` 之前先执行全量 LLM 评分
- **证据**：`app/scoring.py:2944-3015` 先并发调用所有题目的 LLM 评估与 session pass，之后才在 `_build_report()` 中检查 `_insufficient_reasons(ctx)`。当录音时长不足（例如 `duration_s < min_report_seconds`）时，已消耗的 LLM token 被直接丢弃。
- **建议改法**：在 `_evaluate_session` 调用 LLM 前先做 `_insufficient_reasons` 前置判断，不足则直接走 `_build_insufficient_report`。
- **风险**：低（需核对 `insufficient` 报告是否仍需规则 `anchor`；当前 `empty_anchor()` 已不依赖 LLM）。
- **分支状态**：**未实现**（属主评分流程调整，交 Lead 排期）。

### 1.7 [P2] `web/app.js` 单文件 6,791 行且与 `web/share.js` 重复维护两套报告模板
- **证据**：`web/app.js` 6,791 行同时承载状态管理、AudioWorklet/VAD、WebSocket、7 个抽屉/页面渲染；`web/app.js:4788-4932` 与 `web/share.js:195-320` 各自手写一套 v2 报告拼装，导致本次 `factSectionHtml` 从 `app.js` 漏删而 `share.js` 仍通过。`app/server.py` 1,598 行亦混杂配置/DPAPI/反馈/校准/错题/WS。
- **建议改法**：Beta 后按 ESM 模块或 `web/modules/` 拆分（`report-renderer.js` 与 `share.js` 共用纯函数模板；`server.py` 按 FastAPI `APIRouter` 拆出 `review/calibration/feedback/settings`）。
- **风险**：中（大范围拆分易触发 `test_app_contract.py` / `test_ui_brand.py` 静态字符串断言，需同步更新）。
- **分支状态**：**未实现**（仅记录，不适合本轮大重构）。

---

## 二、资源与版本管理

### 2.1 [P1] 版本号 6 处重复定义且 `server.py` / 反馈负载存在真实漂移
- **证据**：基线 `app/server.py:112` 硬编码 `FastAPI(title="有谱 YOUPU", version="0.1.1")`（导致诊断包文件名与 `/api/feedback/survey` 落库仍写 `0.1.1`），而 `web/app.js:8`、`packaging/xiaochangmian.iss:6`、`docs/updates/latest.json:2` 为 `0.1.2`；`web/feedback.js:117,134` 发送 `""`，`web/app.js:5434,6364` 发送 `"local"`。
- **建议改法**：根目录新增 `VERSION` 与 `app/version.py`（支持 PyInstaller `_MEIPASS`），在 `xiaochangmian-server.spec` 打包 `VERSION`；`/api/health` 与 `/api/bootstrap` 暴露 `version`；`feedback.js` 与 `app.js` 统一上报真实版本号；新增 `tools/check_version_sync.py` 校验 6 处一致性。
- **风险**：低；`web/app.js` 保留 `const APP_VERSION` 常量满足静态契约测试。
- **分支状态**：**已实现**（commit `546df33`）。

### 2.2 [P1] `checkForUpdate()` 离线失败也会锁死当天检查，且优先指向安装包而非便携版
- **证据**：`web/app.js:2077-2088`（基线）在 `fetch` 前即写入 `UPDATE_CHECK_KEY`，若用户启动时无网或请求失败，当天不再检查；且下载链接优先取 `downloads.github`（未签名安装器）而非 `downloads.portable`。
- **建议改法**：移到 `resp.ok` 之后再写 `UPDATE_CHECK_KEY`，并优先取 `downloads.portable || downloads.github || downloads.mirror`。
- **风险**：低。
- **分支状态**：**已实现**（commit `546df33`）。

### 2.3 [P2] CI 构建流程缺少测试门禁、版本一致性校验与便携 ZIP 产物
- **证据**：`.github/workflows/build-windows.yml:27-62` 仅编译 launcher、PyInstaller、Inno Setup 并上传 `.exe`，未执行 `tools/check_version_sync.py`、`check_quick.ps1`，也未构建当前推荐内测使用的 `XiaoChangMian-Portable-<version>.zip`。
- **建议改法**：在 CI `Build` 前增加 `check_version_sync.py` + `check_quick.ps1`，构建后增加 `Compress-Archive` 生成便携 ZIP 并一并计算 `SHA256SUMS.txt`。
- **风险**：低；本分支未改 CI workflow，留待 Lead 审核后合入。
- **分支状态**：**未实现**。

### 2.4 [P2] `packaging/xiaochangmian.iss:36` 依赖未入库的 `data/feedback_config.json`
- **证据**：`packaging/xiaochangmian.iss:36` 硬引用 `..\data\feedback_config.json`（`.gitignore` 忽略 `data/`），本地未手工创建该文件时 Inno Setup 会直接报错。
- **建议改法**：在 `.iss` 增加 `Flags: ignoreversion onlyifdoesntexist skipifsourcedoesntexist` 或提供构建脚本检查。
- **风险**：低。
- **分支状态**：**未实现**。

---

## 三、前端效果与结构

### 3.1 [P0] v2 复盘页丢失「事实一致性」区块（`report/fact-section` 门禁失败）
- **证据**：commit `54d192d3` 修改 `web/app.js:4678`（现 5027）时将 `${factSectionHtml(report)}${evidenceSectionsHtml(report)}` 误改回 `${evidenceSectionsHtml(report)}`，导致 `factSectionHtml` 变成死代码、`tests/test_ui_history_report.py` `report/fact-section=0` 持续失败，而 `share.html` 仍有显示。
- **建议改法**：在 `renderReportV2` 恢复 `${factSectionHtml(report)}${evidenceSectionsHtml(report)}`。
- **风险**：极低。
- **分支状态**：**已实现**（commit `b6c906f`）。

### 3.2 [P1] 错题库点击「放回未复习」错误弹出「删除原因反馈」弹窗
- **证据**：`web/app.js:5458` 恢复成功分支调用了 `showReviewDeleteFeedback("已放回未复习")`，打开 `#review-delete-modal`（标题变成「已放回未复习」，副标题却仍是「告诉我们为什么不想练它」）。
- **建议改法**：改为非阻塞 `toast("已放回未复习")`。
- **风险**：极低。
- **分支状态**：**已实现**（commit `a16bc2d`）。

### 3.3 [P1] 首页「打断」滑块在默认录音模式下被强制清零却无提示
- **证据**：`web/app.js:1709`（对应 `if (S.recordMode) f.params.interrupt_probability = 0`）会在发车时静默覆盖用户调节的 `#p-interrupt` 滑块，但首页仍显示 `打断 15%` 与「面试官突然插话的频率」。
- **建议改法**：保持输入可用以免破坏预设测试，但在 `S.recordMode` 下把该项说明改为「录音模式暂不触发打断」。
- **风险**：低。
- **分支状态**：**已实现**（commit `a16bc2d`）。

### 3.4 [P1] HTML 结构错误、Modal Escape 失效、结束页双主按钮视觉冲突、首次引导半栏留白
- **证据**：
  - `web/index.html:495` `#drawer-settings` 多出一个未匹配的 `</div>`；5 个抽屉缺 `role="dialog" aria-modal="true"`，关闭按钮缺 `type="button" aria-label="关闭"`；
  - `web/app.js:6175` 按 `Escape` 只关 `.drawer.on`，无法关闭 `#review-delete-modal` 与 `#share-modal`；
  - `web/index.html:377-378` 结束页「再练一场」和「回到首页」同用 `.primary-btn`（视觉权重打架）；
  - `web/practice.css:816-825` 存在完全重复的 CSS 块；`first-run-simple` 隐藏 `#cal-entry` 后 `.yf-cal-row` 仍保持双列网格，右侧麦克风卡片只占半栏。
- **建议改法**：修复 HTML 闭合标签与 ARIA 属性；`Escape` 优先关闭打开的 modal；结束页「回到首页」改为白底描边次级按钮；清理重复 CSS 并令 `body.first-run-simple .yf-cal-row` 为单列。
- **风险**：低。
- **分支状态**：**已实现**（commit `a16bc2d`）。

### 3.5 [P2] 运行时 DOM 搬移与隐藏品牌兼容层
- **证据**：`web/app.js:2429` `moveMicGroupToCalibrationRow()` 在启动后把麦克风控件从 `#yf-settings` 搬到 `#cal-mic-slot`（增加首屏重排）；`web/index.html:105-111` 的 `.yf-legacy-brand[hidden]` 仅用于满足 `test_ui_brand.py` 的 DOM 断言。
- **建议改法**：Beta 后直接调整 HTML 结构并同步更新 `test_ui_brand.py`，移除 `moveMicGroupToCalibrationRow()` 与 `.yf-legacy-brand`。
- **风险**：低；当前需避免触发 `test_ui_brand.py` 回归，暂不直接删除。
- **分支状态**：**未实现**。

---

## 四、交互状态机

### 4.1 [P0] 音频播放失败发生于 `listen` 之后时仍可能自动开麦
- **证据**：`web/app.js:4065-4076,4118-4136`：若后端已下发 `listen: {on: true}` 而 `Audio.play()` 两次失败或 20s watchdog 超时，`failed()` 设置 `S.lineAudioUnavailable = true` 后调 `playQueue()`；队列空分支直接看 `if (S.awaiting && !S.manualStartNeeded) startListening(true)`，绕过了 `S.lineAudioUnavailable` 检查。同时 `case "listen"`（4286 行）在 `S.lineAudioUnavailable` 时未调用 `requireManualAnswer()` 显式收尾/停采；`forceManualStartAfterAudioFailure()` 为零调用死代码。
- **建议改法**：在 `playQueue()` 队空分支先判断 `if (S.awaiting && S.lineAudioUnavailable)` 并调用 `requireManualAnswer(...)`；在 `case "listen"` 统一调用 `requireManualAnswer(...)`；删除死函数 `forceManualStartAfterAudioFailure`。
- **风险**：低；已由新加的 `record/playback-failure-manual-start` 浏览器用例覆盖。
- **分支状态**：**已实现**（commit `ef8de55`）。

### 4.2 [P0] 录音模式 DeepSeek ASR 失败后按钮显示「说完了」但点击实际会「跳过本题」
- **证据**：`web/app.js:3719-3724` 在 `armRecordSkip()` 设置 `S.skipAnswerOnNextFinish = true` 且把按钮改为「跳过本题」之后，第 3723 行又硬写了 `$("btn-finish").textContent = "说完了"`！用户看到「说完了」点击后直接触发 `skipAnswer()` 跳题。
- **建议改法**：删除覆写 `textContent = "说完了"` 的错误行，并在状态文案显式提示「转写失败，请重新说一遍，或点「跳过本题」继续」；用户重新说话时由 `markVoiced()` 清标记并恢复「说完了」。
- **风险**：低；保留 `test_app_contract.py` 检查的「转写失败，请重新说一遍」子串。
- **分支状态**：**已实现**（commit `ef8de55`）。

### 4.3 [P1] PRD-032 评分失败兜底设计建议（本轮不写代码）
- **证据**：`docs/product/prd/PRD-032-llm-score-fallback.md` 为 Draft；当前 `app/scoring.py:2902-3014` 在全部 LLM 失败后仍生成完整规则报告（`source=rules`），如 session 2（58 分）。
- **建议方案**：
  1. 保留规则层仅用于前置硬检查（字数 `< LLM_TRIVIAL_CHARS`、空答、明显拒答）与指标统计（时长/语速/填充词），不再用规则分替代语义 `overall` / `relevance`。
  2. `_evaluate_session` 新增 `per_question[].scoring_status`（`ok` | `failed`）；每题严格重试 3 次失败后 `score = None`、`scoring_status = "failed"`。
  3. 当全部有效作答题 `scoring_status == "failed"` 时，整场报告 `score = None`、`scoring_status = "failed"`（不计算总分与等级印章，仍保留逐字稿与作答记录）。
  4. 后端新增 `POST /api/sessions/{sid}/rescore`（单题或整场重评并回写 DB），前端复盘抽屉在 `scoring_status == "failed"` 时展示失败提示与「重新评分」按钮。
- **前提依赖**：需用户批准 PRD-032。
- **分支状态**：**未实现（遵循 PRD 门禁，待批准）**。

---

## 五、发布与支持

### 5.1 [P1] 安装器未签名 / SmartScreen 与 Beta 门禁拆分
- **证据**：`docs/releases/BETA-0.1.2.md`（原第 16 行仍误写“仅在有中文系统音色时本机兜底，55% 音量”）；`CODE_SIGNING_POLICY.md`（原第 3 行写得像已由 SignPath 签名，与 2026-12-07 被拒事实矛盾）；`packaging/launcher/Launcher.cs:57,74,88,118` 报错弹窗为英文，且 `Healthy()` 只检查 port 8765 `/api/health` 返回 200，不校验版本一致性。
- **Beta 真实阻塞项 vs 非阻塞项**：
  - **真实阻塞**：1) PRD-031 真机 5 步手测通过；2) 用户对 PRD-032（失败显式重试 vs 暂带 `source=rules` 警示）的拍板；3) 确认便携 ZIP 在干净目录解压启动、设置 Key 与麦克风测试闭环。
  - **不应阻塞 5–10 人便携内测**：代码签名证书、Inno Setup 安装器 SmartScreen 白名单、干净安装/卸载测试（如 `BETA-0.1.2.md` 已决定安装器冻结、内测先发便携 ZIP）。
- **分支状态**：已修正 `BETA-0.1.2.md`、`CODE_SIGNING_POLICY.md`、`beta-go-no-go-2026-12-15.md` 的文档事实错误（commit 8）；`Launcher.cs` 需 `.NET csc.exe` 重编译且涉及打包产物，未在本分支修改，建议下一构建窗口中文化提示并检查 `/api/health` 版本。

---

## 六、测试体系

### 6.1 [P0] `test_ui_asr.py` 36 个场景中有 35 个跑在 `?asr-test=1` 旧链路上，而非生产 `recordMode`
- **证据**：`tests/test_ui_asr.py:700` `open_page()` 默认拼接 `&asr-test=1`（关闭 `RECORD_TRANSCRIBE_ONLY`），仅有 1 个 `test_record_state_machine` 使用 `record_mode=True`，且全文件此前甚至未拦截 `/api/asr/deepseek`。这直接导致「ASR 失败后按钮显示 `说完了` 却触发跳题」「播放失败后仍自动开麦」在全绿门禁下溜进代码库。
- **建议改法**：在 `FAKE_JS` 拦截 `/api/asr/deepseek` 并为生产 `record_mode=True` 补齐真实点击路径测试（空转写停采不偷录、播放失败停采手动开始、ASR 失败按钮与状态一致）。
- **分支状态**：**已实现**（commit `7605ba0`，新增 6 个 `record/*` 断言，`test_ui_asr.py` 增至 90/90）。

### 6.2 [P1] `regression.py` 速度掩盖了真超时问题 + `e2e.py` 污染受控截图
- **证据**：修复 SSL 上下文缓存前，MockLLM 会话因建连阻塞跑了 `14.5s`，误通过了 `min_report_seconds=1` 门槛却打爆 15s 评分预算；修复后会话 `0.6s` 跑完，暴露出 `ws_full_session`（`0.15s×3`）和 `e2e.py`（`0.12s×3`）实际低于自身配置的 `min_report_seconds=1`。此外 `e2e.py:278,304` 每次运行直接覆写受 git 跟踪的 `docs/shots/e2e-call.png` 与 `e2e-share.png`。
- **建议改法**：在不放宽 `min_report_seconds` 门槛的前提下，将模拟作答间隔调至 `0.4s`（3 题 ≥ 1.2s）；`e2e.py` 后续可将截图写到临时目录，仅在需要更新基线时显式导出。
- **分支状态**：模拟作答间隔已修（`7605ba0`）；`docs/shots/` 本次已 `git checkout --` 保持干净，截图输出路径重构留待后续。

### 6.3 [P1] `test_validation.py` 耦合线上 8765 端口且未纳入门禁；`check_quick.ps1` 缺少脚本签名提示
- **证据**：`tests/test_validation.py:12` 硬编码 `ws://127.0.0.1:8765/ws/interview`，未接入 `check_all.ps1`；本机默认 PowerShell 执行策略下直接运行 `powershell -File tools/check_quick.ps1` 会因脚本未签名报 `UnauthorizedAccess`（需 `-ExecutionPolicy Bypass` 或 `pwsh`）。
- **最小高 ROI 门禁组合**：
  1. `python tools/check_version_sync.py`（<1s）
  2. `powershell -ExecutionPolicy Bypass -File tools/check_quick.ps1`（`test_app_contract` + `test_ui_asr` + `test_interview_flow`，覆盖全部主路径状态机，~2.3 分钟）
  3. 发布/合入前补跑 `test_scoring_v2` + `test_ui_history_report` + `test_ui_brand` + `test_history_backend` + `test_asr_backend` + `test_settings_storage` + `regression.py` + `e2e.py`。
