# 回归测试矩阵（2026-12-02）

生产默认：录音优先。`?ui-test=1` / `?asr-test=1` 是测试旁路，**不代表生产路径**。

| 能力 | 自动化 | 覆盖生产路径？ | 备注 |
|---|---|---|---|
| 录音结束/提交函数 | `tests/test_app_contract.py` | 静态是 | 抓“函数缺失/按钮未绑定” |
| 录音 WAV → DeepSeek ASR | 无真实浏览器 E2E | 否 | **当前最大缺口** |
| 在线 ASR 恢复 | `test_ui_asr.py` | 否（asr-test） | 只保护旧链路 |
| 面试状态机/评分 | `test_interview_flow.py`、`test_scoring_v2.py` | 是（后端） | 无真实麦克风 |
| 页面/分享/品牌 | `test_ui_brand.py` | 是（静态/浏览器） | 不覆盖录音 |
| 历史/复盘 | `test_ui_history_report.py`、`test_history_backend.py` | 是 | |
| 设置/数据 | `test_settings_storage.py` | 是 | |
| 端到端 mock | `e2e.py` | 是（mock） | 不覆盖真实设备 |
| 重启恢复 | `regression.py` | 是 | |

## 已知缺口

1. 没有真实 MediaRecorder + 真实麦克风的自动化；
2. 没有“录音 → DeepSeek 转写 → sendUtterance → 下一题”的浏览器 E2E；
3. 现有 UI 测试走在线/测试链路，不能证明生产录音链路；
4. 浏览器缓存旧 JS 无法由后端测试发现，只能部署校验 + 关闭重开验证。

## 下一步补测优先级

1. 用 Playwright/Puppeteer 或 CDP fake media 跑生产录音路径；
2. 该测试要断言：录音动画出现、无实时字幕、点击后出现转写文字、回答只入一次、下一题出现；
3. 加入 `tools/check_all.ps1`，失败阻止构建。
