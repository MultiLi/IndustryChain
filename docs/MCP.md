# Studio MCP 交界面

MCP 是工作台**服务端**的工具交界面：agent 直接调用，前端页面绑定 Studio MCP 凭证后也调用同一端点，
写操作不再另开无认证 REST 接口。二者共用同一个 `ic.serve` 进程、同一个监听端口、同一套
`ic/studio.py` 应用层、写锁与 `ic/content.py` 写回语义。不另起进程/端口，也不是进程内调用。
接口实现在 `ic/mcp.py`，挂在服务端 `POST /mcp`；状态与契约版本见 `GET /health`。

## 启动与凭证

MCP 与前端共用服务（prod 默认 `127.0.0.1:8787`；test 沙盒用当前 feature 分配端口）：

```bash
make preview ENV=prod        # 或 make preview ENV=test
```

**未配置凭证时服务照常提供前端，只有 `/mcp` 返回 503。** 启用 MCP 二选一：

### 方式一：环境变量（随服务进程启动）

```bash
export IC_MCP_TOKEN='<至少16字符的随机令牌>'
export IC_MCP_SEATS=technical,research,macro   # 可写席位；省略/空 = 只读凭证
export IC_MCP_PRINCIPAL='local-editor'         # 已认证主体，缺省 mcp-editor
make preview ENV=test
```

生成令牌：`python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`。
`IC_MCP_TOKEN_FILE` 也可指向一个只含令牌的文件；`IC_MCP_TOKEN` 优先。

### 方式二：数据根凭证文件（适合常驻服务/launchd）

不设置 token 环境变量时，服务端读取当前数据根/环境的 `<IC_DATA_ROOT>/<env>/mcp/auth.json`；
prod 的 launchd 服务无需改 plist 即可自动加载。单凭证沿用旧格式：

```json
{
  "token": "<至少16字符的随机令牌>",
  "principal": "local-editor",
  "seats": ["technical", "research", "macro"]
}
```

多个 actor 各自持有独立凭证（推荐：生产者与独立复核人分开，每个 `principal` 对应
`work/actors.json` 中已指派的 actor）：

```json
{
  "credentials": [
    {"token": "<不小于16字符的随机令牌 A>", "principal": "local-editor", "seats": ["technical", "research"]},
    {"token": "<不小于16字符的随机令牌 B>", "principal": "macro-1", "seats": ["macro"]}
  ]
}
```

每个凭证独立绑定 `principal` 与可写席位上限；服务端按请求的 Bearer token 选择对应
`Actor`，再走 actor 指派与席位矩阵校验。`credentials` 非空、token 不重复、principal
不重复；未知字段、混合单/多凭证字段或非法席位均 fail-closed。

用仓内小工具管理（自动 `chmod 600`，文件在仓外；`--seats none`/留空 = 只读）：

```bash
python3 -m tools.mcp_auth init --seats technical,research,macro --principal local-editor
python3 -m tools.mcp_auth add --principal macro-1 --seats macro   # 新增独立复核 actor 凭证，保留既有凭证
python3 -m tools.mcp_auth list                                    # 只看主体与席位，不打印 token
python3 -m tools.mcp_auth show [--principal macro-1] [--token]    # 查看元信息；--token 才显示令牌
python3 -m tools.mcp_auth rotate --principal macro-1              # 只轮换该主体 token
python3 -m tools.mcp_auth remove --principal macro-1              # 撤销该主体凭证
python3 -m tools.mcp_auth init --rotate                           # 单凭证旧格式轮换
```

初始化、新增与轮换时 token 会在终端显示一次；`/health` 与应用日志都不返回 token。
凭证文件或环境变量存在但非法（太短、未知席位、坏 JSON、重复 token/principal）会让服务
启动失败（fail-closed），不会静默放宽。

**凭证只确定 principal 与席位上限；principal 还必须作为 actor 指派到当前领域。** 运行期 actor 控制面在
当前环境 `<数据根>/<env>/work/actors.json`（`ic/actors.py`），由架构/运维显式管理：

```bash
python3 -m ic.desk actors set local-editor --expert research --json
python3 -m ic.desk actors set tech-1 --expert technical --specialty equipment --specialty foundry --json
python3 -m ic.desk actors list --json
```

