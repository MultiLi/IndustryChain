# 开发工作流

面向人与 agent 协作的本地开发、环境、沙盒、CI/CD、门禁与交付说明。
**谁可以写什么判断、谁能做哪一种复核不看本文**：分工原则见 [COLLAB.md](COLLAB.md)，
可执行权限由全局专家注册表 `experts/` 与领域职责 `domains/<domain>/responsibilities.json` 编译（[EXPERTS.md](EXPERTS.md)）；数据模型与字段见 [DATA.md](DATA.md)。

核心约束：**数据在代码仓之外，代码仓只留代码与契约**。策展数据是判断资产，仓外存放让仓内任何操作
（切分支、rebase、`git clean`、worktree 切换）都不可能碰到它。

## 环境：prod 与 feature test 沙盒

通过 `IC_ENV` 切换，取值只有 `prod`（默认）与 `test`。数据根由 `IC_DATA_ROOT` 指定
（默认值见 `ic/config.py`，`make env` 可打印实际路径），两个环境都在仓外数据根下：

```text
<IC_DATA_ROOT>/
├── prod/                                # 唯一正式环境，长期保留
│   ├── data/store.sqlite                # 策展数据（判断资产）：curated 表 + 队列表
│   ├── docs/  fin/  work/               # 人读文档、财务、协作队列（判断资产，prod 默认只读）
│   ├── raw/                             # 原始凭证：capture 写入的不可变原件，按 raw_id 分目录
│   ├── derived/graph.sqlite             # 派生图缓存（视图，可删重建）
│   ├── marts/marts.sqlite               # 派生分析表（分桶/割边/单点，可重建）
│   ├── reports/  runs/                  # 人读报告与执行日志（可重建/append-only）
│   ├── web-public/  web-dist/           # 前端导出数据与静态产物
│   ├── logs/                            # prod 常驻服务日志
│   └── deploy/                          # 部署记录、staging 与旧产物回滚点（CD 管理）
├── test/
│   ├── .registry.json                   # feature 沙盒端口/分支/时间登记（18788 起最小空闲端口）
│   └── <sandbox-id>/                    # 每个 feature/worktree 一个隔离沙盒，结构与 prod 同构
│       ├── data/store.sqlite            # 合成小样本（8 节点 / 6 边），绝不复制 prod
│       └── derived/ marts/ ... web-*    # 沙盒自己的推导与预览产物
└── backup/                              # 跨环境共享的备份根（按备份名区分）
```

**环境是数据边界，不是安全边界。** test 沙盒里的结论不会回流 prod；代码与契约
（`ic/`、`tools/`、`tests/`、`experts/`、`domains/`、`capabilities.toml`、`web/`）不分环境，两边共享同一份源码与契约。

领域包契约在仓内 `domains/<domain>/`，由 `IC_DOMAIN` 选择（默认 `ai-compute`）；数据根的一个实例只绑定一个领域包，
非默认领域必须显式指定独立的 `IC_DATA_ROOT`，否则配置加载即拒绝。可配置边界、新增领域与一致性测试见 [DOMAIN.md](DOMAIN.md)。

### feature 级 test 沙盒

- **定位**：只用于开发隔离预览与手工试验，合成种子，不读取也不复制 prod。
- **沙盒 id**：`IC_TEST_SANDBOX` 显式指定；否则由当前 git 分支推导为小写连字符 slug
  （detached HEAD 用 `detached-<短 commit>`）。显式 id 必须匹配 `[a-z0-9][a-z0-9-]{0,63}`，
  禁止 `/`、`..`、大写与保留目录名。
- **端口**：注册表从 **18788** 起分配**当前活跃沙盒最小的空闲端口**；同一时刻活跃沙盒端口不重复。
  `reset` 同一沙盒保留原端口；`remove`／合入清理释放端口，后续新沙盒可复用最小空闲端口。
- **命令语义**：`make sandbox-*` 永远操作 **test 数据根**，不需要也不改变 `ENV`；
  `make preview ENV=test` 才会按 `ENV` 切到沙盒并启动服务。

```bash
make sandbox             # 当前 feature 的沙盒 id / 数据路径 / 分配端口 / 是否已 seed
make sandbox-reset       # 创建或重置当前 feature 沙盒并 seed（保留/分配端口）
make preview ENV=test    # 在沙盒自己的端口起预览（不存在则自动 seed，首次自动构建产物）
make sandbox-rm          # 手工删除当前 feature 沙盒并释放端口
make sandbox-list        # 列出全部 feature 沙盒与端口
make sandbox-prune       # 清理已合入 main 的 feature 沙盒（兜底）
```

**沙盒何时清理**：

