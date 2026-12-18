# AGENTS.md

本文件是 agent 在本仓库的**入口契约**：只做角色分流与不可违反的约束。细节以真源为准：

- 分工与复核原则：[docs/COLLAB.md](docs/COLLAB.md)；可执行权限：全局专家 `experts/` + 领域职责 `domains/<domain>/responsibilities.json`
- 数据模型、字段、评分与完整硬规则：[docs/DATA.md](docs/DATA.md)
- 环境、feature 沙盒、worktree、CI/CD 与交付：[docs/WORKFLOW.md](docs/WORKFLOW.md)
- 内容席位操作 skill：`.workbuddy/skills/industrychain-content*`
- 内容席位交界面：Studio 服务端前端 + MCP（`POST /mcp`，工具 `studio_*`）；协议/凭证/工具契约见 [docs/MCP.md](docs/MCP.md)

## 第一步：确认角色、席位与动作

| 你要做什么 | 归属 | 入口 |
|---|---|---|
| 改代码、全局专家注册表（`experts/`）、领域包（`domains/`）、枚举、口径、能力实现、写守卫、前端、测试 | **产品／架构／研发一体化架构角色** | `docs/WORKFLOW.md` + `make ci` + git |
| 核验能力依赖、能力元数据、技术侧观测、候选能力、缓冲参数 | 内容席位 **技术专家**（`technical`） | MCP `studio_*` 工具（`studio_goals` 起步）；加载生产 skill；复核加载 review skill |
| 核验大模型算法演进与训练/推理对芯片、数据中心能力的依赖（模型层能力、能力依赖边、相关预测/假设） | 内容席位 **大模型+算力专家**（`llm_compute`，技术类，须 `specialty`） | MCP `studio_*` 工具（`studio_goals` 起步）；加载生产 skill；复核加载 review skill |
| 核验能力持有、公司关系、份额、行研侧观测 | 内容席位 **行研专家**（`research`） | MCP `studio_*` 工具（`studio_goals` 起步）；加载生产 skill；复核加载 review skill |
| 结构自洽复核与口径建议 | 内容席位 **宏观研究者**（`macro`） | MCP `studio_reviewable` / `studio_review`；只加载 review skill |
| 对已有结论做独立复核 | 不是独立角色 | `studio_reviewable` 盲态任务，按 scope 资格提交 `studio_review` |

**不确定就问，不要猜。** 混用是本项目最常见的事故来源：内容席位顺手改代码或跑 `make data`、
架构角色直接写判断列、技术专家写 `share`、宏观做 `technical` 复核、用 `verify` 覆盖别人结论。

知识层只用业务名与机器键：**能力依赖**（`capability`）、**能力持有**（`holder`）、
**公司关系**（`company`）、**状态观测**（`state`）；不再使用数字编号。

## 内容席位速查

完整字段归属以全局 [experts/](experts/registry.toml) 与领域职责 `domains/<domain>/responsibilities.json` 为准（[docs/EXPERTS.md](docs/EXPERTS.md)）。

| 席位 | 主要归属 | 不写／禁令 |
|---|---|---|
| `technical` 技术专家 | 能力依赖（`capabilities` 元数据与 `spec`、`capability_edges` 含 `alt_capabilities`/`lead_time_months`）；候选能力判决；`buffers`；`edges` 仅 `subst_level`/`alt_suppliers`；`state_vars` 的 `capacity`/`utilization`/`lead_time`/`yield`/`qualification`；`tier_basis=capability` 的预测／假设；`capability` 层核验；`evidence`/`technical` 复核 | 不写 `share`、`share_basis`、`strength`、`strength_basis`；不写公司关系与能力持有；不写 `capability_edges.verifiability`（归行研） |
| `llm_compute` 大模型+算力专家 | 模型层（`layer=model`）能力定义；与 `technical` 共写 `capability_edges`（大模型/训练/推理负载 → 芯片/数据中心能力）；与 `technical` 共写 `tier_basis=capability/state` 预测与承重假设；`capability` 层核验；候选能力判决；`evidence`/`technical` 复核（`technical` 须声明 `specialty`） | 不写硬件层 `capabilities`（设备/材料/代工/存储/互联/云/电力等，归 `technical`）；不写 `share`/`strength`、公司关系与能力持有、`buffers`、`state_vars`；不写 `capability_edges.verifiability`（归行研）；不改代码与口径 |
| `research` 行研专家 | 公司节点、`edges` 公司关系、`shadow_edges`、`status_log`；`capability_holders` 判断字段（含 `role`/`share`/`share_basis`/核验）；全层 `verifiability`；`state_vars` 的 `price`/`capex`；`tier_basis=holder`/`company` 的预测／假设；`holder`/`company` 层核验；`evidence` 复核 | 不写能力依赖技术字段、`buffers`；不改代码与口径 |
| `macro` 宏观研究者 | 只做 `review --scope structural` 与口径建议 | 不写任何判断字段；不做 `evidence`/`technical` 复核；不改派生规则 |

