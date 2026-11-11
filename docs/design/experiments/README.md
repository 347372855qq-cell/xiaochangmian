# 歸藏设计插件实验：复盘分享页

> 插件：`dsh-guizang-design` v0.1.4（DSH 插件管理器安装，已启用）
> 实验日期：2026-11-10

## 插件是什么

不是一套直接替换 App 皮肤的前端组件库，而是 5 个**内容生产 skill** + 一套共享设计系统：

- `guizang-page-skill`：Markdown → 单页精排 HTML（杂志风 / 瑞士风）
- `guizang-ppt-skill`：横向翻页网页 PPT
- `guizang-social-card-skill`：小红书 / 公众号封面卡片
- `humanizer-zh`：去 AI 味
- `guizang-voice`：个人语气档案

它对我们的项目最合适的落点不是“把通话页换成杂志风”，而是**把复盘导出/分享做成一张可阅读的单页**。

## 这次实验做了什么

拿项目现有复盘的内容结构（Q2/Q4/Q6 偏题、难度基线、逐题诊断、下一场只练一件事），用 `guizang-page-skill` 渲染成两个版本：

| 版本 | 风格 | 文件 |
|---|---|---|
| 杂志风 | 墨水经典：米白纸、衬线、居中报头 | [guizang-report.html](guizang-report.html) ｜ [截图](guizang-report.png) |
| 瑞士风 | 克莱因蓝：冷灰底、极细无衬线、大编号、卡片语言 | [guizang-report-swiss.html](guizang-report-swiss.html) ｜ [截图](guizang-report-swiss.png) |

页面内容来自 [guizang-report.md](guizang-report.md) + [annotations](guizang-report.annotations.json)，渲染命令：

```bash
node <插件目录>/skills/guizang-page-skill/scripts/render.mjs \
  guizang-report.md guizang-report.annotations.json guizang-report.html \
  --style magazine --theme ink-classic
```

## 观察

- **杂志风**更像一份“面试档案/教练批注”，适合给用户保存、打印、发给朋友或教练。
- **瑞士风**更像产品/研究报告，数字和大编号更锐利，但情感温度低。
- 我们的 App 内通话页仍然适合深色沉浸；复盘抽屉也适合紧凑阅读。**没有必要把整个 App 换成纸面风格。**
- 真正合适的落点是：**复盘导出/分享页**。App 内保持现在的抽屉，另开一个“导出分享页”生成这种单页。

## 许可提醒（重要）

`dsh-guizang-design` 是 **AGPL-3.0**，我们的项目是 MIT。

- 这次产物只放在 `docs/design/experiments/`，属于本地设计实验，不进入打包/发布流程。
- 如果要把这种版式做成产品功能，有两个选择：
  1. 接受 AGPL 义务（开源整个衍生作品）；
  2. 不复制插件代码/CSS，按它的设计原则用我们自己的 CSS 重画（推荐，保持 MIT）。
- 不要把插件生成的 HTML 当成“无版权模板”直接塞进应用。

## 动效版复盘分享页

杂志风已做成可交付的**动效分享页**（自有 MIT 实现，不复制插件的 AGPL 代码/CSS）：

- 打开 [share.html](../../../web/share.html) 直接看（file:// 也能打开，无 session 时显示示例数据）；
- App 内：面试结束 → 查看复盘 → 右上角「分享版」打开当前 session 的同款页面；
- 动效：报头一次性入场、section 滚动显现、分数 900ms 计数、维度条展开、逐题/事件错峰淡入；无循环、无视差、无滚动劫持；
- 完整时间表见 [share-motion.md](share-motion.md)，预览 [GIF](share-page-motion.gif)。

## 下一步可选

1. 把分享页接到「导出 PDF / 打印」按钮；
2. 把杂志风的排版原则用到复盘抽屉的“分享视图”；
3. 继续用插件做 README 配图/发布卡片/项目介绍页，但不进产品代码。
