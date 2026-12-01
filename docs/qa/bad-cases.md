# Bad Case 库：录音优先面试（2026-12-02）

用途：每次回归必须过一遍；新坏案例先登记，再修复，再补自动检查。  
证据优先看 `%LOCALAPPDATA%\Youpu\data\logs\server.log` 和 `__voiceDiagnostics()`。

| ID | 场景 | 过去实际症状 | 根因/证据 | 期望 | 回归 |
|---|---|---|---|---|---|
| BC-01 | 开始答题 | 有录音动画，但结束日志 `pcm=0` | `beginCapture` 只在 ws/online 初始化 PCM tap，record 模式漏掉 | 已修：record 也初始化 tap；需真实验证 pcm>0 | 人工看 `Recorded finish pcm=` |
| BC-02 | 点「说完了」 | 无转写请求、无下一题 | `finishRecordedAnswer` 曾不存在/未绑定 | 出现“正在转写”，随后当前回答出现一次 | `test_app_contract` + 人工 |
| BC-03 | 静音自动提交 | 提示自动提交但没反应 | `finalizing/pending` 被锁；MediaRecorder onstop 不返回 | 自动结束并转写；800ms 兜底 | 人工；补浏览器 E2E |
| BC-04 | 转写失败 | 只剩「跳过本题」 | WebM 回退失败 `InvalidDataError` | 已改 WAV-only；无 WAV 时提示重试，不强制跳过 | 待人工 |
| BC-05 | 转写失败后 | 下一题也不提交 | `skipAnswerOnNextFinish` 残留 | 成功转写后清除跳过状态 | 契约/人工 |
| BC-06 | 题目反馈 | 点“太难”无反应、下一题还保留选项 | CSS `display:flex!important` 覆盖 hidden；面试中状态机不完整 | 已修：录音模式移除反馈节点；复盘逐题反馈未做 | 待人工 |
| BC-07 | 连续提问 | 同一轮出现两个问题 | 跳过/空回答/旧字幕重复推进组合 | 一次回答只推进一题 | 待补状态机测试 |
| BC-08 | 最后一道 closing 题 | 跳过之后不结束 | `skip_answer` 误走 `_begin_closing` 返回空 | 已修：closing 跳过直接 finish | 待人工 |
| BC-09 | 部署后测试 | 实际在测旧 JS | 浏览器缓存旧 app.js | 页面版本/hash 可核对；静态资源 no-store | 待加版本校验 |
| BC-10 | 面试中打字反馈 | 识别挂掉、麦克风无响应 | 反馈暂停/恢复与 capture/ASR 生命周期冲突 | 面试中无反馈输入；复盘处理 | 待产品实现 |
| BC-11 | 实时字幕 | 边说边出字、质量差、语气词多 | 在线 ASR 质量不稳定 | 录音优先；实时字幕最多做展示预览 | 待确认 |
| BC-12 | 报告为空 | 整场无回答，报告空白 | 提交链路未成功，未标样本不足 | 明确“未回答/样本不足”，不空白 | 已有部分；补真实路径 |

## 回归顺序

1. 静态契约：`python tests/test_app_contract.py`
2. 快速门禁：`pwsh -File tools/check_quick.ps1`
3. 全量门禁：`pwsh -File tools/check_all.ps1`
4. 真实录音人工：按 BC-01/02/03/04/05/07/08 走一场，抓 `Recorded finish`、`Recorded ASR failed`、`/api/asr/deepseek`。

## 失败记录格式

```
BC-ID:
题目/轮次:
操作:
实际:
预期:
截图:
server.log 时间点:
pcm= / transport= / ASR HTTP:
```
