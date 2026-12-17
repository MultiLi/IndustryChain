# 开发工作流

面向 agent 与人协作的本地工作流。核心约束：**数据在代码仓之外，代码仓只留代码与契约**。
策展数据是判断资产，仓外存放让仓内任何操作（切分支、rebase、`git clean`、worktree 切换）
都不可能碰到它。

本文讲开发、环境、测试沙盒、CI/CD、门禁、交付与恢复；**谁可以写什么判断、谁能做哪一种复核不看本文**：
分工原则见 `docs/COLLAB.md`，可执行席位矩阵见 `schema/seats.json`。发布、门禁、
架构约束由产品／架构／研发一体化角色负责；技术／行研专家按工作台入口写判断，宏观研究者只做 `structural` 复核与口径建议。

## 只有两个环境：prod 与 feature test 沙盒

通过 `IC_ENV` 切换，取值 `prod`（默认）| `test`。**两个环境都在本地仓外数据根**：

```text
~/WorkBuddy/IndustryChain-data/          # IC_DATA_ROOT 可覆盖（如外接磁盘）
├── prod/                                # 唯一正式环境，长期保留
│   ├── data/store.sqlite                # 策展数据（判断资产）：curated 表 + 队列表
│   ├── docs/  fin/  work/               # 人读文档、财务、协作队列（判断资产，prod 默认只读）
│   ├── raw/                             # 原始凭证：capture 写入的不可变原件，按 raw_id 分目录
│   ├── derived/graph.sqlite             # 派生图缓存（视图，可删重建）
│   ├── marts/marts.sqlite               # 派生分析表（分桶/割边/单点，可重建）
│   ├── reports/  runs/                  # 人读报告与执行日志（可重建/append-only）
│   ├── web-public/  web-dist/           # 前端导出数据与静态产物
│   ├── logs/                            # prod 常驻服务日志
│   └── deploy/                          # 部署记录与旧产物回滚点（CD 管理）
├── test/
│   ├── .registry.json                   # feature 沙盒端口/分支/时间登记（18788 起最小空闲端口）
│   └── <sandbox-id>/                    # 每个 feature/worktree 一个隔离沙盒，结构与 prod 同构
│       ├── data/store.sqlite            # 合成小样本（8 节点 / 6 边），绝不复制 prod
│       └── derived/ marts/ ... web-*    # 沙盒自己的推导与预览产物
├── backup/                              # 跨环境共享的备份根（按备份名区分）
└── dev/（旧目录，仅保留不删，代码不再读取）
```

代码仓（git）只有：`ic/` `tools/` `tests/` `web/src/` `schema/` `capabilities.toml` `docs/` 等源码与契约。
旧共享 `test/` 与 `dev/` 目录按用户要求保留，待所有 feature 上线后再清理。

**环境是数据边界，不是安全边界。** test 沙盒里的结论不会回流 prod；dev 已退役。

### feature 级 test 沙盒

- 沙盒 id：`IC_TEST_SANDBOX` 显式指定；否则由当前 git 分支推导为小写连字符 slug
  （detached HEAD 用 `detached-<短 commit>`）。显式 id 必须匹配 `[a-z0-9][a-z0-9-]{0,63}`，
  禁止 `/`、`..`、大写与旧共享目录名。
- 端口：注册表从 **18788** 起分配**当前活跃沙盒最小的空闲端口**；同一时刻活跃沙盒端口不重复。
  `reset` 同一沙盒保留原端口；`remove` / 合入清理释放端口，后续新沙盒可复用最小空闲端口（18788、18789…）。
- 种子：`tools/seed_env.py test` 只写合成小样本，不提供“复制 prod”通路。

```bash
make sandbox             # 当前 feature 的沙盒 id / 数据路径 / 分配端口
make sandbox-reset       # 创建或重置当前 feature 沙盒并 seed（分配端口）
make preview ENV=test    # 在沙盒自己的端口起本地预览（默认从 18788 起）
make sandbox-rm          # 手工删除当前 feature 沙盒
make sandbox-list        # 列出全部 feature 沙盒与端口
make sandbox-prune       # 手工清理已合入 main 的 feature 沙盒
```

**代码合入后自动清理对应沙盒**：
- `make cd` 每次成功校验新 main 并部署后调用 `tools/sandbox.py prune`；
- 本地 `.githooks/post-merge` 在合并/拉取 main 后也会调用 `prune`；
- 判定依据：该分支（或记录 head/base）对应 PR 已 merged（覆盖 squash/rebase/删分支），
  或分支 tip 已合入 `origin/main`；只删除 `<IC_DATA_ROOT>/test/<sandbox-id>/` 及其注册记录。
