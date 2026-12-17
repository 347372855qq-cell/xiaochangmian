# 0.1.2 内测 Go/No-Go 决策单（2026-12-15）

## 事实

- 当前安装版 health=True；便携 ZIP SHA 与 latest.json 一致；
- 新会话：无。当前库只有 12/10 的 2 场自测；最新“停止采集后手动开始”修复未被真实验证；
- session 2：TTS 8/8 ready；报告 source=rules、58 分；
- 全量门禁：`test_ui_history_report.py` 的 `report/fact-section=0` 未绿；
- 安装器 SmartScreen 未验证；未签名；SignPath Foundation 未通过；
- 外部用户/访谈/反馈：0；
- PRD-031、PRD-032：Draft，未批准。

## 结论

**No-Go（暂不发 0.1.2 内测）**，直到至少满足：

1. 用户用最新安装版完成一场 2–3 题面试，第二题手动开始时麦克风停采；
2. PRD-031 批准并验收；
3. 明确接受或修掉 `source=rules` / `report/fact-section` 两个已知缺陷。

## 备选

- **A（推荐）**：用户完成一次复验 → 批准 PRD-031 → 修规则兜底/fact-section → 发 5–10 人便携版；
- **B（不推荐）**：直接把当前便携版当 alpha 发出，附带已知状态风险；会消耗首批用户信任；
- **C**：冻结内测，保留 0.1.2 候选与数据，不再迭代。

## 最需要用户决定

选 A/B/C，或授权我按 A 继续但由你承担未复验风险。
