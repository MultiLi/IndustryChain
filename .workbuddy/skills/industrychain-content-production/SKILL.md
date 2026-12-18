---
name: industrychain-content-production
description: IndustryChain Studio 内容生产 skill（MCP 封装）。供技术专家（technical）、大模型+算力专家（llm_compute）或行研专家（research）通过 Studio MCP 工具 studio_* 执行按席位核验、补本席位负责的判断列、追加状态观测与预测、新增结构数据、纠正已写入值；候选能力判决归技术类专家。内容生产不是复核；复核加载 industrychain-content-review。宏观研究者不写数据字段。先读 industrychain-content 确认席位。
description_en: MCP tool workflow for IndustryChain Studio content production — seat-scoped verification, owned-field filling, append-only observations/predictions, structural adds, amendments, and candidate decisions via studio_* MCP tools. Not review; macro writes no judgment fields.
agent_created: true
---

# IndustryChain Studio 内容生产工作流（MCP 工具）

你的工作是**查原文、生产结构化判断，并通过 Studio MCP 工具写回工作台**。你只做内容，
不碰代码、领域包、口径、构建与数据库文件。本 skill 是 Studio MCP 工具的内容生产封装：
工具列表与 inputSchema 以服务端 `tools/list` 为准；本文件只规定按席位怎么用这些工具。

## 先确认席位与凭证

分工原则见 `docs/COLLAB.md`，可执行权限由全局专家注册表 `experts/` 与领域职责
`domains/<domain>/responsibilities.json` 编译（见 `docs/EXPERTS.md`）。
席位：`technical` 技术专家、`llm_compute` 大模型+算力专家（技术类，须 `specialty`）、
`research` 行研专家、`macro` 宏观研究者。
**宏观研究者不写判断字段**；需要写数据时是 `technical`、`llm_compute` 或 `research`。

- 先 `tools/list` 找到 `studio_*` 工具；MCP 凭证由宿主配置（Bearer），服务端绑定 `principal`
  和它被授予的写席位。工具参数里的 `seat` 必须显式给出，且不能越出凭证授予的席位集合；
  字段/表/条件归属再由服务端按生效权限矩阵校验。越权会被拒绝，不要换参数或绕过工具。
- 凭证 `principal` 还必须在当前环境 `work/actors.json` 有 active actor 指派（expert_type、
  domain、specialties[]）；未登记/停用/专长不符会被拒。actor 指派里只有一个专长时服务端自动采用；
  有多个专长时每个写工具都要带 `specialty`（如 `"specialty":"equipment"`），不要猜默认第一个。
  写回成功会在 `actor_actions` 追加 actor 与 profile 版本，供审计与看板使用。
- **开始前读方法层次**：全局 `experts/<席位>/playbook.md` + 当前领域
  `domains/<domain>/playbooks/<席位>.md`（若存在）+ `studio://schema/manifest` 中
  `playbooks[<席位>].sources` 列出的领域来源。领域来源是检索入口提示，不是已验证事实。
- 工具返回统一信封：成功 `{"ok":true,"tool":"...","data":{...}}`，失败
  `{"ok":false,"tool":"...","error":{"code":"...","message":"..."}}`（且结果 `isError=true`）。
  失败原因在 `error.message`，不要重复提交同一写操作；先读原因。
- 如果只想知道该做什么：`studio_goals {"seat":"technical"}` → `studio_status {}`。

```json
// studio_goals
{"seat": "technical"}
// studio_status
{}
```

## 本席位主要能写什么

