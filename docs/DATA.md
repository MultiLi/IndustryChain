# 数据模型、口径与字段规范

本文是数据层的参考手册：存储分层、能力依赖的策展口径、能力注册与调度、核验队列、
完整硬规则、字段规范与评分标准。角色与复核分工见 [COLLAB.md](COLLAB.md)；
环境、沙盒与交付见 [WORKFLOW.md](WORKFLOW.md)。

## 数据在代码仓之外

数据与产物全部落在**代码仓之外**的数据根（`IC_DATA_ROOT` 可覆盖，实际位置用 `make env` 查看）。
代码仓只留代码与契约；切分支、rebase、`git clean`、worktree 切换都碰不到判断资产。
`prod/` 是唯一正式环境；每个开发 feature/worktree 在 `test/<sandbox-id>/` 拥有独立隔离沙盒
（合成种子，不复制 prod）。

### 存储分层（按“谁写、能否重建”划分，不按数据种类）

| 层 | 路径（相对数据根） | 谁写 | 可否重建 | prod 写入 |
|---|---|---|---|---|
| 原始凭证 | `raw/` | 内容席位经 `desk capture`（程序写入） | 不可（不可变原件） | 可（非判断资产，不需放行开关） |
| 人工策展 | `data/store.sqlite`（curated 知识表 + 工作台队列表） | 人／工作台 | 不可（判断资产） | **默认只读** |
| 派生库 | `derived/` | 程序 | **随时可删重建** | 可 |
| 前端导出 | `web-public/data/` | 程序 | 可重建 | 可 |
| 分析产物 | `marts/` | 程序 | 可重建 | 可 |
| 人读报告 | `reports/` | 程序 | 可重建 | 可 |
| 执行日志 | `runs/` | 程序 | append-only | 可 |

结构化数据统一在 SQLite：`data/store.sqlite` 是唯一真源（curated 知识表、财务表与工作台队列），
`marts/marts.sqlite` 存派生分析表，`derived/graph.sqlite` 是视图缓存（可删重建）。
派生库是缓存不是资产。分析一律读派生库，避免各能力各自解析导致口径漂移。

领域包（`domains/<domain>/`）定义词表、规则权重、席位矩阵与口径说明，属仓内契约、不分环境；
同一数据根只绑定一个领域包。详见 [DOMAIN.md](DOMAIN.md)。

`raw/` 按原文字节的内容哈希寻址：`raw/<raw_id>/original.<ext>` + `meta.json`（来源、抓取时间、哈希、
媒体类型、捕获席位），写入后不可变；重复捕获同一内容幂等，不覆盖首次凭证。它是核验的锚点，已纳入
`make backup`（`BACKUP_TARGETS` 含 `raw`）。`data/store.sqlite` 的 `evidence_links` 表记录
raw → 判断的证据链。

**所有数据读写经 `ic/store.py` / `ic/tables.py`。** SQLite 连接只经 `store.open_db` 打开
（只读连接 `mode=ro`，写连接先过 prod 只读守卫）：`data/store.sqlite` 是判断资产，仓外无版本历史，
覆盖即丢失，因此 prod 下写入需显式 `IC_ALLOW_PROD_WRITE=1`。`make arch` 会拦住绕过 store 的
文件写入、直接 `sqlite3.connect` 与重新引入 CSV 读写。详见 [WORKFLOW.md](WORKFLOW.md)。

可回溯性不靠 git 历史，靠 `runs.jsonl` 里每条记录的**输入指纹**——它回答“这个结论基于哪版数据”。

## 能力依赖的策展口径

候选能力从现有公司关系边的 `item` 抽取（`capability.seed_candidates`，只提议不落库），
它本身就是“被供给的东西”，不是能力清单。落库时按四条判据过了一遍：

- **公司名、产品型号、商业合同不是能力。** `AWS 算力供应`、`Azure 算力供应`、`算力租赁`、
  `云算力` 合成一个「AI 算力服务」；`GPU 供应`/`TPU 供应` 是设计能力的产出，退回 `gpu-design`/`asic-design`
  （采购关系留在公司关系层）；`核电 PPA` 直接拒绝——购电合同不构成物理能力，依赖由「电力供应」承载。
