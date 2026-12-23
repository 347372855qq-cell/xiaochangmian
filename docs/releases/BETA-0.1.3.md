# 小场面 v0.1.3 内测候选

未签名内测版。Windows 可能提示“未知发布者”。

## 本版包含

- Neon 两轮修复：第一题录音提交链（token 端口隔离/7 天 TTL/403 日志/自动刷新）、AudioWorklet 跨会话复用、预览失败保留并标记「未提交」；
- 删除事实一致性全部用户可见入口（复盘/分享/badge/复制）；
- 交互与布局：通话底栏 4 列、按钮状态语义、麦克风电平条、设置空栏、复盘卡片对齐；
- 评分：SSL 上下文缓存、部分评分结果保留，减少 `source=rules`；
- 版本号单一来源与同步校验。

## 安装

- 便携版：解压后运行 `xiaochangmian-launcher.exe`；
- 安装版：运行 Setup；未签名，SmartScreen 可能拦截；
- 数据仍在 `%LOCALAPPDATA%\Youpu\data`。

## 已知限制

- 真机第一题/第二题已验证 2–3 题（2026-12-23，session 3 source=llm，3 题有答案）；
- 安装器干净安装/升级未验证；未签名；
- 服务开机自启未实现（PRD-033 Draft）；
- 评分失败仍可能规则兜底（PRD-032 Draft）；
- 外部用户 0；
- 依赖 Edge TTS/DeepSeek API；极端网络失败时只有字幕。