MCP 凭证的 `principal` 就是 `actor_id`（调用工具不另传 actor；请求体里的 `actor` 字段不存在）。
写操作有效权限 = 凭证被授予 seat ∩ actor 的 `(expert_type, domain, specialties[], active)` 指派 ∩
专家 profile × 领域职责矩阵。未登记/停用 actor、专长不符或多专长未在本次工具参数 `specialty` 指定，
返回 `CONTENT_REJECTED`。每次成功写回落 `actor_actions`（含 profile 版本）。
复核人不得为目标任一结论作者：同一凭证 principal 自核自验会被拒，必须由另一个已认证 actor 凭证提交。
只为独立复核而新增凭证时，用 `tools.mcp_auth add --principal <复核 actor> --seats <seat>` 单独发 token，
不要复用生产者的 token，也不要靠改 `reviewer` 显示名规避；`reviewer`/显示标识与凭证 `actor_id` 都会校验。
CI/test 沙盒的合成 actor 由 `tools/seed_env.py` 写入；prod 需管理员显式登记，首次可用
`python3 -m ic.desk actors bootstrap --from-ledger --json`（只迁移可确定项，歧义列 skipped）。

> **prod 写判断的守卫没有变**：prod 服务仍默认 `IC_ALLOW_PROD_WRITE=0`，策展区只读；
> 要通过 MCP 在 prod 写回，必须按既有规则显式允许写（且先 `make backup ENV=prod`）。
> MCP 的 Bearer 凭证和席位授权是在此之上的外部服务层授权，不是替代。

## 客户端

MCP 端点：`http://127.0.0.1:8787/mcp`（test 沙盒换对应端口；`/health` 返回同端口信息）。
客户端需支持 **Streamable HTTP** 并能配置请求头 `Authorization: Bearer <token>`。
通用配置形态（具体字段名依客户端而定）：

```json
{
  "mcpServers": {
    "industrychain-studio": {
      "type": "http",
      "url": "http://127.0.0.1:8787/mcp",
      "headers": {"Authorization": "Bearer <token>"}
    }
  }
}
```

agent 通过 MCP 工具工作；人在同一服务的前端阅读，点击页面右上角「绑定凭证」粘贴管理员/运维
发放的 Studio MCP token 后，也经 `/mcp` 调用同一批 `studio_*` 工具（token 只存浏览器
sessionStorage，关闭标签页失效）。未绑定、token 无效或 MCP 未启用时前端只读；读页面与静态快照
仍无需凭证。内容贡献者的 skill 只是对 `studio_*` 工具的编排封装，不修改服务端规则，也不另开写库通道。

## 传输与协议

- `POST /mcp`：MCP Streamable HTTP，JSON-RPC 2.0；单条或批量 JSON 消息。单条请求返回
  `application/json` 响应；通知（无 `id` 或 `notifications/*`）返回 `202 Accepted` 空响应。
  不提供 server-initiated SSE；`GET /mcp` 返回 `405`（`Allow: POST`）。
- 握手：`initialize` → `notifications/initialized`；支持协议版本 `2025-06-18`、`2025-03-26`，
  未知的请求版本按最新支持版本回应；后续请求带 `MCP-Protocol-Version` 时校验，不支持返回 400。
  服务端无状态，不分配 session id：每个请求独立 Bearer 认证。
- `ping`、`tools/list`、`tools/call`、`resources/list`、`resources/templates/list`、
  `resources/read` 可用。`tools/list` 是唯一工具清单，契约版本与 `/health` 的
  `contract_version` 对应（当前 `1.0`）。
- 传输错误：未认证/错误 token → `401`（带 `WWW-Authenticate`）；`Origin` 不在允许列表 → `403`
  （无 `Origin` 的非浏览器客户端可通过；可用 `IC_MCP_ALLOWED_ORIGINS` 逗号列表覆盖，`*` 不推荐）；
  非 `application/json` → `415`；请求体超过 `IC_MCP_MAX_BODY_BYTES`（默认 8 MiB）→ `413`；
  缺少 `Content-Length`（含 chunked 请求体）→ `411`；坏 JSON → `400`，JSON-RPC `-32700`。
- JSON-RPC 协议错误用 `error`：未知方法 `-32601`；未知工具/未知参数/参数类型错误 `-32602`
  （`data.code=INVALID_ARGUMENTS` 或 `UNKNOWN_TOOL`）；未知资源 `-32002`。
- `GET /health` 无需认证，只返回服务版本、契约版本、环境/领域、MCP 启用状态与协议版本，
  不含 token。

