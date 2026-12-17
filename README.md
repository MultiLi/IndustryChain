# IndustryChain — AI 算力产业链依赖网络

## 规划

**目标：预测价值链条的变化。**

方法论前提：市场定价 = 结构 × 信息。信息不透明且滞后，因此不拼信息速度，而是把产业链与技术链的
**物理层关联结构**做硬并持续积累。结构以年计、可核验、跨周期有效；当结构足够硬时，一条很小的
增量信息（一次产能公告、一份月营收、一项出口管制）就能沿结构推导出二阶、三阶影响。

推论：增量信息只有落在稳定结构上才有价值，否则只是噪音。因此本项目把知识按**稳定性**分成四个业务层，
并用对象名而不是数字编号称呼；按稳定性分配核验预算——这是全部管理架构的轴。

| 知识层（机器键） | 内容 | 变化尺度 | 核验成本 | 策略 |
|---|---|---|---|---|
| **能力依赖**（`capability`） | 节点是能力/工艺/物料规格；边是物理依赖（做 X 必须有 Y）与替代关系 | 5–10 年 | 低（技术文献、专利、路线图） | 一次核验管多年，重仓 |
| **能力持有**（`holder`） | 谁具备该能力、份额、认证状态、是否双源 | 季度–年 | 中 | 定期复验 |
| **公司关系**（`company`） | 公司与公司之间的供货、订单、股权、适配；缓冲参数挂在这里 | 季度 | 高（年报集中度、招股书） | 少量，可被公开信息替代 |
| **状态观测**（`state`） | 产能、lead time、价格、库存、认证进度与状态变化 | 周–月 | 只需采集 | 增量信息的**唯一**入口 |

推导路径是一条显式管道：

```
状态观测增量 → 更新公司关系/能力持有状态 → 沿能力依赖结构传播 → 受影响的能力与公司 + 时间窗 + 置信度
```

四层之外的「推导与自检」（预测、假设、复核、修订记录）与「财务」不参与业务层编号。
职责分工、席位归属与复核原则见 `docs/COLLAB.md`。

## 现状

本文件**不维护进度快照**（节点/边/核验/预测/候选判决/测试数量等高频变量随数据变化，
写在这里必然过期）。范围仍是 AI 算力链（设备 → 材料 → 代工 → 封测 → 存储 → 设计 →
互联 → 整机 → 云 → 模型 + 电力）；实时状态与缺口一律现算：

```bash
python3 -m ic.desk status --json    # 统一判断投影：核验进度、复核欠账、候选判决、空列缺口
python3 -m ic.desk goals --json --seat technical   # 本席位目标 → 命令序列 + 实时缺口 + 完成判据
make preview                        # 本地工作台（默认 127.0.0.1:8787）
```

门禁、内容工作台、备份与交付的命令见下文及 `docs/WORKFLOW.md`。

### 能力依赖的策展口径

候选能力从现有公司关系边的 `item` 抽取（`capability.seed_candidates`，只提议不落库），
它本身就是"被供给的东西"，不是能力清单。落库时按四条判据过了一遍：

- **公司名、产品型号、商业合同不是能力。** `AWS 算力供应`、`Azure 算力供应`、`算力租赁`、
  `云算力` 合成一个「AI 算力服务」；`GPU 供应`/`TPU 供应` 是设计能力的产出，退回 `gpu-design`/`asic-design`
  （采购关系留在公司关系层）；`核电 PPA` 直接拒绝——购电合同不构成物理能力，依赖由「电力供应」承载。
- **同一能力的代际差异进 `spec`，不另立节点。** `EUV 光刻机` 与 `EUV/High-NA 光刻机`、
  `HBM`/`HBM3E`/`HBM3E-HBM4` 各自合并，代际写在 `spec` 里。分列会让上游（蔡司光学、DRAM、测试机）
  在图上出现两条一模一样的依赖，传导结果却是两份。
- **复合项拆开，不整体接受。** `沉积/刻蚀/CMP 设备`、`电源与散热`、`液冷与配电` 各拆成两条独立能力——
  沉积是加法、刻蚀是减法，散热与配电可以分别短缺，合并后一条断供会同时点亮两处，看似保守实则失真。
- **按传导边界拆路线，不按厂商拆。** 晶圆代工拆成 `foundry-leading`（EUV 路线）与 `foundry-mature`（DUV 路线）：
  若合成一个节点，"EUV 断供 → 海光失联"会被算出来，而海光在中芯走的是 DUV。

代价是能力节点里有一部分是"单持有者能力"（`euv-optics` 只有蔡司），这在能力依赖层是正常的：
能力可以只有一个持有者，但节点描述的是能力，不是那家公司。

