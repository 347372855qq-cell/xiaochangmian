# 小场面发布步骤

目标：GitHub Pages 放更新清单，GitHub Releases 放安装包；应用只读清单，不自动替换。

## 1. 首次准备

1. 创建公开仓库，例如 `YOUR_GITHUB_USERNAME/xiaochangmian`。
2. Settings → Pages → Deploy from a branch：
   - Branch: `main`
   - Folder: `/docs`
3. 确认清单地址可访问：

```text
https://YOUR_GITHUB_USERNAME.github.io/xiaochangmian/updates/latest.json
```

4. 修改 `web/app.js`：

```js
const APP_VERSION = "0.2.0";
const UPDATE_MANIFEST_URL = "https://YOUR_GITHUB_USERNAME.github.io/xiaochangmian/updates/latest.json";
```

## 2. 每次发版

1. 修改版本号并校验一致性：
   - 根目录 `VERSION`（后端与打包唯一版本源）
   - `web/app.js` 的 `APP_VERSION`
   - `packaging/xiaochangmian.iss` 的 `MyAppVersion`
   - 运行 `python tools/check_version_sync.py` 确认与 `docs/updates/latest.json` 一致
2. 构建安装包。
3. 计算 SHA256：

```powershell
Get-FileHash dist\XiaoChangMian-Setup-0.2.0.exe -Algorithm SHA256
```

4. 创建 GitHub Release：
   - Tag: `v0.2.0`
   - 上传安装包
5. 修改 `docs/updates/latest.json`：
   - version
   - download URL
   - notes
   - sha256
6. 提交并推送；GitHub Pages 更新后，应用会检测到新版。

## 3. 应用行为

- 每天最多检查一次；
- 无更新、无网络不打扰；
- 有新版显示非阻塞提示；
- 用户点击下载，进入 GitHub Release；
- 不静默替换，不自动重启。

## 4. 注意

- 安装程序必须保留 `%LOCALAPPDATA%\Youpu\data`；
- 公开版需要代码签名，否则 SmartScreen 会拦；
- `latest.json` 使用 `main` 分支；正式发布后可改为专门更新分支；
- 不要在这里放 GitHub token、API Key 或用户数据。