| 对象／字段 | `technical` 技术专家 | `research` 行研专家 |
|---|---|---|
| 能力依赖 `capabilities` 元数据／`spec`、`capability_edges`（含 `alt_capabilities`、`lead_time_months`） | **归技术**（`verifiability` 例外归行研） | 仅写 `capability_edges.verifiability` 等归属字段 |
| 公司关系：`nodes`、`edges`、`shadow_edges`、`status_log` | 仅可修订既有 `edges` 的 `subst_level`、`alt_suppliers`；不新增公司层记录 | **主笔**：新增／修订节点、公司关系、影子边、状态日志；写 `strength`、`strength_basis`、`verifiability` |
| 能力持有 `capability_holders` | 不写 | **全权**：新增／修订、`role`、`share`、`share_basis`、`verifiability`、核验 |
| 缓冲参数 `buffers` | **归技术** | 不写 |
| 候选能力判决 `studio_decide` | **归技术** | 不写 |
| 状态观测 `state_vars` | `capacity`、`utilization`、`lead_time`、`yield`、`qualification` | `price`、`capex` |
| `state_vars.var=inventory` | 两席共写 | 两席共写 |
| `predictions.tier_basis` / `assumptions.tier` | `capability`；与行研共写 `state` | `holder`、`company`；与技术共写 `state` |
| 核验 `studio_verify.tier` | `capability` | `holder`、`company` |
| 捕获原文原件 `studio_capture` | **可**（核验前先落 raw） | **可**（核验前先落 raw） |

**`llm_compute` 大模型+算力专家**（技术类，actor 须至少声明一个领域 `specialty`）：
拥有 `capabilities.layer=model` 的模型/负载能力定义；与 `technical` 共写 `capability_edges`
（大模型训练/推理负载 → 芯片、数据中心能力）、`tier_basis=capability|state` 的预测与承重假设，
并与 `technical` 共担 `capability` 层核验；可 `capture`、`studio_decide`，可做 `evidence` 与
`technical` 复核（`technical` 必须带领域 `specialty`）。不写硬件层能力定义、公司关系/能力持有、
`share`/`strength`、`buffers`、`state_vars`。完整字段归属以 `studio://schema/manifest` 与
`studio_goals {"seat":"llm_compute"}` 现算结果为准。

跨表：`evidence` 等级与 `verify_by` 随核验席（`capability` 技术；`holder`／`company` 行研；登记类随登记席）；
`source_expect`、`note` 是技术类／行研可补充的公共注释；改已有值都走 `studio_amend`。宏观研究者不写任何数据字段。
**复核不是本 skill 内容**：任何内容席位不应为了表达异议去重跑 `studio_verify`；复核加载 `industrychain-content-review`。
以上枚举随领域包变化；不确定时用 `studio_guide` 与 `studio://schema/enums` 读当前真源。

## 标准核验循环（MCP）

1. 取待办：`studio_next {"seat":"technical","limit":5}`。
2. 看上下文：`studio_show {"ref_id":"CE02"}`（得到 tier、应查出处 `source_expect`、当前结论）。
3. 在工作台之外检索原文、核对一手披露；**读到原文的那一刻先落 raw**，不要只记摘要：
   `studio_capture {"target":"<URL 或本地文件路径>","seat":"technical"}`（多专长 actor 加
   `"specialty":"<专长>"`）→ 取 `data.raw_id`。
4. 提交核验：
   `studio_verify {"ref_id":"CE02","tier":"capability","decision":"promote","raw":"<raw_id>","excerpt":"<从该原件逐字摘录>","reviewer":"<核验人标识>","seat":"technical"}`。
   若当前 actor 的 technical 指派有多个专长，追加 `"specialty":"<本次专长>"`。
5. 检查返回：`data.published=true`（写回已自动重建派生产物）或 `published=false` + `publish_error`。
   发布失败**不是写回失败**：不要重跑 `studio_verify`（会拒绝或重复追加），用 `studio_publish` 重试/报告；
   页面暂时旧数据时不要误判为没写进去。
6. 核验后按规则补 `verify_by`（复验到期日）：`studio_set {"table":"capability_edges","row_id":"CE02","values":{"verify_by":"2027-12-31"},"seat":"technical"}`。

工具语义：

