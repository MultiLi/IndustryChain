# 开发工作流

面向 agent 与人协作的本地工作流。核心约束：**数据在代码仓之外，代码仓只留代码与契约**。
策展数据是判断资产，仓外存放让仓内任何操作（切分支、rebase、`git clean`、worktree 切换）
都不可能碰到它。

本文只讲开发、环境、门禁、交付与恢复；**谁可以写什么判断、谁能做哪一种复核不看本文**：
分工原则见 `docs/COLLAB.md`，可执行席位矩阵见 `schema/seats.json`。本文的发布、门禁、
架构约束由产品／架构／研发一体化角色负责；技术／行研专家按工作台入口写判断，宏观研究者只做 `structural` 复核与口径建议。

## 数据在哪

```
~/WorkBuddy/IndustryChain-data/          # IC_DATA_ROOT 可覆盖（如外接磁盘）
├── prod/                                # 唯一发布环境，策展区只读
│   ├── data/store.sqlite                # 策展数据（判断资产）：curated 表 + 队列表
│   ├── docs/                            # 人读文档（不可重建）
│   ├── raw/                             # 原始凭证：capture 写入的不可变原件，按 raw_id 分目录
│   ├── derived/graph.sqlite             # 派生图缓存（视图，可删重建）
│   ├── marts/marts.sqlite               # 派生分析表（分桶/割边/单点，可重建）
│   ├── reports/  runs/                  # 人读报告与执行日志（可重建）
│   └── web-public/  web-dist/           # 前端产物
├── dev/                                 # prod 全量镜像，在真实规模上试验
└── test/                                # 固定小样本（8 节点 / 6 边），秒级门禁
```

代码仓（git）只有：`ic/` `tools/` `tests/` `web/src/` `schema/` `capabilities.toml` `docs/`。

**所有数据读写必须经 `ic/store.py`。** 它是唯一入口，负责 prod 只读守卫。
`make arch` 会拦住绕过 store 的写操作。

## 环境

通过 `IC_ENV` 切换，三环境**跑同一份代码、同一套契约**，只切数据与产物。

```bash
make env                  # 看当前环境与路径映射
make seed ENV=test        # 生成 test 种子（固定小样本）
make seed ENV=dev         # 生成 dev 种子（复制 prod 策展数据）
make ci ENV=test          # 在 test 环境跑全量门禁
make dist ENV=dev         # 在 dev 环境出包
make preview ENV=dev      # 起 dev 环境的服务（可写回核验/复核结果）
```

| 类别 | 随环境 | 理由 |
|---|---|---|
| `data/store.sqlite` | 是 | 判断资产，dev/test 的实验改动不得污染 prod |
| `derived/` `marts/` `reports/` `runs/` `raw/` | 是 | 混用会让人分不清结论出自哪份数据 |
| `web-public/` `web-dist/` | 是 | 构建期固化，必须与数据同源 |
| `ic/` `tools/` `tests/` | **否** | 同一份代码跑所有环境，否则测试失去意义 |
| `schema/` `capabilities.toml` | **否** | 若分环境，`validate_framework()` 就抓不到漂移 |

**环境是数据边界，不是安全边界。** dev 里通过的 `ic check` 在 prod 语义上同样成立，
但数据不同，**不构成发布许可**。

## prod 只读

prod 的**策展区**（`data/store.sqlite`、`docs/`）默认只读。开发过程读多少都行，写入被拒。

| 目标 | prod 默认 | 说明 |
|---|---|---|
| `data/store.sqlite`、`docs/` | **只读** | 判断资产，仓外无版本历史，覆盖即丢失 |
| `derived/` `marts/` `reports/` `runs/` `web-*` | 可写 | 缓存，prod 要能重建才能出报告 |

```bash
make dist                      # prod：写 store.sqlite 队列表被拒（守卫生效）
make dist ALLOW_PROD_WRITE=1   # prod：显式声明"我要改判断资产"
make dist ENV=dev              # dev：正常出包
```

守卫防的是**误操作**，不是恶意绕过——`IC_ALLOW_PROD_WRITE=1` 或直接改 `config.py` 都能突破。
真正的安全边界是文件系统权限。

一个后果需要知道：prod 下 `run-all` 会在 `graph.verify_queue` 处停下（它要重写 `store.sqlite#verify_queue`），
因此 **prod 默认跑不完整链路**。日常开发用 dev；出 prod 报告时显式放行。

## 分支

| 分支 | 用途 | 谁能推 |
|---|---|---|
| `master` | 已验证的稳定状态 | 仅合并，pre-push 拦截直推 |
| `feat/*` `fix/*` | 代码改动 | 任何人，经 pre-push 门禁 |
| `workbuddy/*` | WorkBuddy worktree 自动创建 | agent |

数据已不在 git 里，因此不再需要 `data/*` 分支——数据改动直接落在外部数据根。

```bash
git switch -c feat/sec-edgar-collector   # 从 master 开分支
# ... 改动 ...
make ci                                   # 本地门禁
git commit                                # hooks 自动校验
git push -u origin feat/sec-edgar-collector
```