- `make cd` 每次成功校验远端 `main` 并部署后调用 `tools/sandbox.py prune`（失败不影响部署结果）；
- 本地 `.githooks/post-merge` 在合并/拉取 `main` 后也会调用 `prune`（失败不阻塞合并）；
- 判定依据：该分支对应 PR 已 merged（覆盖 squash/rebase/删远端分支），或分支 tip 已包含在
  `origin/main`。PR 判定依赖已登录的 `gh`；`gh` 不可用时只按分支祖先关系判定，若 `make sandbox-prune`
  提示无法查询，请先 `gh auth login`，或确认合入后用 `make sandbox-rm` 手工清理；
- 只删除 `<IC_DATA_ROOT>/test/<sandbox-id>/` 与其注册记录；未合入的沙盒、`main` 的沙盒不会被自动删除。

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
`make cd` 的备份、staging 构建与发布链始终以 `IC_ALLOW_PROD_WRITE=0` 运行，不调用 `run-all`、
不写 prod 策展数据；最终服务单元的 `IC_ALLOW_PROD_WRITE` 默认沿用现有 plist（缺省只读），
`make cd ALLOW_PROD_WRITE=1` 才显式以可写模式重启服务。

## 分支、开发 worktree 与 PR

| 位置 / 分支 | 用途 | 规则 |
|---|---|---|
| 主 worktree（`main`） | 唯一部署源 | 必须保持 `main` 且干净；只用于快进 `origin/main` 与执行 `make cd`，不直接开发 |
| 开发 worktree（`feat/*` `fix/*`） | 功能/修复开发 | 从最新 `origin/main` 创建，配当前分支专属 test 沙盒；PR 合入后清理 |

下面的 `<main-worktree>`、`<worktree-path>`、`<name>` 按本机习惯替换，不写死在仓库文档里：

```bash
cd <main-worktree>
git fetch origin main
git worktree add -b feat/<name> <worktree-path> origin/main
cd <worktree-path>

npm ci --prefix web       # 新 worktree 首次需要（web/node_modules 不在 git 里）
make sandbox-reset        # 当前 feature 沙盒（合成种子，18788 起最小空闲端口）
make preview ENV=test     # 沙盒预览（首次自动构建；Ctrl+C 结束）
make ci                   # 本地完整 hermetic 门禁（局部：make ci-backend / make ci-web）
git push -u origin feat/<name>
gh pr create --fill       # GitHub 按路径精准 CI 通过后 squash merge；远端分支自动删除
```

**合入后的完整闭环（先清理开发 worktree，再更新主 worktree 并部署）：**

```bash
cd <main-worktree>
# 1) 清理已合入的开发 worktree（确认 PR merged、worktree 干净）
git worktree remove <worktree-path>
git branch -D feat/<name>
git worktree prune
make sandbox-prune        # 兜底；post-merge / make cd 也会自动 prune 已合入沙盒

# 2) 更新主 worktree 并本地 CD
git fetch origin main
git switch main
git merge --ff-only origin/main   # post-merge hook 自动清理对应沙盒
make cd                           # 校验精确 commit CI 绿 → 备份 → 只读构建冒烟 → 切换 → 重启 → 健康检查
```

不要在主 worktree 直接开发；不要用 `git worktree remove --force` 掩盖未提交改动；确认 PR 已合并后才删本地分支。
GitHub 已配置 `delete_branch_on_merge=true`，PR 合入后自动删除远端 feature 分支。

## 门禁：hermetic、本地与 GitHub 同构

`make ci` 是唯一权威入口（`tools/gate.py all`），自动创建仓外一次性临时数据根，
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

`make ci-backend` 只跑后端部分（ruff/arch/单测/check/幂等/内容发布闭环，无需 Node）；
`make ci-web` 只跑前端部分（typecheck/目录导出/构建/冒烟）。
`make test` / `make idempotent` 也通过 `tools/gate.py` 各自在一次性临时数据根执行，
**任何单测都不会写真实 prod 或 feature 沙盒**。

`tests/test_env_isolation.py` 锁死：非法 `IC_ENV`（含已退役的 `dev`）被拒；prod 与各 `test/<id>`
根互斥且在仓外；非法 sandbox id 被拒；prod 策展写入被拒而派生产物可写；test 沙盒可写；
全局专家注册表（`experts/`）、领域包（`domains/`）与 `capabilities.toml` 留在仓内且两环境共享。

### CI：GitHub Actions（按改动路径精准触发）

`.github/workflows/ci.yml` 只在 GitHub 临时 runner 的仓外临时数据根跑合成种子，不需要本地数据/密钥，
不上传数据 artifact。路径分类由 `tools/ci_changes.py` 负责（有单测 `tests/test_ci_changes.py`）：