### 存储分层（按"谁写、能否重建"划分，不按数据种类）

数据与产物全部落在**代码仓之外**：`~/WorkBuddy/IndustryChain-data/`（`IC_DATA_ROOT` 可覆盖）。
正式环境固定 `prod/`；每个开发 feature/worktree 在 `test/<sandbox-id>/` 拥有独立隔离沙盒（合成种子，端口从 18788 起）。
代码仓只有代码与契约。仓内任何操作（切分支、rebase、`git clean`、worktree 切换）都碰不到判断资产。

| 层 | 路径（相对数据根） | 谁写 | 可否重建 | prod 写入 |
|---|---|---|---|---|
| 原始凭证 | `raw/` | 内容席位经 `desk capture`（程序写入） | 不可（不可变原件） | 可（非判断资产，不需放行开关） |
| 人工策展 | `data/store.sqlite`（curated 知识表 + 工作台队列表） | 人 / 工作台 | 不可（判断资产） | **默认只读** |
| 派生库 | `derived/` | 程序 | **随时可删重建** | 可 |
| 前端导出 | `web-public/data/` | 程序 | 可重建 | 可 |
| 分析产物 | `marts/` | 程序 | 可重建 | 可 |
| 人读报告 | `reports/` | 程序 | 可重建 | 可 |
| 执行日志 | `runs/` | 程序 | append-only | 可 |

结构化数据统一在 SQLite：`data/store.sqlite` 是唯一真源（curated 知识表、财务表与工作台队列），
`marts/marts.sqlite` 存派生分析表，`derived/graph.sqlite` 是视图缓存（可删重建）。
派生库是缓存不是资产。分析一律读派生库，避免各能力各自解析导致口径漂移。

`raw/` 按原文字节的内容哈希寻址：`raw/<raw_id>/original.<ext>` + `meta.json`（来源、抓取时间、哈希、
媒体类型、捕获席位），写入后不可变；重复捕获同一内容幂等，不覆盖首次凭证。它是核验的锚点，已纳入
`make backup`（`BACKUP_TARGETS` 含 `raw`）。`data/store.sqlite` 的 `evidence_links` 表记录 raw → 判断的证据链。

**所有数据读写经 `ic/store.py` / `ic/tables.py`。** SQLite 连接只经 `store.open_db` 打开
（只读连接 `mode=ro`，写连接先过 prod 只读守卫）：`data/store.sqlite` 是判断资产，仓外无版本历史，
覆盖即丢失，因此 prod 下写入需显式 `IC_ALLOW_PROD_WRITE=1`。`make arch` 会拦住绕过 store 的
文件写入、直接 `sqlite3.connect` 与重新引入 CSV 读写。详见 `docs/WORKFLOW.md`。

可回溯性不靠 git 历史，靠 `runs.jsonl` 里每条记录的**输入指纹**——它回答"这个结论基于哪版数据"。

### 能力注册与调度

`capabilities.toml` 是"这个系统会什么"的唯一真源。每个能力声明 `kind / inputs / outputs / depends_on / schedule / status`。
未知字段、缺必填字段、id 重复、依赖成环、产物命名空间非法——全部在加载时硬失败。

```
python3 -m ic list          # 全部能力
python3 -m ic show <id>     # 能力契约与产物存在性
python3 -m ic deps          # 依赖拓扑顺序
python3 -m ic run <id>      # 执行单个能力
python3 -m ic run-all       # 按依赖顺序执行全部 active 能力
python3 -m ic check         # 只跑校验
```

每次执行写 `runs/runs.jsonl`：时间、能力、**输入指纹**、耗时、状态、产出统计。输入指纹让"这个结论基于哪版数据"可回溯。

新增能力的步骤：① 在 `capabilities.toml` 声明 → ② 在 `ic/capabilities/` 实现 `run(ctx) -> dict` →
③ 读写数据一律用 `store` 或 `tables`（后者已委托 store）→ ④ `run-all` 验证。
能力实现里不允许藏隐式逻辑，不得绕过 store 直接写文件。

开发流程（分支、门禁、hooks、交付）见 `docs/WORKFLOW.md`。

### 代码结构

```
ic/
  config.py       路径与常量，唯一真源；prod 策展区只读守卫
  store.py        数据读写唯一入口（守卫 + 建目录 + append-only 日志）
  tables.py       表结构声明 + 结构校验（列错位即硬失败）
  registry.py     能力清单解析、产物路径映射、拓扑排序
  runner.py       统一执行入口 + run log
  graphops.py     图算法库（纯函数，无 IO）
  serve.py        本地静态服务 + 核验写回
  capabilities/   能力实现
```