## 工具返回契约

工具调用结果遵循 MCP `CallToolResult`：

```json
{"content":[{"type":"text","text":"<与 structuredContent 相同的 JSON>"}],
 "structuredContent":{"ok":true,"tool":"studio_verify","data":{"message":"...","published":true}},
 "isError":false}
```

- 成功信封：`{"ok":true,"tool":"<name>","data":{...}}`。
- 业务拒绝（内容规则、席位归属、raw 门禁、找不到对象、发布失败等）：`isError=true`，
  `structuredContent` 为 `{"ok":false,"tool":"<name>","error":{"code":"...","message":"..."}}`。
- 失败码：`FORBIDDEN_SEAT`（凭证未被授予该 seat，或只读凭证调用写工具）、
  `INVALID_SEAT`、`CONTENT_REJECTED`（判断/内容规则拒绝）、`SEAT_DENIED`（域模型席位归属拒绝）、
  `RAW_REJECTED`（raw 缺失/篡改/不可抽取/摘录对不上）、`NOT_FOUND`、`PUBLISH_FAILED`、
  `ENV_READONLY`（prod 策展区只读守卫拒绝写入）、`INTERNAL_ERROR`。
- **写回与发布分离**：写工具成功时若 `published=true` 表示派生与页面导出已重建；若
  `published=false` 且带 `publish_error`，判断已落库，不要重跑写操作造成重复追加/拒绝，
  改用 `studio_publish` 重试。默认自动发布；传 `"publish":false` 可批量后统一调用 `studio_publish`。
- 批量工具 `studio_verify_batch` / `studio_append_batch`：逐条独立成败、单条失败不整批回滚、
  整批最多发布一次；`data` 含 `submitted`、`succeeded`、`failed`、`all_succeeded`、`results`
  （失败项带 `error`/`code`）与 `published`/`publish_error`。
- 所有工具参数 schema 在 `tools/list` 中，未知参数按 `-32602` 拒绝；工具层不暴露 SQL、
  任意文件读写、构建或执行命令的入口（`studio_capture` 可按服务主机本地路径捕获原件，是有意保留的原料入口）。

## 工具清单

**读工具（有效凭证即可；读者也能用）**

| 工具 | 说明 |
|---|---|
| `studio_status` | 统一判断投影：核验进度、复核覆盖/欠账、原文证据链覆盖、候选判决、空列缺口 |
| `studio_goals` | 按席位/专长切片给目标、实时缺口与建议工具（`seat` 可 `all`，可选 `specialty`；返回当前 principal 的 actor 指派与凭证 `allowed_seats`，只读凭证为空数组） |
| `studio_board` | 协作质量看板：actor 指派 + 按 `(domain, expert_type, specialty)` 切片的 goals 与质量指标；可选 `seat`/`specialty` 过滤 |
| `studio_next` | 按核验预算排序的待办（`limit`、可选 `seat`） |
| `studio_reviewable` | 盲态复核任务；只给对象、承重原因、已有/缺失 scope，不泄漏原 verdict/note/摘录 |
| `studio_show` | 单条记录上下文；盲态复核提交前不得用它查看原判断 |
| `studio_state` | 按目标+变量+口径（basis）分组读回状态观测 |
| `studio_guide` | field_notes 或 `表.列` 的类型/枚举/依据要求/口径说明 |
| `studio_records` | 只读分页查询任意工作台表，支持行内子串查询（读者浏览内容） |
| `studio_raw_list` | raw 凭证元信息（不含本地路径、不读全文） |
| `studio_raw_text` | 按 `raw_id` 分页读取哈希校验后的可比对文本 |
| `studio_docs` | 人读文档库：留空列出 `docs/*.md` 元信息（含 `body_length`），传 `doc_id` 返回该篇完整正文；与前端深度文章共用 `ic.doclib` 同一解析/排序 |

**写工具（凭证需被授予对应 `seat`）**

