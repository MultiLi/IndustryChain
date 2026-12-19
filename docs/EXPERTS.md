# 专家角色与 M:N 维护

领域和专家类型是 M:N：同一个专家类型（如 `technical`）服务多个领域；同一个领域需要多类专家。
维护方式是拆成三层，**每层只写自己那一份，靠 id 引用而不是复制**：

| 层 | 位置 | 回答什么 | 变化频率 |
|---|---|---|---|
| 专家类型（全局） | `experts/registry.toml` + `experts/<type>/{profile.toml,playbook.md}` | 这类专家的方法、证据标准、可执行动作、复核资格、competency 清单与通用 playbook | 低（内核级契约，PR + `make ci`） |
| 领域职责（领域包） | `domains/<domain>/responsibilities.json` | 本领域的判断槽位归哪类专家、用哪个 competency；本领域承认的专长（specialty） | 中（随领域口径变更，PR + `make ci`） |
| 运行期指派 | 数据根 `work/actors.json`（`ic/actors.py` 管理，不入 git） | 哪个 actor 以哪类专家身份、服务于哪个领域/专长、是否激活 | 高（人员/agent 调度，不写仓内契约） |

生效权限 = 凭证/交界面声明席位 ∩ 运行期 actor 指派（`actor_id × expert_type × domain × specialties[] × active`）
∩ 全局专家 profile（动作与复核资格）∩ 领域职责（槽位归属与 competency）。
`ic/seats.py` 把全局 profile 与领域职责编译成既有权工作台消费的生效矩阵，因此 M:N 不会产生
M×N 份权限表；`ic/actors.py` 在每次写回时解析运行期指派并校验。

## 运行期 actor 控制面

文件在当前环境的 `<数据根>/<env>/work/actors.json`，属于高变更的调度数据，不进 git；
随环境隔离并受 prod 策展区只读守卫与备份保护（写入需显式 `IC_ALLOW_PROD_WRITE=1`）。

```json
{
  "version": 1,
  "domain": "ai-compute",
  "experts_registry_version": 1,
  "assignments": [
    {"actor_id": "tech-1", "expert_type": "technical", "domain": "ai-compute",
     "specialties": ["equipment", "material"], "active": true},
    {"actor_id": "research-1", "expert_type": "research", "domain": "ai-compute",
     "specialties": [], "active": true},
    {"actor_id": "macro-1", "expert_type": "macro", "domain": "ai-compute",
     "specialties": [], "active": true}
  ]
}
```

- `version` 是控制面格式版本；`domain` 与 `experts_registry_version` 显式钉住当前领域包与
  全局注册表版本，不匹配时 fail-closed 要求显式升级，不静默沿用旧指派。
- `(actor_id, expert_type, domain)` 唯一；`actor_id` 只允许小写字母/数字/下划线/点/连字符。
  `technical` 指派必须至少一个领域 `specialties`，其他类型可空；所有专长都必须属于当前领域包。
- **MCP 入口**：已认证凭证的 `principal` 就是 `actor_id`；凭证 `seats` 是席位上限，服务端写工具
  再按 actor 指派的 `expert_type/domain/specialties` 校验（`ic/studio.py` → `ic/content.py`）。
- **前端与 MCP 入口**：前端在页面右上角绑定 Studio 写入凭证（MCP token）后经同一 `/mcp` 调用 `studio_*`，
  凭证 `principal` 绑定为 `actor_id`，表单不再自报 actor/reviewer；读页面无需凭证但不可写。
  面向人的页面按任务、方向、指标与日期组织并折叠协议细节，不代表另一种权限，见 [WEB.md](WEB.md)。
- **CLI 兼容入口**：`python3 -m ic.desk` 无认证，`--actor`/`IC_ACTOR` 是显式自报标识；同样必须
  在控制面登记，否则拒绝。身份只用于防误用与追溯，不是安全边界。
- **专长选择**：指派只有一个专长时自动选中；多个专长时必须显式给 `specialty`
  （`technical` 的 `scope=technical` 仍要求显式领域专长）；不猜、不默认第一个。
- **落库归因**：每次成功写回（capture/verify/review/set/append/add/amend/decide）在同一事务
  向 `actor_actions` 追加 `action/actor_id/expert_type/domain/specialty/profile_version/
  expert_registry_version/tier/ref_id`。`runs.jsonl` 另记 `experts` 与 `actors` 内容指纹。
