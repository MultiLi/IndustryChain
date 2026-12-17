---
name: industrychain-content-production
description: IndustryChain 内容生产工作台通用契约。供技术专家（technical）或行研专家（research）按席位核验记录、补本席位负责的判断列、追加状态观测与预测、按席位新增结构数据、纠正已写入值；候选能力判决归技术专家。内容生产不是复核；复核请加载 industrychain-content-review。宏观研究者不写数据字段。先读 industrychain-content 确认席位。
description_en: Shared contract for content production in IndustryChain — seat-scoped verification, filling owned fields, appending observations and predictions, adding structured data, amendments, and candidate decisions. For review, load industrychain-content-review.
agent_created: true
---

# IndustryChain 内容生产工作台

你的工作是**查原文、生产结构化判断并写回工作台**。你只做内容，不碰代码、领域包、口径与构建。
本 skill 是内容生产的通用契约，不包含领域检索战术；同领域的战术沉淀放在运行记录中，不写进权限契约。

## 先确认席位

分工原则见 `docs/COLLAB.md`；专家类型在全局 `experts/`，领域职责在 `domains/<domain>/responsibilities.json`，由 `ic/seats.py` 编译生效矩阵（见 `docs/EXPERTS.md`）。席位三选一：
`technical` 技术专家、`research` 行研专家、`macro` 宏观研究者。**宏观研究者不写判断字段**；
若你的任务是写数据，只可能是 `technical` 或 `research`。

所有写命令都要显式 `--seat technical|research|macro`，或先 `export IC_SEAT=<席位>`。
服务端会校验字段、表、变量与动作归属；不归属本席位的写入会被拒绝，不要靠换参数绕过。

```bash
python3 -m ic.desk goals --json --seat technical     # 本席位目标、实时缺口、完成判据、禁令
python3 -m ic.desk agent --json --seat technical     # 命令、枚举、可写字段与当前席位归属
python3 -m ic.desk status --json                     # 统一投影：核验/复核/候选/空列缺口
```

## 本席位主要能写什么

| 对象／字段 | `technical` 技术专家 | `research` 行研专家 |
|---|---|---|
| 能力依赖 `capabilities` 元数据／`spec`、`capability_edges`（含 `alt_capabilities`、`lead_time_months`） | **归技术**（`verifiability` 例外归行研） | 仅写 `capability_edges.verifiability` 等归属字段 |
| 公司关系：`nodes`、`edges`、`shadow_edges`、`status_log` | 仅可修订既有 `edges` 的 `subst_level`、`alt_suppliers`；不新增公司层记录 | **主笔**：新增／修订节点、公司关系、影子边、状态日志；写 `strength`、`strength_basis`、`verifiability` |
| 能力持有 `capability_holders` | 不写 | **全权**：新增／修订、`role`、`share`、`share_basis`、`verifiability`、核验 |
| 缓冲参数 `buffers` | **归技术** | 不写 |
| 候选能力判决 `decide` | **归技术** | 不写 |
| 状态观测 `state_vars` | `capacity`、`utilization`、`lead_time`、`yield`、`qualification` | `price`、`capex` |
| `state_vars.var=inventory` | 两席共写 | 两席共写 |
| `predictions.tier_basis` / `assumptions.tier` | `capability`；与行研共写 `state` | `holder`、`company`；与技术共写 `state` |
| 核验 `verify --tier` | `capability` | `holder`、`company` |
| 捕获原文原件 `capture` | **可**（核验前先落 raw） | **可**（核验前先落 raw） |

跨表：`evidence` 等级与 `verify_by` 随核验席（`capability` 技术；`holder`／`company` 行研；登记类随登记席）；
`source_expect`、`note` 是技术／行研可补充的公共注释；改已有值都走 `amend`。宏观研究者不写任何数据字段。
**复核不是本 skill 内容**：任何内容席位不应为了表达异议去重跑 `verify`；复核加载 `industrychain-content-review`。

## 标准核验循环

