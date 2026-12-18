# 协作框架

本文件是项目**分工、席位归属与复核尺度的原则真源**。它回答「谁可以做什么判断、谁能复核什么」；
命令、环境与交付流程见 `docs/WORKFLOW.md`，各角色的操作入口见 `AGENTS.md`。

可执行的权限由两层仓内契约编译：全局专家类型注册表 `experts/`（方法、动作、复核资格、competency 与通用 playbook）
与领域职责 `domains/<domain>/responsibilities.json`（判断槽位 → 专家类型 + competency、专长列表），
由 `ic/seats.py` 供内容工作台与校验消费。领域与专家类型是 M:N：领域只引用专家，不复制专家定义；
维护规则见 [EXPERTS.md](EXPERTS.md)。运行期 actor 指派（谁以哪类专家身份服务哪个领域/专长）在数据根
`work/actors.json`，由 `ic/actors.py` 校验并记入 `actor_actions`（见 [EXPERTS.md](EXPERTS.md)）。
内容侧对外只经 Studio 前端或服务端 MCP 工具（`studio_*`）；两者共用 `ic/studio.py` 应用层与
`ic/content.py` 写回语义，协议与凭证见 [MCP.md](MCP.md)。
原则与矩阵必须一致：改分工先改本文件，再改契约并跑门禁。席位权限不以职级划分，也没有上级覆盖下级结论的通道。

一句话：**架构一条线（产品／架构／研发一体化）与内容四个专业席位（技术／大模型+算力／行研／宏观）；
核验生产结论，复核是按 `scope` qualification 的盲态独立再取证，不是独立角色。**

## 职责纵轴

| 纵轴 | 席位 | 拥有 | 完成判据 | 硬禁令 |
|---|---|---|---|---|
| 架构 | **产品／架构／研发一体化** | 产品口径、代码（`ic/` `tools/` `tests/`）、`experts/` 全局专家注册表、`domains/` 领域包与枚举、能力实现、写守卫、前端 | `make ci` 全绿 + 产物幂等 | **不写任何判断列**；不代替内容席位填数据 |
| 内容 | **技术专家**（`technical`） | 能力依赖、技术判断、替代周期、缓冲参数；详见下方归属 | 一手披露 + 替代周期有区间 | 不写 `share` / `share_basis` / `strength` / `strength_basis`；不写能力持有的份额 |
| 内容 | **大模型+算力专家**（`llm_compute`） | 大模型算法演进及其训练、推理对芯片、数据中心能力的依赖；详见下方归属 | 负载→芯片/数据中心能力的规格依据 + 假设区间 | 不写硬件层能力定义、`share`/`strength`、公司关系/能力持有、`buffers`、`state_vars`；不改代码与口径 |
| 内容 | **行研专家**（`research`） | 能力持有、公司关系、份额与来源可核验性；详见下方归属 | A/B 级披露 + basis 成对 | 不写能力依赖的技术字段与缓冲参数 |
| 内容 | **宏观研究者**（`macro`） | `structural` 复核与口径建议；不直接写判断字段 | 按结构尺度封闭清单给意见；口径问题反馈架构 | 不直接写任何判断列，不改派生规则；不得做 `evidence` / `technical` 复核；不判技术细节 |

- **架构不拆席**：产品、架构、前端与后端研发由同一个一体化角色负责；代码、领域包、口径与能力实现归它，内容判断与数据行不归它。
- **复核不是独立席位**：同领域专家换盲态上下文、按封闭清单独立再取证。技术类专家（`technical`／`llm_compute`）可做 `technical` 复核，宏观研究者只做 `structural` 复核。
- **一手核对不是独立席位**：它是可兼任动作，由能读原文的技术类或行研专家执行 `review --scope evidence`。宏观研究者不得做 `evidence` / `technical` 复核。
- **席位与 actor 必须声明**：MCP 写工具显式传 `seat`，凭证 `principal` 绑定为 `actor_id`；CLI 用
  `--seat`/`--actor`（或 `IC_SEAT`/`IC_ACTOR`），网页写表单显式填 `actor`。MCP 凭证先限制可写席位，
  运行期 actor 指派再限定 expert_type/domain/specialties，最后按专家 profile × 领域职责校验字段与动作。
  本地 CLI/网页的 actor 是自报标识，用于防误用与追溯，不是身份认证或安全边界。

## 知识层命名

全项目统一用业务对象名，不再使用数字编号。机器键与人类名称如下：

