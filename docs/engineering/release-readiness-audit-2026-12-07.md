# 小场面发布前工程审计（2026-12-07）

状态：**审计完成，禁止公开发布；等待 P0 修复批准**
范围：源码、测试、打包、隐私、更新、遥测、本地服务、数据恢复
方法：三路只读代码审计 + 静态/运行验证 + 当前构建产物核对；未修改产品代码

## 0. 一句话结论

核心架构（Windows 本地优先：浏览器 UI + 本机 FastAPI + SQLite + 用户自带 Key；GitHub Pages 只做更新清单；Cloudflare Worker/D1 只做匿名事件）**是合理的，不需要重写**。

真正阻塞发布的是四类工程问题：

1. **隐私承诺与实现不一致**（录音、校准/反馈、匿名遥测）；
2. **用户可命中的不可恢复状态**（计划失败后卡死、错题复习串题/热麦、录音无跳过、OpenAI 配置下转写必失败）；
3. **发布工程不成立**（未签名、dist 与源码不一致、更新桥接占位、干净安装/升级未验证）；
4. **数据可信度与支持能力不足**（报告落库失败被吞、事件无幂等、无备份/诊断）。

## 1. 当前真实进度

- 本机 105 场面试记录；其中 103 场为历史恢复，2 场为近期自测；**外部用户为 0**。
- 最新源码测试：flow 155/155、契约 37/37、e2e 35/35；服务 health=True。
- 产品功能：语音面试、复盘、错题复习、首次路径、匿名同意/上报、版本/更新提示均已存在。
- 发布物：**仓库内 `dist/XiaoChangMian-Setup-0.1.0.exe` 是 12/03 旧安装包**；workspace 根 `dist/小场面-server` 与当前安装目录是 12/06 新构建（hash 5B8E…）。公开发布必须以 HEAD 全量重建 **installer**，不能直接拿旧包。
- 版本号在 `web/app.js`、`app/server.py`、`packaging/xiaochangmian.iss` 三处手写为 `0.1.0`，不可区分新旧构建。

## 2. P0：发布阻塞项

| ID | 问题 | 证据 | 风险 | 修复方向 |
|---|---|---|---|---|
| P0-1 | 隐私页说“不做遥测”，但已实现 opt-in Cloudflare 遥测 | `web/privacy.html:112`、`web/app.js:14/2124`、`cloudflare/telemetry-worker/` | 对外承诺虚假 | 二选一：移除遥测或完整披露并批准 PRD-026 |
| P0-2 | 每条录音以 WAV 经本机服务转发 DeepSeek ASR，隐私页称“不中转录音” | `web/app.js:969/3583`、`app/server.py:1360`、`app/deepseek_asr.py:15`、`web/privacy.html:75` | 最敏感数据未披露 | 隐私页明确披露；或改回不中转的 ASR |
| P0-3 | 校准/复盘反馈默认自动外发，隐私页未披露字段与自动行为 | `web/index.html:475/477`、`app/server.py:69/71`、`web/app.js:2025/2147` | 用户内容外发、合规风险 | 默认关闭 + 首次外发显式确认 + 字段白名单 |
| P0-4 | 安装包/launcher 未签名，旧 installer 未重建 | `Get-AuthenticodeSignature` NotSigned；仓库内 installer 12/03，当前 server 构建 12/06 | SmartScreen/AV 拦截；发布旧代码 | 重跑 Inno 生成 installer、版本 bump、代码签名、校验 hash |
| P0-5 | 题目计划生成失败后本场不可恢复：不发新题、不结束、不落报告 | `app/engine.py:902-909`、`app/server.py:1173-1188/1211` | 配错 Key 即卡死 | LLMError 降级种子题，或结束并广播 `ended` |
| P0-6 | 错题复习转写期无锁：旧答案写入新题/重复提交 | `web/app.js:5139-5176` | 数据串题、状态错乱 | 显式 phases + seq/index 校验 + 禁用按钮 |
| P0-7 | 离开错题复习页不释放复习麦克风，后台自动提交 | `web/app.js:5955`、`screen()` 不清理 review | 离开页面仍录音（隐私） | 统一 teardown，离开/新场必调 |
| P0-8 | 录音模式没有“跳过本题”，提示让用户点不存在的按钮 | `web/app.js:3566/3625/3711`、`web/index.html:365` | 用户单题卡死，只能挂断 | record 模式失败后提供跳过，或移除误导提示 |
| P0-9 | 设置可选 OpenAI/自定义，但生产转写固定要求 DeepSeek，整场回答 400 | `web/app.js:969/3583`、`app/server.py:1360-1368` | 整场无法提交回答 | 启动前校验/阻止，或通用 ASR 降级 |

