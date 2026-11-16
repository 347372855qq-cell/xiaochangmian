# 小场面 XIAOCHANGMIAN

小场面·AI 语音面试。面试官会追问、打断、施压，什么时候结束由他决定。

练过了，都是小场面。

当前界面采用「ON AIR 录音棚 + 磁带标签复盘」主题（设置页/通话页深色工作室，复盘页暖白纸面）。截图数据为演示数据。

| 设置 | 面试间 | 复盘 |
|---|---|---|
| ![Setup](docs/shots/setup.png) | ![Call](docs/shots/call.png) | ![Report](docs/shots/report.png) |

## 视觉与动效

- 整套界面统一为**杂志风**（米白纸色、衬线标题、墨色正文、赤陶强调色），和复盘分享页共用同一套设计语言；不再使用深色录音室面板。
- **设置页**：居中报头 + 分节版面（01 面试信息 / 02 面试设置），字段只留中文大标签 + 一句说明；右侧只保留开始按钮和缺少项提示；结束停顿改为 1–10 秒滑条，推荐区间 3–5 秒。
- **通话页**：桌面横屏两栏——左侧面试官、右侧实时字幕，底部操作按钮；字幕像引文，不再有装饰面板。
- **复盘页**：与分享页同一套版式（衬线分数、参考区间、维度条、下一遍怎么改、逐题、逐字稿）；右上角「分享版」打开同款单页。
- **品牌标识**：使用用户提供的 3D 环形箭头 logo；源码在 `docs/brand/final/source/`，网页用 40/96/192 WebP，应用图标/ favicon 由 `tools/build_brand_assets.py` 生成。
- 动效克制：logo 一次性入场、设置页报头/分节入场，通话红点呼吸与声波、字幕淡入，复盘分数与维度条展开、逐题卡错峰、趋势线绘制，品牌页滚动显现；无循环漂浮、无视差、无滚动劫持，遵循 `prefers-reduced-motion`。
- **音效**：Web Audio 本地合成，无音频文件；开始/收听/提交/复盘/错误有低音量提示，设置页和通话页都可一键静音，偏好存在 `localStorage.youpu_sfx_enabled`。
- 动效/音效与资源说明：[docs/design/motion-sound.md](docs/design/motion-sound.md)；品牌资源清单：[docs/brand/final/README.md](docs/brand/final/README.md)。
- 设计过程与备选方向见：[docs/ui-concepts/README.md](docs/ui-concepts/README.md)；分享页动效说明：[share-motion.md](docs/design/experiments/share-motion.md)。

## 接通与复盘速度

- 固定开场「先简单介绍一下你自己」，不等题目计划；计划在后台生成。
- 题目计划按「岗位 + 背景 + JD」缓存；填写资料后会在后台预热，开始面试时可复用。
- 问候语音与开场并行合成；4 条 backchannel 改到会话开始后异步生成。
- 实测（mock LLM + 真实 Edge TTS）：页面预热完成后首条语音约 **0.27s**，二次开始约 **0.08s**；说明见 [startup-latency.md](docs/design/startup-latency.md)。
- 挂断后复盘在后台生成；点「查看复盘」先显示进度/骨架，已生成好时秒开。

## 使用

1. 双击桌面「小场面」或 `启动小场面.bat`。
2. 第一次打开先点右上角 **模型设置** 填 API Key（必填），点 **测试连接**：
   - 测试用的是当前填写的值，**不保存也能测**；
   - 测试通过会自动保存。
3. 填岗位、背景、JD（必填，自动缓存），调压力参数，点「开始面试」。
4. 允许麦克风，开始说话。

如果说话没有被转写，先在开始页右侧的「麦克风」下拉框里选实际使用的设备，再点「测试」说一句话：
- 有电平、提示「检测到声音」：设备正常，可以开始；
- 没有电平、提示「没有检测到声音」：系统默认可能选到了音箱/摄像头麦克风，换一个设备再测；
- 服务端日志出现 `ASR ws final (... chars=0, peak=0)` 表示音频已经送到本地模型，但输入是静音——不是模型没装好。
- 如果首页麦克风测试有电平、进入面试却没有转写，检查 PCM tap 的 `source -> tap` 连线；这条边曾漏接，导致 VAD 能看到声音、实际发给 ASR 的 PCM 却全是 0（已修复并加了回归）。

语音识别是基础链路：页面启动时会显示「语音识别已就绪 / 正在启动本地语音模型」。模型没就绪时开始按钮会置灰并给出安装命令，不会进入面试，也不会用文字输入代替语音。新机器首次安装：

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
- 如果桌面快捷方式图标没更新/显示空白，运行 `tools\install_desktop_shortcut.ps1`：它会把图标复制到 `%LOCALAPPDATA%\Youpu\app-icon.ico` 并刷新快捷方式（Windows 对 Documents 下图标路径的缓存兼容性较差）。
- 连接断开时客户端会立刻停止播放、清空队列、回到结束页，不会出现“没有界面还在说话”的情况。
- 常见错误：
  - `401 Authentication Fails`：Key 无效或复制错了；
  - `API Key 里有中文或全角字符`：多半是把 JD 或别的内容粘进了 Key 输入框；
  - `准备面试失败：...`：模型接口报错（余额、模型名、网络）。

## 需要什么 API

| 能力 | 方案 | Key |
|---|---|---|
| 语音识别 | Edge 在线语音识别；本地 Whisper 仅备用 | 不需要 |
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

- 无账号、无云端数据库。API Key 用 Windows DPAPI 加密后存在本机 `data/settings.json`；会话和题库存在本机 SQLite（`data/youpu.db`，旧 `mirror.db` 首次启动自动备份迁移）。
- 完整隐私说明：[web/privacy.html](web/privacy.html)（产品内也可从首页「隐私」进入）。
- 面试记录、题库和复盘在本机 SQLite；小场面不保存录音。
- 在线语音识别会把音频交给 Edge 的语音服务，小场面只接收文字，不接收、不保存、不中转录音；回答文字会发给你自己配置的模型服务。
- 每次保存配置都会保留上一版 `profile.json.bak` / `settings.json.bak`；如果 profile 丢失或损坏，会从备份或最近一场会话恢复。
- 页面启动时如果本地服务正好在重启，会显示「配置加载失败，自动重试」，**不会把空表单当成已加载配置**；重试成功后自动回填。
- 回归测试使用临时数据目录 + 模拟模型，不会读写你的真实配置。命名与数据迁移记录见 [docs/design/naming-audit.md](docs/design/naming-audit.md)。

## 已知限制

- 仅支持桌面浏览器（推荐 Edge）；**手机端不支持**（iOS 的麦克风/语音识别限制，已放弃该方向）。
- 启动时按 1920×1080 横屏最大化打开；页面按桌面横屏设计，不做手机竖屏。
- 「表达」评分基于浏览器端声学采样，安静环境下更准；麦克风增益差异会影响音量/音高绝对值，目前只做个人内比较。
- 在线语音识别不可用时才会尝试本地 Whisper；本地模型没装或缺失时，开始按钮会置灰并提示，不会用文字输入冒充语音面试。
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