| 名称 | 机器键 | 内容 | 表 | 稳定性 |
|---|---|---|---|---|
| **能力依赖** | `capability` | 节点是能力／工艺／物料规格；边是物理依赖（做 X 必须有 Y）与替代关系 | `capabilities`、`capability_edges` | 5–10 年 |
| **能力持有** | `holder` | 谁具备该能力、角色、份额、认证与来源可核验性 | `capability_holders` | 季度–年 |
| **公司关系** | `company` | 公司与公司之间的供货、订单、股权、适配等关系；缓冲参数挂在这里 | `nodes`、`edges`、`shadow_edges`、`buffers` | 季度 |
| **状态观测** | `state` | 产能、交期、价格、库存、良率等增量观测与状态变化 | `status_log`、`state_vars` | 周–月 |

四层之外是「推导与自检」（`predictions`、`assumptions`、`reviews`、`amendments`）与「财务」（`fin_quarterly`）。
`nodes.layer` 表示产业领域标签（equipment / memory / foundry 等），不是知识层；代码中的知识层统一用 `tier`。

## 席位归属

> 专家类型的**方法、动作与复核资格**是全局的（`experts/<type>/profile.toml`）；
> 以下「谁写哪些判断」是默认领域 `ai-compute` 在 `responsibilities.json` 中的归属，其他领域包可不同，
> 但必须引用全局已注册的专家类型与 competency。

### 技术专家（`technical`）

- **能力依赖**：`capabilities`（除 `layer=model` 模型层外）的元数据与 `spec`；`capability_edges` 的能力边（含 `alt_capabilities`、`lead_time_months` 等，与 `llm_compute` 共写）；能力边的新增与修订。
- **能力依赖的 `verifiability` 例外归行研**：`capability_edges.verifiability` 是跨层由行研负责的字段。
- **公司关系内的技术字段**：只可修订既有 `edges` 的 `subst_level`、`alt_suppliers`；不主笔公司关系。
- **缓冲参数**：`buffers`。
- **候选能力判决**：`decide`（接受／合并／拆分／拒绝）。
- **状态观测**：`state_vars` 中 `var` 为 `capacity`、`utilization`、`lead_time`、`yield`、`qualification` 的登记与修订；`inventory` 与行研共写。
- **预测与假设**：`predictions.tier_basis=capability`、`assumptions.tier=capability`（与 `llm_compute` 共写）；`tier=state` 与行研、`llm_compute` 共写。
- **核验**：与 `llm_compute` 共担 `capability` 层的核验；`evidence` 等级与 `verify_by` 随能力核验席（技术类）。
- **复核资格**：`scope=evidence` 与 `scope=technical`（全局 profile）；`technical` 必须填 `--specialty`（兼容别名 `--domain`，如 `memory`、`foundry`，取自领域包 `specialties`）。

### 行研专家（`research`）

- **公司关系**：公司节点元数据（`nodes`）、`edges` 公司关系、`shadow_edges`、`status_log`；`edges` 中 `strength`、`strength_basis`、`verifiability` 等研究字段。`edges.subst_level`、`edges.alt_suppliers` 除外，归技术。
- **能力持有**：`capability_holders` 的判断字段全部归行研，含 `role`（sole / primary / …）、`share`、`share_basis`、`verifiability`、核验与新增／修订。
- **跨层 `verifiability`**：`capability_edges`、`capability_holders`、`edges` 等表中的 `verifiability` 统一归行研。
- **状态观测**：`state_vars` 中 `var` 为 `price`、`capex` 的登记与修订；`inventory` 与技术共写。`status_log` 归行研。
- **预测与假设**：`predictions.tier_basis=holder|company`、`assumptions.tier=holder|company`；`tier=state` 与技术类共写。
- **核验**：负责 `holder`、`company` 层的核验；`evidence` 等级与 `verify_by` 随这两层的核验席（行研）。
- **复核资格**：`scope=evidence`。

### 大模型+算力专家（`llm_compute`）

- **定位**：技术类专家，理解大模型算法演进（架构、训练/后训练与对齐范式、推理方式、上下文/精度/规模假设），
  并把算法变化落到训练/推理负载，再映射到芯片与数据中心能力的硬依赖、使能关系与替代边界。
- **能力定义**：模型层（`capabilities.layer=model`）能力节点的定义、`spec`、来源注释与核验；
  训练/推理负载与芯片、数据中心能力的 `capability_edges`（与 `technical` 共写，遵守同一结构校验）。