- `studio_verify` 的 `decision`：`promote`（证据成立，升级 core）/ `reject`（证据不成立，只记结论，不自动改结构）/ `hold`（暂缓，保留队列）。
  - `promote` 必须带 `raw` 与 `excerpt`；摘录必须能在该 raw 原件文本中找到（只做空白/不可见字符归一化，不改字）。
    无 raw、raw 不存在、摘录对不上、原件被篡改、无法抽取文本（扫描件/需密码 PDF/其它二进制）会被拒绝且不改判断。
    带文本层的 PDF 是正常凭证；扫描件不做 OCR，需找到带文本层版本或同一披露的文字版（HTML/TXT/MD）。
  - `hold` / `reject` 不需要 `raw`。
  - **已 promote 结论不可静默覆盖**：重跑 promote 必须 `"revise":true` 并附新 raw/摘录，旧摘录保留在 `note`，
    `evidence_links` 再追加一行；不显式 `revise` 会被拒。已 promote 不能经 `studio_verify` 改成 `hold`/`reject`；
    不同意请用 `studio_review`，不是复核替代。
  - `tier` 取 `capability|holder|company`，层核验归属见上表。
  - `reviewer` 可留空，服务端用已认证 `principal`；填了会记为该标识。
- `studio_verify_batch {"seat":"technical","items":[...]}`：逐条独立成败、单条失败不影响其余、整批最多发布一次。
  每项字段同 `studio_verify`（`ref_id/tier/decision/raw/excerpt/reviewer/revise/seat`，
  可带 `specialty`；顶层 `specialty` 作所有项默认）。核对返回
  `data.succeeded`/`data.failed`/`data.all_succeeded`/`data.results`；只补失败项，不重跑整批。
  promote 每项自备 raw；不要因为某条失败而重置已完成项。

## 补空列用 `studio_set`

```json
{
  "table": "edges",
  "row_id": "E001",
  "values": {"strength": "90%", "strength_basis": "TSMC 2025 20-F"},
  "seat": "research"
}
```

- `studio_set` **只补空列**，字段必须归本席位；不能覆盖已有值，没有覆盖开关。
- 成对约束：`strength` + `strength_basis`、`share` + `share_basis` 必须在同一次 `values` 里给齐；
  缺依据的数字会被拒。可用列/枚举/成对要求先问 `studio_guide {"key":"edges.strength_basis"}` 或
  `studio://schema/manifest`。
- 原子写：同一次 `values` 任一列校验失败，整次不写盘。
- 结构列、`last_verified` 不归 `studio_set`：`last_verified` 只能经 `studio_verify`；`subst_level` 等已有值变更走 `studio_amend`。
- 返回值：`data.message`、`data.published`；发布失败看 `data.publish_error`，不要重跑写回。

## 改已有值只走 `studio_amend`

写错、口径修正、依据补全：旧值、理由、修改人必须一起进 `data/store.sqlite` 的 `amendments` 表。
不要直接改库，不要重跑 `studio_append`，不要用 `studio_set` 覆盖。

```json
{
  "table": "predictions",
  "row_id": "P001",
  "values": {"basis_refs": "hbm;dram;SV001;SV003;SV004"},
  "reason": "判定要用同一来源的投片与位元序列",
  "by": "<你的标识，可留空由服务端绑定 principal>",
  "seat": "research"
}
```

`studio_amend` 硬拦：主键（改 id 等于换记录）、`last_verified`（只能经 `studio_verify`）、
`edges.status`（必须走 `status_log`）；`reviews` 永不 amend；改已有结论要由原核验席重跑
`studio_verify` 并显式 `revise=true`。修正结构列（如技术专家修 `edges.subst_level`）也用
`studio_amend`，但只能改本席位拥有的字段／记录。

## 新增结构数据用 `studio_add`

结构数据不是人人可写：**能力侧新增归技术专家，公司层与能力持有新增归行研专家**。
`studio_add {"table":"...","values":{...},"seat":"..."}` 在写入时做枚举、必填、整数、引用完整性、
结构规则校验（不许自环、D/E 不进核心表、同一能力只能一个 sole）：