| 工具 | 说明 |
|---|---|
| `studio_capture` | URL 或本地文件捕获为不可变 raw 原件；返回 `raw_id`；技术/行研可用 |
| `studio_verify` | 提交核验（promote/reject/hold）；promote/revise 必须带 raw 与逐字摘录 |
| `studio_verify_batch` | 批量核验，逐条独立，整批发布一次 |
| `studio_review` | 追加 scope 复核意见（append-only，不覆盖原结论） |
| `studio_set` | 补本席位空列；已有值不可覆盖，成对依据同次给齐 |
| `studio_append` / `studio_append_batch` | 追加增量表行（status_log/state_vars/predictions/assumptions/buffers） |
| `studio_add` | 新增结构数据行（能力侧/公司关系等按席位与结构校验） |
| `studio_amend` | 修订已有值，必须给 reason，旧值/理由/修改人进 amendments |
| `studio_decide` | 候选能力判决（accept 须 capability_id，merge 须 merge_into，split 须 note） |
| `studio_publish` | 显式重建 PUBLISH_CHAIN 派生与页面导出；不写判断资产；需至少一个内容席位 |

写工具的 `seat` 与开发席位矩阵校验字段/层/scope 不变；`technical` actor 指派多个专长时必须传
`specialty`（或批量每项带 `specialty`），`scope=technical` 仍必须显式给出领域专长。所有写工具
默认自动发布；`--specialty` 对应 JSON 字段 `specialty`，未知专长按参数错误/`INVALID_ARGUMENTS` 拒绝。

**资源（`resources/list`，JSON）**：`studio://status`、`studio://schema/manifest`、
`studio://schema/enums`、`studio://guide/field-notes`。枚举、表结构与可写字段一律以当前领域包
（`IC_DOMAIN`）与 `studio://schema/manifest` 为准，不要硬编码 AI 算力枚举。

## 路由、权限与安全

- 服务只绑定 `127.0.0.1`（见 `ic/serve.py`）；若要跨机访问，请放在 TLS/反向代理后并自行做网络访问控制。
  服务端不做 TLS 终止、多租户或限流，`/health` 无认证但不含机密。
- 每个 Bearer token 绑定一个 `principal` 与写席位上限（`IC_MCP_SEATS` 或 `auth.json` 中对应凭证的 `seats`）。
  读工具不因席位受限；写工具的 `seat` 只能在该集合内选，之后再由全局 `experts/` 与领域
  `responsibilities.json` 编译的生效权限矩阵校验字段/行/scope/层（`technical` 复核用 `specialty`）。
  同时还要通过运行期 actor 指派（`ic/actors.py`）并落库 `actor_actions`；凭证 principal 未登记则不获得写权限。
  `auth.json` 的 `credentials` 数组支持多个 actor 各自持有独立 token；为了最小权限，
  生产者与独立复核人应使用不同 actor 的凭证，宏观复核凭证通常只需 `macro` 席位（或只读）。
- 写操作在服务端进程内由一把可重入锁串行化（写库 + 自动发布）；不提供跨进程写锁。
  不要在服务运行时用旧 CLI/`ic.desk` 并发写同一数据根。前端与 agent 的写操作走同一 `/mcp`：
  页面右上角「绑定凭证」绑定写入凭证（MCP token）后以 Bearer 调用，与 agent 共用写锁、错误码与
  `published`/`publish_error` 语义；旧的 `/api/verify`、`/api/review` 无认证写接口已移除
  （POST 返回 404）。未绑定 token、凭证无效或 MCP 未启用时前端只读：`GET /api/ping` 返回
  `{mode:"local", mcp:<是否启用MCP>, write_requires_token:true}` 供页面探测，`GET /health` 的
  `mcp.enabled` 仍是公开契约。
- `python3 -m ic.desk` 本地 CLI 仍保留为运维/兼容入口，`--actor`/`IC_ACTOR` 是显式自报标识，
  不是身份认证或安全边界；它仍必须在同一环境 `work/actors.json` 有 active 指派，写回同样落
  `actor_actions` 并强制复核人 ≠ 作者。前端写操作不再由表单自报 `actor`/`reviewer`：服务端以
  Bearer 绑定的 principal 作为 `actor_id`（`reviewer` 留空时同样用 principal），并校验凭证席位
  授权与运行期 actor 指派。
- **人和 agent 平权，但界面不做同形呈现**：MCP 是 agent 的密集结构化交界面；面向人的页面按任务、
  方向、指标与日期组织，先概要后明细，原始字段与工具协议默认折叠（见 [WEB.md](WEB.md)）。
  `工作台 → 高级调用` 仍保留全部 `studio_*` 的原始调用能力，但默认收起，日常写入应走任务化表单。
- 外部调用者不要把 MCP 当通用执行器；`tools/list` 中没有 SQL、任意 shell、构建/部署工具，
  内容 skill 只能编排 `studio_*` 工具。