共写：`state_vars.var=inventory` 与 `tier=state` 的预测／假设归 `technical`＋`research`；`capability_edges`
与 `tier_basis=capability/state` 预测／假设归 `technical`＋`llm_compute`。`source_expect`、`note` 是
技术类／行研可补的公共注释（宏观不写）。`evidence` 等级与 `verify_by` 随核验席；登记类记录随登记席。
一手核对不是独立席位：技术类（`technical`／`llm_compute`）／行研可兼任 `review --scope evidence`，原字段主负责落库。

## 内容生产与复核的硬约束

标准循环：`studio_goals` → `studio_next`／`studio_show` → 检索原文 → `studio_capture` →
`studio_verify`（`decision=promote`）→ 自动发布。内容侧对外只经 Studio 前端或 MCP 工具；
写工具显式带 `seat`（`technical|llm_compute|research|macro`），并受 MCP 凭证席位授权 + 领域席位矩阵双重校验。
MCP 凭证的 `principal` 即运行期 `actor_id`，还必须在当前环境 `work/actors.json` 有 active 指派；
多专长 actor 必须显式 `specialty`。有效权限 = 凭证席位 ∩ actor 指派 ∩ 专家 profile × 领域职责。
工具 schema、字段归属与示例见对应 skill、MCP `tools/list` 与 [docs/MCP.md](docs/MCP.md)。

- **先有原件再有结论。** `studio_verify` 的 `promote`（含 `revise=true`）必须带 `raw` 与能在该原件
  文本中逐字找到的 `excerpt`；没有 raw、摘录对不上、原件被篡改或无法抽取文本一律拒绝。查不到原文用 `hold`。
- **只补空列与追加。** `studio_set` 只填本席位空列；已有值修改一律 `studio_amend`（带 `reason`，`by`
  可留空由服务端绑定 principal）；`studio_append` 只用于 `status_log`／`state_vars`／`predictions`／
  `assumptions`／`buffers`；新增结构数据走 `studio_add`，候选判决走 `studio_decide`。
  `reviews` 不可 amend，也不允许通用 `studio_append`。
- **复核只追加。** 复核前走 `studio_reviewable` 盲态任务，不要调用 `studio_show`（或按目标 row 翻
  `studio_records`/原摘录）偷看原 verdict／note／摘录；不同意用 `studio_review` 的 `verdict=challenge`，
  绝不改原结论、原核验人或原摘录。
- **复核人 ≠ 作者。** `studio_review` 拒绝 actor_id 或 reviewer 标识等于目标结论作者的提交；
  独立复核必须换另一个已认证 actor 凭证（MCP principal）；原结论只能由作者席重验修订。
- **scope 资格固定。** `evidence`：技术类／行研兼任；`technical`：仅技术类专家（须声明 `specialty`）
  （CLI 兼容别名 `--domain`）；`structural`：仅宏观，专长可空。承重点（core ∪ 单点候选 ∪ sole）需要 ≥2 个不同 scope
  且含至少 1 条 `structural`；覆盖不足只记 warning／欠账，不拦写。
- **写回自动发布。** `studio_verify`／`studio_verify_batch`／`studio_set`／`studio_append`／
  `studio_append_batch`／`studio_add`／`studio_amend`／`studio_decide`／`studio_review`／
  `studio_capture` 成功后默认自动重建派生产物；批量连写可传 `publish=false`，最后统一
  `studio_publish`。发布只重建派生区，绝不写判断资产。
- **直接编辑 SQLite 策展表被禁止**；读写一律经 Studio 服务端（MCP/前端，内部走 `ic/store.py`／`ic/tables.py`）。

