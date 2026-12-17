# AGENTS.md

本文件是 agent 在本仓库的**入口契约**。职责归属的原则真源是 `docs/COLLAB.md`，
可执行的席位权限矩阵是 `schema/seats.json`（由 `ic/seats.py` 消费）。本文件只做入口分流与操作约束，
不另造一份权限口径。

## 第一步：确认纵轴、席位与动作

| 你要做什么 | 归属 | 入口 |
|---|---|---|
| 改代码、schema、枚举、口径、能力实现、写守卫、前端、测试 | **产品／架构／研发一体化架构角色** | `docs/WORKFLOW.md` + `make ci` + git |
| 核验能力依赖、能力边、候选能力、缓冲参数、技术侧观测 | 内容席位 **技术专家**（`technical`） | `python3 -m ic.desk goals --json --seat technical` |
| 核验能力持有、公司关系，填份额／强度／可核验性、行研侧观测 | 内容席位 **行研专家**（`research`） | `python3 -m ic.desk goals --json --seat research` |
| 结构自洽复核与口径建议 | 内容席位 **宏观研究者**（`macro`） | `python3 -m ic.desk goals --json --seat macro` |
| 按某个 scope 对已有结论做独立复核 | 不是独立角色：技术／行研做 `evidence`，技术做 `technical`，宏观只做 `structural` | `reviewable ... --seat <席位>`，见下文 |

**不确定就问，不要猜。** 混用是本项目最常见的事故来源：内容席位顺手跑 `make data`、架构角色直接改策展数据库表、
技术专家去写 `share`、宏观研究者越权做 `technical` 复核，或任何人用 `verify` 覆盖别人的结论。
**知识层不再用数字编号**，统一用：能力依赖、能力持有、公司关系、状态观测（机器键见 `docs/COLLAB.md`）。

项目级 skill（WorkBuddy agent 在本工作区自动获得）：

| skill | 用途 |
|---|---|
| `industrychain-content` | 席位与动作路由：先判架构／内容、专业席位与复核 scope，再加载下面两个 |
| `industrychain-content-production` | 内容生产工作台通用契约：按席位核验、填列、追加、新增、改错 |
| `industrychain-content-review` | 带 scope 的盲态独立复核与三张封闭清单 |

**写命令必须显式声明席位**：`--seat technical|research|macro`，或环境变量 `IC_SEAT`。
合法性不只靠自觉：不归属该席位的字段／行／动作／scope 会被拒绝。身份仍是自报标识，不是安全边界。

## 内容席位速查

职责原则以 `docs/COLLAB.md` 为准，可写字段以 `schema/seats.json` 为准。速查：

| 席位 | 主要归属 | 不写／禁令 |
|---|---|---|
| `technical` 技术专家 | 能力依赖（`capabilities` 元数据与 `spec`、`capability_edges` 全字段含 `alt_capabilities`、`lead_time_months`）；候选能力判决；`buffers`；`edges` 仅 `subst_level`、`alt_suppliers`；`state_vars` 的 `capacity`、`utilization`、`lead_time`、`yield`、`qualification`；`predictions.tier_basis=capability`、`assumptions.tier=capability`；`inventory` 与 `state` 类预测／假设与技术、行研共写 | 不写 `share`、`share_basis`、`strength`、`strength_basis`；不写公司关系与能力持有；不写 `capability_edges.verifiability`（归行研） |
| `research` 行研专家 | 公司节点、`edges` 公司关系、`shadow_edges`、`status_log`；`capability_holders` 判断字段全权（含 `role`、`share`、`share_basis`、核验）；全层 `verifiability`；`state_vars` 的 `price`、`capex`；`predictions.tier_basis` / `assumptions.tier` 为 `holder`、`company`；`inventory` 与 `state` 类预测／假设共写 | 不写能力依赖技术字段、`buffers`；不改代码与口径 |
| `macro` 宏观研究者 | 只做 `review --scope structural` 与口径建议；不直接写任何判断字段 | 不做 `evidence`／`technical` 复核；不改派生规则；不判技术细节 |

