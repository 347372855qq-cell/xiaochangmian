# Neon 第二轮任务书（2026-12-18）

工作区：`C:\Users\Admin\Documents\deepseek-harness\default-workspace\mirror-interview-neon`

分支：`neon/overall-review`（基于你第一轮 8 个提交继续）

前置：继续遵守 `NEON_BRIEF.md`、`docs/engineering/ai-collaboration.md`。不碰 main、用户数据、Key、封存数据、签名/发布；不弱化测试。

## 用户本轮决定

1. **事实一致性：删除。** 用户明确要求把「事实一致性」栏目去掉。
   - 你第一轮的 `b6c906f` 是“恢复事实区”，现在方向反转：请在该分支 **回退/删除** 事实一致性栏目，不要把它带回 main。
   - 要清理用户可见的全部入口：v2 复盘页、分享页、逐题事实 badge、报告文案/复制内容中相关文案（如果存在）；不要只删一个渲染调用。
   - 后端 `fact_consistency` 数据字段可以保留以兼容历史报告，但不得出现在用户可见 UI；如需一并删除，请说明兼容风险。
   - 同步更新测试：新契约是“不显示事实一致性/事实 badge”，不是“显示”；不要用删断言的方式糊弄，写清楚旧契约被用户决定替换。

2. **第一题“实时预览有字、最终提交为空”是 P0。**

   用户 2026-12-18 在 8766 预览实测：
   - 第一题完整回答，右侧能看到识别内容；
   - 转录完成后内容消失，又被要求重新开始回答；
   - 预览日志 `%TEMP%\xcm-neon-preview-data\logs\server.log`：
     - session 3（15:19:18）只有 TTS ready、82 秒后结束；**没有** `Recorded finish`、**没有** DeepSeek ASR 请求；
     - 报告 `per_question[0].answer=""`、`score=None`、`fallback=['Q1:short']`；
     - session 4（15:21:56）1.1 秒结束，同样空答案。
   - 这说明右侧内容很可能是 **online 预览字幕**，但 record 提交链没有执行；不是后端删除已保存答案。
   - 请查清：`S.listening` / `S.capture.active` / `S.manualStartNeeded` / `S.lineAudioUnavailable` / `finishRecordedAnswer` 的真实状态，为什么点击或 VAD 没有走到 `Recorded finish`；修成“预览有字时提交必有 WAV/ASR，或明确提示未提交且保留预览内容”。
   - 必须补能覆盖这条真实路径的回归或可复现脚本；现有假 ASR 测试全绿不能证明真机路径。
   - 若需要客户端日志，可增加不含逐字稿的状态日志（capture/listening/manual/playing）。

3. **整体交互与布局：给出你的修改意见并直接实现一部分。**

   用户明确想听 Neon 对整体交互和布局的判断，不想只看到后端修复。请：
   - 审查：首页信息层级与首屏、首次路径、通话页控制台/字幕/状态、错题复习、复盘/分享、设置、响应式/可访问性、动效与反馈；
   - 产出 `docs/reviews/NEON-UX-REVIEW-2026-12-18.md`：
     - 每条带截图/文件/现有行为证据；
     - P0/P1/P2；
     - “如果只能做 3 件，做哪 3 件”；
     - 明确哪些是“opinion/建议”，哪些已实现；
   - 在分支实现你认为安全、可验收的高价值交互/布局改进（不必等 Lead 二次分配）；
   - 不做全站重构、不改品牌名、不增加外部依赖；保持现有文案精简风格；
   - 不要只写“建议优化层级”，要给出具体改法、验收和截图/测试。

## 交付

- 事实一致性删除（含测试）；
- 第一题提交链路修复与可复现证据；
- `docs/reviews/NEON-UX-REVIEW-2026-12-18.md` + 实现 commit；
- 更新 `docs/reviews/NEON-HANDOFF-2026-12-18.md`（或新 handoff）：commit 清单、已实现/未实现、测试结果、风险、哪些 commit 不要合并；
- 不要合并 main、不要发布、不要碰真实用户数据。

完成并经 Lead 审核后，Lead 会重启 8766 预览或整合后让你手测。
