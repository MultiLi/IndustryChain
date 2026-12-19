---
name: industrychain-content
description: IndustryChain Studio 的内容工作总入口与席位/动作路由。所有内容动作通过工作台服务端的 MCP 工具（studio_*）完成；前端与 MCP 是同一 studio 的两个交界面，不通过 CLI、构建或直接改库。当用户要求核验依赖、补 verifiability / strength / share、新增结构数据、写预测、判决候选能力、复核已有结论或判断现在该做什么时使用：先判定是一体化架构角色还是内容三席位（technical / research / macro），再判定内容生产还是带 scope 的盲态复核，加载对应 skill。
description_en: Entry point and task router for IndustryChain Studio content work. All content operations go through the studio MCP tools (studio_*); frontend and MCP are the two interfaces of the same studio, never CLI or direct DB edits.
agent_created: true
---

# IndustryChain Studio 内容工作：席位与动作路由

本 skill 只做三件事：确认纵轴、确认内容席位、确认动作类型。**分工原则真源是 `docs/COLLAB.md`，
机器可执行权限由全局专家注册表 `experts/` 与当前领域职责 `domains/<domain>/responsibilities.json`
编译（见 `docs/EXPERTS.md`）；本文件不另造权限口径。**

## 交界面：前端 + MCP

- **人**：用 Studio 前端浏览知识、查看证据与结果；读页面与静态快照无需凭证，纯只读发布版只能读。
  贡献者点击页面右上角「绑定凭证」，粘贴管理员/运维发放的 Studio MCP token（只存浏览器
  sessionStorage，关闭标签页失效）；绑定后页面用该 Bearer 调同一 `/mcp` 的 `studio_*` 工具，与
  agent 共用写锁、错误码和 `published`/`publish_error` 语义，并显示当前 principal（即运行期
  `actor_id`）、凭证 `allowed_seats`、运行期 actor 指派与可写席位。`actor`/`reviewer` 不再由表单
  自报（服务端默认用已认证 principal）。未绑定、token 无效或 MCP 未启用时保持只读。
  当前页面可直接完成 `studio_capture`（原始凭证页/核验详情）、`studio_verify`（promote/reject/hold，
  以及修订已有 promote 结论的 `revise`，须附新 raw 与逐字摘录）、`studio_review`（复核页）、
  `studio_decide`（候选能力页，技术专家）、`studio_set`/`studio_append`/`studio_add`/`studio_amend`
  （核验 → 填写与修订，任务化表单，字段仍来自服务端 manifest/framework 真源）与 `studio_publish`（顶栏「重建发布」）；
  其余工具可经「工作台 → 高级调用」使用（默认折叠；绑定凭证后读取服务端 `tools/list`，按 schema 模板调用
  全部 `studio_*`，含 `set`/`append`/`append_batch`/`add`/`amend`/`verify_batch` 与只读诊断），
  与 agent 走同一 `/mcp`、同一 principal 与权限语义；常用动作优先使用专用表单。
- **agent / skill**：用 Studio MCP 服务端的工具。MCP 是工作台服务端的可编程交界面
  （`POST /mcp`，Streamable HTTP / JSON-RPC 2.0，Bearer 凭证），与前端共用同一个服务端和同一套
  应用层规则（前端绑定凭证后也调同一端点）；不是命令行，也不是函数导入。
- 宿主若已挂载该 MCP，直接按 `tools/list` 使用 `studio_*` 工具：先调用 `studio_goals`
  看本席位/专长切片目标与缺口（按专长切片用 `studio_goals {"specialty":"..."}`，看全局看板用
  `studio_board`），再决定动作。工具返回统一结构化信封
  `{ok, tool, data}` / `{ok:false, tool, error:{code, message}}`；不要解析给人看的文本。
- **内容贡献者同时是读者**：任意有效凭证都可以调用只读工具（`studio_status`、`studio_records`、
  `studio_show`、`studio_state`、`studio_guide`、`studio_raw_list`、`studio_raw_text`、`studio_docs` 等）
  查看知识；写动作另按凭证授予的席位与域模型归属校验。
- **运行期 actor 指派**：MCP 凭证的 `principal` 就是 `actor_id`；它必须在当前环境数据根的
  `work/actors.json` 中有 active 的 `(expert_type, domain, specialties[], active)` 指派。
  有效写权限 = 凭证席位 ∩ actor 指派 ∩ 专家 profile × 领域职责；actor 分派由架构/运维管理员维护，
  内容席位不改控制面、不借用或伪造其他 actor 的凭证。多专长 actor 每次写工具用 `specialty`
  指定本次专长；复核人不得是原结论作者（须换独立 actor 凭证）。