跨表规则：

- **`evidence` 等级与 `verify_by` 随核验席**：`capability` 随技术，`holder` / `company` 随行研；登记类记录随登记席。
- **`source_expect`、`note` 是内容公共注释**：技术／行研专家可补充；宏观研究者不写任何数据字段；改已有值走 `amend` 留审计。
- **一手核对不是独立席位**：由能读原文的技术或行研专家兼任 `review --scope evidence`；原字段主负责落库，复核本身只追加 `reviews`。

## 内容生产：标准循环

先拿本席位目标与实时缺口（也可 `export IC_SEAT=technical` 后用环境变量）：

```bash
python3 -m ic.desk goals --json --seat technical
python3 -m ic.desk next 5 --json --seat technical     # 按核验预算排序的待办
python3 -m ic.desk show CE02 --json                  # 单条要查什么、去哪查
# ↓ 在工作台之外检索原文（用你自己的检索能力）；读到原文就原样落 raw，不要只记摘要
python3 -m ic.desk capture '<URL|本地文件>' --seat technical --json   # 返回 raw_id
python3 -m ic.desk verify CE02 --tier capability --decision promote --raw <raw_id> \
    --excerpt '<从该原件逐字摘录>' --reviewer <核验人标识> --seat technical --json
```

- `verify --tier capability|holder|company`：`capability` 归技术；`holder`、`company` 归行研。
- `capture <URL|文件>`：技术／行研可捕获原文原件（宏观不可）。URL 抓原始响应字节、本地文件原样拷贝，按内容哈希命名存入 `raw/<raw_id>/`，带来源、抓取时间、哈希、媒体类型、捕获席位；重复捕获幂等。捕获不改判断，但默认自动发布（重建 `evidence.json` 让凭证库页面立即可见；批量可用 `--no-publish`）。
- `promote`（含 `--revise`）**必须**带 `--raw <raw_id>` 与真实原文摘录：摘录必须能在该原件的文本里找到（只做空白/不可见字符归一化，不改字）。没有 raw、raw 不存在、摘录对不上、原件被篡改或无法抽取文本（扫描件 PDF、需打开密码的 PDF、其它二进制）一律拒绝且不改任何判断。PDF 文本层同样可抽取：优先本机 pdftotext，其次 macOS PDFKit；扫描件不做 OCR，需提供带文本层版本或文字版原件。查不到原文用 `hold`，不要凭记忆重打摘录或改写摘录去凑。
- 成功 promote：`last_verified` 更新；摘录连同 `· raw <raw_id>` 追加进 `note`；`data/store.sqlite` 的 `evidence_links` 表追加一条 `verified_at, raw_id, tier, ref_id, reviewer, seat, excerpt`。`hold` / `reject` 不需要 raw。
- 已有 `promote` 结论时重跑 `verify` 会被拒绝；确需修订须显式加 `--revise` 并附新的 raw 与原文摘录（旧摘录保留在 `note`，证据链再追加一行）。已 promote 的结论不能经 `verify` 改成 `hold`/`reject`。
- 核验后按规则补 `verify_by`（复验到期日）；没有失效期的核验，久了等于没核验。
- `show` 在复核前不要用来看原判断（见复核一节）。

批量提交用 `verify-batch`（JSONL；每行一个对象，可带 `"seat"`，否则用 `--seat`；逐条独立成败，不整批回滚）：

```bash
python3 -m ic.desk verify-batch --file items.jsonl --seat technical --json
# 行示例：{"ref_id":"CE02","tier":"capability","decision":"promote","raw":"R-0123456789abcdef","excerpt":"...","reviewer":"...","seat":"technical"}
# promote 每行都要先 capture 并带 raw；hold/reject 可省略 raw
```

### 补列、追加与新增

全量命令、可写字段与当前归属见 `python3 -m ic.desk agent --json`。