- **复核人 ≠ 作者**：`review` 同时比较 `actor_id` 与 `reviewer` 显示标识；任一命中该目标
  任一历史结论作者（新 `actor_actions` 或旧 `evidence_links`/`verify_queue`）就拒绝且不追加。
  独立复核须由不同 actor 凭证提交；无法换 actor 时只能报告分歧，不能盖章。
  一个 `principal` 只能有一条凭证；需要独立复核 actor 时用
  `python3 -m tools.mcp_auth add --principal <已指派 actor> --seats <seat>` 单独发 token
  （`auth.json` 支持单凭证旧格式与 `credentials` 数组多凭证格式），生产者的 token 不共用。

管理命令由架构/运维在目标数据根执行（写入遵循该环境守卫；prod 先 `make backup ENV=prod`）：

```bash
python3 -m ic.desk actors list --json
python3 -m ic.desk actors set tech-1 --expert technical --specialty equipment --specialty memory --json
python3 -m ic.desk actors set tech-1 --expert technical --specialty equipment --inactive --json
python3 -m ic.desk actors set research-1 --expert research --json
python3 -m ic.desk actors remove research-1 --expert research --json
python3 -m ic.desk actors bootstrap --from-ledger --json   # 首次迁移：从旧核验/复核台账推导，歧义项列 skipped
```

`actors bootstrap --from-ledger` 只读旧 `evidence_links`、`reviews`、`verify_queue` 推导；只接受
能确定专家类型与专长的项，歧义项（如仅有 evidence scope 的复核人）列入 `skipped` 交管理员决定，
不自动授予写权限。已有任何指派时拒绝 bootstrap，避免覆盖。

## 目录

```text
experts/                         # 全局，领域无关
├── registry.toml                # version + order（展示/报错稳定顺序）
├── technical/
│   ├── profile.toml             # 方法、动作、复核资格、competencies
│   └── playbook.md              # 通用方法（领域战术不写这里）
├── research/{profile.toml,playbook.md}
└── macro/{profile.toml,playbook.md}

domains/ai-compute/
├── responsibilities.json        # 只引用专家 id 与 competency id
├── playbooks/<type>.md          # 可选：本领域独到战术（没有就沿用全局）
├── sources.toml                 # 可选：本领域检索来源（按专家类型/专长提示）
└── ...                          # framework/enums/seed 等其他领域契约
```

`profile.toml` 字段：

- `version`、`id`、`name`、`owns`；`id` 必须与目录名一致。
- `writes`：是否允许写判断字段（`macro` 为 false，禁止被指派任何字段/核验归属）。
- `actions`：内核写动作里的通用授权（当前支持 `capture`、`decide_candidate`）。
- `review_scopes`：具备资格的复核 scope；`review_scopes_requiring_specialty` 必须是其子集。
- `competencies`：方法级能力清单（`id` / `name` / `desc`），全局唯一；领域职责只能引用这里声明过的 id。
- 同目录 `playbook.md`：该专家类型的**通用**方法底线，至少 40 字符，必须存在。

`experts/` 不含任何具体领域事实（表名归属、公司、指标、领域检索来源都不在这里）。
`domains/<domain>/responsibilities.json` 不含专家定义（无 `seats` / `competencies` / `playbook` 字段）。

## 领域职责矩阵 `responsibilities.json`

```json
{
  "version": 1,
  "experts_registry_version": 1,
  "specialties": ["equipment", "material", "foundry", "..."],
  "table_owners": {
    "capabilities": {"technical": "tech.capability_definition"},
    "capability_holders": {"research": "research.holder_share"}
  },
  "public_fields": ["source_expect", "note"],
  "public_field_owners": {
    "technical": "tech.public_annotation",
    "research": "research.public_annotation"
  },
  "field_overrides": {
    "edges.subst_level": {"technical": "tech.substitution_cycle"},
    "capability_edges.verifiability": {"research": "research.evidence_verifiability"}
  },
  "conditional": {
    "state_vars": {
      "column": "var",
      "owners": {
        "capacity": {"technical": "tech.capacity_metrics"},
        "inventory": {
          "technical": "tech.capacity_metrics",
          "research": "research.market_metrics"
        }
      }
    }
  },
  "actions": {
    "verify": {
      "capability": {"technical": "tech.verify_capability"},
      "holder": {"research": "research.verify_holder_company"},
      "company": {"research": "research.verify_holder_company"}
    }
  }
}
```

语义与约束（全部由 `ic/seats.py::validation_errors()` 校验，`arch_check` 与测试调用）：

- 所有 owner 值都是 `{专家 id: competency id}`：专家必须已在全局注册表；competency 必须在该专家
  profile 中声明；`writes=false` 的专家不能成为任何字段/核验归属。