## 架构角色

架构角色（产品／架构／研发一体化）负责代码、契约与口径，**不写任何判断列**。
`make arch` 机械校验的关键约束：

- 运行时零第三方依赖（Python ≥ 3.11 标准库）；能力之间不得横向引用。
- 路径唯一真源在 `ic/config.py`；数据路径不得锚定代码仓根。
- `graphops` 必须是纯函数；run log 单写者；读写策展数据必须经 `store`／`tables`。
- `PUBLISH_CHAIN` 只能包含输出落在派生区的能力。
- 专家定义只在 `experts/`，领域归属只在 `domains/<domain>/responsibilities.json`；生效矩阵由 `ic/seats.py` 编译，代码不得另抄一份。
- 运行期 actor 指派只在数据根 `work/actors.json`（`ic/actors.py` 校验、CLI `ic.desk actors` 管理），不入 git；
  每次写回落 `actor_actions`（actor + profile 版本）。架构/运维管理指派，内容席位不改控制面。
- 全局 `experts/` 不含领域事实；领域战术与检索来源在 `domains/<domain>/playbooks/`、`sources.toml`（可缺省回退全局）。
- 改口径或领域包时同步 `docs/COLLAB.md`、[docs/DOMAIN.md](docs/DOMAIN.md)、[docs/EXPERTS.md](docs/EXPERTS.md)、`domains/<domain>/` 与测试；改专家类型时同步 `experts/` 与版本钉住。

### 开发与交付闭环

主 worktree 保持 `main` 且干净，只用于同步已合入代码与执行本地 `make cd`；**不在主 worktree 直接开发**。
每个功能／修复从最新 `origin/main` 建独立开发 worktree 与 feature 分支（通用步骤见
[docs/WORKFLOW.md](docs/WORKFLOW.md)）：

1. 开发 worktree 内：`make sandbox-reset` → `make preview ENV=test` → `make ci`。
2. 提交、推送、开 PR；GitHub Actions 按改动路径精准执行 `backend`／`web`，所有改动都跑 `hygiene`；
   聚合检查 `ci` 始终运行，是分支保护与本地 `make cd` 唯一要求的 status check。
   仅文档／skill 改动只跑 `changes` + `hygiene` + 聚合 `ci`，`backend`／`web` skipped。
3. PR 以 squash merge 合入；确认已合并且 worktree 干净后移除开发 worktree 与本地分支。
4. 主 worktree：`git fetch origin main` → `git switch main` → `git merge --ff-only origin/main` → `make cd`。
   `make cd` 校验精确 commit 的 GitHub CI 成功，再备份、只读构建冒烟、切换、重启与健康检查；
   失败自动回滚旧产物与服务。结束后兜底清理已合入的 feature 沙盒。细节与排障见 `docs/WORKFLOW.md`。

## 环境与硬规矩

两个环境（数据根在仓外，由 `IC_DATA_ROOT` 指定，实际值用 `make env` 查看）：

| 环境 | 用途 | 目录（相对数据根） | 写入 |
|---|---|---|---|
| `IC_ENV=prod` | 正式判断资产与交付 | `prod/` | 策展区默认只读；写判断需 `IC_ALLOW_PROD_WRITE=1` |
| `IC_ENV=test` | 每分支隔离试验 | `test/<sandbox-id>/` | 可写；只用合成种子，绝不复制或污染 prod |

写 prod 固定动作：先 `make backup ENV=prod` → 写命令加 `IC_ALLOW_PROD_WRITE=1` 与 `--seat <席位>` →
写后 `make check ENV=prod`。`make data`／`release` 不顺手写判断；`make cd` 的备份与构建阶段不设置
`IC_ALLOW_PROD_WRITE=1`、不调用 `run-all`，只读引用 prod 策展区；服务单元模式默认沿用现有 plist
（缺省只读），可显式 `make cd ALLOW_PROD_WRITE=1` 开启可写。test 沙盒里的结论不会回流 prod。

硬规矩速览：不虚构数字（`strength`/`share` 必须有 basis）；口径必须结构化（`state_vars.basis`，
不同口径不相加不平均）；无核验不升级；已否认须注明否认人与日期；复核不覆盖；写命令一律 `--json`；
数据与产物不入 git。完整规则、字段规范与评分标准见 [docs/DATA.md](docs/DATA.md)。