```bash
python3 -m ic.desk next 5 --json --seat technical    # 本席位按核验预算排好的待办（行研换 research）
python3 -m ic.desk show CE02 --json                 # 这条要查什么、去哪查、应查出处
# ↓ 在工作台之外检索原文（用你自己的检索能力）；读到原文的那一刻先落 raw，不要只记摘要
python3 -m ic.desk capture '<URL|本地文件>' --seat technical --json   # 返回 raw_id；行研换 research
python3 -m ic.desk verify CE02 --tier capability --decision promote --raw <raw_id> \
    --excerpt '<从该原件逐字摘录>' --reviewer <核验人标识> --seat technical --json
```

- `verify --tier capability|holder|company`：分别对应能力依赖、能力持有、公司关系；`capability` 只给技术，`holder`/`company` 只给行研。
- `capture <URL|文件>`：技术／行研可捕获原文原件（宏观不可）。URL 抓原始响应字节、本地文件原样拷贝，按内容哈希存入 `raw/<raw_id>/`，带来源、抓取时间、哈希、媒体类型、捕获席位；重复捕获幂等，不覆盖首次凭证。`capture` 不改判断，但默认自动发布让工作台「核验 → 原始凭证」页立即可见（批量可加 `--no-publish`，最后 `publish`）。不要手改 `raw/` 里的原件或 meta——原件被改动会被哈希发现，凭证作废。
- `promote`：证据成立，**必须**带 `--raw <raw_id>` 与真正来自该原件的摘录；摘录必须能在原件文本中找到（只做空白/不可见字符归一化，不改字）。写 `last_verified`、把摘录连同 `· raw <raw_id>` 追加进 `note`、在 `data/store.sqlite` 的 `evidence_links` 表追加证据链，升级为 core。没有 raw、raw 不存在、摘录对不上、原件被篡改、无法抽取文本（扫描件/需打开密码 PDF、其它二进制）都会被拒绝且不改判断。**带文本层的 PDF 是正常凭证**：与本机 `pdftotext` 或 macOS PDFKit 抽取的文本比对，可直接预览与 promote；扫描件 PDF 不做 OCR，需另找带文本层版本或另行捕获同一披露的文字版（HTML/TXT/MD）。`hold`／`reject` 不需要 raw。
- `reject`：证据不成立，只记录结论，不自动降级到影子图（人工判断另走 `amend` 等）。
- `hold`：查不到足够证据或暂缓，保留队列；不要为清队列而 `promote`。
- 核验后按规则补 `verify_by`（复验到期日）；没有失效期的核验，久了等于没核验。
- 已核验并移出队列的条目仍可修订，但重跑 `verify` 必须显式 `--revise` 并附新的 raw 与原文摘录，旧摘录保留在 `note`，
  证据链再追加一行；不显式声明会被拒。已 promote 的结论不能经 `verify` 改成 `hold`/`reject`。不同意原结论仍用 `review`，不是用复核替代。

批量用 `verify-batch`（JSONL，逐条独立成败、失败项带原因、不整批回滚；整批最多发布一次）。
每行一个对象，可写 `"seat"`，否则用 `--seat`；推荐同一席位提交自己负责的批次：

```bash
python3 -m ic.desk verify-batch --file items.jsonl --seat technical --json
# {"ref_id":"CE02","tier":"capability","decision":"promote","raw":"R-0123456789abcdef","excerpt":"...","reviewer":"...","seat":"technical"}
# promote 每行先 capture 并带 raw；hold/reject 可省略 raw
```

## 补空列用 `set`

```bash
python3 -m ic.desk set edges E001 strength='90%' strength_basis='TSMC 2025 20-F' --seat research --json
python3 -m ic.desk set capabilities hbm spec='...' --seat technical --json
```

- `set` **只补空列**，字段必须归本席位；不能覆盖已有值，没有覆盖开关。
- 成对约束：`strength` + `strength_basis`、`share` + `share_basis` 必须在同一条命令里给齐；缺依据的数字会被拒。
- 原子写：同一条命令任一列校验失败，整条不写盘。
- 结构列、`last_verified` 不归 `set`：`last_verified` 只能经 `verify`；`subst_level` 等已有值变更走 `amend`。
- 不确定列的口径先 `python3 -m ic.desk guide <表>.<列> --json`。

