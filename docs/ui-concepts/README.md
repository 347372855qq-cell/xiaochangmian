# 前端视觉方案（6 个方向 + 参考图板）

> **落地状态（2026-11-09，已按用户反馈调整）**：最终版本弱化了录音机拟物，优先中文可读性：设置页改为清晰的中文表单与说明，去掉左右声道/VU 表/输入通道等装饰；保留深色录音室氛围、通话页极简布局与 F 的纸面复盘批注。落地文件：`web/index.html` / `web/style.css` / `web/app.js`；截图见 [docs/shots](../shots/)。
>
> 目的：当前主视觉（深色 + 冷蓝 + 小字号）被用户和测试员认为「像开发者工具」。
> A–C 是较稳妥的「风格方向」；**D–F 是刻意做不一样的「概念方向」**，用具体物件/场域做视觉锚点，不是常规 SaaS 主题。
>
> 说明：参考截图来自对应开源仓库（Aural、TechSpar、Lujie、DeepInterview），仅用于设计研究，不复制其代码或素材。

## 文件

| 文件 | 内容 |
|---|---|
| [references.png](references.png) / [references.html](references.html) | 参考图板：4 个产品的 7 张界面 + 可借鉴/要避开的模式 |
| [concept-a.png](concept-a.png) / [concept-a.html](concept-a.html) | A · Aurora：深色沉浸，极光/玻璃（稳妥默认） |
| [concept-b.png](concept-b.png) / [concept-b.html](concept-b.html) | B · Studio Paper：暖白 + 衬线 + 细线（编辑/教练感） |
| [concept-c.png](concept-c.png) / [concept-c.html](concept-c.html) | C · Instrument：冷灰 + 等宽字 + 模块（仪表感） |
| [concept-d.png](concept-d.png) / [concept-d.html](concept-d.html) | **D · ON AIR：模拟录音设备**（旋钮/VU 表/磁带盘/ON AIR 灯） |
| [concept-e.png](concept-e.png) / [concept-e.html](concept-e.html) | **E · Case File：牛皮纸案卷**（打字机/CONFIDENTIAL 章/回形针/批注） |
| [concept-f.png](concept-f.png) / [concept-f.html](concept-f.html) | **F · Coach Notebook：教练批注手帐**（楷体手写/荧光笔/便利贴/红笔圈注） |
| `refs/` | 参考截图原件（来自对应仓库） |

重新渲染：`python tools/render_ui_pages.py`（headless Edge，无窗口、无声音）。

## A–C：稳妥方向（上一版）

| | A · Aurora | B · Studio Paper | C · Instrument |
|---|---|---|---|
| 气质 | 沉浸、安静、有氛围 | 正式、编辑感、像一份档案 | 冷峻、数据感、像专业设备 |
| 最适合 | 默认主题，通话页最有真实感 | 复盘页 + 教练/正式场景 | 高级设置/参数 + 数据型用户 |
| 风险 | 深色仍可能像工具 | 中文衬线容易显旧 | 太像开发者工具，对学生不亲和 |

## D–F：特色方向（这一版，刻意避开「AI 味」）

| | D · ON AIR | E · Case File | F · Coach Notebook |
|---|---|---|---|
| 视觉锚点 | 模拟录音棚：磁带盘、VU 表、旋钮、ON AIR 灯 | 牛皮纸案卷：打字机笔录、卷宗标签、印章、回形针 | 教练手帐：方格纸、楷体手写、荧光笔、便利贴、红笔圈注 |
| 特色元素 | ON AIR 灯、磁带标签式复盘、通道推子、LCD 时间码 | CONFIDENTIAL/DRAFT/REVIEWED 印章、案卷号、手写批注、剪报式留白 | 分数被红笔圈住、页边批注、可撕便签、示范开头抄在便签上 |
| 最适合 | 「声音训练」定位，通话页最有仪式感 | 复盘/正式交付，带一点戏剧性 | 陪伴式训练，降低压迫感，适合学生/转行者 |
| 风险 | 硬件拟物可能显得重；小屏适配成本高 | 案卷/审讯隐喻可能让用户紧张；信息层级要克制 | 手写体不适合大量正文；容易「太随意」 |
| 实现成本 | 高（大量 CSS/SVG 拟物，动效另算） | 中高（纸张/印章/字体组合） | 中（纸纹/手写字体/便签，字体需自带或系统楷体） |

## 推荐：不要整站照搬某一个

- **通话页**：借 D 的「ON AIR 灯 + 定时器 + 极简物理按键」，但不要真做整台录音机。
- **复盘页**：借 F 的「红笔圈分 + 页边批注 + 便签示范开头」，这是三个特色方向里最可用的；或 E 的印章式标签做「REVIEWED」状态。
- **设置页**：借 E 的「案卷式信息密度」或 D 的「旋钮/预设」——但都要保留 A 的清晰度。
- **不建议**：E 的审讯隐喻做默认；D 的整机拟物做整站；F 的手写体做正文。

一句话：**D 提供仪式感，E 提供叙事，F 提供温度；把它们的「元素」拆出来，而不是把皮肤整套换上。**

## 与第 1 轮测试结论的对应

- P0「入口不透明」→ D 的 ON AIR/READY 状态、E 的 OFFICER/DURATION/END CONDITION 字段、F 的「今天的计划」。
- P0「复盘不可执行」→ F 的红笔批注 + 便利贴示范开头（最直接）；E 的 NEXT STEPS + 附录原话。
- P0「压力参数不懂」→ D 的旋钮 + 数值（需要配一句人话解释）；F 的「只练一件事」。
- P0「演示素材误导」→ 所有概念都按真实信息结构画，不再用 `DEMO_REPORT` 冒充真实报告。

## 下一步

选 1 个「主方向」+ 1–2 个「特色元素」后，我再落成真实的 `web/style.css` + 页面改造；建议先做 **A/F 混合**（A 的清晰 + F 的复盘批注）或 **A/D 混合**（A 的底 + D 的通话仪式感），然后跑回归 + 第 2 轮桌面走查。