```json
{"table": "capabilities", "values": {"id": "lpddr-module", "name": "LPDDR Module",
 "name_zh": "LPDDR 模组", "kind": "packaging", "layer": "memory"}, "seat": "technical"}
```

```json
{"table": "capability_edges", "values": {"id": "CE52", "src": "lpddr-module", "dst": "hbm",
 "relation": "substitutes", "item": "推理侧内存替代", "subst_level": "3", "evidence": "C"},
 "seat": "technical"}
```

（`values` 数值会被写成字符串，但枚举/整数校验仍执行；表中全部列可用 `studio_guide` 或
`studio://schema/manifest` 查。上例只是占位，按当前领域包真实枚举填写。）

新增即结构变更：`note` 必须写清「这条判断凭什么成立」，不能为有行而凑数。
节点 `layer` 是领域标签，不要与知识层名称混用。

## 判决候选能力（仅技术专家）

```json
{"cand_id": "CAND01", "decision": "accept", "capability_id": "<id>",
 "note": "<理由>", "seat": "technical"}
```

`accept` 必须给 `capability_id`，`merge` 必须给 `merge_into`，`split` 必须在 `note` 写清拆成哪些能力，
`reject` 无需落点。候选表只是判决记录，**落库还要另走 `studio_add`**；判决了不落库，
候选表说这是能力而能力图里没有。

## 追加状态观测、预测与假设（`studio_append` / `studio_append_batch`）

只可向 `status_log`、`state_vars`、`predictions`、`assumptions`、`buffers` 追加；
**`reviews` 不在通用 append 中**（复核只用 `studio_review`）。行归属与字段归属同样按席位校验。

```json
{
  "table": "state_vars",
  "values": {"id": "SV027", "date": "2026-12-17", "target_type": "capability",
             "target_id": "hbm", "var": "capacity", "value": "470", "unit": "千片/月",
             "basis": "wafer_starts", "evidence": "B", "source_url": "<URL>"},
  "seat": "technical"
}
```

```json
{
  "table": "predictions",
  "values": {"id": "P001", "created": "2026-12-17", "tier_basis": "company",
             "basis_refs": "E001;E004", "claim": "<可证伪判断>", "mechanism": "<为什么>",
             "horizon_date": "2027-06-30", "falsifier": "<什么情况算错>",
             "confidence": "medium", "status": "open"},
  "seat": "research"
}
```

- `state_vars`：技术负责 `capacity`/`utilization`/`lead_time`/`yield`/`qualification`，行研负责
  `price`/`capex`，`inventory` 两席共写。`basis` 必写；占比类写分母口径
  （占投片比 → `wafer_starts`，占位元/供应比 → `bits`）。枚举随领域包，读 `studio://schema/enums`。
- `predictions`：`tier_basis` ∈ `capability|holder|company|state`（以当前包枚举为准）；`falsifier` 必填——
  写不出证伪条件就不是预测，是立场。
- `assumptions`：`tier` 同上；写清 `breaks_if`，状态变化时补 `watch_signals` / `last_reviewed`。
- `buffers`：归技术专家；`inventory_months` / `contract_cover_months` / `dual_source_ratio`，按缓冲口径登记。
- 多条一次写用 `studio_append_batch {"seat":"<默认席位>","items":[...]}`：每项形如
  `{"table":"state_vars","id":"SV027",...}`（列直接放顶层）或 `{"table":"state_vars","values":{...}}`，
  可带单条 `"seat"`。逐条独立成败、整批发布一次；看 `data.all_succeeded`/`data.results`，只补失败项。
- `status_log` 归行研：状态变化只追加 `status_log`，不直接改结构表的 `status`；
  新闻、研报、传闻不得新增或改能力依赖结构。

## 读回状态观测

