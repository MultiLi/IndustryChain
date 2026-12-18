# 领域包（Domain Pack）

内核是领域无关的知识引擎：分层、可核验、可证伪、原件锚定、席位分工与只读发布。
**领域包**是一个领域自己的契约：词表、规则权重、口径说明、职责矩阵（引用全局专家类型）与合成种子。
同一份内核代码通过 `IC_DOMAIN` 加载不同领域包，不改 Python。

## 目录与边界

```text
domains/
└── ai-compute/              # 默认领域包（既有 AI 算力链，行为与此前一致）
    ├── pack.toml            # 身份：id / name / version / description
    ├── enums.json           # 词表：layer、edge_type、capability_kind、state_var、state_basis…
    ├── framework.json       # 分层定义、核验优先级权重、分桶、传导语义、口径说明与标签
    ├── responsibilities.json # 领域职责：判断槽位 → 全局专家 id + competency（不复制专家定义）
    ├── playbooks/<type>.md  # 可选：本领域独到的检索/判读战术；缺失回退全局通用 playbook
    ├── sources.toml         # 可选：本领域来源清单（URL 入口/用途/适用专家类型与专长）
    ├── ROADMAP.md           # 可选：本领域路线与判断任务（不写进通用 roadmap）
    └── seed.json            # 合成种子：仅 test 沙盒使用，绝不进 prod
```

**可配置（改包即可）：**

| 位置 | 内容 |
|---|---|
| `enums.json` + `framework.enum_labels` | 领域词表取值与中文标签：`layer`、`capability_kind`、`edge_type`、`state_var`、`state_basis` 等 |
| `framework.tiers[].queue_weight`、`name`、`stability`、`strategy` | 各知识层名称、说明与核验预算权重 |
| `framework.priority` | `formula`、`subst_weight`、`reach_cap`、`verifiability_weight`、`role_weight`——核验队列排序**只读这里** |
| `framework.buckets` | `core_evidence`/`shadow_evidence` 证据分桶、`non_flow_types` 非流边类型、`hard_relations`/`soft_relations` 关系分类、`sole_roles` 唯一来源角色、`single_point_threshold` |
| `framework.hints.layer_to_kind` | 候选能力起草时的 layer → kind 提示 |
| `framework.rules` / `pipeline` / `principle` / `field_notes` / `subst_meaning` | 框架页、工作台与报告的说明与口径 |
| `responsibilities.json` | 判断槽位 → 全局专家类型 + competency、`specialties` 列表（如 `ai-compute` 的 `technical` 专长含 `llm_compute` 大模型+算力）、核验层归属；可写表/字段/条件覆盖由 `ic/seats.py` 校验。专家类型本身在全局 `experts/`，见 [EXPERTS.md](EXPERTS.md) |
| `playbooks/<type>.md` / `sources.toml` | 可选的领域战术与检索来源；`ic/domain.py` 校验未知类型、过短正文、非法来源字段/URL/专长；`agent` 清单给出全局+领域路径及适用来源 |
| `seed.json` | 该领域的最小自洽合成样本，供沙盒预览与一致性测试 |

**内核稳定（不能只靠改包）：**

- 专家类型（`technical / research / macro`）的方法、动作、复核资格与 competency 在全局 `experts/`，所有领域共享；领域包只引用 id，不复制定义。
- 表结构与列定义在 `ic/tables.py`；六类知识层 id 固定为 `capability / holder / company / state / self / fin`，
  领域包改其名称、说明与权重，不改 id 与承载表。
- 证据纪律（raw 原件锚定、append-only、复核不覆盖、prod 只读、发布只重建派生区）不可由领域包关闭。
- 核验动作 `capability/holder/company` 与复核 scope `evidence/technical/structural` 是内核流程；
  `responsibilities.json` 配置哪个领域槽位归哪类专家，但不新增流程原语。
- 关系语义由 `hard_relations` / `soft_relations` 分类驱动传导、单点与承重；若领域需要
  「概率关联」等新的推理原语，那是内核变更，必须带代码、测试与文档一起提交。