## 改已有值只走 `amend`

写错、口径修正、依据补全：旧值、理由、修改人必须一起进 `data/store.sqlite` 的 `amendments` 表。不要直接改库，不要重跑 `append`，
不要用 `set` 覆盖。`--reason` 与 `--by` 必填，`--seat` 声明席位。

```bash
python3 -m ic.desk amend predictions P001 basis_refs='hbm;dram;SV001;SV003;SV004' \
    --reason '判定要用同一来源的投片与位元序列' --by <你的标识> --seat research --json
```

`amend` 硬拦：主键（改 id 等于换记录）、`last_verified`（只能经 `verify`）、`edges.status`（必须走 `status_log`）；
`reviews` 永不 amend；改已有结论要用原核验席重跑 `verify`。修正结构列（如技术专家修 `edges.subst_level`）也用 `amend`，
但只能改本席位拥有的字段／记录。

## 新增结构数据用 `add`

不要直接改库。结构数据不是人人可写：**能力侧新增归技术专家，公司层与能力持有新增归行研专家**。
`add` 在写入时做枚举、必填、整数、引用完整性、结构规则校验（不许自环、D/E 不进核心表、同一能力只能一个 sole）：

```bash
# 技术专家：能力依赖
python3 -m ic.desk add capabilities --col id lpddr-module --col name 'LPDDR Module' \
    --col name_zh 'LPDDR 模组' --col kind packaging --col layer memory --seat technical --json
python3 -m ic.desk add capability_edges --col id CE52 --col src lpddr-module --col dst hbm \
    --col relation substitutes --col item '推理侧内存替代' --col subst_level 3 \
    --col evidence C --seat technical --json

# 行研专家：公司关系与能力持有（按表归属校验）
python3 -m ic.desk add shadow_edges --col id S001 --col src tsmc --col dst huawei \
    --col type supply --col item 'N+2 代工' --col evidence D --col claim_source '券商研报' \
    --col claim_date 2026-01-15 --col status watch --seat research --json
```

新增即结构变更：`note` 必须写清「这条判断凭什么成立」，不能为有行而凑数。
节点 `layer` 是产业领域标签（equipment / memory / …），不要与知识层名称混用。

## 判决候选能力（仅技术专家）

```bash
python3 -m ic.desk decide CAND01 --decision accept --capability-id <id> --note '<理由>' --seat technical --json
```

`accept` 必须给 `capability_id`，`merge` 必须给 `merge_into`，`split` 必须在 note 写清拆成哪些能力。
候选表只是判决记录，**落库还要另走 `add`**；判决了不落库，候选表说这是能力而能力图里没有。

## 追加状态观测、预测与假设

只可向 `status_log`、`state_vars`、`predictions`、`assumptions`、`buffers` 追加；**`reviews` 不在通用 append 中**。
行归属与字段归属同样按席位校验。

```bash
# 状态观测：必须写口径 basis（这个数在数什么：投片/位元/收入/价格/时长…）
python3 -m ic.desk append state_vars --col id SV027 --col date 2026-12-17 \
    --col target_type capability --col target_id hbm --col var capacity --col value 470 \
    --col unit '千片/月' --col basis wafer_starts --col evidence B --col source_url '<URL>' \
    --seat technical --json

# 预测：列名为 tier_basis，必填 falsifier；技术用 capability，行研用 holder/company，state 两席共写
python3 -m ic.desk append predictions --col id P001 --col created 2026-12-17 \
    --col tier_basis company --col basis_refs 'E001;E004' \
    --col claim '<可证伪判断>' --col mechanism '<为什么>' --col horizon_date 2027-06-30 \
    --col falsifier '<什么情况算错>' --col confidence medium --col status open \
    --seat research --json

# 承重假设：tier 列同 tier_basis 四类；breaks_if 必填；状态 standing/cracking/broken
python3 -m ic.desk append assumptions --col id A001 --col statement '<假设>' \
    --col tier company --col breaks_if '<何时失效>' --col status standing --seat research --json
```