- **预测与假设**：`predictions.tier_basis=capability|state`、`assumptions.tier=capability|state`
  （与 `technical`／`research` 按矩阵共写）；算法-算力协同演进的预测、承重假设、时间窗与证伪条件。
- **候选能力判决**：`decide`（接受／合并／拆分／拒绝），与 `technical` 同一决策口径。
- **核验**：与 `technical` 共担 `capability` 层核验；`evidence` 等级与 `verify_by` 随核验席。
- **复核资格**：`scope=evidence` 与 `scope=technical`；`technical` 必须填 `--specialty`
  （取自领域包 `specialties`，如 `model`、`cloud`、`system`）。
- **不写**：非 `model` 层的能力定义（归 `technical`）；`edges.strength`/`strength_basis`、
  公司关系、能力持有、`buffers`、`state_vars`（归既有席位）；`capability_edges.verifiability` 归行研；
  不改代码、口径与领域包。

### 宏观研究者（`macro`）

- 只做 `review --scope structural` 与口径建议；不直接写判断字段。
- `core`／bucket、单点归组、传导口径由代码按规则从数据派生；宏观通过 `structural` 复核质疑结构自洽、跨结论冲突与证据强度，口径调整交一体化架构改规则。
- **复核资格**：仅 `scope=structural`（`domain` 可空）；不得做 `evidence` / `technical` 复核。

### 跨表与公共字段

- **`evidence` 等级与 `verify_by` 随核验席**：能力依赖随技术类（`technical`／`llm_compute`），能力持有／公司关系随行研；登记类记录（如状态观测、预测、假设）随登记席位。
- **`source_expect`、`note` 是内容公共注释字段**：技术类（`technical`／`llm_compute`）／行研专家都可补充；宏观研究者不写任何数据字段；改已有值必须走 `amend` 留旧值、理由与修改人。
- **改值与新增**：`set` 只填空列且字段须归本席位；已有值只能 `amend`（带 `--reason`、`--by`）；`add` 按表归属校验，能力侧数据归技术，公司关系与能力持有归行研。
- **通用 `append` 不允许写 `reviews`**：复核意见只能通过专用 `review` 命令追加。
- `reviews` 永久 append-only、不可 `amend`；`last_verified` 只能经 `verify` 写，`edges.status` 变更必须走 `status_log`。

## 核验与复核

- **核验（`verify`）**：生产结论，回答「这条证据成立吗」。`promote` 必须先把原文原件 `capture` 进 `raw/`，带 `--raw <raw_id>` 且摘录能在该原件文本中逐字找到；写 `last_verified`，把摘录连同 raw id 追加进 `note`，并在 `data/store.sqlite` 的 `evidence_links` 表追加一条 raw → 判断的证据链。没有原件、摘录对不上就不升级；可写本席位负责的 `capability` / `holder` / `company` 条目。
- **复核（`review`）**：对已有结论追加第二意见，回答「这个判断做得对不对」，永不覆盖原结论或原核验人字段。复核的追加记录是 `reviews`，不是新的核验结论。
- 两者的题域不同，不能互相代替：不满意原结论时用 `review --verdict challenge`，不要用 `verify` 覆盖。要修正原结论，由对应核验席重新查证后显式 `verify --revise` 并附新证据摘录与对应 raw 原件；旧摘录保留在 `note`，证据链再追加一行，普通重跑不覆盖已有 promote 结论。

### 盲态独立复核

复核是同领域专家**换盲态上下文重新取证**，不是坐在原结论上做评语：

- **共享 base**：口径、定义、字段规范、其他已核结论与证据。
- **隔离 thinking**：不先看原核验人的 `verdict`、`note`、证据摘录或复核理由。`reviewable --seat <席位>` 只返回对象、承重原因、已有 scope 与缺失 scope；开始复核时不要调用 `show <ref_id>` 查看原判断，也不要把 `show` 的输出交给复核上下文。
- **复核人 ≠ 作者**：`review` 拒绝 actor_id 或 reviewer 显示标识等于该目标任一结论作者的提交；
  独立复核须换一个已认证 actor 凭证（MCP principal）或不同 actor 标识，原结论与 reviewer 字段不改。
  运行期由架构/运维在数据根 `mcp/auth.json` 为独立复核 actor 单独发放凭证（同一服务支持多个
  Bearer token/principal；不共用作者 token，也不靠改 `reviewer` 显示名绕过）。
- 提交 `review` 后才对照原判断，说明维持或质疑的原因。`review` 自动触发派生产物重建，使复核记录与欠账状态可见。
- `review` 只接受真实存在且已有结论的条目；派生承重候选（单点候选、sole）属于待复核判断，也可先进入复核投影。

