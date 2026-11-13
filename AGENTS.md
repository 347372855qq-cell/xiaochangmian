# 有谱 YOUPU — 项目工作约定

这个文件是给后续接手本项目的 AI / 工程同事看的，不是产品文档。

## 任何 bug 的完成标准

用户报的是一个**具体路径上的症状**，不是一句抽象的“某功能坏了”。修完必须用同一条路径复验；不能用“相关单元测试绿了”代替。

强制顺序：

1. **先复现或先拿到证据**：日志、浏览器诊断、接口响应、实际 DOM 状态，至少一种能证明症状发生在哪一层。
2. **先写会失败的检查**：可以是自动化测试，也可以是明确的重复步骤 + 预期证据。这个检查必须是因为用户报的那条路径失败，而不是只测旁边一个函数。
3. **改最小范围**：不要在没证据时同时改文案、换设备、重构链路。
4. **跑同一路径复验**：UI 问题用真实浏览器路径；音频问题必须看到 PCM 数据或转写结果；数据问题必须看到迁移前后记录数。
5. **没有复验证据就不说“已修复”**。如果只能确认一部分，直接说明还缺哪一层，不要用“应该好了”结束。

## PRD 门禁（强制）

任何新功能、页面、流程、服务器/数据/隐私改动，开始写代码前必须有已确认的 PRD：

- 流程与模板：`docs/product/prd/README.md`、`docs/product/prd/PRD-000-template.md`
- 当前任务是 **Draft** 时，只能写/改 PRD，不能实现功能代码；用户明确批准后才进入开发。
- L0 微型改动可以用 3–6 行 mini-PRD；L1 功能用一页 PRD；L2 服务器/埋点/打包/账号必须加设计稿和隐私影响评估。
- 实现中发现 PRD 没覆盖的内容，先停下更新 PRD，不允许“顺手做一下”。
- 完成时按 PRD 的验收标准逐条验证；没有验收证据不能标 Done。
- 每天推送进度时，第一段必须先说明今天是否有已批准 PRD；没有则今天任务只能是写/改 PRD。

## 交付时必须给用户手测清单（强制）

每次开发完成后的最终回复，必须包含 **「本轮你应该测什么」**，不能只说“测试通过”。用户需要知道现在打开产品要做什么、看到什么算成功、失败时给你什么信息。

固定格式：

1. **本轮自动化已验证**：测试套件/数量/结果；说明自动化覆盖不到什么。
2. **你本轮应该测什么**：3–6 个编号步骤；
   - 每步写操作 + 预期结果；
   - 控制在 3–5 分钟内能完成；
   - 标出必须看的文案/视觉/交互；
   - 说明失败时要提供什么：截图、URL、页面文字、日志路径、复现步骤。
3. **本轮不用测什么**：明确 out of scope，避免用户替我们测服务器/打包/无关链路。
4. **PRD 状态**：实现完成但用户未手测时标 `Implemented，待用户手测`，不要直接标 `Done`；用户确认后再改 Done。

## 音频 / 语音路径的额外规则

任何涉及麦克风、VAD、PCM、ASR、TTS 的改动，先读：

`docs/engineering/voice-bug-playbook.md`

硬性要求：

- 假测试必须实现真实的 `connect()/disconnect()` 边。只模拟“processor 回调被调用”会漏掉接线 bug。
- 面试无转写时，不要只看模型健康状态；必须同时检查：
  - 选中的设备 label；
  - analyser/VAD 是否看到 speech；
  - PCM tap 的 `samples16k` / `pcmSent`；
  - 服务端日志的 `peak` 和 `chars`。
- 首页麦克风测试通过，不代表面试链路通过：测试走 `stream -> analyser`，面试还多一条 `source -> tap -> ASR`。
- 排查工具：浏览器 console 执行 `__voiceDiagnostics()`；服务端看 `data/logs/server.log` 的 `ASR ws final`。

## 常用验证

```powershell
python tests/regression.py
python tests/e2e.py
python tests/test_ui_asr.py
python tests/test_ui_brand.py
```

音频后端变更还要跑 `python tests/test_asr_backend.py`，并至少做一次真实 WS smoke（不能只靠 stub）。

## 交付边界

- 用户数据（`data/youpu.db`、`data/profile.json`、`data/settings.json`）不清理、不覆盖；`data/mirror.db` 是迁移前备份。
- 构建/重启后必须确认 `http://127.0.0.1:8765/api/health` 和 `/api/asr/health`。
- 用户可见文案改动同步到 `docs/brand/final/`、README 和对应静态测试。