```bash
# 补空列：字段必须归本席位；成对约束（strength+strength_basis / share+share_basis）同条给齐
python3 -m ic.desk set edges E001 strength='90%' strength_basis='TSMC 2025 20-F' --seat research --json
python3 -m ic.desk set capabilities hbm spec='...' --seat technical --json

# 追加增量记录：只可追加 status_log / state_vars / predictions / assumptions / buffers
python3 -m ic.desk append state_vars --col id SV027 --col date 2026-12-12 \
    --col target_type capability --col target_id hbm --col var capacity --col value 470 \
    --col unit '千片/月' --col basis wafer_starts --col evidence B --col source_url '<URL>' \
    --seat technical --json
```

`append predictions` 的列是 **`tier_basis`**（`capability` / `holder` / `company` / `state`），不是旧编号：
技术专家写 `capability`（及共写的 `state`），行研写 `holder` / `company`（及共写的 `state`）。
`assumptions` 用 `tier` 列。示例：

```bash
python3 -m ic.desk append predictions --col id P001 --col created 2026-12-17 \
    --col tier_basis company --col basis_refs 'E001;E004' \
    --col claim '<可证伪判断>' --col mechanism '<为什么>' --col horizon_date 2027-06-30 \
    --col falsifier '<什么情况算错>' --col confidence medium --col status open \
    --seat research --json
```

多条一次写用 `append-batch`（JSONL，逐条独立成败；每行可带 `"seat"`，否则用 `--seat`）：

```bash
python3 -m ic.desk append-batch --file items.jsonl --seat research --json
```

**新增结构数据不是只有架构能做，也不是人人可写。** 用 `add`，枚举／必填／引用完整性／结构规则写入时校验：

```bash
# 能力侧结构数据归技术专家
python3 -m ic.desk add capabilities --col id lpddr-module --col name 'LPDDR Module' \
    --col name_zh 'LPDDR 模组' --col kind packaging --col layer memory --seat technical --json
python3 -m ic.desk add capability_edges --col id CE52 --col src lpddr-module \
    --col dst hbm --col relation substitutes --col item '推理侧内存替代' \
    --col subst_level 3 --col evidence C --seat technical --json

# 公司节点、公司关系、影子边、能力持有归行研；按表席位校验，不要跨席写
python3 -m ic.desk add shadow_edges --col id S001 --col src tsmc --col dst huawei \
    --col type supply --col item 'N+2 代工' --col evidence D --col claim_source '券商研报' \
    --col claim_date 2026-01-15 --col status watch --seat research --json
```

候选能力判决归技术专家（`accept` 必须给 `capability_id`，`merge` 必须给 `merge_into`，`split` 必须写 note）：

```bash
python3 -m ic.desk decide CAND01 --decision accept --capability-id <id> \
    --note '<理由>' --seat technical --json
```

### 改错只走 `amend`

`set` **只填空列、不提供覆盖**；要改已有值一律 `amend`，旧值、理由、修改人一起进 `data/store.sqlite` 的 `amendments` 表。
`amendments` 表是仓外判断唯一修改史，仓内 git 无法替它追溯。

```bash
python3 -m ic.desk amend predictions P001 basis_refs='hbm;dram;SV001;SV003;SV004' \
    --reason '判定要用同一来源的投片与位元序列' --by <你的标识> --seat research --json
```

`amend` 拦三类改动：主键（改 id 等于换记录）、`last_verified`（只能经 `verify`）、
`edges.status`（状态变化必须走 `status_log`）；`reviews` 永不 amend。技术专家改 `edges` 时只能改
`subst_level` / `alt_suppliers` 等归属字段，不能借此写公司关系或份额。

### 读回状态观测

```bash
python3 -m ic.desk state hbm --var capacity --json
```

按 `(目标, 变量, 口径 basis)` 归组，同口径多值会标出冲突。`basis` 写清这个数在数什么
（投片 / 位元 / 收入 / 价格 / 时长…）；口径没登记就由该条所属席位 `amend ... basis=...`。
不同口径的数不能相加、不能取平均。

## 复核：带 scope 的盲态独立复核

复核**不是独立角色，也不是给原结论写评语**。同领域专家换盲态上下文，按对应 scope 的封闭清单重新读原文、独立取证，
然后把 verdict 追加到 `reviews`。核验与复核是两个问题：