- 未合入的沙盒、`main` 的沙盒与旧共享目录不会被自动删除。

## prod 只读

prod 的**策展区**（`data/store.sqlite`、`fin/`、`work/`、`docs/`）默认只读。`raw/` 按原规则是
不可变原件写入区，不设放行开关。派生产物（`derived/` `marts/` `reports/` `runs/` `web-*`）
是缓存，prod 允许重建。

| 目标 | prod 默认 | 说明 |
|---|---|---|
| `data/store.sqlite`、`fin/`、`work/`、`docs/` | **只读** | 判断资产，仓外无版本历史，覆盖即丢失 |
| `derived/` `marts/` `reports/` `runs/` `web-*` | 可写 | 缓存，prod 要能重建才能出报告 |

```bash
make backup ENV=prod                     # 写判断前先备份
make release ENV=prod                    # 只读发布链 + 构建 + 冒烟，不写策展区
make data ENV=prod ALLOW_PROD_WRITE=1    # 全量 run-all（会重写队列，显式放行；CD 不走这里）
```

真正的安全边界是文件系统权限；`IC_ALLOW_PROD_WRITE=1` 防的是误操作。
`make cd` 永远不设置 `IC_ALLOW_PROD_WRITE=1`，不调用 `run-all`，不写 prod 策展数据。

## 分支、开发 worktree 与 PR

| 位置 / 分支 | 用途 | 规则 |
|---|---|---|
| 主 worktree `~/WorkBuddy/IndustryChain`（`main`） | 唯一部署源 | 必须保持 `main` 且干净；只用于快进 `origin/main` 与执行 `make cd`，不直接开发 |
| 开发 worktree `~/WorkBuddy/Worktrees/IndustryChain/<name>`（`feat/*` `fix/*`） | 功能/修复开发 | 从最新 `origin/main` 创建，配当前分支专属 test 沙盒；PR 合入后清理 |

```bash
# 开开发 worktree（主 worktree 不动）
cd ~/WorkBuddy/IndustryChain
git fetch origin main
git worktree add -b feat/sec-edgar-collector ~/WorkBuddy/Worktrees/IndustryChain/sec-edgar-collector origin/main
cd ~/WorkBuddy/Worktrees/IndustryChain/sec-edgar-collector

make sandbox-reset                         # 当前 feature 沙盒（合成种子，18788 起最小空闲端口）
make preview ENV=test                      # 沙盒预览（首次自动构建；Ctrl+C 结束）
make ci                                    # 本地完整 hermetic 门禁（按需局部：make ci-backend / make ci-web）
git push -u origin feat/sec-edgar-collector
gh pr create --fill                        # GitHub 按路径精准 CI 通过后 squash merge；远端分支自动删除
```

**合入后的完整闭环（先清理开发 worktree，再更新主 worktree 并部署）：**

```bash
cd ~/WorkBuddy/IndustryChain
# 1) 清理已合入的开发 worktree（确认 PR merged、无未提交改动）
git worktree remove ~/WorkBuddy/Worktrees/IndustryChain/sec-edgar-collector
git branch -D feat/sec-edgar-collector
git worktree prune
make sandbox-prune                         # 兜底；post-merge / make cd 也会自动 prune 已合入沙盒

# 2) 更新主 worktree 并本地 CD
git fetch origin main
git switch main
git merge --ff-only origin/main            # post-merge hook 自动清理对应沙盒
make cd                                    # 验证精确 commit CI 绿 → 备份 → 只读构建冒烟 → 切换 → 重启 → 健康检查
```

不要在主 worktree 直接开发；不要用 `git worktree remove --force` 掩盖未提交改动；确认 PR 已合并后才删本地分支。
GitHub 已配置 `delete_branch_on_merge=true`，PR 合入后自动删除远端 feature 分支。

## 门禁：hermetic、本地与 GitHub 同构

`make ci` 是唯一权威入口（`tools/gate.py all`），自动创建仓外一次性 `$TMPDIR` 数据根，
设 `IC_ENV=test`、`IC_TEST_SANDBOX=gate`，seed 合成样本后依次执行，结束自动清理：

| 环节 | 命令/实现 | 抓什么 |
|---|---|---|
| 静态检查 | ruff | 未用变量、导入顺序、风格 |
| 架构约束 | `tools/arch_check.py` | 零第三方运行依赖、能力隔离、路径真源、graphops 纯函数、写入经 store、席位矩阵单一真源等 |
| 单元测试 | `unittest discover` | 全部测试（含环境/沙盒隔离、sandbox 端口分配） |
| 数据校验 | `python3 -m ic check` | 结构与语义校验（`graph.validate`） |
| 幂等性 | `-k Idempotency` | 连跑两次全量能力产物一致 |
| 类型检查 | `npm run typecheck` | 前端 TypeScript |
| 发布链 + 构建冒烟 | `ic.desk publish` → `vite build` → `tools/smoke_dist.py` | 只读发布链、产物完整且与环境同源 |
| 内容闭环 | `ic.desk set` / `amend --no-publish` | 写回自动发布真实生效；`--no-publish` 真的不刷新 |

