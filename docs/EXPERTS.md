# 专家角色与 M:N 维护

领域和专家类型是 M:N：同一个专家类型（如 `technical`）服务多个领域；同一个领域需要多类专家。
维护方式是拆成三层，**每层只写自己那一份，靠 id 引用而不是复制**：

| 层 | 位置 | 回答什么 | 变化频率 |
|---|---|---|---|
| 专家类型（全局） | `experts/registry.toml` + `experts/<type>/{profile.toml,playbook.md}` | 这类专家的方法、证据标准、可执行动作、复核资格、competency 清单与通用 playbook | 低（内核级契约，PR + `make ci`） |
| 领域职责（领域包） | `domains/<domain>/responsibilities.json` | 本领域的判断槽位归哪类专家、用哪个 competency；本领域承认的专长（specialty） | 中（随领域口径变更，PR + `make ci`） |
| 运行期指派（后续） | 控制面 / 数据根（不在本 PR） | 哪个 actor 以哪类专家身份、服务于哪个领域/专长、是否激活 | 高（人员/agent 调度，不写仓内契约） |

生效权限 = 全局专家 profile（动作与复核资格）∩ 领域职责（槽位归属与 competency）∩ 运行期指派（后续）。
`ic/seats.py` 把前两者编译成既有权工作台消费的生效矩阵，因此 M:N 不会产生 M×N 份权限表。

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
  由 `--seat` 或 `IC_SEAT` 声明。

## M:N 的维护规则

1. **新增领域**：写 `domains/<new>/responsibilities.json`，引用已有专家 id 与 competency；
   写本领域 `playbooks/<type>.md` / `sources.toml`（按需，仅在有领域战术时）。不改 `experts/`。
2. **新增专家类型**：在 `experts/` 新建 `<type>/profile.toml` + `playbook.md`，登记到
   `experts/registry.toml` 的 `order`，升 `version` 并同步各领域包的 `experts_registry_version`
   （以及新类型要参与的职责规则）。已有领域未引用它前，其权限不变。
3. **改领域归属**：只改该领域 `responsibilities.json`，不改专家 profile；若需要新的 competency，
   先给对应专家类型在全局 profile 里补充 competency（方法级能力，不带领域事实）。
4. **人员/agent 调度**：后续控制面以 `(actor_id, expert_type, domain, specialties[], active)` 指派；
   不改领域职责与专家 profile。落库记录要同时保留 `actor_id + expert_type + domain + specialty +
   profile_version`，历史结论才可解释。当前仍是 `--seat` 自报席位，尚无 actor 控制面。
5. **版本**：专家 profile 与注册表 `version` 表达方法语义变化；领域包 `experts_registry_version`
   显式钉住兼容版本，`responsibilities.json.version` 表达职责矩阵自身变化。
6. **防漂移**：`ic/seats.py::validation_errors()` 在 `make arch` 与单测中强制引用合法、覆盖完整；
   `tests/test_experts.py` 锁住语义边界；合成领域包端到端测试验证另一套词表/职责可在不改 Python 下运行。

## Playbook 分层

- 全局：`experts/<type>/playbook.md` —— 跨领域通用的方法底线与禁区。
- 领域：`domains/<domain>/playbooks/<type>.md` 或 `sources.toml` —— 只写该领域独到的检索来源、
  口径阈值与战术；没有就回退全局版。不要为每个 `(领域, 专家)` 组合复制一份通用文本。
