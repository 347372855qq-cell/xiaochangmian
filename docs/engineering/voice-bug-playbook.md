# 语音链路 bug 排查与验收 playbook

这份文档解决一个具体问题：**“麦克风测试有声音，但面试里没有转写”**，以及同类“前面看起来正常、后面没反应”的链路 bug。

## 链路分层

```
Windows 输入设备
  -> Edge getUserMedia 选中的 MediaStreamTrack
  -> AudioContext.createMediaStreamSource
       ├─ Analyser（VAD / 首页测试 / 字幕电平）
       └─ PCM tap（Worklet 或 ScriptProcessor）-> /ws/asr
  -> 服务端 VAD -> faster-whisper -> transcript
```

首页测试只走 `Analyser`；面试同时走 `Analyser` 和 `PCM tap`。因此**首页有声音、面试没反应**时，优先查 `source -> tap` 这条边，而不是先重装模型。

## 必须拿到的五层证据

| 层 | 看什么 | 正常值 | 工具 |
|---|---|---|---|
| 1. 设备 | 实际选中的 label，而不是“系统默认” | 用户实际说话的设备 | 开始页麦克风下拉框 / `__voiceDiagnostics().micLabel` |
| 2. 浏览器采集 | `getUserMedia` 后 track `readyState` | `live` | `__voiceDiagnostics().trackState` |
| 3. VAD | analyser 是否看到 speech | `hadSpeech=true`、有 speech_ms | `__voiceDiagnostics()` / 通话字幕 |
| 4. PCM tap | `samples16k` 和 `pcmSent` | > 0，且持续增长 | `__voiceDiagnostics().samples16k` / `.pcmSent` |
| 5. 服务端 | `ASR ws final` 的 `peak` 和 `chars` | `peak` 明显 > 0，`chars` > 0 | `data/logs/server.log` |

### 快速判读

- `hadSpeech=true`，但 `samples16k=0`：tap 接线/节点问题，VAD 和 ASR 不是同一路音频。
- `samples16k>0`，服务端 `peak=0`：发送前 PCM 被清零，或发的是错误通道。
- 服务端 `peak>0`，`chars=0`：音频到达模型，但模型/VAD 认为是静音或非语音，查设备音量/模型。
- 服务端 `chars>0`，页面没字幕：查 WebSocket 消息处理和 UI 渲染，不要碰麦克风。

## 假测试的正确写法

错误做法：只提供一个“processor 回调”，测试时直接调用回调。这样即使 `source` 从未连到 `tap`，测试也会绿。

正确做法：

```js
createMediaStreamSource() {
  return {
    connect(node) { node.sourceConnected = true; },
    disconnect(node) { node.sourceConnected = false; },
  };
}
// pump 只在 sourceConnected 为 true 时产生 PCM
```

`tests/test_ui_asr.py` 已按这个方式收紧；它会直接拦住本次的“VAD 有声音、PCM 全 0”回归。

## 修复后的验收

必须依次完成：

1. 首页点「测试」，确认音频电平动、提示「检测到声音」。
2. 开始面试，对麦克风说一句完整的话。
3. 通话页出现实时字幕；`__voiceDiagnostics().pcmSent` 增长。
4. 服务端日志出现 `ASR ws final ... peak>0, chars>0`。
5. 点「说完了」，面试官收到回答并继续。
6. 跑 `python tests/test_ui_asr.py`（62+ 项）和 `python tests/regression.py`。

只完成第 1 步不算修好；这次就是第 1 步正常、第 2–3 步断掉。

## 自动诊断（2026-11-16）

不用让用户找日志行号：在项目根目录运行

```powershell
python tools/diagnose_asr.py
```

它会自动读取最近一场 session、turn/event、ASR health 和服务端 ASR/client 日志，写到 `data/diagnostics/`，并打印摘要。

重点看：

- `user_turns` 是否为 0；
- `asr_finals` 是否为 0；
- `ASR ws closed` 的 code/reason；
- `ASR input clipping` 和 mic label；
- 当前 model/device。

## 单轮排查顺序

1. 先看服务端最近一条 `ASR ws final` 和时间戳，确认用户刚跑的是哪一场。
2. 看旁边是否有 `/ws/asr` accepted；有连接但 `peak=0` 就是音频数据问题。
3. 在用户页面执行 `__voiceDiagnostics()`；`hadSpeech` 与 `samples16k/pcmSent` 的对比能直接区分 VAD/tap 问题。
4. 在代码里找到 `setTapEnabled()`，确认 `source.connect(tap)` 和断开逻辑。
5. 修完跑同一路径（首页测试 + 面试说话），不要只跑 mock。

## ASR 慢/质量低/噪声误触发（2026-11-15）

先区分三件事，不要直接换模型：

1. **削波**：日志 `peak=32768` 表示输入爆音。调低系统麦克风增益/换设备，不要先换模型。
2. **误触发**：客户端 VAD 固定阈值会把环境噪音当说话；当前已加自适应噪声地板，仍要复验。
3. **慢**：流式 partial 会反复解码增长中的音频，CPU 上 `small` 会忙；看 `Processing audio with duration` 的频率和系统负载。

判读顺序：

- `__voiceDiagnostics()` 看 micLabel、hadSpeech、samples16k、pcmSent；
- `data/logs/server.log` 看 `ASR ws final` 的 `peak/chars/latency` 和 `ASR ws closed`；
- 如果 `peak` 很高但 `chars` 是乱码：优先查设备/增益/环境，不是模型换没换。
- 没换模型时，不要用“换模型”掩盖输入问题。

## 2026-12-02：录音优先模式

生产面试不再依赖 Edge 实时字幕：录音动画 → 停 3.5s/说完了 → WAV → DeepSeek ASR → 当前字幕/报告。

排障顺序：

1. 日志 `transport=record` 是否出现；不是 record 说明页面/启动路径旧了。
2. 点击后是否有 `Recorded finish`，`pcm=` 是否大于 0。
3. 是否有 `/api/asr/deepseek` 请求；无请求说明卡在 finish 前端，不是 ASR。
4. 有请求无文本看 DeepSeek 错误；有文本无下一题看 sendUtterance/WS。
5. 录音模式下不应出现 `Online ASR error`；出现就说明仍在旧链路。
6. 任何前端补丁后必须跑 `tests/test_app_contract.py`，防止函数/按钮绑定又静默缺失。