| | 核验 `verify` | 复核 `review` |
|---|---|---|
| 问题 | 这条证据／关系成立吗 | 这个判断做得对不对 |
| 写入 | 写 `last_verified`、队列 decision、note 追加摘录 | 只向 `reviews` 追加一行 |
| 副作用 | 更新原判断、进入 core／队列 | **不改原结论、原核验人字段或原摘录** |
| 资格 | `capability` 技术；`holder`/`company` 行研 | `evidence` 技术／行研兼任；`technical` 仅技术且须 `--domain`；`structural` 仅宏观 |

复核流程（以宏观研究者为例；技术专家把 `--seat` 换成 `technical`，做一手核对用 `research` 或 `technical`）：

```bash
python3 -m ic.desk reviewable 5 --json --seat macro       # 只给盲态任务：对象、承重原因、已有/缺失 scope
# ↓ 不看原 verdict/note/摘录；先独立读原文、独立取证。不要在这里调用 show <ref_id>！
python3 -m ic.desk review CE38 --tier capability --scope structural \
    --verdict challenge --reason '<哪条结构不自洽／与已核结论冲突／强度超证据>' \
    --reviewer <复核人标识> --seat macro --json
```

技术复核示例：

```bash
python3 -m ic.desk reviewable 5 --json --seat technical
python3 -m ic.desk review CE01 --tier capability --scope technical --domain equipment \
    --verdict insufficient --reason '<按技术封闭清单说明>' --reviewer <复核人标识> --seat technical --json
```

- **`scope=evidence`**：核对原文数字／单位／期间、口径分母、引用对象、来源等级与实质；能读原文的技术或行研可兼任，原字段主落库，复核不改原字段。
- **`scope=technical`**：工艺是否可能、替代周期分界、是否把能做当量产、孤源判断；仅技术专家，必须 `--domain <领域>`。
- **`scope=structural`**：结构自洽与上下游数量矛盾、与已核结论冲突、结论强度是否超证据等级／证据不足却进 core；仅宏观研究者，`--domain` 可空。
- `reviewable` 与 `review` 都不先展示原 verdict／理由；`review` 是 append-only。**不同意时用 `review --verdict challenge`，绝对不要用 `verify` 改别人的结论。**
- `review` 自动发布派生产物：复核记录、承重覆盖与欠账会进入统一判断投影和页面。`review` 的 `--reason` 必填；`challenge` 必须写清原核验人该重新查什么。
- 承重 = core 条目 ∪ 单点候选 ∪ `sole`；每个承重点需 ≥2 个不同 scope 且含至少 1 条 `structural`。覆盖不足只记 warning／欠账，不拦写。

## 写完怎么看到自己的产出

**不用额外跑发布。** `verify` / `verify-batch` / `set` / `append` / `append-batch` / `add` /
`amend` / `decide` / **`review`** 写回成功后都会自动重建派生产物，返回里带页面地址
（`capture` 只往 `raw/` 落原件、不改判断，但默认自动发布让「核验 → 原始凭证」页可见）：

```json
{"ok": true, "data": {"published": true, "preview_url": "http://127.0.0.1:8787",
                      "preview_up": true, "rebuilt": ["derived.build", ...]}}
```

打开 `preview_url` 刷新即可；`preview_up=false` 说明服务没在跑，先 `make preview`。
批量连写多条时加 `--no-publish`，全部写完后统一发布一次：

```bash
python3 -m ic.desk publish --json
```

发布只重建派生产物（派生库 + 前端 JSON + 复核投影），**不写任何判断资产**；白名单 `config.PUBLISH_CHAIN`
由 `make arch` 机械校验，因此发布本身不需要 `IC_ALLOW_PROD_WRITE=1`。
`status --json` 同时给出统一判断投影的核验进度、复核覆盖与欠账、候选判决和空列缺口；
`goals --seat <席位>` 只显示该席位有资格做的目标与缺口。

## 你（内容席位）不该做的事