### 三个复核 scope

| scope | 挡住什么错 | 谁有资格 |
|---|---|---|
| `evidence` | 数字与原文不符、口径错配、摘录张冠李戴、来源等级与实质不符 | 能读披露原文的技术类／行研席位兼任；**不需要专家头衔** |
| `technical` | 工艺上不可能、替代周期判错、把「能做」当「在量产」、孤源判断错误；模型/负载约束上不可能、算法演进依赖或替代周期判错、把工程可行当已部署/已量产 | 该领域技术类专家（`technical`／`llm_compute`，`--specialty` 必填） |
| `structural` | 结构不自洽、与已核结论冲突、结论强度超证据等级 | 宏观研究者（`domain` 可空） |

`evidence` 是来源等级，不是核对动作。C 级来源可以既真实又不足格；A 级 10-K 也可以被引错口径（投片当位元）。判了等级不等于对过数字。

### 各 scope 的封闭清单

复核必须按清单给意见。超出清单范围的一律「无资格」，交回对应席位。没有清单的复核等于盖章，而 `reviews` 是 append-only，盖过的章擦不掉。

**`evidence`：只能质疑以下四类**

1. 原文数字、单位、期间与摘录或结论不一致。
2. 口径／分母错配（投片 vs 位元、单季 vs 累计、财年 vs 自然年、分母是谁）。
3. 引用对象错位（把 A 公司的披露挂到 B 公司，或张冠李戴的文档）。
4. 来源等级与实质不符（标 A 实为二手转述等）。

无资格判：这条关系是否成立、份额是否合理、结构该不该拆。

**`technical`：只能质疑以下四类**（涉及大模型算法/负载与芯片、数据中心能力的记录，工艺/架构/负载约束与以下边界同样适用）

1. 工艺上不可能（良率 / 线宽 / 层数 / 材料体系）。
2. 替代周期判错（`subst_level` 1–5 的分界）。
3. 把工程可行性当产能（能做 ≠ 在量产）。
4. 孤源／唯一来源判断错误（是否真的无可替代）。

无资格判：份额、客户关系、价格、结构自洽性。

**`structural`：只能质疑以下三类**

1. 结构自洽（上游投片/产能与下游出货/需求能否同时成立，上下游数量或单点归组是否矛盾）。
2. 与其它已核结论冲突（同一节点两条边矛盾）。
3. 结论强度超证据等级（`semi` / `opaque` 的证据不得进 core；证据不足也进 core 的强度错误）。

无资格判：技术细节、具体数字是否与原文一致。

verdict 沿用现有枚举：`uphold` / `challenge` / `insufficient`。`--reason` 必填；`challenge` 必须写清原核验人该重新查什么。

## 承重点与复核欠账

需要双尺度复核的集合**现算，不维护人工清单**：

```
承重 = core 条目 ∪ 单点候选 ∪ role=sole
```

- `core` 是证据 A/B/C 且已核验原文的条目（能力依赖与公司关系）；
- 单点候选由拓扑按能力归组现算；`sole` 来自 `capability_holders.role`。三者都是当前数据的函数，不靠一张会漂移的人工名单。
- **每个承重点必须覆盖至少 2 个不同的 `scope`，且其中至少 1 条是 `structural`。** 这是 warning／欠账口径，不拦写。
- 非承重点：单尺度复核 + 抽检。双复核一旦变成流水线，两个尺度都会退化成背书。

复核欠账由统一判断投影现算：`status` 报数，`graph.validate` 出 warning；欠账不改写数据、不阻止核验或复核写入。

**原文证据链覆盖是独立口径。** 当前知识表（`capability_edges` / `capability_holders` / `edges`）的每一行
至少绑定一条 `evidence_links`（raw 原件证据链）才算覆盖，按 `capability` / `holder` / `company` 三层现算。
`verify_queue.reason` 只是生成队列时的入队原因，已结论行保留在队列时会变旧，不能当实时欠账清单；
队列待核（`decision` 为空）与复核欠账（承重目标的 scope 覆盖）也都不等于「全部核对了原文」，
两者为 0 不代表没有原文证据链缺口。原文链缺口按层交回对应核验席（能力依赖—技术；能力持有／公司关系—行研）。

## 分批

存量按承重而非领域分批（宏观是横切的，无法按领域工作）。「一次性成本」不是放弃标准的理由——**关键不在批多小，在每批有没有封闭清单**。有清单，300 条也能做；没清单，15 条也是走过场。