- `table_owners` 必须覆盖全部可写表（`ic/content.py` 的可写集合），不能漏项默认放权。
- `field_overrides` 的 `表.列` 必须存在；优先级不变：公共字段 > 字段覆盖 > 条件行 > 表默认。
- `conditional` 的 `column` 必须是该表的枚举列，`owners` 必须**恰好覆盖该枚举全部取值**
  （例如 `state_vars.var`、`predictions.tier_basis`、`assumptions.tier`）；条件表的表级归属也必须存在。
- `specialties` 必须与当前领域 `layer` 枚举取值一致：它是**本领域内部**的专长标签，
  用于 `technical` scope 的复核资格；`layer` 仍是节点标签，但 `specialties` 是明确声明的权威列表。
- `actions` 在领域职责里只允许 `verify`，且必须覆盖内核三个核验层
  `capability / holder / company`；`capture`、`decide_candidate` 与 `review_scopes` 来自全局专家 profile。
- `experts_registry_version` 必须等于 `experts/registry.toml` 的 `version`：全局注册表升级版本时，
  领域包必须显式复核后升级，不会静默改变行为。

`review_scopes` 与 `review_domain_required` 不在领域职责里配置：由全局专家 profile 的
`review_scopes` / `review_scopes_requiring_specialty` 汇总导出。当前：

| 专家类型 | writes | 写动作 | 复核 scope | 需声明 specialty |
|---|---|---|---|---|
| `technical` | true | capture、decide_candidate | evidence、technical | technical |
| `research` | true | capture | evidence | — |
| `macro` | false | — | structural | — |

## 命名：领域、专长、专家类型

- **领域（domain）**：顶层知识世界，由 `IC_DOMAIN` 选择领域包（如 `ai-compute`）。
- **专长（specialty）**：领域内部的子方向，来自本领域 `responsibilities.json.specialties`
  （如 `memory`、`foundry`、`equipment`）。`technical` 复核必须声明专长。
  CLI 新参数 `--specialty`；`--domain` 保留为兼容别名。`reviews.reviewer_domain` 是历史存储列名，
  语义就是 specialty，为避免破坏策展数据不改列名。
- **专家类型（expert type）**：全局方法角色（`technical` / `research` / `macro`），
  由 MCP 工具 `seat` / CLI `--seat`（或 `IC_SEAT`）声明，并须与运行期 actor 指派一致。

## 新增不同类角色：先判层级，再改对应文件

“新增一种角色”可能落在四个不同层级；层级判错会把内容改动扩散成权限/契约改动。
先选层级，只改该层允许的文件，其余一律不动：

| 层级 | 是什么 | 例子 | 只改 | 不改 |
|---|---|---|---|---|
| 领域角色 / 方向 | 既有专家类型在某领域的一种身份方向，不是新专家类型也不是新专长 | `technical` 的大模型+算力方向 | 在 `domains/<domain>/playbooks/<expert_type>.md` 现有角色 playbook 里扩充内容（方法、口径、判读边界） | `experts/`（不新增 type/profile、不改 registry/版本）；领域 `enums.json`、`responsibilities.json`、`framework.json`、`pack.toml`、`sources.toml`；docs/skill/测试/代码/前端 |
| 领域专长（specialty） | 本领域内部的子方向标签，与 `layer` 枚举一致，可参与 actor 授权、看板切片与 `technical` 复核 | `memory`、`foundry`、`equipment` | `domains/<domain>/enums.json`（`layer`）、`responsibilities.json`（`specialties` 并升 `version`）、`framework.json`（`enum_labels.layer`、`hints.layer_to_kind`）；必要时 `sources.toml`、现有 `playbooks/<type>.md` 与对应文档/测试 | 全局 `experts/`（不新增 expert type、不升 registry `version`、不改 `experts_registry_version`）；不把新专长硬编码进代码/前端 |
| 全局专家类型 / 内容席位 | 全局方法角色：方法、动作、复核资格、competency 与通用 playbook | `technical`、`research`、`macro`（预留 `finance`、`policy`） | 新增 `experts/<type>/profile.toml` + `playbook.md`；`experts/registry.toml` 登记 `order` 并升 `version`；同步各领域 `responsibilities.json.experts_registry_version` 与该类型实际承担的槽位/动作；同步 `docs/COLLAB.md`、`docs/EXPERTS.md`、`docs/DOMAIN.md` 与测试 | 不把新席位伪装成领域 `specialties`/`layer`；不改内核表结构、证据纪律与派生规则；未注册前不得在 `work/actors.json` 指派 |
| 运行期 actor 指派 | 谁以哪类专家身份上岗 | `ic.desk actors set tech-1 --expert technical --specialty memory` | 数据根 `<IC_DATA_ROOT>/<env>/work/actors.json`（`ic.desk actors set/remove`，不入 git） | `experts/`、`domains/`、代码、测试与文档契约 |