- ✗ 改 `ic/` `tools/` `tests/` `web/` `schema/` `capabilities.toml` 里的任何文件——那是产品／架构／研发一体化角色的工作
- ✗ 跑 `make ci` / `make data` / `make build` / `python3 -m ic run`（`make preview` 可以，只起本地服务）
- ✗ 直接编辑 `data/store.sqlite` 等策展数据库表（绕过写守卫与枚举校验）
- ✗ 改口径（优先级公式、层权重、枚举取值、派生规则）
- ✗ 写不归自己席位的字段／表／scope，或用 `verify` 表达对别人结论的异议
- ✗ 因为「数据看起来不对」就改代码——先在 `status` 里报出来

### 遇到这些就停下，交回一体化架构角色

- 需要新增列、修改枚举取值或调口径
- 需要新增一条**能力实现**（`capabilities.toml` 里的一个能力），而不是一条能力数据
- 校验报错，且原因在代码或口径而非数据
- 发现优先级排序看起来不合理
- 宏观研究者发现的系统性口径问题：以 `structural` 复核记录意见，交架构改规则，不直接改派生结果

## 架构角色（产品／架构／研发一体化）

你的入口是 `docs/WORKFLOW.md` 与 `make ci` + git。内容工作台对你同样可用作只读观察，但**不写任何判断列**。
代码、schema、枚举、口径实现、能力实现、写守卫、前端与测试都由你负责；内容判断数据由对应内容席位写。

关键约束（`make arch` 机械校验）：

- 零第三方运行时依赖（Python ≥ 3.11 标准库）
- 能力之间不得横向引用
- 路径真源在 `ic/config.py`，不得硬编码，数据路径不得锚定代码仓根
- `graphops` 必须是纯函数，run log 单写者
- 读写策展数据必须经 `store` / `tables`
- `PUBLISH_CHAIN` 只能包含输出落在派生区的能力
- 席位权限只在 `schema/seats.json` 定义，代码不得另抄一份
- 改口径或 schema 时同步 `docs/COLLAB.md`、`schema/framework.json` 与测试

## 开发 worktree 与完整闭环

主 worktree 是 `~/WorkBuddy/IndustryChain`，必须保持在 `main` 且干净；它只用于同步已合入代码与执行本地 `make cd`，**不在主 worktree 直接开分支写功能**。

每个 feature / fix 从最新 `origin/main` 开独立开发 worktree：

```bash
cd ~/WorkBuddy/IndustryChain
git fetch origin main
git worktree add -b feat/<name> ~/WorkBuddy/Worktrees/IndustryChain/<name> origin/main
cd ~/WorkBuddy/Worktrees/IndustryChain/<name>

make sandbox-reset          # 当前分支专属 test 沙盒 test/<slug>，端口取 18788 起最小空闲端口
make preview ENV=test       # 首次自动构建；Ctrl+C 结束；绝不读写 prod
make ci                     # 完整 hermetic 门禁（按需局部：make ci-backend / make ci-web）
```

- 功能改动、提交、推送、开 PR 都在开发 worktree / feature 分支完成；不要污染主 worktree 的 `main`。
- 活跃 test 沙盒端口互不重复；同沙盒 `reset` 保留端口，`remove`/合入清理释放端口供后续新沙盒复用。
- harness / WorkBuddy 自动生成的 worktree（如 `workbuddy/*`）同样遵守分支级沙盒与端口隔离。
- push 后由 GitHub Actions 按改动路径精准执行 `backend` / `web`，所有改动都跑 `hygiene`；聚合检查 `ci` 必须绿，PR 走 squash merge（远端 feature 分支自动删除）。

**PR 合入后的完整收尾（缺一不可：先清开发 worktree，再更新主 worktree 并部署）：**

