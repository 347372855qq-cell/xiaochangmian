# 小场面 Android（0.1.3 实验移植）

架构：Chaquopy 内嵌 Python 3.11 + 现有 FastAPI 服务，WebView 加载 `http://127.0.0.1:8765/`。

## 构建

工具链：JDK 17、Android SDK 35、Gradle 8.9、Chaquopy 16.1.0。

```powershell
$env:JAVA_HOME="D:\android-tools\jdk-17.0.21.1+2"
$env:ANDROID_HOME="D:\android-tools\sdk"
& "D:\android-tools\gradle-8.9\bin\gradle.bat" -p android assembleDebug --no-daemon
```

APK：`android/app/build/outputs/apk/debug/app-debug.apk`（24.2MB）。

## 安卓适配

- DPAPI 在 Android 无 Windows API：降级为 app-private 目录内的 base64 编码（仅内测，不是强加密）；
- 不使用本地 Whisper；使用 DeepSeek ASR（浏览器 WAV 直传）+ Edge TTS；
- WebView 授予麦克风权限；Android 启动时请求 RECORD_AUDIO；
- 数据目录为 App 私有 `filesDir`；不读写 Windows 数据；
- 测试 Key seed 未打进此 APK；首次需自己填 DeepSeek Key。

## 已知限制

- **尚未在真机/模拟器运行验证**：本机无可用 Android 设备，Google 系统镜像下载约 50KB/s，验收时间内未完成；
- 需真机验证：Chaquopy 启动、WebView 麦克风、TTS 播放、DeepSeek ASR、分享图；
- debug 签名，仅内测；不是上架包；
- 图标为系统默认（尚未做品牌图标）。