### 人机协作：核验流程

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
实时判决进度、缺理由的行数看 `ic.desk status`，不写死在文档里。

### 内容工作台

分工原则以 `docs/COLLAB.md` 为唯一真源，可执行席位矩阵是 `schema/seats.json`。
**产品／架构／研发一体化**负责代码、schema、枚举、口径、能力实现、写守卫与前端，不写判断列；
内容侧由**技术专家**（`technical`）与**行研专家**（`research`）按归属写判断；**宏观研究者**（`macro`）只读，只做 `structural` 复核与口径建议。
复核不是独立角色：技术／行研可以兼任 `evidence` 一手核对，技术专家做 `technical`，宏观只做 `structural`
与口径建议；同领域专家换盲态上下文独立再取证，结果 append-only 写入 `reviews`，不覆盖原结论。

所有写命令必须显式声明席位（`--seat technical|research|macro` 或 `IC_SEAT`），服务端按席位校验字段与动作：

```
python3 -m ic.desk goals --json --seat technical    本席位目标、实时缺口与完成判据
python3 -m ic.desk next 5 --json --seat technical   按核验预算排序的本席位待办
python3 -m ic.desk show CE02 --json                 单条上下文 + 应查出处（复核前勿用来偷看原判断）
python3 -m ic.desk capture '<URL|本地文件>' --seat technical --json  先落 raw 原件，返回 raw_id
python3 -m ic.desk verify CE02 --tier capability --decision promote --raw <raw_id> \
    --excerpt '<从原件逐字摘录>' --reviewer <核验人> --seat technical --json
python3 -m ic.desk reviewable 5 --json --seat macro 盲态复核任务：对象、承重原因、已有/缺失 scope
python3 -m ic.desk review <ref_id> --tier capability --scope structural \
    --verdict challenge --reason '<按封闭清单说明>' --reviewer <复核人> --seat macro --json
python3 -m ic.desk set edges E001 strength='90%' strength_basis='TSMC 2025 20-F' --seat research --json
python3 -m ic.desk set capabilities hbm spec='...' --seat technical --json
python3 -m ic.desk append state_vars --col id SV027 ... --col basis wafer_starts --seat technical --json
python3 -m ic.desk append predictions --col id P001 ... --col tier_basis company ... --seat research --json
python3 -m ic.desk append-batch --file items.jsonl --seat research --json
python3 -m ic.desk add capabilities --col id lpddr-module ... --seat technical --json
python3 -m ic.desk amend predictions P001 basis_refs='hbm;SV001;SV003' \
    --reason '<为什么改>' --by <修改人> --seat research --json
python3 -m ic.desk state hbm --var capacity --json   按口径读回状态观测
python3 -m ic.desk decide K07c4e1 --decision split --note '拆为 A / B' --seat technical --json
python3 -m ic.desk status --json                    统一投影：核验进度 / 复核欠账 / 候选 / 关键列缺口
python3 -m ic.desk guide edges.strength             某列为什么空、怎么填
```

席位归属摘要（字段边界以 `schema/seats.json` 与 `docs/COLLAB.md` 为准）：

| 席位／动作 | 负责 |
|---|---|
| 技术专家 | 能力依赖（`capabilities` 元数据/spec、`capability_edges` 含 `alt_capabilities`/`lead_time_months`）；候选能力判决；`buffers`；`edges` 仅 `subst_level`/`alt_suppliers`；`state_vars` 的 `capacity`/`utilization`/`lead_time`/`yield`/`qualification`；`tier_basis=capability` 的预测与假设；`inventory` 与 `state` 层预测/假设与行研共写；`capability` 层核验；`evidence`/`technical` 复核（`technical` 须 `--domain`） |
| 行研专家 | 公司节点、`edges` 公司关系、`shadow_edges`、`status_log`；`capability_holders` 全部判断字段（含 `role`/`share`/`share_basis`/核验）；全层 `verifiability`；`state_vars` 的 `price`/`capex`；`holder`/`company` 预测与假设；`inventory`/`state` 共写；`holder`/`company` 层核验；`evidence` 复核 |
| 宏观研究者 | 只做 `structural` 复核与口径建议；不写判断字段，不做 `evidence`/`technical` 复核 |
| 公共规则 | `evidence` 等级与 `verify_by` 随核验席；`source_expect`/`note` 为技术／行研可补的公共注释（宏观不写数据字段）；改已有值走 `amend` 留审计 |

