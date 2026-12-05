# 小场面匿名事件 Worker

不采集面试内容，只接收白名单行为事件。部署后把 Worker URL 填入
`web/app.js` 的 `TELEMETRY_ENDPOINT`。

## 1. 安装 Wrangler

```powershell
npm install -g wrangler
wrangler login
```

## 2. 创建 D1

```powershell
cd cloudflare/telemetry-worker
wrangler d1 create xiaochangmian-telemetry
```

把输出的 `database_id` 填入 `wrangler.toml`。

## 3. 建表

```powershell
wrangler d1 execute xiaochangmian-telemetry --remote --file=schema.sql
```

## 4. 部署 Worker

```powershell
wrangler deploy
```

部署后会得到类似：

```text
https://xiaochangmian-telemetry.YOUR_SUBDOMAIN.workers.dev
```

测试：

```powershell
curl -X POST https://.../v1/events `
  -H "Content-Type: application/json" `
  -d '{"install_id":"test","version":"0.1.0","os":"Windows","events":[{"name":"app_start","props":{},"at":1}]}'
```

## 5. 填入应用

修改 `web/app.js`：

```js
const TELEMETRY_ENDPOINT = "https://xiaochangmian-telemetry.YOUR_SUBDOMAIN.workers.dev/v1/events";
```

未替换前应用不会上报。

## 6. 查询

```powershell
wrangler d1 execute xiaochangmian-telemetry --remote --command "SELECT name, COUNT(*) FROM telemetry_events GROUP BY name"
```

## 隐私

- 不存 IP；
- 不存录音/逐字稿/回答内容/API Key；
- `install_id` 是随机 UUID，不是账号；
- 用户不同意时应用既不上报，也不写新事件。