## 3. P1：发布前应修（内测前）

- **报告落库失败被静默吞掉**：`app/engine.py:2244-2253`；发送失败会跳过 `start_report`；需日志 + 重试/补偿。
- **真实 WS `line` 不保证顶层 `question_index`**：`app/engine.py:626-638` 只在 `meta` 中，前端读顶层；题号/反馈可能错。
- **本地服务无鉴权/Origin/Host 校验**：`app/server.py:1093/1390`；跨站 WS、同机其他账户、快速用户切换可串数据。
- **升级无备份、MIRROR_DATA_DIR 依赖启动器**：`run_server.py:20`、`packaging/xiaochangmian.iss`；覆盖安装可能落到错误目录。
- **更新桥接是占位符且不校验 hash**：`web/app.js:10`；`tests/test_app_contract.py` 反而断言占位。
- **遥测端点公网可写、无幂等/限流**：`cloudflare/telemetry-worker/src/index.js`；客户端单飞只解决同页并发。
- **构建不可复现**：`requirements.txt` 缺 PyAV/av，`feedback_config.json` 被 .gitignore，无一键构建/CI。
- **隐私政策缺 PIPL 要素**：运营者、第三方清单、保留期、删除渠道、跨境。
- **双份回答整理**：客户端 `/api/refine-text` + 服务端 refinement 互相覆盖，费用和结果不确定。
- **性能阻塞**：`/api/review/items` 同步 O(n²) 解析历史报告，阻塞事件循环。

## 4. P2：可以接受或后续打磨

- 通话页题号/进度、移动端滚动、抽屉焦点/读屏、字幕 aria-live、伪按钮可访问性；
- 历史快速切换旧响应覆盖；结束页无超时/重试；分享预览重复生图；
- 死代码（旧 review drawer、mute 按钮）、反馈双击、题库删除乐观更新；
- 日志接口/字段脱敏、安装器按端口杀进程、无限重启无退避；
- 第三方 NOTICE/FFmpeg 许可、GitHub 治理、Issue 模板、CI；
- 遥测保留期、删除入口、fork 端点配置。

## 5. 目标技术方案（不重写）

### 5.1 边界

```text
浏览器 UI ↔ 本机 FastAPI（127.0.0.1，带 per-launch token）
              ↔ SQLite（WAL，busy_timeout，迁移版本表，自动备份）
              ↔ 用户 LLM / ASR / TTS（显式外发披露）
GitHub Pages：只读更新清单
Cloudflare Worker + D1：仅匿名事件，可选、可关闭、可限流
```

### 5.2 关键改动