- **同一能力的代际差异进 `spec`，不另立节点。** `EUV 光刻机` 与 `EUV/High-NA 光刻机`、
  `HBM`/`HBM3E`/`HBM3E-HBM4` 各自合并，代际写在 `spec` 里。分列会让上游（蔡司光学、DRAM、测试机）
  在图上出现两条一模一样的依赖，传导结果却是两份。
- **复合项拆开，不整体接受。** `沉积/刻蚀/CMP 设备`、`电源与散热`、`液冷与配电` 各拆成两条独立能力——
  沉积是加法、刻蚀是减法，散热与配电可以分别短缺，合并后一条断供会同时点亮两处，看似保守实则失真。
- **按传导边界拆路线，不按厂商拆。** 晶圆代工拆成 `foundry-leading`（EUV 路线）与 `foundry-mature`（DUV 路线）：
  若合成一个节点，“EUV 断供 → 海光失联”会被算出来，而海光在中芯走的是 DUV。

代价是能力节点里有一部分是“单持有者能力”（`euv-optics` 只有蔡司），这在能力依赖层是正常的：
能力可以只有一个持有者，但节点描述的是能力，不是那家公司。

## 能力注册与调度

`capabilities.toml` 是“这个系统会什么”的唯一真源。每个能力声明
`kind / inputs / outputs / depends_on / schedule / status`。
未知字段、缺必填字段、id 重复、依赖成环、产物命名空间非法——全部在加载时硬失败。

```
python3 -m ic list          # 全部能力
python3 -m ic show <id>     # 能力契约与产物存在性
python3 -m ic deps          # 依赖拓扑顺序
python3 -m ic run <id>      # 执行单个能力
python3 -m ic run-all       # 按依赖顺序执行全部 active 能力
python3 -m ic check         # 只跑校验
```

每次执行写 `runs/runs.jsonl`：时间、能力、**输入指纹**、耗时、状态、产出统计。
输入指纹让“这个结论基于哪版数据”可回溯。

新增能力的步骤：

1. 在 `capabilities.toml` 声明（`make arch` 会校验 entry 可导入、命名空间合法、依赖无环）；
2. 在 `ic/capabilities/` 实现 `run(ctx) -> dict`；
3. 读写数据一律用 `store` 或 `tables`（后者已委托 store）；
4. 补 `tests/`，在 feature 沙盒验证后跑 `make ci`。

能力实现里不允许藏隐式逻辑，不得绕过 store 直接写文件；不得横向引用其他能力、不得硬编码路径、
不得写 run log（`make arch` 会拦直接 `sqlite3.connect` 或重新引入 CSV 的写法）。

## 人机协作：核验流程

核验是项目最贵的一笔开销，预算按稳定性分配：

```
provisional 边 / 复验到期的边
   ↓ graph.verify_queue
data/store.sqlite#verify_queue  ← 人工填 evidence_excerpt / reviewer / decision
   ↓ 核对原文后回填 last_verified + note（证据摘录）
core 边（自动移出队列）
```

优先级口径：

```
priority = 层权重（能力依赖 +1000 / 能力持有 +500 / 公司关系 +0）
         + 不可替代性 × 100
         + 可核验性（disclosed +60 / semi +30 / opaque +0 / 未登记 +0）
         + min(下游可达, 20)
```

- **层权重**：能力依赖一次核验管多年，公司关系按季度变化且最易被公开信息覆盖。能力持有关系按季度到年
  变化，但它决定「某能力断供后谁能补位」，错一条传导就错一片，故排在能力依赖之后、公司关系之前。
- **不可替代性**：能力依赖与公司关系用边的 `subst_level`；能力持有不是供给依赖，没有这个字段，
  改用 `role` 折算（sole 500 / primary 300 / 其余 100）——`sole` 错一条，该能力的单点判定
  整个翻转。能力持有的 `subst_level` 列留空，不虚构。