知识层只用业务名（机器键）：**能力依赖**（`capability`）、**能力持有**（`holder`）、**公司关系**（`company`）、**状态观测**（`state`）。
`verify --tier capability|holder|company` 分别对应三张可核验对象；`append predictions` 的列是 `tier_basis`，`append assumptions` 用 `tier`。
复核的 `evidence` 由技术／行研兼任，`technical` 仅技术，`structural` 仅宏观；复核前只读 `reviewable` 的盲态输出，不要先调用 `show` 看原 verdict/note/摘录。
承重 = core ∪ 单点候选 ∪ sole，每个承重点需 ≥2 个不同 scope 且含至少 1 条 `structural`；覆盖不足只出 warning 与复核欠账，不拦写。

工作台**只暴露内容动作**：不跑能力、不构建前端、不碰 `schema/` 与 `capabilities.toml`。
但它必须覆盖判断的完整生命周期，否则人会绕过去直接改数据库表——那会绕过全部校验：

| 通道 | 命令 | 语义 | 护栏 |
|---|---|---|---|
| 捕获 | `capture` | 原文原件落地 `raw/`（技术／行研）；默认自动发布凭证库，可 `--no-publish` | 不可变内容寻址 / 哈希防篡改 / 不改判断 |
| 核验 | `verify` / `verify-batch` | 证据是否成立 | `promote` 必附 raw 原件 + 能在原件中找到的摘录；按 `tier` 校验席位 |
| 填空 | `set` | 只补本席位负责的空列，**不能覆盖已有值** | 枚举 / 成对约束（值 + basis）/ 席位字段归属 |
| 增量 | `append` / `append-batch` | 追加状态变化、观测、预测、假设、缓冲参数 | 必填 / 引用完整性 / 按行归属与变量校验；**`reviews` 不走通用 append** |
| 结构 | `add` | 按席位新增能力侧或公司层结构数据行 | 枚举 / 引用 / 不许自环 / D/E 不进核心表 / sole 唯一 |
| 改错 | `amend` | 改本席位负责的已写入值 | 主键、`last_verified`、`edges.status` 不可改；旧值、理由、修改人进 `amendments` |
| 候选 | `decide` | 候选能力判决（技术专家） | `accept`/`merge`/`split` 落点完整性 |
| 复核 | `review` | 按 scope 的盲态独立复核 | append-only，只追加 `reviews`，不改既有记录；资格与 scope 校验 |

改错为什么要留旧值：策展数据在代码仓之外，没有 git 可查。`data/store.sqlite` 的 `amendments` 表是
「这条判断为什么变过」的唯一凭证，所以 `amend` 强制 `--reason` 与 `--by`。
`reviews` 刻意不可 amend——复核是第二意见，能改就等于允许改口。

状态观测的口径写成 `basis` 列（投片 / 位元 / 收入 / 价格 / 时长 / …），因为
「47 万片/月」与「300 万片/年」是互斥值：口径塞在 `unit` 的括号和 `note` 里，
机器就读不出这两个数能不能比，引用它们的预测也就无法判定。占比类的 `basis`
写分母的口径（占投片比 → `wafer_starts`，占位元或供应比 → `bits`）。
`state_vars` 按 `var` 归席位：技术负责 `capacity`/`utilization`/`lead_time`/`yield`/`qualification`，
行研负责 `price`/`capex`，`inventory` 两席共写。

写回语义集中在 `ic/content.py`，`ic/serve.py`（网页）与 `ic/desk.py`（命令行）共用一份——
两个入口各写一套口径必然漂移。所有写命令（含 `review`）成功后自动重建派生产物；
复核记录、承重覆盖与欠账由统一判断投影供 `status`、校验、`goals`、`reviewable` 与页面导出共用，
因此复核不再是被动的孤立记录。批量写可加 `--no-publish` 后统一 `publish`。

`capture` 与 `verify` 的语义：
- **先有原件再有结论。** `capture <URL|文件>` 把原文原始字节落进 `raw/`，返回 `raw_id`。`promote`（含
  `--revise`）必须带 `--raw <raw_id>`，摘录必须真的出现在原件的文本里（只做空白/不可见字符归一化，不改字）；
  没有 raw、raw 不存在、摘录对不上、原件被篡改或原件无法抽取文本（扫描件 PDF、需密码 PDF、其它二进制）一律拒绝，且不改任何判断字段。
  `hold` / `reject` 不改判断，不需要 raw。`verify-batch` 每行带 `"raw":"R-..."`。
