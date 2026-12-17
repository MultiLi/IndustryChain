---
name: industrychain-content
description: IndustryChain（AI 算力产业链依赖网络）项目的内容工作总入口与席位/动作路由。当用户要求核验依赖、补 verifiability / strength / share、新增结构数据、写预测、判决候选能力、复核已有结论或判断现在该做什么时使用。先判定是一体化架构角色还是内容三席位（technical / research / macro），再判定是内容生产还是带 scope 的盲态复核，加载对应 skill。内容侧只写判断，不改代码与口径。
description_en: Entry point and task router for IndustryChain content work. Decide the seat (technical / research / macro) and mode (production vs scoped blind review), then load the matching skill. Content seats never touch code or definitions.
agent_created: true
---

# IndustryChain 内容工作：席位与动作路由

本 skill 只做三件事：确认纵轴、确认内容席位、确认动作类型。**分工原则真源是 `docs/COLLAB.md`，
机器可执行权限由全局专家注册表 `experts/` + 领域职责 `domains/<domain>/responsibilities.json` 编译（见 `docs/EXPERTS.md`）；本文件不另造权限口径。**

## 第一步：先判定你属于哪条纵轴

| 你要做什么 | 归属 | 入口 |
|---|---|---|
| 改代码、`experts/` 专家注册表、`domains/` 领域包、枚举、口径、能力实现、写守卫、测试、前端 | **产品／架构／研发一体化架构角色** | 读 `AGENTS.md` 架构一节与 `docs/WORKFLOW.md`，走 `make ci` + git；**不写判断列** |
| 核验、补列、追加观测／预测、新增结构数据、判决候选、复核 | 内容侧 | `python3 -m ic.desk`，继续下面两步 |

内容侧一切写命令必须显式声明席位：`--seat technical|research|macro`，或环境变量 `IC_SEAT`。
不归属本席位的字段／行／动作／scope 会被命令拒绝；席位是职责约束与追溯，不是身份认证。

## 第二步：确认内容席位（`technical` / `research` / `macro`）

| 你的任务 | 席位 | 加载 |
|---|---|---|
| 能力依赖、能力元数据／`spec`、能力边、`alt_capabilities`／`lead_time_months`、候选能力判决、`buffers`；公司关系边上的 `subst_level`／`alt_suppliers`；技术侧状态观测与预测；`capability` 层核验；`technical` 复核 | **技术专家 `technical`** | `industrychain-content-production`；复核加载 `industrychain-content-review` |
| 公司节点、公司关系、影子边、状态日志；能力持有全部字段（`role`／`share`／`share_basis`／核验）；全层 `verifiability`；价格／资本开支等行研观测与 `holder`／`company` 预测；`holder`／`company` 层核验；`evidence` 一手核对 | **行研专家 `research`** | `industrychain-content-production`；复核加载 `industrychain-content-review` |
| `structural` 结构复核、口径建议 | **宏观研究者 `macro`** | `industrychain-content-review`；不写判断字段 |

- `state_vars` 的 `inventory` 与 `tier=state` 的预测／假设：技术、行研两席共写。
- `source_expect`、`note` 是技术／行研可补的公共注释（宏观不写数据字段）；`evidence` 等级与 `verify_by` 随核验席（`capability` 技术，`holder`／`company` 行研；登记类随登记席）。
- **一手核对不是独立席位**：由能读原文的技术或行研专家兼任 `review --scope evidence`；原字段主落库，复核本身只追加 `reviews`。
- **复核不是独立角色**：同领域专家换盲态上下文重新取证。技术可做 `evidence`／`technical`；行研可做 `evidence`；**宏观只做 `structural` 与口径建议，不得做 `evidence`／`technical`，也不写判断字段**。

## 第三步：确认动作类型

1. **内容生产**（核验、填列、追加、新增、改错、候选判决）→ 加载 `industrychain-content-production`。
2. **复核**（“复核／质疑／第二意见／抽查一条已有结论”）→ 加载 `industrychain-content-review`。
   先按 scope 选资格：`evidence` 技术／行研；`technical` 仅技术且需 `--specialty`（兼容旧名 `--domain`）；`structural` 仅宏观。
   **提交前先盲态独立取证，不看原 verdict／note／摘录，不调用 `show` 看原判断。**
3. **只是想知道现在该做什么** → 先跑本席位 `goals`，再看对应 skill。

## 第一组命令

```bash
python3 -m ic.desk goals --json --seat technical     # 或 research / macro
python3 -m ic.desk agent --json --seat research      # 全量命令、字段、枚举与当前归属
python3 -m ic.desk brief --json --seat technical     # 边界与禁令
python3 -m ic.desk next 5 --json --seat technical    # 生产待办；行研换 --seat research
python3 -m ic.desk capture <URL|本地文件> --seat technical --json  # 检索到原文先落 raw，返回 raw_id
python3 -m ic.desk reviewable 5 --json --seat macro  # 盲态复核任务
python3 -m ic.desk status --json                     # 统一投影：核验进度、复核覆盖/欠账、候选、空列缺口
```

知识层只用业务名与机器键：**能力依赖 `capability` / 能力持有 `holder` / 公司关系 `company` / 状态观测 `state`**。
`verify --tier` 与 `review --tier` 取 `capability|holder|company`；预测用 `tier_basis`，假设用 `tier`。
不再使用数字编号或旧的分层参数。

## 内容席位共同禁令

- ✗ 改 `ic/` `tools/` `tests/` `web/` `experts/` `domains/` `capabilities.toml` 或口径、枚举、优先级公式、派生规则
- ✗ 跑 `make ci` / `make data` / `make build` / `python3 -m ic run`（`make preview` 可以，只起本地服务）
- ✗ 直接编辑 `data/store.sqlite` 的策展表；不要绕过工作台
- ✗ 改不属于自己席位的字段／表，或做没有资格的 scope 复核
- ✗ 用 `verify` 覆盖原核验人的结论来表达异议；用 `review`，原结论只由原核验席重跑 `verify` 修订
- ✗ 把不同口径的数字相加或取平均；没有 `basis` 的数字不可与同目标其它数字比较
- ✗ 没有 `capture` 落 raw 原件、没有 `--raw <raw_id>` 或摘录在原件中找不到就 `promote`；查不到原文就用 `hold`，不要为清队列升级
- ✗ 手改 `raw/` 里的原件或 `meta.json`；原件不可变，被改动会被哈希发现、凭证作废
- ✗ 对已有值再用 `set` 覆盖；`set` 只补本席位空列，改已有值只走 `amend`

## 遇到这些就停下，交回一体化架构角色

- 需要新增列、修改枚举取值、调口径或改优先级／分桶规则
- 需要新增一条能力实现（`capabilities.toml` 中的一项能力，而不是一条能力数据）
- 校验报错且原因在代码／口径而非数据，或发现排序规则不合理
- 需要新增一种专家类型（全局 `experts/`）、修改领域 `responsibilities.json` 或 competency/权限矩阵

完整命令、字段与示例由 `python3 -m ic.desk agent --json` 与生产 skill 提供；
入口约束见 `AGENTS.md`，分工与复核尺度见 `docs/COLLAB.md`。