- **可核验性**：私有公司无公开披露，把它排在有强制披露的边之前是浪费预算。
- **下游可达封顶 20**，只做同分排序。旧公式（不可替代性×10 + 下游可达）让链长当关键性，
  把无公开披露的蔡司 SMT 顶到了 ASML→台积电 之前。

重跑**不覆盖人工字段**。已核验且未过复验周期的记录自动移出队列；`verify_by` 过期的以
`reason=expired` 重新入队。

能力依赖由 `capability.seed_candidates` 启动：从现有公司关系边的 `item` 抽取候选能力，
**只提议不落库**，输出 `data/store.sqlite#capability_candidates`，由人做接受/合并/拆分/拒绝的判断。
判决落点写在各行的 `capability_id` 或 `merge_into`；重跑只保留人工字段，不会覆盖判断。
实时判决进度、缺理由的行数看 Studio MCP 的 `studio_status` 或兼容命令 `ic.desk status`，不写死在文档里。

## 规则（硬约束）

1. **增量信息只改状态观测，不改结构。** 新闻、研报、传闻不得新增边、不得修改能力依赖，
   只能写 `status_log`（定性状态）与 `state_vars`（定量观测），且归行研登记。状态变化不得直接改结构表的
   `status` 列——那样没有来源、无法复核、无法回溯。校验会拦住这种绕过。
2. **证据分级决定归属。** A/B/C 进核心表；D/E 进 `shadow_edges` 表。校验拦截泄漏。
3. **无核验不升级。** `last_verified` 为空的边是 provisional，只可用于拓扑推断，不得用于定量结论。
   `promote` 还必须锚定一条 `raw/` 原件并登记 `evidence_links`；查不到原文用 `hold`，不要凭记忆重打摘录。
4. **真单点判据 = `subst_level` ≥4 且 `alt_suppliers` 为空，按能力归组。** 同一上游卖给 N 个客户是
   1 个断点、N 个受害者，按边计数等于用客户数量冒充关键性。不用图路径推断替代关系——
   割边数量是建模完整度的函数，不是产业事实。
5. **方向约定。** `src` = 上游供给方，`dst` = 下游使用方。断供传导 = 从上游沿边向下游可达。
6. **可替代性由人工判断**，不由脚本推断。
7. **不虚构数字。** `strength` / `share` 由行研专家填写，必须来自实际披露，且必须同时写
   `strength_basis` / `share_basis`。
8. **节点 id 稳定。** 改名不改 id；`region` 用中文区域名，不使用国家代码。
9. **文件缺失即报错；核心表为空即报错。** 空表几乎必然是文件截断或写坏，不当合法状态放行。
10. **适配不等于采购，投钱不等于供货。** `compat` 与 `capital` 边不参与任何拓扑推断。
    模型能在某芯片上跑、股东能撤资，都不改变物料来源，因此不进割边、传导与单点判定。
11. **“已否认”与“尚未证实”必须分开。** 影子边 `status=refuted` 必须写明由谁在何时否认。
12. **影子边同样禁止自环。** “主体自身的约束或行为”不是边，应写进该节点的 `note`。
13. **能力与公司分离。** 能力节点描述“能做什么”，公司是能力的持有者。公司会死、会并购、会转产，
    能力不会——建在公司上的图会持续腐烂。
14. **`enables` 与 `substitutes` 不构成硬依赖**，不参与传导与单点判定（与 `compat` 同理）。
15. **时间常数是预测的前提。** 缺 `lead_time_months` 只能推方向，推不出时间窗。
16. **核验有失效期。** `verify_by` 过期的边重新入队。没有失效期的核验，久了等于没核验。
17. **预测必须可证伪。** `falsifier` 必填。没有证伪条件的预测不是预测，是立场。
18. **承重假设必须显式列出。** 技术路线切换是唯一能一次性作废积累的事件。
19. **缓冲参数不可省。** 物理依赖存在 ≠ 商业影响兑现；中间有库存、长协、产能预留、双源策略。

## 字段规范

### 公司关系（`company`）

由行研专家主笔；其中 `edges.subst_level`、`edges.alt_suppliers` 两个技术字段由技术专家修订，
`source_expect` / `note` 是技术／行研可补的公共注释（宏观只读），`evidence` 等级与 `verify_by`
随公司关系核验席（行研）。

