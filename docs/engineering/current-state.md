# 小场面 · 当前状态（单一入口）

更新：2027-01-02  
用途：接手/续聊先读这里，不要从几十条日志里猜当前状态。

## 产品阶段

Windows 本地优先 AI 语音模拟面试。0.1.3 已合并 Neon 修复、部署 `D:\小场面` 并瘦身（解压约 160MB / 便携 ZIP 67.7MB），测试 Key 包就绪、仅私聊；Android 内测 0.1.7 APK 在桌面，MuMu 安卓 12 验证启动/布局/抽屉/外链系统浏览器，真机麦克风与 TTS/ASR/完整面试未验证；安装器未签名未验证并冻结；旧 112 场封存，当前 2 场旧自测；没有外部用户/留存/付费数据。12/31 已清理约 2.4GB 旧产物与 12 个 worktree（分支全部保留）。

## 当前生产面试路径

- 录音优先（`RECORD_TRANSCRIBE_ONLY`，生产默认 true）；record 模式已初始化 PCM tap，只提交 WAV；
- 回答期间有录音动画；在线字幕仅做展示预览，不参与提交；录音模式不渲染题目反馈条；
- 复盘逐题反馈已移到结束后的复盘卡片；事实一致性入口已全部删除；
- 候选人可点「先问一下」，追问不评分、每题最多 1 次；
- 复盘反馈已有标签，提交/输入栏/批量上传待 PRD-022；
- 停 3.5 秒或「说完了」→ 停止录音 → 优先用本机 WAV 调 DeepSeek ASR；
- 转写成功 → 当前字幕 + 后台 LLM 整理 + 下一题；
- 转写失败 → 停在本题，重试或手动跳过；
- 录音模式关闭打断；
- 测试模式：URL 带 `asr-test=1` 才走旧在线 ASR，仅供回归，不代表生产；
- 本地 Whisper 不在产品路径（`/api/asr/health` 返回 `runtime_missing` 属预期）；Windows 主 ASR 为 Edge 在线，DeepSeek ASR 兜底；
- Android：Chaquopy 内嵌 Python 3.11 + 现有 FastAPI + WebView（`http://localhost:8765/`）；录音走 WAV → DeepSeek ASR；无本地 Whisper；DPAPI 在非 Windows 降级为 app 私有目录 base64（仅内测）。

## 代码/测试状态

- 2027-01-02：`check_quick` 156/156（契约 + UI ASR + 面试流）；8765 已拉起（health=True, version=0.1.3）；
- 构建前：`pwsh -File tools/check_quick.ps1`
- 全量：`pwsh -File tools/check_all.ps1`
- 部署后：`python tools/verify_install.py`
- 源码契约：`tests/test_app_contract.py`
- 部署/源码差异：`verify_install` 报 `installed app.js differs from source`——12/30 移动端抽屉/麦克风诊断改动只在源码，`D:\小场面` 仍为 0.1.3 桌面构建，待决定是否重新部署；health 与 4 项关键标记 PASS（2026-12-31 复核）；
- 桌面 Android 最新：`C:\Users\Admin\Desktop\小场面-Android-0.1.7.apk`（24.2MB，debug 签名，无测试 Key）；
- Git：main 最新 `403885d`（12/31 清理文档）；14 个分支，无额外 worktree。

## 已实现但未真实手测

- 录音优先提交、WAV 转写、当前字幕整理、报告整理稿；
- 题目反馈/校准 MVP、分享预览、首次引导、评分门槛、TTS +15%、45 秒打断；
- 真实录音路径仍缺自动化 E2E；ui-test 不等价；
- Android：真机麦克风、TTS 播放、DeepSeek ASR、完整 2–3 题、复盘与分享图（MuMu 只有权限桥与 `Unable to select audio device` 证据）。

## 未实现/Draft

- PRD-031 语音恢复、PRD-032 评分失败不静默规则兜底、PRD-033 开机自启：均 Draft，待批准；
- PRD-018 错题复习与重答（已实现 MVP，待验证）；真正题库级校准、云端清洗审核；
- Agent 刷题/训练；
- 干净安装/升级、进程 watchdog、签名；安装器冻结；
- Android 扩展到新范围前先补 PRD；
- ToA 研究（不排期）。

## 已知风险

- DeepSeek ASR 可能丢专有名词（AIPM 等），LLM 只能尽量修；
- 浏览器会缓存旧 JS；部署后必须彻底关闭旧窗口再开；
- 外部网络/API Key 同时失败时，不能伪造转写，只能重试/跳过；
- 0.1.3 GitHub Release 仍未上传（线上只有旧 v0.1.1），外部用户 0；`gh` 未登录；
- 8765 随机器重启停止，需手动拉起（PRD-033 Draft）；
- Android 真机麦克风失败原因未定位（需错误名/真机日志）。

## 当前第一件事

1. 用户上传 0.1.3 正常便携包到 GitHub Release，或 `gh auth login` 后由我上传并校验；
2. 用户装 Android 0.1.7，反馈麦克风错误名/截图；再验证 TTS、ASR、完整面试与分享图；
3. 是否把 12/30 移动端改动同步部署到 `D:\小场面`（恢复 `verify_install` 一致），待拍板。