- 成功 promote 后：`last_verified` 更新，摘录连同 `· raw <raw_id>` 标记**追加**进 `note`（不覆盖已有
  策展内容），并在 `data/store.sqlite` 的 `evidence_links` 表追加一条 `verified_at/raw_id/tier/ref_id/reviewer/seat/excerpt`。
- **PDF 文本层是 PDF 的一等凭证能力。** `extract_text` 对 `application/pdf` 优先调用本机 `pdftotext`（poppler），
  没有则用 macOS 自带 PDFKit（`osascript` 调用 `ic/pdfkit_extract.js`），不引入 Python 第三方依赖；无打开密码的
  已加密 PDF 也可抽。抽取文本与 HTML/TXT 走同一套空白归一化、同一份 `derived/raw_text_v1/` 缓存和同一套摘录门禁，
  所以带文本层的 PDF 可直接预览、检索、参与 promote 摘录比对。扫描件/纯图片 PDF 无文本层会明确报错（当前不做 OCR），
  需提供带文本层版本或另行捕获同一披露的文字版；需要打开密码的 PDF 同样明确拒绝。其它二进制只能存档。
- 已核验并移出队列的条目仍可修订——但必须显式 `verify --revise` 并附新的 raw/摘录，旧摘录保留在 `note`；
  不显式声明会拒绝覆盖。已 promote 的结论不能经 `verify` 直接改成 `hold`/`reject`。
- 不同意原结论时用 `review --verdict challenge`，**不要**用 `verify` 覆盖原核验人的字段；
  原结论只能由对应核验席重新查证后重跑 `verify`。

### 前端

一份产物两种模式：`web.export` 把派生库导出为静态 JSON（含 `reviews`、统一判断投影 `judgment`、
`state_vars` 观测、`predictions` 与 `assumptions`）→
`vite build` 出纯静态包；本地 `python3 -m ic.serve` 额外提供核验／复核写回接口，发布版探测不到接口即进入只读模式。
本地测的就是发布的那个包，不存在两套行为。

```
python3 -m ic run web.export && (cd web && npm run build)
python3 -m ic.serve 8788        # 本地可写回
```

依赖图为纵向分层布局（上游在上），层内用重心法降交叉。两种读法：

- **上下游探索**：选中节点高亮其全部上游与下游。
- **断供推演**：把选中节点当作断供点，分三档给出影响——
  `彻底失联`（从任何供给源头不可达）、`关键投入中断`（仍可达但失去 `subst_level` 4/5 的关键投入）、
  `一般冲击`（仅失去 `subst_level` 3 及以下）。三档而非一档，是因为"从源头可达"这个判据太弱：
  台积电有 15 个供应商，几乎永远不会失联，但丢了 EUV 光刻机就是致命打击。

选中与模式写入 URL hash（`#sel=asml&mode=disrupt`），推演视图可直接分享。

页面强制暴露核验状态：core=0 时顶部常驻未核验横幅，每条边标 bucket，图中未核验边用虚线。

一级导航按读者问题排：**总览 → 关键技术 → 依赖网络 → 核验 → 体系 → 工作台**。
前三区是人读知识，后三区是生产与参考；总览顶部直接给出「关键瓶颈技术」速览，再列核验进度与状态分布。

**「关键技术」是独立的一级区，把能力依赖对应的关键技术、科技信息拎到页面最前。** 四个子视图：

- **关键技术（默认）**：把 `capability_edges` 每条依赖还原成一项关键技术条目——`item` 是技术名称，
  两端是供给/使用它的能力及其 `spec` 规格，旁边给专家解读、证据等级、核验状态、交付/扩产周期与替代能力。
  硬依赖按不可替代性 `subst_level` 分组（5 级唯一来源 → 4 级 → 3 级 → 2 级），替代关系单列；支持搜索与级别筛选。
  未核验条目明确标「待核验」，不当作已逐字核对的事实。
- **科技观测**：`web.export` 导出的状态观测按目标能力/公司归组，每条保留指标、数值、单位、**口径 `basis`**、
  日期、证据等级与原始备注（不同口径分列、不合并、不取平均）；下方并列承重假设（含推翻条件与被盯信号）
  与可证伪预测（含判定口径、到期日与证伪条件），引用编号可点回能力档案。公司侧观测归公司目标，不改写能力判断。
- **能力档案**：每个能力由 `capabilities.spec/note`、`capability_holders`、`capability_edges` 与
  `state_vars` 实时拼成——档案页先给关键技术规格与专家解读，再给「关键技术依赖」卡（上游/下游关键技术条目、
  供给/使用方规格、不可替代性、周期、专家解读，原文摘录默认折叠可展开核对 raw 原件），挂上该能力的科技观测、
  承重假设与预测，然后才是持有者、延伸深读与证据来源。所有档案可搜索、按产业环节筛选；首页列出最近被确认的知识。