`data/store.sqlite#nodes`
`id, name, name_zh, layer, segments, region, listed, ticker, role, last_verified, note`

`data/store.sqlite#edges`
`id, src, dst, type, item, subst_level, alt_suppliers, evidence, strength, strength_basis, status, source_expect, last_verified, note, verifiability, verify_by`

- `type`：`tech` 技术/工艺/设备/软件/IP｜`supply` 物料/产能/代工/封测/存储｜`infra` 基础设施｜`capital` 股权/补贴｜
  `compat` 模型或软件已适配某芯片/平台
- `alt_suppliers`：已知替代来源节点 id，`;` 分隔。为空表示“未登记”，不等于“不存在替代”。
- `source_expect`：该边应查的出处类型，核验时用于定位。
- `last_verified`：填入即表示已核对原文，**必须在 `note` 留下证据原文摘录**。
- `verifiability`：可核验性，`disclosed` 有强制披露可查｜`semi` 需交叉推断｜`opaque` 无公开披露。
  由人判断，不由脚本推断；留空表示未登记。
- `verify_by`：复验到期日（ISO 日期）。

`data/store.sqlite#shadow_edges`
`id, src, dst, type, item, evidence, claim_source, claim_date, status, promoted_to, note`

`status`：`watch`｜`corroborated` 已被 A/B 级印证｜`refuted` 已证伪｜`promoted` 已升级（`promoted_to` 填核心边 id）。
**预期差来源**：`claim_date` 到 `promoted` 的时滞即市场认知领先期。

`data/store.sqlite#buffers`
`id, edge_id, inventory_months, contract_cover_months, dual_source_ratio, evidence, source_expect, last_verified, note`

### 能力依赖（`capability`）

能力元数据与 `spec`、能力边（含 `alt_capabilities`、`lead_time_months`）、候选能力判决与缓冲参数归技术专家；
`capability_edges.verifiability` 跨层归行研，`source_expect` / `note` 为技术／行研公共注释（宏观只读），
`evidence` 等级与 `verify_by` 随能力层核验席（技术）。

`data/store.sqlite#capabilities`
`id, name, name_zh, kind, layer, spec, source_expect, last_verified, verify_by, note`

- `kind`：`process` 工艺｜`material` 材料｜`equipment` 设备｜`ip` 设计与 IP｜`packaging` 封装｜
  `interconnect` 互联｜`power` 电力｜`capacity` 产能
- `spec`：关键规格/代际。缺了它能力节点就退化成公司别名。

`data/store.sqlite#capability_edges`
`id, src, dst, relation, item, subst_level, alt_capabilities, evidence, lead_time_months, verifiability, source_expect, last_verified, verify_by, note`

- `relation`：`requires` 物理必需（缺此能力则下游无法实现）｜`enables` 使能（提升性能/良率/成本，
  缺失不构成硬约束）｜`substitutes` 可替代
- `alt_capabilities`：已知可替代的能力 id，`;` 分隔。
- `lead_time_months`：**时间常数**，从决策到能力可用的月数。预测时间窗的唯一来源。

### 能力持有（`holder`）

持有关系的判断字段（含 `role`、`share`、`share_basis`、`verifiability` 与核验）全部归行研专家；
`source_expect` / `note` 为技术／行研公共注释（宏观只读）。

`data/store.sqlite#capability_holders`
`id, capability_id, node_id, role, share, share_basis, evidence, verifiability, source_expect, last_verified, verify_by, note`

- `role`：`sole` 唯一｜`primary` 主供｜`secondary` 次供｜`qualified` 已认证未量产｜`developing` 在研

### 状态观测（`state`）

`status_log` 归行研；`state_vars` 按 `var` 分席：`capacity` / `utilization` / `lead_time` / `yield` /
`qualification` 归技术，`price` / `capex` 归行研，`inventory` 两席共写。

`data/store.sqlite#status_log`（append-only）
`date, edge_id, status, trigger, source_url, note`