操作顺序：

1. 默认先考虑「领域角色 / 方向」：例如“大模型+算力专家”就是 `technical` 在 `ai-compute`
   的一种方向——只扩充 `domains/ai-compute/playbooks/technical.md`，不改任何契约、枚举、版本、
   职责矩阵、来源、文档、skill、测试或代码。
2. 只有确实需要新的 `specialty`/`layer` 标签时才走「领域专长」：只改该领域包并按 `make ci` 校验。
3. 只有确实需要独立的方法角色/席位时才走「全局专家类型」：profile/playbook → registry `order`+`version`
   → 所有领域 pin/职责 → 文档/测试 → `make ci` + PR。已有领域未引用它前其权限不变。
4. 人员/agent 上岗只走「运行期 actor 指派」，不改仓内契约。

拿不准属于哪一层时先问，不要先动契约或扩改无关文件。

## M:N 的维护规则

1. **新增领域**：写 `domains/<new>/responsibilities.json`，引用已有专家 id 与 competency；
   写本领域 `playbooks/<type>.md` / `sources.toml`（按需，仅在有领域战术时）。不改 `experts/`。
2. **新增专家类型**：在 `experts/` 新建 `<type>/profile.toml` + `playbook.md`，登记到
   `experts/registry.toml` 的 `order`，升 `version` 并同步各领域包的 `experts_registry_version`
   （以及新类型要参与的职责规则）。已有领域未引用它前，其权限不变。
3. **改领域归属**：只改该领域 `responsibilities.json`，不改专家 profile；若需要新的 competency，
   先给对应专家类型在全局 profile 里补充 competency（方法级能力，不带领域事实）。
4. **人员/agent 调度**：用 `ic.desk actors set/remove` 维护数据根内
   `(actor_id, expert_type, domain, specialties[], active)`，不改领域职责与专家 profile。
   每次写回由 `actor_actions` 保留 `actor_id + expert_type + domain + specialty +
   profile_version + expert_registry_version`；MCP 的 `actor_id` 来自已认证 principal。
5. **版本**：专家 profile 与注册表 `version` 表达方法语义变化；领域包 `experts_registry_version`
   显式钉住兼容版本，`responsibilities.json.version` 表达职责矩阵自身变化。
6. **防漂移**：`ic/seats.py::validation_errors()` 在 `make arch` 与单测中强制引用合法、覆盖完整；
   `tests/test_experts.py` 锁住语义边界；合成领域包端到端测试验证另一套词表/职责可在不改 Python 下运行。

## Playbook 分层

- 全局：`experts/<type>/playbook.md` —— 跨领域通用的方法底线与禁区。
- 领域：`domains/<domain>/playbooks/<type>.md` —— 只写该领域独到的判读陷阱、口径阈值与战术；
  没有就用全局版。不要为每个 `(领域, 专家)` 组合复制一份通用文本。
- 领域：`domains/<domain>/sources.toml` —— 可选的检索来源清单（`id/title/url/purpose`，
  可选 `kind/expert_types/specialties/notes`）；只指向公开入口或一手披露页，不是事实结论，
  也不自动抓取；`technical` 有专长时可据此收窄来源。`domain.sources_for(expert_type, specialty)`
  是唯一读取口径，MCP `studio://schema/manifest` / `ic.desk agent --json` 的 `playbooks`
  会给出全局路径、领域路径与适用来源。
- 领域 `playbooks/` 下文件名只能是已注册的 `<type>.md`；正文至少 40 字符，未知类型/过短文件
  让 `make arch` 硬失败。`sources.toml` 校验版本、必需字段、http/https URL、唯一 id 与专长子集。

## 预留专家类型（尚未注册，不产生权限）

不为“可能会用到”提前注册空角色；等触发条件满足再走专家注册表 PR：

- `finance`：当现金流、资本开支强度、单位经济性等财务判断成为需要独立核验的**判断槽位**
  （写入判断表/影响核心结论），且 `technical`/`research` 的 competency 无法无越权容纳时启用。
- `policy`：当出口管制、补贴、法规等政策约束成为独立的结构判断槽位，并需要独立来源等级与
  复核尺度时启用。

启用时在 `experts/` 新建 `<type>/profile.toml` + `playbook.md`、登记 `registry.toml` 并升版本，
同步各领域 `responsibilities.json.experts_registry_version` 与职责矩阵；未注册前不在
`work/actors.json` 指派、不新增本领域槽位。
