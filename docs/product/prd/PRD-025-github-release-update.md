# PRD-025：GitHub 发布与更新检测

状态：**Draft（2026-12-06，待批准；不进入实现）**  
类型：P0 发布基础设施  
目标：不租服务器，用 GitHub Pages + Release 让用户安全收到更新。

## 1. 问题

产品目前只有本地安装包，没有公开版本清单和更新检测：

- 用户无法知道有新版本；
- 修好的问题无法低成本送达；
- 没有版本号/发布说明，无法定位用户在用哪一版；
- 没有升级/回滚验证，公开发布风险高。

## 2. 目标

- GitHub Pages 托管 `latest.json`；
- GitHub Release 托管安装包；
- 应用每天最多检查一次；
- 非阻塞提示，不静默替换；
- 下载后校验 SHA256，保留本地数据；
- 更新失败可手动回滚/重新下载。

## 3. 流程

```text
应用启动（每天最多一次）
→ GET github.io/.../updates/latest.json
→ 比较 version
→ 有新版显示横幅
→ 用户查看说明
→ 下载 Release 安装包
→ 校验 SHA256
→ 用户确认安装
→ 安装程序保留 data 目录
→ 重启后显示新版本
```

## 4. 数据与仓库

```text
docs/updates/latest.json
```

字段：

```json
{
  "version": "0.2.0",
  "min_version": "0.1.0",
  "published_at": "2026-12-10",
  "notes": "更新说明",
  "downloads": {"github": "https://github.com/.../XiaoChangMian-Setup-0.2.0.exe"},
  "sha256": "...",
  "mandatory": false
}
```

## 5. 验收

- 旧版本能检测到 `0.2.0`；
- 无更新时不打扰；
- 无网络/Pages 不可达时不影响面试；
- 下载包 SHA256 正确；
- 升级后历史记录/设置/Key 不丢失；
- 更新失败可回到旧版；
- 发布流程文档化，非开发者也能按步骤发版。

## 6. 依赖/不做

依赖：代码签名（公开版 P0，Beta 可先不签）。
不做：静默自动替换、后台强制升级、自建更新服务器。