`status`：`normal`｜`tight` 偏紧｜`constrained` 受限｜`disrupted` 中断。
派生库取该边最新一条日志覆盖 `edges.status`。

`data/store.sqlite#state_vars`
`id, date, target_type, target_id, var, value, unit, basis, evidence, source_url, note`

- `target_type`：`capability`｜`node`｜`edge`
- `var`：`capacity` 产能｜`utilization` 利用率｜`lead_time` 交期｜`price` 价格｜`inventory` 库存｜
  `qualification` 认证进度｜`yield` 良率｜`capex` 资本开支
- `basis`：这个数在数什么（投片 / 位元 / 收入 / 价格 / 时长 / …）。占比类写分母口径
  （占投片比 → `wafer_starts`，占位元或供应比 → `bits`）。不同口径分列保留，不合并、不相加、不取平均。

状态观测的口径写成 `basis` 列，因为「47 万片/月」与「300 万片/年」是互斥值：
口径塞在 `unit` 的括号和 `note` 里，机器就读不出这两个数能不能比，引用它们的预测也就无法判定。

### 推导与自检

`data/store.sqlite#predictions`
`id, created, tier_basis, basis_refs, trigger, claim, mechanism, horizon_date, falsifier, confidence, status, resolved_at, outcome, postmortem`

- `tier_basis`：推导主要依据哪一层（`capability` 能力依赖 / `holder` 能力持有 / `company` 公司关系 / `state` 状态观测），
  用于按层归因命中率。`capability` 归技术，`holder` / `company` 归行研，`state` 两席共写。
- `basis_refs`：依据的能力/边/节点 id，`;` 分隔。
- `falsifier`：**必填**。什么情况算我错。
- `status`：`open`｜`hit`｜`miss`｜`partial`｜`void`。非 `open` 必须填 `resolved_at` 与 `outcome`。

`data/store.sqlite#assumptions`
`id, statement, tier, depends_on_refs, breaks_if, watch_signals, status, last_reviewed, note`

- `tier`：同 `tier_basis` 的四类（`capability` / `holder` / `company` / `state`）；技术写 `capability`，
  行研写 `holder` / `company`，`state` 两席共写。
- `status`：`standing` 成立｜`cracking` 出现裂痕｜`broken` 已推翻

`data/store.sqlite#reviews`（append-only）
`id, reviewed_at, tier, ref_id, scope, verdict, reviewer, reviewer_domain, reason, note`

- `tier`：复核目标所在层（`capability` / `holder` / `company`）。
- `scope`：复核尺度（`evidence` 一手核对／`technical` 技术判断／`structural` 结构自洽）。
- `reviewer_domain`：历史存储列名，语义是复核专长 specialty（`technical` scope 必填；`structural` 可空；取值必须在当前领域包 `responsibilities.json.specialties` 中，且与 `layer` 枚举一致）。CLI 新参数 `--specialty`，`--domain` 为兼容别名。
- `verdict`：`uphold` 维持｜`challenge` 质疑｜`insufficient` 证据不足。`review` 只追加、不改原核验记录；`--reason` 必填。
- `reviews` 不可 amend，也不允许通过通用 `append` 写入；复核覆盖与欠账由统一判断投影现算，
  `graph.validate` 的复核欠账只出 warning，不拦写。

`data/store.sqlite#actor_actions`（append-only，运行期归因审计）
`recorded_at, action, actor_id, expert_type, domain, specialty, profile_version, expert_registry_version, tier, ref_id`

- 每次成功写回（`capture` / `verify` / `review` / `set` / `append` / `add` / `amend` / `decide`）
  追加一行；`actor_id` 与当前专家 `profile_version`、`expert_registry_version` 一起落库，历史结论可解释。
- 与 `<数据根>/<env>/work/actors.json` 的运行期指派配套；MCP 入口的 `actor_id` 就是已认证 `principal`。
  判断字段本身不新增/不覆盖任何审计列；`review` 另强制复核人 actor_id 与 reviewer 标识均不等于目标作者，
  否则在任何写盘前拒绝。`runs.jsonl` 每条记录另带 `experts`、`actors` 内容指纹。

### 协作队列