| 批次 | 范围 | 尺度配比 | 完成判据 |
|---|---|---|---|
| B1 承重 | core ∪ 单点候选 ∪ sole | `technical` + `structural` | 每条 ≥2 个不同 scope 且含 1 条 `structural` |
| B2 能力依赖余量 | 未进 core 的 `capability_edges` + `capabilities` 行核验 | `technical` + `evidence` | 每条 ≥2 个不同 scope |
| B3 能力持有 | `capability_holders` 全量（`share` 待补） | `evidence` + `structural` | 每条有 `share` + `share_basis`，或 `sole` 附独家依据 |
| B4 公司关系 | `edges` + `shadow_edges` | `evidence` 全量 + `structural` 抽检 | evidence 全覆盖；抽检比例见「未定」 |

B3 的完成判据要硬：`role=primary` 这类标签在没有份额时是**不可证伪的断言**，与「暂无证据」无法区分。只有标签、没有份额的，不算核过。

## 机械约束

原则要落成可执行校验，不靠人记：

1. 权限唯一来源是 `experts/<type>/profile.toml`（全局专家类型）与 `domains/<domain>/responsibilities.json`（领域职责，引用专家 id + competency）；`ic/seats.py` 编译生效矩阵并校验表／字段／条件归属（`state_vars.var`、`predictions.tier_basis`、`assumptions.tier`）与核验／复核资格。`ic/content.py`、`ic/studio.py`、`ic/mcp.py` 与 `ic/desk.py` 不另维护一份权限表。
2. 写命令必须声明 `seat` 与运行期 `actor`（MCP 由凭证绑定 principal）；非法席位/actor 指派、越权字段、
   越权 scope、缺省 `specialty`（CLI 旧名 `--domain`）的 `technical` 复核都直接拒绝。
3. `reviews` 记录 `tier`、`scope`、`reviewer`、`reviewer_domain`（历史存储列名，语义是专长 specialty；`technical` 必填，`structural` 可空）等字段；`review` 只追加一行，不能修改任何判断字段。`actor_actions` 追加 actor/领域/专长/profile 版本，用于审计与切片质量看板。
4. 统一判断投影消费队列 decision、结构表 `last_verified` 与 `reviews`，供 `status`、`goals`、`reviewable`、校验与页面导出共用；承重欠账 = 未覆盖 `≥2 个不同 scope 且含 structural` 的承重点数。
5. `graph.validate` 输出复核欠账 warning；`status` 输出欠账计数；写回与复核自动发布派生产物。以上都只 warning／报数，不拦写。
6. **原件门禁。** `capture`（技术／行研可做）把原文原始字节不可变地存入 `raw/<raw_id>/`（内容哈希寻址 + `meta.json`），原件或 `meta` 被改动会被哈希发现。`promote` 必须引用存在的 raw 且摘录逐字可在其中找到（只做空白/不可见字符归一化）；缺失、对不上、无法抽取文本（扫描件/需密码 PDF、其它二进制）一律在写任何判断前拒绝；有文本层的 PDF 与其他文本原件同等可用（pdftotext 或 macOS PDFKit 抽取）。`evidence_links` append-only；`note` 保留摘要与 raw id 供人读。

## 不做什么

- **不按职级分层。** 上级不覆盖下级结论；修订已有 promote 结论须由对应核验席显式 `verify --revise` 并附新证据。
- **不为 14 个领域各写一份角色文档。** 专家类型只有一份全局 profile + 通用 playbook；领域差异落各自的 `responsibilities.json`、领域 `playbooks/<type>.md` 与 `sources.toml`；没有独到战术就不写。
- **不回填存量复核。** 没有历史复核的位置保持空，欠账按当前数据现算；不回填就是造数据。
- **不承诺「每个内容点 ≥2 角色」。** 承重点要求 ≥2 个不同 scope 且含 `structural`，其余单尺度 + 抽检。
- **不把复核做成修改原结论的后门。** 原结论只由核验席的新核验更新，复核永远 append-only。

## 未定

- **增量门禁。** 暂不设，只记欠账。代价是复核可能长期停留在一次性运动；后续是否对新核验设门禁未定。
- **宏观位的形态。** 边界已定（只做 `structural` 复核与口径建议，不写字段），但固定为 2 个 agent 实例还是由兼任专家承担仍未定。
- **B4 抽检比例。** 起手比例与后续按命中率如何调整未定。