## 门禁

`make ci` 是权威关卡，六个环节任一失败即非零退出：

| 环节 | 命令 | 抓什么 |
|---|---|---|
| 静态检查 | `make lint` | ruff：未用变量、导入顺序、风格 |
| 架构约束 | `make arch` | 零第三方依赖、能力隔离、路径真源、graphops 纯函数、runlog 单写者、**读写经 store**、不锚仓根、entry 契约、发布白名单安全、席位矩阵单一真源等（以 `tools/arch_check.py` 当前实现为准） |
| 单元测试 | `make test` | 全部 `unittest`，在 test 环境跑（含写操作的测试需要可写环境；数量现跑现看，不写死） |
| 数据校验 | `make check` | 结构与语义校验（`graph.validate`），只读，prod 可跑 |
| 幂等性 | `make idempotent` | 连跑两次产物必须一致（恒用 test 环境） |
| 类型检查 | `make typecheck` | 前端 `tsc --noEmit` |

`make arch` 的每条约束都对应一个真实的失效模式，写在 `tools/arch_check.py` 的 docstring 里。
它们守的是"看起来能跑、但会慢慢腐蚀结构"的写法——单靠人工 review 守不住。

`tests/test_env_isolation.py` 单独守数据边界：数据根必须在仓外、三环境不得共享数据根、
prod 策展写入必须被拒而派生产物可写、dev 可写、显式放行生效、契约三环境同一份且留在仓内。

## Git hooks

通过 `core.hooksPath = .githooks` 纳入版本管理，因此 hooks 本身可被 review、可随仓库分发。
克隆后需确认：

```bash
git config core.hooksPath .githooks
```

| Hook | 规则 |
|---|---|
| `pre-commit` | 代码改动跑 lint+arch+test |
| `commit-msg` | `<type>: <为什么>`，type ∈ feat/fix/data/refactor/test/chore/docs，描述不得少于 8 字 |
| `pre-push` | 禁止直推 master；推送前跑 `make ci` |

绕过用 `--no-verify`，但请确认后果——hooks 拦的都是历史上真出过问题的地方。

## 可回溯性

数据不在 git 里，因此"这个结论基于哪版数据"由 `runs.jsonl` 里每条记录的**输入指纹**回答。
`runs/` 是 append-only 凭证，不入 git；要长期归档请另存到 `raw/` 或外部存储。

## 交付

```bash
make dist ENV=dev                      # 重建数据 → 构建前端 → 产物冒烟检查
make dist ALLOW_PROD_WRITE=1           # 出 prod 包（会重写 verify_queue 表）
make preview ENV=dev                   # 起本地服务（127.0.0.1:8787），可写回核验/复核结果
```

冒烟检查（`tools/smoke_dist.py`）不开浏览器，专抓"构建成功、发布失败"的坑：
数据文件缺失、`meta.json` 缺指纹、`nodes=0` 数据管道断裂、绝对路径 base 导致子路径 404、
**环境错配**（产物 counts 必须与本环境策展 SQLite 表行数一致）、
**产物回流代码仓**（产物必须在数据根内）。

`make preview` 在 prod 下会提示核验／复核写回已禁用——写回会改 `store.sqlite` 队列与判断表，属策展区。

## 新增能力的步骤

1. 在 `capabilities.toml` 声明（`make arch` 会校验 entry 可导入、命名空间合法、依赖无环）
2. 在 `ic/capabilities/` 实现 `run(ctx) -> dict`
3. 读写数据一律用 `store` 或 `tables`（后者已委托 store）
4. 补 `tests/`，跑 `make ci`

实现里不允许藏隐式逻辑：不得横向引用其他能力、不得硬编码路径、不得写 run log、
**不得绕过 store 直接读写文件**（`make arch` 的 `check_data_read_via_store` 会拦直接用
直接 `sqlite3.connect` 或重新引入 CSV 的写法）。

## 内容工作台（席位入口）

分工原则与字段归属只在 `docs/COLLAB.md`，机器可读权限只在 `schema/seats.json`；
完整操作契约见 `AGENTS.md` 与 `python3 -m ic.desk agent --json`。本文件不另抄权限表。
内容工作台 `python3 -m ic.desk` 只做内容动作，不碰代码、schema、口径与构建。

写命令必须显式声明内容席位：`--seat technical|research|macro`，或设置 `IC_SEAT`。
知识层只用业务名与机器键：能力依赖（`capability`）、能力持有（`holder`）、
公司关系（`company`）、状态观测（`state`）。

```bash
python3 -m ic.desk goals --json --seat technical       # 本席位目标、实时缺口、完成判据
python3 -m ic.desk next 5 --json --seat technical      # 本席位按核验预算排序的待办
python3 -m ic.desk show CE02 --json                    # 单条要查什么、去哪查（复核前勿用于看原判断）
python3 -m ic.desk verify CE02 --tier capability --decision promote \
    --excerpt '<披露原文摘录>' --reviewer <核验人> --seat technical --json
python3 -m ic.desk reviewable 5 --json --seat macro    # 盲态复核任务：只看对象、承重原因、scope 缺口
python3 -m ic.desk review <ref_id> --tier capability --scope structural \
    --verdict challenge --reason '<按封闭清单说明>' --reviewer <复核人> --seat macro --json
```