| 改动路径 | 触发 jobs |
|---|---|
| `ic/` `tools/` `tests/` `domains/` `experts/` `capabilities.toml` `.githooks/` | `changes` + `hygiene` + `backend` + 聚合 `ci` |
| `web/` | `changes` + `hygiene` + `web` + 聚合 `ci` |
| `Makefile` `pyproject.toml` `domains/` `.github/workflows/` | `changes` + `hygiene` + `backend` + `web` + 聚合 `ci` |
| 仅 `docs/` `README.md` `AGENTS.md` `.workbuddy/skills/`（及其它非代码路径） | `changes` + `hygiene` + 聚合 `ci`；`backend`／`web` 自动 skipped |
| `workflow_dispatch` | 全量 `backend` + `web` |

**聚合 job `ci` 始终运行**（`if: always()`），校验 `changes`／`hygiene` 成功、被选中的 `backend`／`web` 成功、
未选中的允许 skipped。因此分支保护与本地 `make cd` 只需要/只认唯一 status check `ci`：
仅文档改动时 workflow 仍会成功完成，`make cd` 照常可用，不需要也不应该跳过 CD 的 CI 校验。
触发事件：`pull_request`、`push main`、`workflow_dispatch`。本地等价命令：
`make ci`（全量）、`make ci-backend`、`make ci-web`（均 hermetic 临时数据根）。

`main` 分支保护：要求 PR、`ci` 通过（strict，审批 0）、linear history、禁止 force push/删除、
管理员同样受限；仓库开启 `delete_branch_on_merge=true`，PR 合入自动删除远端 feature 分支。

### 本地 Git hooks

`core.hooksPath = .githooks`（克隆后确认 `git config core.hooksPath .githooks`）：

| Hook | 规则 |
|---|---|
| `pre-commit` | 数据路径不得入仓；代码改动跑 ruff + arch + `tools/gate.py test`（临时数据根） |
| `commit-msg` | `<type>: <为什么>`，type ∈ feat/fix/data/refactor/test/chore/docs 等，描述有实质内容 |
| `pre-push` | 禁止直推 `main`/`master`；完整 CI 交给 GitHub Actions，本地发布只走 `make cd` |
| `post-merge` | 合并/拉取后自动清理已合入 PR 的 feature test 沙盒（失败不阻塞合并） |

## CD：本地固化入口 `make cd`

CD 不跑在 GitHub，由本地 `tools/cd.py` 顺序执行，失败即停、fail-closed。
**前置条件**：在主 worktree 的 `main` 分支、工作区干净；本机已安装 `gh` 并登录（`gh auth status` 通过）；
prod 策展库已存在；本机为 macOS（使用 `launchd` 常驻服务）。CD 永远以 `IC_ENV=prod` 运行。
在受限命令沙箱（agent 会话）内执行时，`tools/cd.py` 会通过一次性 macOS LaunchServices 辅助程序
把自身转交到用户 GUI 会话的干净环境重新执行（`IC_CD_REEXEC=1` 防递归），使 `launchctl`、备份与
构建不受沙箱注入影响；普通本地终端直接执行，不走该转交路径。

1. **前置校验**：`git fetch origin main`（默认协议失败回退 HTTP/1.1）；本地只允许快进，
   若本地 `main` 有未推送提交则拒绝。
2. **验证 GitHub CI**：通过 `gh api` 查询目标 commit 的 `ci.yml` workflow
   （`push` / `main`）run，必须 `completed/success`；运行中默认最多等 900 秒
   （`IC_CD_WAIT_SECONDS` 可调），失败/超时/查不到一律拒绝部署。
   `gh` 缺失或未登录会在开始等待前直接报错，不会空等；仅文档改动导致 `backend`/`web` skipped 的运行
   其聚合 `ci` 仍为 success，因此正常通过。
3. **备份 prod**：`python3 -m tools.backup create`，先备份 `data/fin/work/docs/raw`。
4. **staging 只读构建**：在 `<prod>/.staging/<sha>-<stamp>/prod` 创建临时根，把
   `data/fin/work/docs/raw` 以指向真实 prod 的符号链接挂入；设
   `IC_ENV=prod IC_ALLOW_PROD_WRITE=0` 只跑 `config.PUBLISH_CHAIN`
   （`derived.build`、`web.export`、`evidence.export`、`framework.export`、`docs.export`）
   → `vite build` → `tools/smoke_dist.py`。staging 的剩余写入受 prod 只读守卫约束，
   不触碰真实 prod 策展表。失败则删除 staging、prod 原样不动。