`make test` / `make idempotent` 也通过 `tools/gate.py` 各自在一次性临时数据根执行，**任何单测都不会写真实
prod 或 feature 沙盒**。`tests/test_env_isolation.py` 锁死：非法 `IC_ENV`（含退役的 `dev`）被拒；
prod 与各 `test/<id>` 根互斥且都在仓外；非法 sandbox id 被拒；prod 策展写入被拒而派生产物可写；
test 沙盒可写；schema 与 `capabilities.toml` 留在仓内且两环境共享。

### CI：GitHub Actions（按改动路径精准触发）

`.github/workflows/ci.yml` 只在 GitHub 临时 runner 的仓外临时数据根跑合成种子，不需要本地数据/密钥，不上传数据 artifact。
路径分类由 `tools/ci_changes.py` 负责（有单测 `tests/test_ci_changes.py`）：

| 改动路径 | 触发 jobs |
|---|---|
| `ic/` `tools/` `tests/` `capabilities.toml` `.githooks/` | `hygiene` + `backend`（ruff、arch、单测、check、幂等、内容发布闭环；无需 Node） |
| `web/` | `hygiene` + `web`（前端 typecheck、只读发布导出、vite build、smoke；无需后端单测） |
| `Makefile` `pyproject.toml` `schema/` `.github/workflows/` | `hygiene` + `backend` + `web` 全跑 |
| 仅 `docs/` `README.md` `AGENTS.md` `.workbuddy/skills/` | 仅 `hygiene`（检查无数据/产物路径入仓）；backend/web 自动 skipped |
| `workflow_dispatch` | 全量 `backend` + `web` |

聚合 job `ci` 始终运行（`if: always()`），校验 `changes`/`hygiene` 成功、被选中的 `backend`/`web` 成功、未选中的允许 skipped，
因此分支保护与本地 `make cd` 只需/只认唯一 status check `ci`。触发：`pull_request`、`push main`、`workflow_dispatch`。

本地等价命令：`make ci`（全量）、`make ci-backend`、`make ci-web`（均 hermetic 临时数据根）。
`main` 分支保护：要求 PR、`ci` 通过（strict，审批 0）、linear history、禁止 force push/删除、管理员同样受限；
仓库开启 `delete_branch_on_merge=true`，PR 合入自动删除远端 feature 分支。

### 本地 Git hooks

`core.hooksPath = .githooks`（克隆后确认 `git config core.hooksPath .githooks`）：

| Hook | 规则 |
|---|---|
| `pre-commit` | 数据路径不得入仓；代码改动跑 ruff + arch + `tools/gate.py test`（临时数据根） |
| `commit-msg` | `<type>: <为什么>`，type ∈ feat/fix/refactor/test/chore/docs 等，描述有实质内容 |
| `pre-push` | 禁止直推 `main`/`master`；完整 CI 交给 GitHub Actions，本地发布只走 `make cd` |
| `post-merge` | 合并/拉取后自动清理已合入 PR 的 feature test 沙盒（失败不阻塞合并） |

## CD：本地固化入口 `make cd`

CD 不跑在 GitHub，由本地 `tools/cd.py` 顺序执行，失败即停、fail-closed：

1. **前置校验**：必须在主仓 `main`、工作区干净；`git fetch origin main`（默认协议失败回退
   HTTP/1.1），本地只允许快进（若本地 main 有未推送提交则拒绝）。
2. **验证 GitHub CI**：通过 `gh api` 查询 `origin/main` 精确 commit 的 `ci` workflow `push/main`
   run，必须 `completed/success`；运行中默认最多等 900 秒（`IC_CD_WAIT_SECONDS` 可调），
   失败/超时/查不到一律拒绝部署。
3. **备份 prod**：`python3 -m tools.backup create`，先备份 `data/fin/work/docs/raw`。
4. **staging 只读构建**：在 `<prod>/.staging/<sha>-<stamp>/prod` 创建临时根，把 `data/fin/work/docs/raw`
   以指向真实 prod 的符号链接挂入；设 `IC_ENV=prod IC_ALLOW_PROD_WRITE=0` 只跑
   `config.PUBLISH_CHAIN`（`derived.build`、`web.export`、`evidence.export`、`framework.export`、
   `docs.export`）→ `vite build` → `tools/smoke_dist.py`。staging 的剩余写入受 prod 只读守卫约束，
   不触碰真实 prod 策展表。失败则删除 staging、prod 原样不动。
