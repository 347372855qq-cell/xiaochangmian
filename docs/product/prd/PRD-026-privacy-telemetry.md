# PRD-026：匿名使用数据与隐私同意

状态：**Draft（2026-12-06，待批准；不进入实现）**  
类型：P0 可观测性  
目标：不收集内容，只收集匿名行为，验证留存与故障率。

## 1. 问题

没有数据就无法判断：

- 用户是否安装成功后完成第一场；
- D1/D7 是否回访；
- ASR/TTS 失败率；
- 新版本是否改善体验；
- 渠道是否带来有效用户。

当前只有 GitHub Star/下载量，不能代表使用和留存。

## 2. 方案

Cloudflare Worker + D1（serverless，不租服务器）：

```text
应用启动/关键动作
→ 本地事件队列
→ 用户已同意
→ 批量 POST /v1/event
→ Worker 校验白名单
→ D1 保存匿名事件
```

## 3. 事件白名单

`app_start`、`onboarding_complete`、`key_configured`、`mic_test_passed`、`interview_start`、`interview_complete`、`answer_transcribed`、`asr_failed`、`tts_failed`、`report_viewed`、`review_started`、`second_session`、`feedback_submitted`。

禁止：

- 录音/逐字稿/回答内容；
- 岗位/JD/简历；
- API Key；
- 姓名/邮箱；
- 明文 IP（服务端不落 IP 或立即哈希）。

## 4. 用户告知

首次启动显示明确选择：

> 是否发送匿名使用数据，帮助改进小场面？  
> 只包含版本、功能和失败类型；不包含面试内容、录音或 API Key。

- 默认不发送；
- 设置中可随时关闭；
- 关闭后本地队列不再上传；
- 隐私政策与实现一致。

## 5. 验收

- 同意前不发送；
- 关闭后不发送；
- 断网事件保留，联网后重试；
- Worker 拒绝非白名单字段/超大请求；
- 无上述敏感内容；
- 能查询安装→首场转化、D1/D7、ASR/TTS 失败率。

## 6. 不做

- 不采集内容；
- 不做用户画像；
- 不接第三方广告 SDK；
- 不做云端账号。
