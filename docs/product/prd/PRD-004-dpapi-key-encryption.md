# PRD-004：用 Windows DPAPI 加密本机 API Key

状态：**Implemented，待用户手测（2026-11-14）**
日期：2026-11-14
关联：[PRD-003](PRD-003-api-key-guide.md)、[隐私页](PRD-001-privacy-page.md)

## 1. 一句话

把本机保存的 API Key 从明文改成 Windows DPAPI 加密，并安全迁移旧设置；不增加用户操作。

## 2. 现状

- Key 明文保存在 `data/settings.json` 的 `llm.api_key`；
- `settings.json.bak` 可能保留上一版明文；
- 当前隐私页只说“保存在本机设置文件”，没有声称加密；
- 用户已把 Key 填进产品，存储安全需要跟上。

## 3. 目标 / 非目标

### 目标

- 用当前 Windows 用户的 DPAPI 加密 Key；
- 旧明文设置自动迁移，Key 不丢；
- 备份文件不留明文；
- 解密失败时提示重填，不崩溃；
- 对外 API 仍不返回 Key；
- 更新隐私/教程文案，准确说明“DPAPI 加密、本机用户绑定”。

### 非目标

- 不做主密码/master password；
- 不做 TPM/硬件密钥；
- 不防同一 Windows 用户下的恶意程序（DPAPI 不提供这种保护）；
- 不做服务器/账号同步；
- 不改变 Key 的输入和测试流程。

## 4. 存储设计

### 4.1 新格式

```json
{
  "llm": {
    "provider": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "model": "deepseek-flash",
    "api_key_enc": {
      "v": 1,
      "method": "dpapi",
      "data": "base64..."
    }
  }
}
```

- 磁盘上不再有 `api_key` 明文字段；
- `load_settings()` 在内存中解密为 `api_key` 供请求使用；
- `public_settings()` 仍只返回 `has_key` / `key_hint`；
- 加密使用 `CryptProtectData`，解密使用 `CryptUnprotectData`；
- 用固定 entropy `youpu-settings-v1`，降低密文被误用；
- 通过 `ctypes` 调用 Windows API，不新增 pywin32 依赖。

### 4.2 迁移

启动/首次读取设置时：

1. 若存在明文 `api_key` 且没有 `api_key_enc`：加密并写回新格式；
2. 若存在 `api_key_enc`：解密到内存；
3. 迁移/保存时同步处理 `.bak`，不能留下明文备份；
4. 写入使用临时文件 + 替换，失败不破坏旧文件；
5. 加密失败：保留旧文件，返回可读错误，不删 Key。

### 4.3 解密失败

- 不同 Windows 用户/机器复制设置、密文损坏、DPAPI 不可用；
- 表现：`has_key=false`，设置页提示“无法解密，请重新填写 Key”；
- 不崩溃、不清空其他设置、不覆盖历史记录；
- 日志只记录“解密失败”原因，不记录密文/Key。

## 5. UI / 文案

- 设置页 Key 提示从“保存在本机设置文件”改为“使用 Windows DPAPI 加密保存在本机”；
- 解密失败时，在 Key 提示上方显示一行可读提示；
- 隐私页 Key 段更新：
  - 当前明文描述 → DPAPI 加密描述；
  - 明确“绑定当前 Windows 用户，换用户/机器无法解密”；
- 教程页信任说明同步为一句：
  - `Key 用 Windows DPAPI 加密，只存本机。`
- 不增加新的弹窗/步骤。

## 6. 验收标准

- 保存 Key 后，`settings.json` 与 `.bak` 中搜索不到完整 Key 明文；
- 新文件包含 `api_key_enc.v=1` / `method=dpapi`；
- 重启应用后 Key 仍可用，`has_key=true`；
- 旧明文 `settings.json` 自动迁移，Key 可用；
- `.bak` 不再保留明文；
- 把设置复制到另一个 Windows 用户/损坏密文：不崩溃，提示重填；
- 测试连接/面试请求正常工作；
- Key 不出现在 API 响应、日志、测试快照；
- 隐私页/教程文案准确，不出现“绝对安全/完全加密”等过度承诺；
- 现有 regression/E2E/ASR/UI 测试通过。

## 7. 测试计划

- DPAPI 单元：encrypt→decrypt roundtrip；错误 entropy/损坏数据失败；
- 迁移单元：明文 fixture → 新格式；Key 一致；明文消失；`.bak` 清理；
- 解密失败：复制密文到临时用户/篡改 → 不崩溃，has_key=false；
- API：`/api/settings` 不返回 Key；test/save 正常；
- 浏览器：设置页提示/无 Key 状态；
- 手动：保存 Key → 关闭 → 重启 → 开始面试。

## 8. 风险

| 风险 | 应对 |
|---|---|
| DPAPI 与当前 Windows 用户绑定，换用户/机器解不开 | UI 说明；失败提示重填 |
| 迁移写坏设置 | 临时文件替换；失败保留旧文件 |
| `.bak` 残留明文 | 迁移时同步加密/删除备份 |
| 用户以为“加密=绝对安全” | 文案明确本机用户绑定，不防同用户恶意程序 |
| 依赖 ctypes 出错 | 启动时检测；失败回退为不覆盖旧数据并提示 |

## 9. 开放问题

1. `.bak` 处理：推荐迁移时重写为加密备份；若失败则删除旧 `.bak`，避免明文残留。
2. 是否需要迁移完成提示？推荐不弹窗，只更新隐私页；设置页正常显示已保存。
3. DPAPI 实现方式：推荐 ctypes，不加 pywin32。
4. 是否现在就做？建议先确认 PRD，再安排一个完整实现时段。

## 10. 工作量

- DPAPI 封装 + 设置读写：1–2 小时；
- 迁移/备份/失败路径：1–2 小时；
- 文案/测试：1–2 小时；
- 合计约半天。

## 11. 批准记录

- [x] 用户确认范围（2026-11-14「开始做吧」）
- [x] .bak 加密/清理
- [x] 进入实现

## 12. 实现记录 / 验收证据

- 新增 `app/dpapi.py`：ctypes 调用 CryptProtectData/CryptUnprotectData，固定 entropy；
- `settings.json` 保存 `llm.api_key_enc`，磁盘不写 `api_key` 明文；
- 启动时迁移 legacy 明文，并同步清理 `settings.json.bak`；
- `save_settings()` 原子写入，备份前先加密；
- 解密失败：`has_key=false` + `key_decrypt_failed=true`，设置页提示“Key 无法解密，请重新填写”，不崩溃；
- 隐私页、品牌页、教程、设置微文案同步为 DPAPI 加密；
- 自动化：`test_settings_storage.py` **16/16**；品牌/UI **229/229**；regression **30/30**；E2E **35/35**；ASR UI **63/63**；后端/评分/历史全部通过；
- 真实数据副本迁移演练：Key 可读、主文件与 `.bak` 均无明文；
- 重启真实服务后：`has_key=true`、`key_decrypt_failed=false`，`settings.json`/`.bak` 只有 `api_key_enc`；实际 DeepSeek 测试连接成功并返回模型；
- 解密失败 UI 用隔离临时服务验证：提示“Key 无法解密，请重新填写”，无 JS 错误。
- 结论：范围内完成；用户按「本轮你应该测什么」手测后改 Done。