`verify --tier capability|holder|company` 的资格是：`capability` 归技术专家，`holder` / `company` 归行研专家。
复核不是独立角色：`evidence` 由能读原文的技术／行研专家兼任，`technical` 仅技术专家且必须 `--domain`，
`structural` 仅宏观研究者。复核前走盲态 `reviewable`，不先看原 verdict／note／摘录；`review` 只追加 `reviews`，
不改原结论。scope 的封闭清单与资格见 `docs/COLLAB.md` 与项目级复核 skill。

写回语义集中在 `ic/content.py`，网页 `ic/serve.py` 与命令行 `ic/desk.py` 共用一份：

| 通道 | 语义 | 护栏 |
|---|---|---|
| `verify` / `verify-batch` | 提交核验结论 | `promote` 必附原文摘录；按 `tier` 校验席位 |
| `set` | 只补本席位负责的空列，**不能覆盖已有值** | 枚举、成对约束（值 + basis）、字段席位归属 |
| `append` / `append-batch` | 追加状态观测、预测、假设、状态日志、缓冲参数 | 必填、引用与口径校验；**不允许 append reviews** |
| `add` | 按席位新增结构数据行 | 枚举、引用完整性、不许自环、D/E 不进核心表、sole 唯一 |
| `amend` | 改本席位负责的已写入值 | 主键、`last_verified`、`edges.status` 不可改；旧值 + 理由 + 修改人进 `amendments` |
| `decide` | 候选能力判决（归技术专家） | `accept` 给 `capability_id`、`merge` 给 `merge_into`、`split` 写清拆分 |
| `review` | 按 scope 追加独立复核意见 | append-only、只追加 `reviews`、有资格校验、`--reason` 必填 |

`set` 填空白、`amend` 改已有值的分工是刻意的：改已写下的判断必须留审计。
`data/store.sqlite` 的 `amendments` 表是「这条判断为什么变过」的唯一凭证——仓外数据没有 git。
一次写多列时，`strength` + `strength_basis`、`share` + `share_basis` 必须同条命令给齐。
`append predictions` 使用 `tier_basis`（`capability` / `holder` / `company` / `state`），`append assumptions` 使用 `tier`。

**目标与缺口现算**：`ic.desk goals --seat <席位> --json` 把目标、命令序列、实时缺口、完成判据与禁令组织在一起；
`agent --json` 是全量命令／字段清单；`status --json` 给出统一判断投影的核验进度、复核覆盖与欠账、候选与空列缺口。
所有子命令支持 `--json`（全局或子命令后均可），输出统一信封 `{"ok","command","data"|"error"}`，不要解析中文表格。
`verify-batch` / `append-batch` 逐条独立成败、失败项带原因、不整批回滚；每行可带 `"seat"`，否则用 `--seat`。

**写回自动发布**：`verify` / `verify-batch` / `set` / `append` / `append-batch` / `add` / `amend` /
`decide` / `review` 成功后都会重建派生产物，返回里带 `published` 与 `preview_url`（服务未起时 `preview_up=false`）。
批量连写可加 `--no-publish`，最后统一 `python3 -m ic.desk publish --json`。发布只重建派生区，不写判断资产。
`review` 已经是被消费的输入：复核记录、承重覆盖与欠账进入统一判断投影、校验 warning、`status` 与页面导出，因此复核也自动发布。

项目级 skill（`.workbuddy/skills/`）：

| skill | 用途 |
|---|---|
| `industrychain-content` | 席位与动作路由：技术／行研／宏观／一体化架构，以及三种复核 scope |
| `industrychain-content-production` | 内容生产工作台通用契约：按席位操作、写回、发布 |
| `industrychain-content-review` | 按 scope 的盲态独立复核、封闭清单与复核流程 |

## 备份

策展数据在仓外、无版本历史，覆盖即丢失。备份是只读动作，prod 下无需放行：

```bash
make backup                 # 打包当前环境 data/store.sqlite docs/ raw/ + 校验和
make backups                # 列出全部备份
make backups VERIFY=<名字>  # 校验某一份（损坏的备份比没有备份更危险）
python3 -m tools.backup prune --keep 10
```

`raw/` 是 `promote` 的原件锚点，随备份一起留存；丢了原件，对应判断的摘录就无法再回到原文。
恢复**刻意不提供命令**：自动恢复最容易在"我以为备份是好的"时把坏数据写进 prod。
请人工核对 `verify` 结果后手工拷贝。

## GitHub Actions

`.github/workflows/ci.yml` 已写好但**未启用**（仓库无远端）。启用方式：推到 GitHub 后自动发现。
CI 只调用 `make`，不复写任何检查逻辑——两套实现必然漂移。

启用后需在 GitHub 设置分支保护：要求 status check `ci` 通过、禁止直推 master、要求 1 人 review。
注意 CI  Runner 上需要 `make seed ENV=test` 先建出 test 数据根。