5. **原子切换 + 重启 + 健康检查**：冒烟通过后把旧 `derived` / `web-public` / `web-dist` 移入
   `prod/deploy/backups/<sha>-<stamp>/` 作为回滚点，移入 staging 产物；追加 staging 的 run log 到 prod。
   由 `tools/cd.py` 渲染/安装 canonical launchd 单元 `com.industrychain.serve.prod`
   （主仓 worktree、绑定 `127.0.0.1:8787`、`IC_ENV=prod`、`IC_ALLOW_PROD_WRITE=0`），重启并检查
   `/api/ping` 与首页；失败自动恢复旧产物并重启旧服务。首次执行会接管手工旧进程并退役
   `com.industrychain.serve.test` 旧 plist。
6. **记录与清理**：成功/回滚写入 `prod/deploy/deployments.jsonl`；成功后调用
   `tools/sandbox.py prune` 清理已合入代码对应的 feature 沙盒。

部署产物路径固定：prod 服务 `127.0.0.1:8787`；feature test 预览端口从 `18788` 起分配最小空闲端口（活跃沙盒不重复，释放后可复用）。

## 备份

策展数据在仓外、无版本历史，覆盖即丢失。备份是只读动作，prod 下无需放行：

```bash
make backup                 # 打包当前环境 data/store.sqlite fin/ work/ docs/ raw/ + 校验和
make backups                # 列出全部备份
make backups VERIFY=<名字>  # 校验某一份（损坏的备份比没有备份更危险）
python3 -m tools.backup prune --keep 10
```

`raw/` 是 `promote` 的原件锚点，随备份一起留存；丢了原件，对应判断的摘录就无法再回到原文。
恢复**刻意不提供命令**：自动恢复最容易在“我以为备份是好的”时把坏数据写进 prod。
请人工核对 `verify` 结果后手工拷贝。

## 可回溯性

数据不在 git 里，因此“这个结论基于哪版数据”由 `runs.jsonl` 里每条记录的**输入指纹**回答。
`runs/` 是 append-only 凭证，不入 git；CD 部署记录在 `prod/deploy/deployments.jsonl`（commit SHA、CI run、备份、回滚点）。

## 新增能力的步骤

1. 在 `capabilities.toml` 声明（`make arch` 会校验 entry 可导入、命名空间合法、依赖无环）
2. 在 `ic/capabilities/` 实现 `run(ctx) -> dict`
3. 读写数据一律用 `store` 或 `tables`（后者已委托 store）
4. 补 `tests/`，在 feature 沙盒验证后跑 `make ci`

不得横向引用其他能力、不得硬编码路径、不得写 run log、不得绕过 store 直接读写文件
（`make arch` 会拦直接 `sqlite3.connect` 或重新引入 CSV 的写法）。

## 内容工作台（席位入口）

分工原则与字段归属只在 `docs/COLLAB.md`，机器可读权限只在 `schema/seats.json`；
完整操作契约见 `AGENTS.md` 与 `python3 -m ic.desk agent --json`。本文件不另抄权限表。
内容工作台 `python3 -m ic.desk` 只做内容动作，不碰代码、schema、口径与构建。

写命令必须显式声明内容席位：`--seat technical|research|macro`，或设置 `IC_SEAT`。
知识层只用业务名与机器键：能力依赖（`capability`）、能力持有（`holder`）、
公司关系（`company`）、状态观测（`state`）。

`verify --tier capability|holder|company` 的资格：`capability` 归技术专家，`holder`/`company` 归行研专家。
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

**写回自动发布**：`verify` / `verify-batch` / `set` / `append` / `append-batch` / `add` / `amend` /
`decide` / `review` 成功后都会重建派生产物，返回 `published` 与 `preview_url`。
批量连写可加 `--no-publish`，最后统一 `python3 -m ic.desk publish --json`。
`publish` 只重建 `config.PUBLISH_CHAIN` 的派生产物，不写判断资产。
所有子命令支持 `--json`，统一信封 `{"ok","command","data"|"error"}`。

## 本地服务

- **prod**：`make preview ENV=prod` 或 launchd `com.industrychain.serve.prod`（由 `make cd` 统一安装/重启），
  固定 `127.0.0.1:8787`，默认只读；写判断须显式 `IC_ALLOW_PROD_WRITE=1` 启动。
- **test feature 沙盒**：`make preview ENV=test`，端口从 18788 起分配空闲端口（活跃沙盒不重复，删除后释放可复用），前台运行，Ctrl+C 结束。
  不再有常驻 test launchd 服务。