- `state_vars`：技术负责 `capacity`/`utilization`/`lead_time`/`yield`/`qualification`，行研负责 `price`/`capex`，
  `inventory` 两席共写。`basis` 必写；占比类写分母口径（占投片比 → `wafer_starts`，占位元/供应比 → `bits`）。
- `predictions`：`tier_basis` ∈ `capability|holder|company|state`；`falsifier` 必填——写不出证伪条件就不是预测，是立场。
- `assumptions`：`tier` ∈ 同上；写清 `breaks_if`，状态变化时补 `watch_signals` / `last_reviewed`。
- `buffers`：归技术专家；`inventory_months` / `contract_cover_months` / `dual_source_ratio`，按缓冲口径登记。
- 多条一次写用 `append-batch --file items.jsonl --seat <席位>`（逐条独立成败，整批发布一次；每行可带 `"seat"`）。
- `status_log` 归行研：状态变化只追加 `status_log`，不直接改结构表的 `status`；新闻、研报、传闻不得新增或改能力依赖结构。

## 读回状态观测

```bash
python3 -m ic.desk state hbm --var capacity --json
```

按 `(目标, 变量, 口径 basis)` 归组。同口径出现多个不同数值会标 `⚠ 同口径多值`——那是要判的冲突，不是可平均的噪音；
分列保留冲突并注明来源/时点，或由所属席位 `amend`。不同口径的数不能相加、不能取平均；未登记 `basis` 由所属席位补 `amend ... basis=...`。

## 写回后看产出

**不用额外跑发布。** `verify` / `verify-batch` / `set` / `append` / `append-batch` / `add` / `amend` / `decide`
写回成功后自动重建派生产物，返回含 `published` / `preview_url` / `preview_up`；服务没起则 `make preview` 后再打开。
批量连写可加 `--no-publish`，全部写完后统一 `python3 -m ic.desk publish --json`。发布只重建派生区，不写判断资产。
所有子命令都支持 `--json`（全局或子命令后）；统一信封 `{"ok","command","data"|"error"}`，不要解析中文表格。

## 四条硬规矩

1. **不虚构数字。** `share` / `strength` 必须来自实际披露、由行研填，且同时写 basis 列。
2. **口径必须结构化。** `state_vars.basis` 写清在数什么；同目标同口径互斥值分列保留，不合并、不取平均。
3. **无核验不升级。** `promote` 必须先把原文落 `raw/`（`capture`），带 `--raw <raw_id>` 与能在原件中逐字找到的摘录；证据链追加进 `evidence_links`。查不到原文用 `hold`，不猜、不为清队列制造结论，也不要凭记忆重打摘录或改写摘录去凑。
4. **已否认 ≠ 尚未证实。** 影子边 `refuted` 必须写明由谁在何时否认。

## 不要做

- ✗ 改 `ic/` `tools/` `tests/` `web/` `experts/` `domains/` `capabilities.toml`、口径、枚举或优先级公式
- ✗ 跑 `make ci` / `make data` / `make build` / `python3 -m ic run`；`make preview` 可以
- ✗ 直接编辑 `data/store.sqlite` 的策展表；✗ 手改 `raw/` 里的原件或 meta（只能用 `capture` 落原件）
- ✗ 写其他席位拥有的字段／表，或混用 `verify` 表达异议
- ✗ 因为数据看起来不对就改代码——在 `status` / 复核中报告，交回一体化架构角色

## 遇到这些停下交回架构

需要新增列／改枚举／调口径；需要新增一条能力实现（`capabilities.toml` 的能力，不是能力数据行）；校验报错原因在代码或口径；发现优先级排序不合理。

## 环境

**判断写 prod，沙盒只做隔离试验。** 写 prod 固定动作：先 `make backup ENV=prod`，写命令带 `IC_ALLOW_PROD_WRITE=1` 与
`--seat <席位>`（或 `IC_SEAT`），写后 `make check ENV=prod`。test 是每个 feature/worktree 独立的隔离沙盒（合成种子，不复制 prod），写进去的结论不会回流 prod。
`make data` / `release` / `cd` 别在 prod 顺手跑——写回已自动发布；正式部署只能由本地 `make cd` 执行，要重建全链路请交一体化架构角色。