- **深度文章**：研究员写的人读长文保留推荐路径、搜索/分类、阅读模式、sticky 目录、进度条与「继续阅读」
  （进度只写本机 `localStorage`，不进数据文件）。文章与实时知识**双向互链**：正文提及的能力 id/名称会连到
  对应能力档案（显示已核验条数），档案页反过来列出相关深读；改文章、核验新证据后链接与内容自动更新。

「依赖网络」默认落在**能力依赖**（稳定结构在前），再是公司关系与单点清单；能力依赖图侧栏直接给
「关键技术规格 / 专家解读 / 关键技术依赖」，能力表格列出关键上游技术。
科技视图只做关联与展示，不新增事实、不改写判断；知识来自生产资产本身，因此专家每核验一条，页面就更新一条。

「核验 → 原始凭证」页展示 `raw/` 里的不可变原件：每条凭证的来源、抓取时间、捕获席位、媒体类型、大小、
SHA-256、归档位置、原件抽取的归一化纯文本（HTML 只保留可见正文，安全地按 React 文本渲染，不注入原始 HTML），
以及引用它的 `evidence_links` 判断与摘录，可搜索并按「已绑定 / 尚未绑定 / 校验失败」筛选。核验队列展开已核验条目时
也显示其 raw 证据链并可跳到原件。该页只读：捕获与编辑仍在终端 `ic.desk capture`。

数据由 `evidence.export` 能力导出到 `web-public/data/evidence.json`（发布链成员；`capture` 与 `promote`
写回都会自动重建）。真实年报原件可达数十 MB、抽取文本百万字符，所以页面快照只带元信息 + 前 4000 字符预览，
绝不把全文塞进 JSON；抽取结果缓存在派生区 `derived/raw_text_v1/`（可删重建）。本地模式选中凭证时由
`GET /api/raw/<raw_id>/text` 按需读取并校验哈希后的完整文本（`ic serve` 需重启到当前代码）；纯只读发布版
显示预览并提示完整原件在本机。被篡改/缺失的原件与缺失原件的证据链会明确标红，不隐藏；
有文本层的 PDF 与 HTML/TXT 一样可预览、检索、参与摘录比对；扫描件 PDF 等不可抽取类型可看元信息并明确提示原因（需 OCR 或文字版）。

「核验」区的「待补判断列」一节不写死待办：判断列清单来自 `framework.json` 的 `field_notes`，
填充率与已核验数由数据实算，补满即从清单消失。空列的口径说明若指向不存在的表/列，
`validate_framework()` 硬失败——键写错只会让说明静默消失，页面又变回一串没有意义的数字。

### 规则（硬约束）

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
7. **不虚构数字。** `strength` / `share` 由行研专家填写，必须来自实际披露，且必须同时写 `strength_basis` / `share_basis`。
8. **节点 id 稳定。** 改名不改 id；`region` 用中文区域名，不使用国家代码。
9. **文件缺失即报错；核心表为空即报错。** 空表几乎必然是文件截断或写坏，不当合法状态放行。
10. **适配不等于采购，投钱不等于供货。** `compat` 与 `capital` 边不参与任何拓扑推断。
    模型能在某芯片上跑、股东能撤资，都不改变物料来源，因此不进割边、传导与单点判定。
11. **"已否认"与"尚未证实"必须分开。** 影子边 `status=refuted` 必须写明由谁在何时否认。
12. **影子边同样禁止自环。** "主体自身的约束或行为"不是边，应写进该节点的 `note`。
13. **能力与公司分离。** 能力节点描述"能做什么"，公司是能力的持有者。公司会死、会并购、会转产，
    能力不会——建在公司上的图会持续腐烂。
14. **`enables` 与 `substitutes` 不构成硬依赖**，不参与传导与单点判定（与 `compat` 同理）。
15. **时间常数是预测的前提。** 缺 `lead_time_months` 只能推方向，推不出时间窗。
16. **核验有失效期。** `verify_by` 过期的边重新入队。没有失效期的核验，久了等于没核验。
17. **预测必须可证伪。** `falsifier` 必填。没有证伪条件的预测不是预测，是立场。
18. **承重假设必须显式列出。** 技术路线切换是唯一能一次性作废积累的事件。
19. **缓冲参数不可省。** 物理依赖存在 ≠ 商业影响兑现；中间有库存、长协、产能预留、双源策略。

### 字段规范

#### 公司关系（`company`）

