# 有谱 YOUPU 命名整理 / naming audit

日期：2026-11-12

这轮只改「用户会看到、会读代码、会影响数据」的命名；不为了整齐去改历史归档、测试 fixture 或已经发布过的 URL。

## 已改名（向前兼容）

| 位置 | 旧 | 新 | 兼容处理 |
|---|---|---|---|
| 本地数据库 | `data/mirror.db` | `data/youpu.db` | 首次启动把旧库完整 backup 到新库；旧文件保留，不删除 |
| 语音选择 | `localStorage.mi_voice` | `localStorage.youpu_voice` | 读取新键失败时回退旧键；写入新键 |
| 音效开关 | `localStorage.mi_sfx_enabled` | `localStorage.youpu_sfx_enabled` | 读取旧键并迁移到新键 |
| FastAPI 应用名 | `Mirror Interview` | `有谱 YOUPU` | 仅 OpenAPI/日志可见，无 API 变化 |
| 日志 logger | `mirror.*` | `youpu.*` | 日志文件名不变，旧日志仍可读 |
| 页面主描述 | `语音模拟面试与复盘` | `有谱·语音面试` | 同步 title / OG / h1 / README / 品牌规范 / 测试 |
| 结果免责声明 | `训练参考，不是能力判定` | `结果仅作参考` | 页面、分享、报告 fallback、品牌规范同步 |
| 窗口 favicon | `/favicon.ico` 缓存 | `/favicon-20261112.ico` | 旧路径保留；页面改用带版本的新路径，绕开 Edge 图标缓存 |
| 快捷方式图标 | 项目 `web/` 下的 ico | `%LOCALAPPDATA%\Youpu\app-icon.ico` | 安装脚本负责复制；旧快捷方式由脚本更新 |

## 有意保留的旧名字

| 名字 | 保留原因 |
|---|---|
| 仓库目录 `mirror-interview` | 桌面快捷方式、启动脚本、DSH 工作区和用户本地路径都已指向它；改目录名会破坏用户入口，收益低于风险。它不会出现在产品界面里。 |
| 环境变量前缀 `MIRROR_*` | 旧部署和 `tests/` 仍在使用；代码同时接受 `YOUPU_DATA_DIR`（优先）与 `MIRROR_DATA_DIR`（兼容）。等外部配置迁移后再移除。 |
| `data/mirror.db` 旧文件 | 用户历史数据备份；不自动删除。 |
| `docs/brand/options/`、`docs/archive/` 中的旧候选名 | 历史决策记录；重写会让「为什么改成有谱」失去证据。当前 canonical 文案在 `docs/brand/final/`。 |

## 数据迁移验证

- 迁移前 `data/mirror.db` 有 30 条 sessions。
- 重启后 `data/youpu.db` 有 30 条 sessions；旧库保留。
- `tests/regression.py` 使用临时 `MIRROR_DATA_DIR`，不会碰用户真实数据。
- 迁移失败不会崩溃启动；最坏情况保留旧库，新库为空，需要人工排查日志。

## 命名规则

1. 用户可见品牌：`有谱` / `YOUPU`，不出现 `面镜`、`MIRROR INTERVIEW`。
2. 资源文件名：favicon 用日期版本，避免 Chromium 缓存；Windows 快捷方式图标固定用 LocalAppData 副本。
3. 数据存储：新代码只用 `youpu.db`；旧文件只作备份。
4. 测试：静态断言和真实回归分开；UI 测试用 `MIRROR_ASR_TEST_READY=1` 模拟已加载模型，不把 464MB 模型复制进每个临时目录。
