# 【已搁置，不实现】手机端（iOS）方案

> 2026-11-08 决定：放弃手机端，本文件仅作调研留档，不开发。

# 手机端（iOS）方案

> 现状：**界面已经适配手机**（见下方截图），但 iPhone 上要真正“说话”还差两步：HTTPS + 服务端语音识别。
> 本文给出三条路线、验证依据、工作量和建议。

| 手机设置页 | 手机面试间 |
|---|---|
| ![mobile setup](mobile-setup.png) | ![mobile call](mobile-call.png) |

---

## 1. 为什么手机不能直接用

在 iPhone 上用 Safari 打开 `http://电脑IP:8765`，会卡在两个硬限制上：

1. **麦克风需要 HTTPS（安全上下文）**
   `getUserMedia` / `MediaRecorder` 只在 `https://` 或 `localhost` 下可用。手机通过局域网 IP 访问 PC 是 `http://`，Safari 会直接拒绝麦克风。

2. **iOS Safari 的语音识别不可靠**
   caniuse 标注 Safari 14.1+ 支持带前缀的 `webkitSpeechRecognition`，但注明：
   - 需要开启 Siri；
   - **“Not available in SafariViewController and web apps added to Home Screen”**（[WebKit bug 225298](https://bugs.webkit.org/show_bug.cgi?id=225298)）；
   - 实际表现还有 interimResults / 重启等 bug（[WebKit bug 288963](https://lists.webkit.org/pipermail/webkit-unassigned/2025-March/1214740.html)）。
   → 不能把它当作可靠方案；Android Chrome 也只是 partial support。

**结论：iOS 上必须改成「手机录音 → 电脑识别 → 电脑回复」**，并且页面必须走 HTTPS。

---

## 2. 三条路线

| 方案 | 做法 | 优点 | 缺点 | 工作量 |
|---|---|---|---|---|
| **A. 局域网 HTTPS + 本地 ASR**（推荐） | PC 生成自签 CA + 证书；手机安装一次 CA 信任；iPhone Safari 打开 `https://电脑IP:8443`；按住说话录音上传，PC 用 faster-whisper 识别 | 音频不出局域网、不用额外账号、离线可用（模型本地） | 需要一次性在 iPhone 装证书；首次下载 ASR 模型（150–500MB） | **1.5–2 天** |
| **B. 隧道 + 服务端 ASR** | PC 跑 `cloudflared tunnel --url http://localhost:8765` 得到临时 https 域名；手机任意网络打开，加访问口令 | 配置快、不用装证书、外网可用 | 公网 URL（必须加 token，否则 API Key 服务裸奔）；依赖 PC 在线和 cloudflared | **0.5 天** |
| **C. 原生壳（Capacitor/TestFlight）** | 把现有 Web UI 包成 iOS App；用原生 Speech framework 替代浏览器识别；后台录音、锁屏可用 | 体验最好、可上架、麦克风无 HTTPS 限制 | 需要 Mac + Xcode + Apple 开发者账号（$99/年）；当前 Windows 环境无法构建 iOS | **1–2 周 + 账号** |

> 另一条“手机只当麦克风”的思路（手机开一个页面把音频发给 PC）**不解决问题**：录音仍受 HTTPS 限制，和方案 A 的前置条件一样。

---

## 3. 方案 A 的详细设计（建议先做这个）

```
iPhone Safari (https://PC-IP:8443)
  ├─ 页面：复用现有 UI（已适配 390px）
  ├─ 按住说话 → MediaRecorder 录 webm/opus（3–30 秒）
  ├─ POST /api/asr (multipart)  ──────────────┐
  └─ 播放面试官 TTS（复用现有 mp3 接口）        │
                                              ▼
PC：FastAPI（两个监听）
  ├─ http://127.0.0.1:8765   桌面 Edge 窗口
  └─ https://0.0.0.0:8443    手机（自签证书）
        ├─ /api/asr → ffmpeg 转 16k wav → faster-whisper 本地转写 → 文本
        └─ 现有 InterviewEngine / LLM / TTS 全部复用
```

### 3.1 HTTPS 证书

- 用 Python `cryptography` 生成一个本地 CA（10 年），再签发包含 `localhost` 和本机局域网 IP 的服务器证书。
- 提供 `/mirror-ca.mobileconfig`：iPhone 下载后「设置 → 通用 → VPN 与设备管理 → 安装」，再到「关于本机 → 证书信任设置」打开完全信任。
- 桌面端继续用 `http://127.0.0.1:8765`，不受证书影响。

### 3.2 语音识别（ASR）

| 选项 | 说明 | 成本 |
|---|---|---|
| **faster-whisper 本地**（推荐） | `base` 模型约 150MB、`small` 约 500MB；CPU int8 转写 5–10 秒语音约 1–3 秒 | 免费 |
| 云端 ASR API | 硅基流动 / 火山 / OpenAI Whisper API 等，需要第二个 Key | 按量计费（很便宜） |

手机端交互改成「按住说话」而不是实时全双工：
- 按住 → 录音 → 松开 → 上传识别 → 面试官回复；
- 打断能力降级（说完再打断，不能边说边打断）；
- 换来的是 iOS 上真正可用。

### 3.3 安全

- 只监听局域网，不要直接暴露公网；
- 增加一次性访问 token（URL 带 token，服务端校验），防止同网段其他人打开你的面试页（页面背后是你的 API Key）；
- Key 永远留在 PC，手机只发音频/收音频。

### 3.4 工作量拆解

| 任务 | 估时 |
|---|---|
| CA/证书生成 + mobileconfig + 双监听 | 0.5 天 |
| faster-whisper 安装、模型下载、`/api/asr` 接口 | 0.5 天 |
| 手机端「按住说话」UI + 录音上传 + 播放 | 0.5 天 |
| 联调（iPhone 实机、延迟/准确度） | 0.5 天 |

---

## 4. 方案 B 的细节（想“随时随地”用）

- 用 Cloudflare Tunnel（免费、无需账号的 quick tunnel）把本地 8765 暴露成 `https://xxx.trycloudflare.com`；
- 手机任意网络可访问，麦克风有 HTTPS，ASR 仍在 PC；
- **必须加访问 token**，否则任何人拿到 URL 就能用你电脑上的模型 Key；
- 缺点：PC 必须开着；URL 每次重启会变；公网暴露有隐私风险（音频经过隧道）。

## 5. 方案 C 的细节（最终形态）

- Capacitor 包壳现有 Web UI，加入原生录音插件；
- 用 iOS `Speech` framework 做端上识别（中文可用，无需服务端 ASR）或继续走服务端；
- 需要 Mac + Xcode + Apple Developer，TestFlight 内测；
- 优点：可锁屏/后台、体验接近真实电话；缺点：成本与周期最高。

---

## 6. 建议

1. **先做方案 A 的最小版**：局域网 HTTPS + 按住说话 + faster-whisper `base` 本地识别。1.5–2 天可在你 iPhone 上真正用起来，隐私最好、无额外账号。
2. 如果经常在外使用，再加方案 B 的隧道（0.5 天）。
3. 想长期做成可上架产品，再考虑方案 C。

**需要你确认**：要不要我现在就实现方案 A？（会安装 faster-whisper 并下载约 150MB 模型；手机第一次需要装一次证书。）