`data/store.sqlite#verify_queue`
`tier, ref_id, reason, priority, src, dst, item, subst_level, evidence, verifiability, source_expect, verify_by, evidence_excerpt, reviewer, decision, decided_at`

前 12 列由能力生成，后 4 列由人填；`tier` 取 `capability`（能力依赖）、`holder`（能力持有）、`company`（公司关系）。

`reason` 是能力生成队列时的入队原因（`unverified` / `expired`），不是实时欠账字段：已结论行保留在队列中
以保存 `evidence_excerpt` / `reviewer` / `decision` 等人工字段，写入不会回写 `reason`；发布快照（`queue.json`）
对已结论行清空 `reason`，待核只认 `decision` 为空的行。三个口径互不代替：

- **队列待核**：`verify_queue.decision` 为空；
- **复核欠账**：承重目标的 `reviews` scope 覆盖缺口（见统一判断投影 summary）；
- **原文证据链覆盖**：当前知识表中每行是否在 `evidence_links` 至少绑定一条 `raw_id` 非空的 raw 证据链，
  按 `capability` / `holder` / `company` 分层现算，并列出缺链行的最新队列结论（hold / reject / promote 无链 / 未结论）。
  后两者与队列待核为 0 都不等于全部判断已核对原文。

`data/store.sqlite#capability_candidates`
`cand_id, proposed_cap_id, item, kind_hint, layer_hint, max_subst, n_edges, suppliers, consumers, edge_ids, evidence, decision, capability_id, merge_into, spec, note`

前 11 列由能力生成，后 5 列由人填。`kind_hint` / `layer_hint` 由供给方节点的 layer 推导，只是提示。

### 财务

`data/store.sqlite#fin_quarterly`
`node_id, period, revenue_usd_m, rev_yoy, gross_margin, op_margin, rd_ratio, capex_usd_m, backlog_usd_m, dio_days, cr5, ocf_to_ni, source, source_date`

## 评分标准

### 可替代性 `subst_level`

| 级别 | 判据 |
|---|---|
| 5 | 全球唯一来源，替代以年计且有实质技术断层 |
| 4 | 替代需 2 年以上，伴随良率或产能实质损失 |
| 3 | 替代需 6–24 个月，路径明确但成本高 |
| 2 | 多供应商并存，切换 3–6 个月 |
| 1 | 商品化，可随时替换 |

### 证据等级

| 等级 | 来源 |
|---|---|
| A | 强制披露（年报/季报等定期报告原文：客户/供应商集中度、股权、风险因素等） |
| B | 公司公告 / 官方新闻稿 / 官网披露 / 法说会 / 产能公告 / 招股书 |
| C | 第三方结构化数据（海关、专利、招投标），需标注归因置信度 |
| D | 媒体报道、券商研报 |
| E | 传闻、产业链调研、无源信息 |

**等级边界**：A 级只指年报、季报、20-F、10-K/10-Q 等强制定期报告中的披露原文；
公司公告、官方新闻稿、官网/官方博客/产品页、8-K 所附公告或投资者材料、法说会、
产能公告与招股书（424B/S-1 等）都属于 B 级公司自主披露，不得因为来自公司官网或 SEC
附件就记成 A。`domains/ai-compute/framework.json` 的 `enum_labels.evidence` 与本表由
`tests/test_domain_pack.py` 锁定一致，改口径必须两边同步。

### PMF 代理指标（待财务层落地后启用）

| 指标 | 判读 |
|---|---|
| 毛利率 vs 营收增速背离 | 增速↑ + 毛利↑ = 真需求；增速↑ + 毛利↓ = 价格战或补贴驱动 |
| 客户集中度 CR5 | 越高越脆弱 |
| 在手订单 / 营收 | 能见度；设备厂比设计厂可信 |
| 产能利用率 + DIO 趋势 | 渠道库存堆积是最早拐点信号 |
| 增量 ROIC | Δ营业利润 / Δ投入资本，真 PMF 的终极检验 |
| 补贴与非经常性损益占比 | 识别“伪盈利” |
| 经营现金流 / 净利润 | 盈利质量 |