```bash
# 1) 清理已合入的开发 worktree 与本地分支（先确认 PR 已 MERGED、worktree 干净）
cd ~/WorkBuddy/IndustryChain
git worktree remove ~/WorkBuddy/Worktrees/IndustryChain/<name>
git branch -D feat/<name>          # squash 合入后只能确认 PR merged 再删，不用 --force 掩盖未提交改动
git worktree prune
make sandbox-prune                 # 兜底清理已合入沙盒（post-merge / make cd 也会自动清）

# 2) 更新主 worktree 并部署
git fetch origin main
git switch main
git merge --ff-only origin/main    # post-merge hook 自动清理对应 test 沙盒
make cd                            # 校验精确 commit 的 GitHub CI 绿 → 备份 → 只读构建冒烟 → 切换 → 重启 → 健康检查
```

收尾核对：`git status -sb` 干净且 `main...origin/main` 同步；`make sandbox-list` 无已合入沙盒残留；`curl -fsS http://127.0.0.1:8787/api/ping` 返回 `{"mode":"local"}`。
不要删除主 worktree；不要用 `git worktree remove --force` 掩盖未提交改动。

## 环境

只有两个环境，均在本地仓外数据根：

| 环境 | 用途 | 数据根 | 策展区 |
|---|---|---|---|
| `IC_ENV=prod` | **内容开发的写入目标**：判断资产就在这里 | `~/WorkBuddy/IndustryChain-data/prod/` | 需 `IC_ALLOW_PROD_WRITE=1` |
| `IC_ENV=test` | 每个 feature/worktree 独立隔离沙盒（合成小样本，端口 18788 起） | `~/WorkBuddy/IndustryChain-data/test/<sandbox-id>/` | 测试可写，绝不复制/污染 prod |

`IC_TEST_SANDBOX` 显式指定沙盒 id；未指定时跟随当前 git 分支自动推导。`make sandbox-reset`
重置当前 feature 沙盒，`make preview ENV=test` 启动其预览，`make sandbox-rm` 删除当前沙盒；
已合入 `main` 的 feature 沙盒由本地 `make cd` 与 `.githooks/post-merge` 自动清理。
CI（GitHub）与本地 `make ci` 使用一次性临时数据根，不触碰真实 prod 或 feature 沙盒。

**内容写 prod，沙盒只做隔离试验。** `verify` / `set` / `append` / `add` / `amend` / `decide` / `review`
写的是行级策展数据，它本身就是判断资产；写进 test 沙盒的结论不会回流 prod，也不构成正式判断。

写 prod 的固定动作：**先 `make backup ENV=prod`，写时加 `IC_ALLOW_PROD_WRITE=1` 与 `--seat <席位>`（或 `IC_SEAT`），写后 `make check ENV=prod`。**
`make data` / `release` / `cd` 别顺手在 prod 写判断——`make cd` 是本地正式部署入口，只读引用 prod 策展区，绝不写判断资产。
`ALLOW_PROD_WRITE=1` 是「我要写判断」的声明，不是给重建开的口子。

## 硬规矩

1. **不虚构数字。** `share` / `strength` 必须来自实际披露，且必须同时写 basis 列；由对应席位填写。
2. **口径必须结构化。** `state_vars.basis` 写清这个数在数什么；同口径多值分列保留，不合并、不取平均；按 `var` 归对应席位。
3. **无核验不升级。** `promote` 必须引用一条 `raw/` 原件并附能在其中逐字找到的原文摘录，证据链追加进 `evidence_links`；查不到原文就用 `hold`，不要猜、不要凭空补摘录。
4. **已否认 ≠ 尚未证实。** 影子边 `refuted` 必须写明由谁在何时否认。
5. **复核不覆盖。** 不同意用 `review --verdict challenge`，不改原记录；要改原结论由原核验席重跑 `verify`。
6. **一律加 `--json`。** 不要解析中文表格文本；统一信封 `{"ok","command","data"|"error"}`。

## 一句话

**一体化架构角色负责代码、契约与口径；技术／行研专家按归属生产判断，宏观研究者只做 `structural` 复核与口径建议；复核是技术／行研／宏观按 scope 资格做的盲态 append-only 动作。**
三方共用一份写回语义（`ic/content.py`）和一份席位矩阵（`schema/seats.json`），所以不会漂移。