5. **切换 + 重启 + 健康检查**：冒烟通过后把旧 `derived` / `web-public` / `web-dist` 移入
   `prod/deploy/backups/<sha>-<stamp>/` 作为回滚点，移入 staging 产物；追加 staging 的 run log 到 prod。
   由 `tools/cd.py` 渲染/安装 canonical launchd 单元 `com.industrychain.serve.prod`
   （主 worktree、绑定 `127.0.0.1:8787`、`IC_ENV=prod`；`IC_ALLOW_PROD_WRITE` 默认沿用现有 plist，
   缺省只读，`make cd ALLOW_PROD_WRITE=1` 或 `IC_CD_ALLOW_PROD_WRITE=1` 设为可写，
   `IC_CD_ALLOW_PROD_WRITE=0` 强制只读），重启并检查 `/api/ping` 与首页；失败自动恢复旧产物并重启旧服务。
6. **记录与清理**：成功/回滚写入 `prod/deploy/deployments.jsonl`；成功后调用
   `tools/sandbox.py prune` 兜底清理已合入代码对应的 feature 沙盒（失败不影响部署结果）。

部署产物路径固定：prod 服务 `127.0.0.1:8787`；feature test 预览端口从 `18788` 起分配最小空闲端口
（活跃沙盒不重复，释放后可复用）。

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
`runs/` 是 append-only 凭证，不入 git；CD 部署记录在 `prod/deploy/deployments.jsonl`
（commit SHA、CI run、备份、回滚点）。

## 内容工作台（席位入口）

分工原则与字段归属只在 [COLLAB.md](COLLAB.md)，机器可读权限来自全局 `experts/` + 领域 `domains/<domain>/responsibilities.json`（见 [EXPERTS.md](EXPERTS.md)）；
完整操作契约见 `AGENTS.md`、项目级 skill 的 MCP 封装与 [MCP.md](MCP.md)。本文件不另抄权限表。
内容侧对外只经 Studio 前端或 MCP 工具（`studio_*`），不碰代码、领域包、口径与构建；
`python3 -m ic.desk` 仅保留为开发/兼容命令行，不再是内容席位的对外交界面。

MCP 挂在同一个工作台服务端 `POST /mcp`（与前端共用端口与进程）；`GET /health` 可查工具数、
协议版本与启用状态。未配置凭证时 `/mcp` 返回 503，前端照常工作。启用方式二选一：

```bash
# 环境变量
IC_MCP_TOKEN='<至少16字符随机令牌>' IC_MCP_SEATS=technical,llm_compute,research,macro make preview ENV=test
# 或仓外凭证文件（prod launchd 自动读取；chmod 600）
python3 -m tools.mcp_auth init --seats technical,llm_compute,research,macro --principal local-editor
```

写工具显式带 `seat`（`technical|llm_compute|research|macro`），服务端先校验 MCP 凭证授予的席位集合，再由
领域专家/职责矩阵校验字段/行/scope/层归属；读工具任意有效凭证可用（贡献者同时是读者）。
凭证 `principal` 还必须作为运行期 actor 在 `<环境>/work/actors.json` 中存在 active 指派，且 expert_type、
domain、specialties[] 与本次动作匹配（专长多选时必须显式 `specialty`）。`mcp/auth.json` 支持
`credentials` 数组（每个 actor 独立 token/principal/seats），用 `python3 -m tools.mcp_auth add/rotate/remove/list`
管理；独立复核 actor 使用自己的凭证，不复用生产者 token。actor 控制面属于数据根运行期数据，
不入 git；由架构/运维用 `python3 -m ic.desk actors set/remove/bootstrap` 管理（prod 写入先备份并显式放行）。
每次成功写回落 `actor_actions` 记录 actor 与 profile 版本；`review` 强制复核人 actor/reviewer 不等于作者。
`goals --group-by slice` / `board` 与前端「协作看板」按 `(domain, expert_type, specialty)` 展示目标缺口与质量。
写回语义集中在 `ic/content.py`，前端、MCP 与兼容 CLI 共用；MCP 工具描述与服务端规则只在
`ic/studio.py` / `ic/mcp.py`，协议、token、工具清单与返回契约（含写成功/发布失败分离）见 [MCP.md](MCP.md)。
内容侧环境规则：**判断写 prod，沙盒只做隔离试验**；写 prod 前先备份，写时显式 `IC_ALLOW_PROD_WRITE=1`，
写后 `make check ENV=prod`。发布只重建派生区，不写判断资产。

## 本地服务

- **prod**：`make preview ENV=prod` 或 launchd `com.industrychain.serve.prod`（由 `make cd` 统一安装/重启），
  固定 `127.0.0.1:8787`，默认只读；写判断须显式 `IC_ALLOW_PROD_WRITE=1` 启动。
  同一端口提供前端与 MCP `/mcp`；MCP 凭证从环境变量或数据根 `mcp/auth.json` 加载。
- **test feature 沙盒**：`make preview ENV=test`，端口从 18788 起分配空闲端口
  （活跃沙盒不重复，删除后释放可复用），前台运行，Ctrl+C 结束。不再有常驻 test launchd 服务。
