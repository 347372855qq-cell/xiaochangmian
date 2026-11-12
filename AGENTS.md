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