**一个数据根只绑定一个领域包。** 数据仍在代码仓外；非默认领域必须显式设置独立的
`IC_DATA_ROOT`，否则拒绝启动——防止换包后误读/误写另一个领域的判断资产。
`IC_DOMAIN_DIR` 只供开发与一致性测试指向仓内固定夹具。

## 新增一个领域包

1. 复制 `domains/ai-compute/` 为 `domains/<id>/`，改 `pack.toml` 的 `id`（与目录名、`IC_DOMAIN` 一致）与 `version`。
2. 改词表与标签、`priority` 权重、`buckets` 分类、说明与 `hints`；写 `responsibilities.json`：
   `specialties` 与 `layer` 枚举对齐，引用全局 `experts/` 已有的专家与 competency，条件归属覆盖新枚举全部取值。
   需要新的方法级 competency 时先改对应全局专家 profile（并升注册表 version）；需要新领域战术时写 `playbooks/<type>.md`。
3. 写该包的合成 `seed.json`（只允许 store 库的表；每行按 `ic/tables.py` 列顺序排列）。
   不要放真实判断资产进仓。
4. 用独立数据根跑通：

```bash
export IC_DOMAIN=<id> IC_DATA_ROOT=/tmp/ic-<id>
IC_ENV=test IC_TEST_SANDBOX=boot python3 tools/seed_env.py test
IC_ENV=test IC_TEST_SANDBOX=boot python3 -m ic check
IC_ENV=test IC_TEST_SANDBOX=boot python3 -m ic run-all
IC_ENV=test IC_TEST_SANDBOX=boot python3 -m ic.desk publish --json
```

5. 正式数据放在该领域自己的数据根下；首次上线前先在 `IC_ENV=test` 的沙盒里校准权重与种子。
   领域包是仓内契约，修改必须走 PR + `make ci`，内容席位不能改包。

## 一致性测试

`tests/test_domain_pack.py` 是「只改配置」的验收门：

- `tests/fixtures/domains/biopharma-cdmo/` 是一个**非 AI** 的合成领域包（生物医药 CDMO，纯测试夹具、非产业事实）。
- 它在不改任何 Python 的情况下通过 `seed → ic check → arch_check → ic run-all → publish`。
- 断言覆盖：新词表（`biotech/api/cmo/fill_finish/clinical`、新 `state_var`/`state_basis`）、
  新标签与层级名进入前端导出；`non_flow_types=["license","equity"]` 下拓扑报告与单点/承重按包排除；
  核验队列每个 `priority` 逐项等于按包内权重手算的值（旧的硬编码常量若残留，测试必红）；
  包内 `responsibilities.json` 把新变量 `backlog` 归给 research（引用全局 research 的 `research.market_metrics`），
  technical 写入被拒；`runs.jsonl` 记录 `domain`、pack 指纹与全局 experts 注册表指纹。

## 当前边界

- 已配置化：核验排序、证据分桶、非流边类型、硬/软关系分类、唯一来源角色、单点阈值、
  layer→kind 提示、领域职责与条件归属、专长列表、可选 playbook/sources、种子。
- 专家角色 M:N：全局 `experts/` + 领域 `responsibilities.json` 编译生效矩阵；运行期 actor 指派在
  数据根 `work/actors.json`（`ic/actors.py`），按 `(domain, expert_type, specialty)` 的 goals
  切片与质量看板由 `ic/workboard.py` / `ic.desk board` / `web-public/data/board.json` 提供。
  `actor_actions` 记录 actor 与 profile 版本；MCP principal 绑定 actor_id，复核人不得是作者。
- 后续：部分深度前端视图仍有语义字面量（`requires`、阈值常量、`sole` 样式与领域文案），
  需要继续统一改为读 `framework.buckets` / `enum_labels`；多领域数据根的显式命名与迁移工具；
  pack 版本升级的结论兼容策略。
- 运行归因：`runs.jsonl` 每条记录带 `domain`、`pack`、`experts`、`actors` 指纹；
  `web-public/data/framework.json` 的 `domain` 字段带包身份与指纹。