由行研专家主笔；其中 `edges.subst_level`、`edges.alt_suppliers` 两个技术字段由技术专家修订，
`source_expect` / `note` 是技术／行研可补的公共注释（宏观只读），`evidence` 等级与 `verify_by` 随公司关系核验席（行研）。

`data/store.sqlite#nodes`
`id, name, name_zh, layer, segments, region, listed, ticker, role, last_verified, note`

`data/store.sqlite#edges`
`id, src, dst, type, item, subst_level, alt_suppliers, evidence, strength, strength_basis, status, source_expect, last_verified, note, verifiability, verify_by`

- `type`：`tech` 技术/工艺/设备/软件/IP｜`supply` 物料/产能/代工/封测/存储｜`infra` 基础设施｜`capital` 股权/补贴｜
  `compat` 模型或软件已适配某芯片/平台
- `alt_suppliers`：已知替代来源节点 id，`;` 分隔。为空表示"未登记"，不等于"不存在替代"。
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

#### 能力依赖（`capability`）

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

#### 能力持有（`holder`）

持有关系的判断字段（含 `role`、`share`、`share_basis`、`verifiability` 与核验）全部归行研专家；
`source_expect` / `note` 为技术／行研公共注释（宏观只读）。

`data/store.sqlite#capability_holders`
`id, capability_id, node_id, role, share, share_basis, evidence, verifiability, source_expect, last_verified, verify_by, note`

- `role`：`sole` 唯一｜`primary` 主供｜`secondary` 次供｜`qualified` 已认证未量产｜`developing` 在研

#### 状态观测（`state`）

`status_log` 归行研；`state_vars` 按 `var` 分席：`capacity` / `utilization` / `lead_time` / `yield` /
`qualification` 归技术，`price` / `capex` 归行研，`inventory` 两席共写。

`data/store.sqlite#status_log`（append-only）
`date, edge_id, status, trigger, source_url, note`

`status`：`normal`｜`tight` 偏紧｜`constrained` 受限｜`disrupted` 中断。派生库取该边最新一条日志覆盖 `edges.status`。

`data/store.sqlite#state_vars`
`id, date, target_type, target_id, var, value, unit, evidence, source_url, note`

- `target_type`：`capability`｜`node`｜`edge`
- `var`：`capacity` 产能｜`utilization` 利用率｜`lead_time` 交期｜`price` 价格｜`inventory` 库存｜
  `qualification` 认证进度｜`yield` 良率｜`capex` 资本开支

#### 推导与自检

`data/store.sqlite#predictions`
`id, created, tier_basis, basis_refs, trigger, claim, mechanism, horizon_date, falsifier, confidence, status, resolved_at, outcome, postmortem`

- `tier_basis`：推导主要依据哪一层（`capability` 能力依赖 / `holder` 能力持有 / `company` 公司关系 / `state` 状态观测），用于按层归因命中率。`capability` 归技术，`holder` / `company` 归行研，`state` 两席共写。
- `basis_refs`：依据的能力/边/节点 id，`;` 分隔。
- `falsifier`：**必填**。什么情况算我错。
- `status`：`open`｜`hit`｜`miss`｜`partial`｜`void`。非 `open` 必须填 `resolved_at` 与 `outcome`。

`data/store.sqlite#assumptions`
`id, statement, tier, depends_on_refs, breaks_if, watch_signals, status, last_reviewed, note`

- `tier`：同 `tier_basis` 的四类（`capability` / `holder` / `company` / `state`）；技术写 `capability`，行研写 `holder` / `company`，`state` 两席共写。
- `status`：`standing` 成立｜`cracking` 出现裂痕｜`broken` 已推翻

`data/store.sqlite#reviews`（append-only）
`id, reviewed_at, tier, ref_id, scope, verdict, reviewer, reviewer_domain, reason, note`

- `tier`：复核目标所在层（`capability` / `holder` / `company`）。
- `scope`：复核尺度（`evidence` 一手核对／`technical` 技术判断／`structural` 结构自洽）。
- `reviewer_domain`：复核人领域（`technical` scope 必填；`structural` 可空；枚举为产业领域 `layer`）。
- `verdict`：`uphold` 维持｜`challenge` 质疑｜`insufficient` 证据不足。`review` 只追加、不改原核验记录；`--reason` 必填。
- `reviews` 不可 amend，也不允许通过通用 `append` 写入；复核覆盖与欠账由统一判断投影现算，
  `graph.validate` 的复核欠账只出 warning，不拦写。

#### 协作队列