1. **状态机化**：面试与错题复习都有显式阶段 `idle/recording/transcribing/scoring/ended`；所有异步返回校验 seq/index；离开页面统一 teardown。
2. **Provider 能力门禁**：record 模式只允许可转写配置；UI 在开始前拦截，不让用户跑到 400。
3. **计划失败降级**：LLM 失败/401/空内容 → 种子计划；若种子也不可用 → `ended(plan_failed)`；绝不进入半死状态。
4. **报告可靠性**：报告写库重试 + 日志；发送失败也要生成；启动时可补偿未完成会话。
5. **本地安全**：启动生成随机 token，首页注入；API/WS 校验 token + Origin/Host；launcher 用实例标识确认是自己的服务。
6. **版本单一来源**：构建信息由一份 manifest 生成到后端/前端/安装器；CI 自动校验。
7. **更新可信**：GitHub Pages `latest.json` 含 version/sha256/signature；客户端只提示，用户确认后下载；发布前真实走通 0.1.0→0.1.1。
8. **数据可恢复**：升级前自动备份 data；安装器先停 server；冻结版固定 `%LOCALAPPDATA%\Youpu\data`；提供导出/导入。
9. **遥测可信**：事件带 client_event_id + Worker/D1 唯一约束；限流/起源检查；D1 保留期；端点可配置，不写死作者账号。
10. **隐私真实**：逐项列出 5 条外发路径（DeepSeek WAV、Edge 在线识别/朗读、LLM 文字、Web3Forms 反馈/校准、Cloudflare 匿名事件）；默认外发关闭；隐私页与同意弹窗一致。

### 5.3 改动风险

- 本地 token 会触及所有 fetch/WS，需完整回归；
- provider 门禁可能挡住部分用户，但比整场失败好；
- 状态机重构是错题复习高风险区，需专门回归；
- 代码签名需要证书/费用，无法用工程绕过 SmartScreen；
- 自动备份会占磁盘，需保留 N 份并清理；
- 遥测端点可配置后，fork 不应默认上报到作者账号。

## 6. 发布门禁

### Gate 0：隐私与范围
- 明确遥测去留；
- 披露 DeepSeek WAV、校准/反馈自动上传；
- 默认自动外发关闭；
- PRD-026 批准；隐私页更新。

### Gate 1：P0 代码
- 计划失败降级；错题复习状态机/释放麦克风；
- record 跳过；provider 门禁；
- P0 测试通过。

### Gate 2：发布工程
- HEAD 全量重建，版本单一来源；
- 代码签名；更新清单真实 URL + SHA256；
- 干净 VM 安装/升级/卸载；数据保留/回滚。

### Gate 3：真实用户
- 10–20 名外部用户；
- 完成率、ASR 失败率、复盘可读性；
- 无 P0 回归；才进入公开。

## 7. 建议顺序

1. 冻结功能，修 P0（隐私 + 不可恢复状态）。
2. 修 P1 数据/安全（报告落库、本地 token、备份、版本）。
3. 重建 + 签名 + 更新实测。
4. 干净 VM + 真实录音 + 外部 beta。
5. 最后做 PRD-028/029 和 Issue 自动化；Issue 自动化已记录为 deferred，等真实 issue 再启动。

## 8. 可接受风险（公开前需在发布说明写明）

- 单人维护、Windows 单平台；
- DPAPI 不是主密码（同一 Windows 用户进程仍可解密）；
- 依赖用户自己的 LLM/ASR Key，成本和可用性由供应商决定；
- 首版不做自动更新/自动合并/云同步；
- 性能不是首要优化目标，先保证正确性和恢复能力。


## 9. P0 修复记录（2026-12-07）

已修并部署：
- 隐私页披露 DeepSeek WAV 转写、Cloudflare 匿名事件、校准/反馈上传；校准/反馈默认关闭；
- 计划生成失败降级种子题；regression 32/32（含空回复/401 后继续答题）；
- 错题复习增加 teardown、转写 seq 校验、transcribing/scoring 禁用；
- 录音模式失败后提供「跳过本题」；
- OpenAI/自定义 provider 启动门禁；
- 版本 bump 0.1.1，重打当前 server + `XiaoChangMian-Setup-0.1.1.exe`；安装 health=True、history=105、隐私新口径已确认。

仍未完成（外部/后续）：
- 安装包与 launcher 仍未签名（本机无证书，NotSigned）；
- 更新桥接仍占位，未做真实 GitHub Pages/Release；
- P1 本地 token/Origin、报告落库补偿、遥测幂等/限流、自动备份仍未修；
- 真实新用户/干净 VM 安装/升级、真实录音复验未做。
