# ToA 研究稿：小场面能不能变成 Agent 工具

状态：**Research（2026-11-27）；不进入产品开发**
结论先行：**值得研究，现在不建议做产品。**

## 1. 产品形态

现有产品是 Windows 本地语音应用，直接 ToA（Tool for Agents）有 3 种可能：

| 形态 | 说明 | 判断 |
|---|---|---|
| A 本地 MCP server（stdio） | 随 app 启动，Claude Desktop/Cursor 等 host 通过 MCP 配置发现；工具返回文本结果 | **最可行** |
| B 本机 HTTP tool API | 现有 FastAPI 加 OpenAPI/localhost token；云 Agent 触达不到 localhost | 可随 A 附带，不单独做 |
| C Agent 启动本地 UI | Agent 传岗位/JD/参数，调起本地语音 UI；语音仍由用户完成 | **适合作为 A 的交付入口** |
| D 托管/远程 MCP | 能触达云端 Agent，但要存逐字稿、账号、计费 | **不做**，与本地优先冲突 |

**推荐组合：A + C。** Agent 负责准备/复盘，语音面试仍然在本地 UI 完成。

## 2. 最小工具集（草案）

```text
prepare_practice(role, jd?, background?, focus?, count=6)
  -> {plan_id, questions:[{id,text}], est_minutes}

score_answer(question, answer, role?, jd_excerpt?)
  -> {total, dimensions:{content,structure}, evidence[], fixes[]}

review_session(answers:[{question,answer}], role?)
  -> {weak_points[], next_focus, sample_sufficient}

get_progress(limit=5)          // 每次显式同意
  -> {sessions[], trend, next_focus}

launch_voice_practice(plan_id?, role?, jd?, preset?)
  -> {launched, local_url}
```

原则：工具结果短、带 id、默认不回传完整逐字稿；读取历史要单独授权。

## 3. 能力边界

**适合工具化**：出题计划、单题文本评分、复盘、历史弱项、启动本地语音。

**不适合**：实时语音面试（多分钟双向流、麦克风权限、打断）、表达维度（依赖浏览器声学采样）、TTS/分享图/录音恢复（依赖本机浏览器路径）。

差异点必须是「本机历史 + 评分口径 + 语音入口」；纯文本评分 Agent 自己也能做，没有存在理由。

## 4. 用户与分发假设

用户是每周用 Agent 的 1–10 年产品/技术/运营求职者。这个交集**未验证**。

- 可能带来真实调用：MCP host 本地 server + 安装包/教程手动分发。
- 只是曝光：MCP 注册表、Agent 工具目录、插件市场；上架不等于调用。
- 当前外部用户、激活、留存、反馈均为 0；**没有市场规模或转化数据**。

发现路径：安装包 + 配置教程，不依赖“工具目录自然流量”。

## 5. 风险

- **数据**：本地 MCP 不等于不出设备；传给 Agent 的文本会进入模型厂商上下文，必须改隐私口径；
- **授权/身份**：本地以 OS 用户为界，host 内任意工具可调；托管需 OAuth/scope；
- **计费**：本地 BYO Key 无法按调用收费；托管容易被当免费 LLM 代理；
- **合规**：可能涉及未满 18 岁用户；不得把评分用于录用决策；
- **伪造**：Agent 可伪造“练过”，只能给本地审计 id，不做证书/背调。

## 6. 两周研究计划（不写 ToA 代码）

**W1**
1. 访谈 5–8 个每周用 Agent 的求职者，只问行为：是否在 Agent 里备面、是否愿意装本地 app、是否愿意交 JD/回答；
2. 逐项核实分发 surface：是否允许本地 server、是否要托管/审核、能否触达目标用户；
3. Wizard-of-Oz：现有产品 + 人工，跑「Agent 文本轮 → 本地语音一场 → 复盘贴回」，拿真实调用。

**W2**
4. 写 1 页 ToA PRD（形态/数据流/授权/计费假设/度量）；
5. 用 tool 描述二访 3 人，看是否愿意接入；
6. 隐私/合规评审，对照现有 D-001。

## 7. Go / No-go

**Go（全满足）**
- ≥3/8 受访者每周用 Agent 备面且真跑一次；
- 手工验证 ≥3 人完成 ≥2 场，≥1 人主动要再来；
- ≥1 条可复制分发路径能拿到 ≥20 个可联系用户；
- 数据流一句话说清，且不破坏“本地优先”承诺。

**No-go**
- 用户说直接打开 app 更好；
- 文本轮无增量；
- 唯一可行形态是托管；
- 2 周拿不到真实调用。

**建议做**：访谈、手工验证、1 页 PRD。  
**不做**：ToA 代码、托管/远程 MCP、目录上架、计费、语音工具化、招聘评分/证书。
