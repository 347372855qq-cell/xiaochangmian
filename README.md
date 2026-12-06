# 小场面 XIAOCHANGMIAN

小场面·AI 语音面试。面试官会追问、打断、施压，什么时候结束由他决定。

练过了，都是小场面。

当前界面采用「练习场」主题：场地灰白、深墨绿、训练橙；第一眼先看“今天只练一件事”，设置收在可展开区，复盘先给行动再看分数。设计过程与三屏原型见 [docs/design/worklog-round1-3.md](docs/design/worklog-round1-3.md) 与 [docs/design/prototype/index.html](docs/design/prototype/index.html)。

## 下载与代码签名

- 最新版本：[v0.1.1 Unsigned Beta](https://github.com/347372855qq-cell/xiaochangmian/releases/tag/v0.1.1)
- **当前 Beta 未签名**：Windows 可能提示“未知发布者”；请核对 Release 页的 SHA-256。
- 代码签名政策：[CODE_SIGNING_POLICY.md](CODE_SIGNING_POLICY.md)
- 免费签名由 SignPath.io 提供，证书由 SignPath Foundation 提供。

## 视觉与动效

- **开始页**：目标卡来自上一场复盘（`next_focus`），下面是趋势、准备清单和「开始练习」；面试资料/声音/压力收进可展开的「面试资料与设置」。
- **通话页**：左侧大问题、右侧实时字幕，顶部四阶段和题号，底部「本场只练」；保留静音、字幕、挂断和「说完了」。
- **复盘页**：先「下一场练一件事 + 证据」，再分数、维度、逐题；逐题用两列可扫读卡片，右上角保留分享版。
- **信任**：本机记录、Key 在设置里可清除、分享失败不显示演示数据；不做“已发送/已保存”的假成功。
- **动效**：8–12px 位移、180–340ms，`prefers-reduced-motion` 时关闭；音效仍由 `web/sfx.js` 本地合成，无音频文件。
- **品牌标识**：保留现有 3D 环形箭头 logo 与品牌规范，不重做视觉资产。

## 接通与复盘速度

- 固定开场「先简单介绍一下你自己」，不等题目计划；计划在后台生成。
- 题目计划按「岗位 + 背景 + JD」缓存；填写资料后会在后台预热，开始面试时可复用。
- 问候语音与开场并行合成；4 条 backchannel 改到会话开始后异步生成。
- 实测（mock LLM + 真实 Edge TTS）：页面预热完成后首条语音约 **0.27s**，二次开始约 **0.08s**；说明见 [startup-latency.md](docs/design/startup-latency.md)。
- 挂断后复盘在后台生成；点「查看复盘」先显示进度/骨架，已生成好时秒开。

## 使用

1. 双击桌面「小场面」；如果快捷方式失效，可运行 `启动小场面.bat`（仅开发兜底）。
2. 第一次打开先点右上角 **模型设置** 填 API Key（必填），点 **测试连接**：
   - 测试用的是当前填写的值，**不保存也能测**；
   - 测试通过会自动保存。
3. 填岗位、背景、JD（必填，自动缓存），调压力参数，点「开始练习」。
4. 允许麦克风，开始说话。

如果说话没有被转写，先在开始页右侧的「麦克风」下拉框里选实际使用的设备，再点「测试」说一句话：
- 有电平、提示「检测到声音」：设备正常，可以开始；
- 没有电平、提示「没有检测到声音」：系统默认可能选到了音箱/摄像头麦克风，换一个设备再测；
- 服务端日志出现 `ASR ws final (... chars=0, peak=0)` 表示音频已经送到本地模型，但输入是静音——不是模型没装好。
- 如果首页麦克风测试有电平、进入面试却没有转写，检查 PCM tap 的 `source -> tap` 连线；这条边曾漏接，导致 VAD 能看到声音、实际发给 ASR 的 PCM 却全是 0（已修复并加了回归）。

语音识别是基础链路：页面启动时会显示「语音识别已就绪 / 正在启动本地语音模型」。模型没就绪时开始按钮会置灰并给出安装命令，不会进入面试，也不会用文字输入代替语音。安装包用户不需要装 Python；新机器首次安装：

```powershell
python -m pip install -r requirements-asr.txt
$env:MIRROR_ASR_ALLOW_DOWNLOAD = "1"
python -m app.asr --install
Remove-Item Env:\MIRROR_ASR_ALLOW_DOWNLOAD
```


停止服务：`停止小场面.bat`。

## 报错怎么看

- 页面顶部红色错误条可以直接点「复制」，把内容发我即可。
- 服务端日志在 `data/logs/server.log`（包含模型/语音/连接失败的堆栈）；页面服务提供 `GET /api/logs?lines=50`。
- 服务现在由 `run_server.py` 在后台无窗口运行，崩溃会自动重启；桌面快捷方式不再弹出控制台窗口。停止服务：`停止小场面.bat`。
- 如果桌面快捷方式缺失，请重新运行最新安装包；不要再用旧的 BAT/VBS 入口。
- 连接断开时客户端会立刻停止播放、清空队列、回到结束页，不会出现“没有界面还在说话”的情况。
- 常见错误：
  - `401 Authentication Fails`：Key 无效或复制错了；
  - `API Key 里有中文或全角字符`：多半是把 JD 或别的内容粘进了 Key 输入框；
  - `准备面试失败：...`：模型接口报错（余额、模型名、网络）。

## 需要什么 API

| 能力 | 方案 | Key |
|---|---|---|
| 语音识别 | Edge 在线语音识别；DeepSeek ASR 用于中断恢复；安装包不含本地 Whisper | 需要网络和用户自己的 Key |
| 语音合成 | Edge TTS | 不需要 |
| 对话 / 出题 / 复盘 | OpenAI 兼容接口 | **必需** |

推荐 DeepSeek：`platform.deepseek.com` → API Keys → 充值 ¥10 → 粘贴到「模型设置」→ 测试。

模型默认 `deepseek-flash`（V4.1 Flash，便宜、快）。也可填 `deepseek-v4-pro`（更强、更贵），或任何 OpenAI 兼容模型。

> DeepSeek 新模型默认开启 thinking 模式，会把推理 token 算进 max_tokens，短请求容易返回空内容。本项目已在请求里显式关闭 thinking（`thinking: {type: disabled}`），并开启 JSON 输出。

**为什么用文本模型而不是「语音模型」**：本项目是级联语音链路——浏览器识别成文字 → 文本模型思考 → Edge TTS 说出。所以只要能处理文字就能「打电话」。DeepSeek 目前没有端到端语音 API；V4.1 Flash 的多模态是视觉，不是音频。想要端到端语音，需要换豆包实时语音 / Qwen-Omni / OpenAI Realtime（暂未接入）。

## 参数

| 参数 | 范围 | 默认 |
|---|---|---|
| 打断概率 | 0–60% | 15% |
| 措辞严厉度 | 1–5 | 3 |
| 压力测试概率 | 0–50% | 15% |
| 意外事件概率 | 0–50% | 25% |

一键预设：**温和**（打断 5 / 严厉 2 / 压力 5 / 意外 10）、**标准**（15 / 3 / 15 / 25）、**压力面**（40 / 4 / 30 / 30）。

意外事件：接电话、网络卡顿（让你重复）、冷场、突然结束。

## 评分规则

- **样本不足不评分**：通话 <90 秒、完整回答 <2 题、有效回答 <80 字，任意一条成立 → 只显示「样本不足，本次不评分」。
- 评四项：**内容、结构、流畅（文本）+ 表达（语音）**。
- 「表达」来自浏览器 Web Audio 采样：语速（字/分）、长停顿次数/分钟、音高波动（半音）、音量稳定性、首响延迟。样本不够时该维度**不出现**，报告会注明。
- 分数是训练参考，不做录用判断。

## 题库

每场生成的题目会写入本地题库（SQLite），同岗位下次优先复用；右上角「题库」可查看删除。

## 回归测试与端到端测试

每次改动后跑一遍（会自动起隔离的本地服务 + 模拟模型，不会动你的真实 Key 和数据）：

```bash
python tests/regression.py
python tests/e2e.py
# 或双击 run_tests.bat
```

覆盖：静态页面接线、**杂志风分享页**、无 Key/缺字段拦截、Key 格式校验、模型连接、**题目计划预热**、完整语音面试会话（含「thinking 模式导致空回复」的回归用例）、**标准模式 tick 打断**、**复盘进度事件**、**语气线索注入**、样本不足不评分、空回复/401 报错、资料缓存、题库增长、JSON 解析、心跳、重复开始拦截、**断线后会话落库为 disconnect**、日志接口、**表达维度有/无音频数据**、**配置备份 .bak**，以及**浏览器级 UI 测试**（CDP 真开 Edge 断言：声音下拉有选项、缓存配置能回填、开始按钮可用、**压力预设写入参数并高亮、结束停顿滑条 1–10 秒**；模拟接口失败时出现错误条且不会清空配置，点重试后恢复）。当前 **28/28** 通过（TTS 用例在离线环境自动跳过）。

E2E（`tests/e2e.py`，**29/29**）额外验证：真实 WebSocket 完整面试、固定开场、报告落库、浏览器 1920×1080 设置/通话/复盘/分享页、图标与启动脚本。报告见 [docs/qa/e2e-report.md](docs/qa/e2e-report.md)。

## 结构

```
app/server.py   FastAPI + WebSocket
app/engine.py   面试流程 / 追问 / 打断 / 压力事件 / 结束 / 复盘
app/llm.py      OpenAI 兼容客户端
app/tts.py      Edge TTS + 缓存
app/db.py       SQLite
web/            单页前端
data/           本地数据（gitignore）
tests/          端到端与校验测试
```

## 隐私与数据安全

- 无账号、无保存面试内容的云端数据库。API Key 用 Windows DPAPI 加密后存在本机 `data/settings.json`；会话和题库存在本机 SQLite（`data/youpu.db`，旧 `mirror.db` 首次启动自动备份迁移）。
- 完整隐私说明：[web/privacy.html](web/privacy.html)（产品内也可从首页「隐私」进入）。
- 面试记录、题库和复盘在本机 SQLite；小场面不保存录音。匿名使用数据默认关闭，只有你同意后才会发送版本、功能状态和失败类型。
- 录音模式的整段 WAV 会先发给本机服务，再上传到 DeepSeek 语音接口转写；不保存录音。回答文字会发给你自己配置的模型服务。校准/反馈上传默认关闭。详见 [隐私说明](web/privacy.html)。
- 每次保存配置都会保留上一版 `profile.json.bak` / `settings.json.bak`；如果 profile 丢失或损坏，会从备份或最近一场会话恢复。
- 页面启动时如果本地服务正好在重启，会显示「配置加载失败，自动重试」，**不会把空表单当成已加载配置**；重试成功后自动回填。
- 回归测试使用临时数据目录 + 模拟模型，不会读写你的真实配置。命名与数据迁移记录见 [docs/design/naming-audit.md](docs/design/naming-audit.md)。

## 已知限制

- 仅支持桌面浏览器（推荐 Edge）；**手机端不支持**（iOS 的麦克风/语音识别限制，已放弃该方向）。
- 启动时按 1920×1080 横屏最大化打开；页面按桌面横屏设计，不做手机竖屏。
- 「表达」评分基于浏览器端声学采样，安静环境下更准；麦克风增益差异会影响音量/音高绝对值，目前只做个人内比较。
- 在线识别中断时会用刚录下的回答调用 DeepSeek ASR 恢复（需要用户自己的 Key）；安装包不包含本地 Whisper 模型。
- 打断时机受浏览器识别延迟影响。
- 结束时间是随机的，可能 6 分钟就结束——这是故意的。

## 说完一句话之后

- 用滑条选择 **1–10 秒**，步进 0.5 秒，默认 **3.5 秒**；推荐区间 3–5 秒。
- 中间短暂停顿不会被切断；想立刻结束回答：点底部「说完了」，或直接说「我说完了 / 回答完毕 / 就这些」。

## 模拟用户测试

在缺少真人样本时，用 AI 虚拟人设做「桌面走查」（**不是真实用户测试**）：

- 方法与人设：[docs/user-testing/README.md](docs/user-testing/README.md)
- 第 1 轮汇总（3 个人设，P0/P1/P2 改动清单）：[docs/user-testing/round1-synthesis.md](docs/user-testing/round1-synthesis.md)
- 修改报告 + 方案图：[round1-modification-report.md](docs/user-testing/round1-modification-report.md) ｜ [方案图](docs/user-testing/round1-solution-map.png)
- 前端视觉方案（6 个方向：A–C 稳妥 / D–F 特色）：[docs/ui-concepts/README.md](docs/ui-concepts/README.md)

> 注意：测试材料中的 `call.png` / `report.png` 是前端演示数据，不能用于判断真实评分质量。

## License

MIT