- **方法阅读顺序**：先读全局 `experts/<席位>/playbook.md`（通用方法底线），再读当前领域
  `domains/<domain>/playbooks/<席位>.md`（若存在；领域战术）与 `domains/<domain>/sources.toml`
  中适用来源；`studio://schema/manifest` 的 `playbooks` 给出当前领域路径与适用来源。

## 第一步：先判定你属于哪条纵轴

| 你要做什么 | 归属 | 入口 |
|---|---|---|
| 改代码、`experts/` 专家注册表、`domains/` 领域包、枚举、口径、能力实现、写守卫、测试、前端 | **产品／架构／研发一体化架构角色** | 仓内开发流程（`docs/WORKFLOW.md` + git + CI）；**不写判断列** |
| 核验、补列、追加观测／预测、新增结构数据、判决候选、复核 | 内容侧 | MCP `studio_*` 工具（人用前端任务化页面，绑定凭证后经同一 `/mcp`；页面已提供 capture/verify/review/decide 与「填写与修订」，低频工具在「工作台 → 高级调用」），继续下面两步 |

## 第二步：确认内容席位（`technical` / `research` / `macro`）

| 你的任务 | 席位 | 加载 |
|---|---|---|
| 能力依赖、能力元数据／`spec`、能力边、`alt_capabilities`／`lead_time_months`、候选能力判决、`buffers`；公司关系边上的 `subst_level`／`alt_suppliers`；技术侧状态观测与预测；`capability` 层核验；`technical` 复核 | **技术专家 `technical`** | `industrychain-content-production`；复核加载 `industrychain-content-review` |
| 公司节点、公司关系、影子边、状态日志；能力持有全部字段（`role`／`share`／`share_basis`／核验）；全层 `verifiability`；价格／资本开支等行研观测与 `holder`／`company` 预测；`holder`／`company` 层核验；`evidence` 一手核对 | **行研专家 `research`** | `industrychain-content-production`；复核加载 `industrychain-content-review` |
| `structural` 结构复核、口径建议 | **宏观研究者 `macro`** | `industrychain-content-review`；不写判断字段 |

- `state_vars.var=inventory` 与 `tier=state` 的预测／假设：技术、行研两席共写。
- `source_expect`、`note` 是技术／行研可补的公共注释（宏观不写数据字段）；`evidence` 等级与
  `verify_by` 随核验席（`capability` 技术，`holder`／`company` 行研；登记类随登记席）。
- **一手核对不是独立席位**：由能读原文的技术或行研专家兼任 `studio_review --scope evidence`；
  原字段主负责落库，复核本身只追加 `reviews`。
- **复核不是独立角色**：同领域专家换盲态上下文重新取证。技术可做 `evidence`／`technical`；
  行研可做 `evidence`；**宏观只做 `structural` 与口径建议，不得做 `evidence`／`technical`，也不写判断字段**。
- 写工具必须传 `seat`（`technical|research|macro`）。MCP 凭证只允许它被授予的席位集合：
  凭证未授予该席位会被服务端拒绝；席位归属再由生效矩阵（`experts/` × `responsibilities.json`）校验。两者不是一回事。

## 第三步：确认动作类型

1. **内容生产**（核验、填列、追加、新增、改错、候选判决）→ 加载 `industrychain-content-production`。
2. **复核**（“复核／质疑／第二意见／抽查一条已有结论”）→ 加载 `industrychain-content-review`。
   先按 scope 选资格：`evidence` 技术／行研；`technical` 仅技术且需 `specialty`；`structural` 仅宏观。
   **提交前先盲态独立取证，不看原 verdict／note／摘录；不要调用 `studio_show` 或按目标 row 查
   `studio_records`／原摘录来偷看原判断。** 前端「复核覆盖」页按席位只加载 `reviewable.json`
   盲态任务（与 `studio_reviewable` 同源，不含原 verdict／note／摘录／复核理由，也不加载原判断
   targets 或复核理由台账），提交仍走同一 `studio_review`。
3. **只是想知道现在该做什么** → 先调用 `studio_goals {seat}` 或
   `studio_goals {"seat":"technical","specialty":"<专长>"}`、`studio_board {}`，再看对应 skill。

## 第一组工具

