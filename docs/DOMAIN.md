# 领域包（Domain Pack）

内核是领域无关的知识引擎：分层、可核验、可证伪、原件锚定、席位分工与只读发布。
**领域包**是一个领域自己的契约：词表、规则权重、口径说明、席位矩阵与合成种子。
同一份内核代码通过 `IC_DOMAIN` 加载不同领域包，不改 Python。

## 目录与边界

```text
domains/
└── ai-compute/              # 默认领域包（既有 AI 算力链，行为与此前一致）
    ├── pack.toml            # 身份：id / name / version / description
    ├── enums.json           # 词表：layer、edge_type、capability_kind、state_var、state_basis…
    ├── framework.json       # 分层定义、核验优先级权重、分桶、传导语义、口径说明与标签
    ├── seats.json           # 席位与字段归属（含 state_vars.var 等条件归属）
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
| `seats.json` | 席位名称、表与字段归属、按 `state_vars.var` 等条件归属、复核 scope 资格 |
| `seed.json` | 该领域的最小自洽合成样本，供沙盒预览与一致性测试 |

**内核稳定（不能只靠改包）：**

- 表结构与列定义在 `ic/tables.py`；六类知识层 id 固定为 `capability / holder / company / state / self / fin`，
  领域包改其名称、说明与权重，不改 id 与承载表。
- 证据纪律（raw 原件锚定、append-only、复核不覆盖、prod 只读、发布只重建派生区）不可由领域包关闭。
- 核验动作 `capability/holder/company` 与复核 scope `evidence/technical/structural` 是内核流程；
  `seats.json` 配置谁拥有哪些表和 scope，但不新增流程原语。
- 关系语义由 `hard_relations` / `soft_relations` 分类驱动传导、单点与承重；若领域需要
  「概率关联」等新的推理原语，那是内核变更，必须带代码、测试与文档一起提交。

**一个数据根只绑定一个领域包。** 数据仍在代码仓外；非默认领域必须显式设置独立的
`IC_DATA_ROOT`，否则拒绝启动——防止换包后误读/误写另一个领域的判断资产。
`IC_DOMAIN_DIR` 只供开发与一致性测试指向仓内固定夹具。

## 新增一个领域包

1. 复制 `domains/ai-compute/` 为 `domains/<id>/`，改 `pack.toml` 的 `id`（与目录名、`IC_DOMAIN` 一致）与 `version`。
2. 改词表与标签、`priority` 权重、`buckets` 分类、说明与 `hints`；`seats.json` 的条件归属键必须与新 `state_var` 对齐。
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
  包内 `seats.json` 把新变量 `backlog` 归给 research，technical 写入被拒；`runs.jsonl` 记录
  `domain` 与 pack 指纹。

## 当前边界（第一步已完成，后续见路线）

- 已配置化：核验排序、证据分桶、非流边类型、硬/软关系分类、唯一来源角色、单点阈值、
  layer→kind 提示、席位条件归属、种子。默认 `ai-compute` 包行为与升级前一致。
- 后续：前端视图里仍有一些语义字面量（`requires`、阈值 4、`sole` 样式、写死的证据/关系筛选项）
  与 AI 叙事文案，需要统一改为读 `framework.buckets` / `enum_labels` / 领域文案；
  多领域数据根的显式命名与迁移工具；pack 版本升级的结论兼容策略。
- 运行归因：`runs.jsonl` 每条记录带 `domain` 与 `pack` 指纹，`web-public/data/framework.json`
  的 `domain` 字段带包身份与指纹。