`studio_state {"target_id":"hbm","var":"capacity"}`。按 `(目标, 变量, 口径 basis)` 归组；
同口径出现多个不同数值会标 `multi_valued`——那是要判的冲突，不是可平均的噪音。
分列保留冲突并注明来源/时点，或由所属席位 `studio_amend`；不同口径的数不能相加、不能取平均；
未登记 `basis` 由所属席位补 `studio_amend` 改 `basis`。

## 撰写前的口径查询

- `studio_guide {"key":"edges.strength"}` 或 `studio_guide {}` 列出有说明的键；字段规格用 `表.列`。
- `studio://schema/manifest` 给出席位矩阵、可写字段、可追加/可新增/可修订表、枚举与硬规则。
- `studio_records {"table":"state_vars","query":"hbm","limit":50}` 可按需只读检索表行；
  只用于阅读/核对，不能替代写工具。

## 写回后看产出

**不用额外发布。** `studio_verify` / `studio_verify_batch` / `studio_set` / `studio_append` /
`studio_append_batch` / `studio_add` / `studio_amend` / `studio_decide` / `studio_capture`
写成功默认重建派生产物并返回：
`data.published`、`data.rebuilt`、`data.publish_error`（仅失败）、`data.preview_url`、`data.preview_up`。
- `published=true`：页面/导出已更新，可 `studio_status {}` 或前端确认。
- `published=false`：判断已落库（不要重跑写回）；用 `studio_publish {}` 显式重试并查看前端。
- 批量写想省发布开销，可在多次调用中传 `"publish":false`，全部写完后调用一次 `studio_publish {}`；
  批量工具本身已整批只发布一次。发布只重建派生区，不写判断资产。

## 四条硬规矩

1. **不虚构数字。** `share` / `strength` 必须来自实际披露、由行研填，且同时写 basis 列。
2. **口径必须结构化。** `state_vars.basis` 写清在数什么；同目标同口径互斥值分列保留，不合并、不取平均。
3. **无核验不升级。** `promote` 必须先把原文落 `raw/`（`studio_capture`），带 `raw` 与能在原件中
   逐字找到的 `excerpt`；证据链追加进 `evidence_links`。查不到原文用 `hold`，不猜、不为清队列制造结论，
   也不要凭记忆重打摘录或改写摘录去凑。
4. **已否认 ≠ 尚未证实。** 影子边 refuted 必须写明由谁在何时否认（用 `studio_amend` 留下依据）。

## 不要做

- ✗ 改 `ic/` `tools/` `tests/` `web/` `experts/` `domains/` `capabilities.toml`、口径、枚举或优先级公式
- ✗ 不通过 Studio MCP 工具写回；不要直接编辑 `data/store.sqlite`、手改 `raw/` 原件或 meta，
  不要跑旧 CLI／`make ci` / `make data` / `make build` / `python3 -m ic run`
- ✗ 写其他席位拥有的字段／表，或混用 `studio_verify` 表达异议
- ✗ 因为数据看起来不对就改代码——在 `studio_status` / 复核中报告，交回一体化架构角色
- ✗ 把 MCP 错误当成成功继续下一步；检查 `isError` 与 `error.code/message`

## 遇到这些停下交回架构

需要新增列／改枚举／调口径；需要新增一条能力实现（`capabilities.toml` 的能力，不是能力数据行）；
校验报错原因在代码或口径；发现优先级排序不合理；MCP 工具缺少必需能力。

## 环境

**判断写 prod，沙盒只做隔离试验。** prod 写判断仍受服务端现有守卫约束：启动/部署的 Studio
服务必须显式允许写（`IC_ALLOW_PROD_WRITE=1` 或既有 prod 写流程），并先把 prod 备份；
MCP 的 `studio_*` 工具只走服务端，仍建议写 prod 前 `make backup ENV=prod`、写后 `make check ENV=prod`。
test 是每个 feature/worktree 独立的隔离沙盒（合成种子，不复制 prod），写进去的结论不会回流 prod。
正式部署/重建全链路交一体化架构角色；内容侧不跑构建与发布命令。