| 工具 | 用途 |
|---|---|
| `studio_goals` | 席位/专长切片 → 目标、实时缺口、完成判据与建议工具；返回当前 principal 的 actor 指派与凭证 `allowed_seats`（只读凭证为空） |
| `studio_board` | 按 `(domain, expert_type, specialty)` 的协作看板：actor 指派、目标与质量 |
| `studio_status` | 统一投影：核验进度、复核覆盖/欠账、候选、空列缺口 |
| `studio_next` | 按核验预算排序的待办（可按席位过滤） |
| `studio_show` | 单条记录上下文与应查出处；**盲态复核提交前不得使用** |
| `studio_reviewable` | 盲态复核任务（只返回对象、承重原因、已有/缺失 scope） |
| `studio_state` | 按目标 + 变量 + 口径分组读回状态观测 |
| `studio_guide` | 查 field_notes 或 `表.列` 的类型/枚举/依据要求/口径说明 |
| `studio_records` | 只读分页查询工作台表（读者浏览内容也可用）；盲态复核勿查原判断行 |
| `studio_raw_list` / `studio_raw_text` | 列出 raw 凭证元信息 / 分页读取已校验哈希的可比对文本 |
| `studio_docs` | 列出/读取人读深度文章（`docs/*.md` 元信息与正文；与前端深度文章同源） |
| `studio_capture` | 把 URL 或本地文件捕获为 raw 原件（技术/行研） |
| `studio_verify` / `studio_verify_batch` | 提交核验结论（promote/reject/hold；promote 必须带 raw 与逐字摘录） |
| `studio_review` | 追加 scope 复核意见（append-only，不覆盖原结论） |
| `studio_set` / `studio_append` / `studio_append_batch` / `studio_add` / `studio_amend` / `studio_decide` | 内容写入动作（归属校验与写回门禁在服务端） |
| `studio_publish` | 显式重建派生产物；写工具默认已自动发布 |

读资源：`studio://status`、`studio://schema/manifest`、`studio://schema/enums`、
`studio://guide/field-notes` 可用于读取最新口径与枚举。

知识层只用业务名与机器键：**能力依赖 `capability` / 能力持有 `holder` / 公司关系 `company` / 状态观测 `state`**。
`verify` 与 `review` 的 `tier` 取 `capability|holder|company`；预测用 `tier_basis`，假设用 `tier`。
枚举随领域包（`IC_DOMAIN`）变化，**不要假设永远是 AI 算力那套枚举**；用 `studio_guide` 或
`studio://schema/enums` 读当前真源。

## 内容席位共同禁令

- ✗ 改 `ic/` `tools/` `tests/` `web/` `experts/` `domains/` `capabilities.toml` 或口径、枚举、优先级公式、派生规则
- ✗ 绕过 MCP 直接编辑 `data/store.sqlite` 或手改 `raw/` 里的原件／`meta.json`
- ✗ 在本地 shell 里跑 `make ci` / `make data` / `make build` / `python3 -m ic run` 或旧 CLI 写命令；
  内容侧只经 Studio MCP 工具或前端写入（前端绑定凭证后走同一 `/mcp`）
- ✗ 改不属于自己席位的字段／表，或做没有资格的 scope 复核
- ✗ 用 `studio_verify` 覆盖原核验人的结论来表达异议；用 `studio_review`，原结论只由原核验席
  重跑 `studio_verify` 并显式 `revise=true` 修订
- ✗ 没有任何 raw 原件、没有 `raw` 或摘录在原件中找不到就 `promote`；查不到原文用 `hold`，不要为清队列升级
- ✗ 对已有值再用 `studio_set` 覆盖；`studio_set` 只补本席位空列，改已有值只走 `studio_amend`

## 遇到这些就停下，交回一体化架构角色

- 需要新增列、修改枚举取值、调口径或改优先级／分桶规则
- 需要新增一条能力实现（`capabilities.toml` 中的一项能力，而不是一条能力数据）
- 校验报错且原因在代码／口径而非数据，或发现排序规则不合理
- 需要新增一种专家类型（`experts/`）或 competency、修改领域 `domains/<domain>/responsibilities.json` 或权限矩阵
- 需要给 MCP 增加/修改工具或资源（交界面契约属于服务端代码，内容侧不改）
- 需要新增/停用/改专长 actor 指派（交架构/运维管理员用管理员数据根流程或 `ic.desk actors`，
  内容席位不在 MCP 里自助改 `work/actors.json`）

完整工具 schema 与示例由 MCP `tools/list`、`studio://schema/manifest` 与生产/复核 skill 提供；
入口约束见 `AGENTS.md`，分工与复核尺度见 `docs/COLLAB.md`，服务端协议与部署见 `docs/MCP.md`。