`data/store.sqlite#verify_queue`
`tier, ref_id, reason, priority, src, dst, item, subst_level, evidence, verifiability, source_expect, verify_by, evidence_excerpt, reviewer, decision, decided_at`

前 12 列由能力生成，后 4 列由人填；`tier` 取 `capability`（能力依赖）、`holder`（能力持有）、`company`（公司关系）。

`data/store.sqlite#capability_candidates`
`cand_id, proposed_cap_id, item, kind_hint, layer_hint, max_subst, n_edges, suppliers, consumers, edge_ids, evidence, decision, capability_id, merge_into, spec, note`

前 11 列由能力生成，后 5 列由人填。`kind_hint` / `layer_hint` 由供给方节点的 layer 推导，只是提示。

#### 财务

`data/store.sqlite#fin_quarterly`
`node_id, period, revenue_usd_m, rev_yoy, gross_margin, op_margin, rd_ratio, capex_usd_m, backlog_usd_m, dio_days, cr5, ocf_to_ni, source, source_date`

### 评分标准

#### 可替代性 `subst_level`

| 级别 | 判据 |
|---|---|
| 5 | 全球唯一来源，替代以年计且有实质技术断层 |
| 4 | 替代需 2 年以上，伴随良率或产能实质损失 |
| 3 | 替代需 6–24 个月，路径明确但成本高 |
| 2 | 多供应商并存，切换 3–6 个月 |
| 1 | 商品化，可随时替换 |

#### 证据等级

| 等级 | 来源 |
|---|---|
| A | 强制披露（年报客户/供应商集中度、股权、风险因素） |
| B | 公司公告 / 法说会 / 产能公告 / 招股书 |
| C | 第三方结构化数据（海关、专利、招投标），需标注归因置信度 |
| D | 媒体报道、券商研报 |
| E | 传闻、产业链调研、无源信息 |

#### PMF 代理指标（待财务层落地后启用）

| 指标 | 判读 |
|---|---|
| 毛利率 vs 营收增速背离 | 增速↑ + 毛利↑ = 真需求；增速↑ + 毛利↓ = 价格战或补贴驱动 |
| 客户集中度 CR5 | 越高越脆弱 |
| 在手订单 / 营收 | 能见度；设备厂比设计厂可信 |
| 产能利用率 + DIO 趋势 | 渠道库存堆积是最早拐点信号 |
| 增量 ROIC | Δ营业利润 / Δ投入资本，真 PMF 的终极检验 |
| 补贴与非经常性损益占比 | 识别"伪盈利" |
| 经营现金流 / 净利润 | 盈利质量 |

## 缺口

不在这里维护缺口快照——哪些层待核、哪些列空、哪些判决缺理由、单点/传导还有哪些盲区，
都是随数据变化的变量。**实时缺口与下一步**：

```bash
python3 -m ic.desk goals --json --seat technical   # 按本席位目标列出实时缺口与完成判据
python3 -m ic.desk status --json                  # 统一投影：核验进度、复核欠账、候选判决、空列填充率
python3 -m ic.desk next 5 --json --seat technical # 按核验预算排序的本席位待办
```

长期方向见下方 Roadmap；具体到单条数据的问题写回对应记录（`note` / `assumptions` /
`state_vars`），不写进 README。

## Roadmap

| 阶段 | 内容 |
|---|---|
| P0 | 核验能力依赖边：优先核 `subst_level=5` 的能力边（EUV 光学→光刻、EUV→先进制程、ABF 膜→载板）；核完写 `last_verified` + 证据摘录 + `verify_by` |
| P1 | 登记 `verifiability` 与 `verify_by`：公司关系未登记项逐条补；再按队列顺位少量核验能力持有与公司关系 |
| P2 | 补 `alt_capabilities` 与 `alt_suppliers`；判定单持有者能力是 `sole` 还是未登记替代；登记缓冲参数（`buffers`） |
| P3 | 启用预测台账：每条推导写清依据、预期、时点、证伪条件；同步建立承重假设清单 |
| P4 | 填充 `strength`（优先客户集中度披露可得的边），做规模加权传导 |
| P5 | 补能力依赖缺口能力（交换芯片/交换机/PCB 载板）与孤立节点的边，再接数据源：SEC EDGAR XBRL + 台湾公开资讯观测站月营收 |
| P6 | PMF 评分卡；同链条交叉验证（NVIDIA 数据中心收入 ↔ 台积电 HPC ↔ SK 海力士 HBM ↔ CoWoS 产能 ↔ ASML/AMAT 订单） |
| P7 | 外扩至机器人产业链（需独立判读标准：订单质量、关联方收入占比、补贴依赖度） |
