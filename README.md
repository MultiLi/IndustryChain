# IndustryChain — 可配置的分层结构知识引擎

**目标：预测价值链条的变化。**

市场定价 = 结构 × 信息。信息不透明且滞后，因此不拼信息速度，而是把领域里的
**底层关联结构**做硬并持续积累。结构以年计、可核验、跨周期有效；当结构足够硬时，
一条很小的增量信息（一次产能公告、一份经营披露、一项政策变化）就能沿结构推导出二阶、三阶影响。

**内核不含具体产业。** 同一份代码通过 `IC_DOMAIN` 加载领域包（词表、规则权重、职责矩阵、
领域 playbook/sources 与合成种子）；仓内自带 `domains/ai-compute/` 作为默认的 AI 算力领域包。
其他领域只需新增 `domains/<domain>/` 并引用全局 `experts/`，不改 Python；
一个数据根只绑定一个领域包（见 [docs/DOMAIN.md](docs/DOMAIN.md)）。

推论：增量信息只有落在稳定结构上才有价值，否则只是噪音。因此知识按**稳定性**分层，
按稳定性分配核验预算：能力依赖一次核验管多年，状态观测是增量信息的唯一入口。

| 知识层（机器键） | 内容 | 变化尺度 | 核验成本 | 策略 |
|---|---|---|---|---|
| **能力依赖**（`capability`） | 节点是能力／工艺／物料规格；边是物理依赖与替代关系（名称与词表由领域包配置） | 5–10 年 | 低（文献、专利、路线图） | 重仓，一次核验管多年 |
| **能力持有**（`holder`） | 谁具备该能力、角色、份额、认证状态 | 季度–年 | 中 | 定期复验 |
| **公司关系**（`company`） | 公司之间的供货、订单、股权、适配；缓冲参数挂这里 | 季度 | 高（年报、招股书） | 少量，可被公开信息替代 |
| **状态观测**（`state`） | 产能、交期、价格、库存、认证与状态变化 | 周–月 | 只需采集 | 增量信息的唯一入口 |

推导管道由数据驱动：

```
状态观测增量 → 更新公司关系／能力持有状态 → 沿能力依赖结构传播 → 受影响的能力与公司 + 时间窗 + 置信度
```

职责、席位与复核口径见 [docs/COLLAB.md](docs/COLLAB.md)；数据口径与字段见
[docs/DATA.md](docs/DATA.md)；开发、沙盒与交付见 [docs/WORKFLOW.md](docs/WORKFLOW.md)。

## 快速开始

前置：Python ≥ 3.11；前端开发需要 Node 22；交付依赖本地 `gh`（已登录）与 macOS `launchd`。
数据与产物全部在代码仓之外的数据根（`IC_DATA_ROOT` 可覆盖，实际路径用 `make env` 查看）。
本文件不维护进度快照——节点、核验、缺口等实时状态一律现算：

```bash
make env                                           # 当前环境、数据根与契约位置
python3 -m tools.mcp_auth init --seats technical,research,macro   # 可选：生成本地 MCP 凭证（仓外）
python3 -m ic.desk actors set <actor_id> --expert technical --specialty <专长> --json  # 运行期指派
python3 -m ic.desk actors list --json              # 当前数据根的 actor 指派（随环境隔离）
python3 -m ic.desk status --json                   # 统一判断投影：核验进度、复核欠账、空列缺口
python3 -m ic.desk board --json                    # 按领域 × 专家类型 × 专长看目标与质量
python3 -m ic.desk goals --json --group-by slice   # 各切片目标、实时缺口与完成判据
make preview                                       # prod 本地服务：前端 + MCP 同一服务端（默认 127.0.0.1:8787；前端绑定写入凭证后写回）
make ci                                            # hermetic 全量门禁，不触碰真实数据
```

前端与 MCP（`POST /mcp`，Streamable HTTP）是 Studio 服务端的两个交界面：读页面无需凭证，
贡献者在页面右上角「绑定凭证」粘贴 Studio token 后也经 `/mcp` 调用 `studio_*`，与 agent
共用 `ic/studio.py` 应用层、写锁与 `ic/content.py` 写回规则（未绑定或写入未启用时只读）；
旧的 `/api/verify`、`/api/review` 无认证写接口已移除。MCP 凭证、工具清单与示例见
[docs/MCP.md](docs/MCP.md)。**人和 agent 平权，但界面不做同形**：agent 用密集、结构化的 MCP 工具
一次读写；人用按任务组织的页面（方向卡片、指标导航、协作动态、分步填写与修订），先看概要与下一步，
再展开依据，原始字段和低频高级调用折叠备查。内容席位通过 skill 编排 `studio_*` MCP 工具（或用前端
任务化入口），不再以 CLI/直接改库作为对外工作面。
MCP 凭证的 `principal` 就是运行期 `actor_id`：凭证授予的席位、领域 `work/actors.json`
里的 `(expert_type, domain, specialties[], active)` 指派与专家×职责矩阵三者取交集；
每次写回落 `actor_actions` 记录 profile 版本，复核人不得是原结论作者。运行期控制面在数据根内，
由架构/运维用 `actors set/remove/bootstrap` 管理，不进 git、不随领域包发布。

测试或开发隔离试验用 feature 级沙盒（合成小样本，不复制 prod）：

```bash
make sandbox-reset          # 创建/重置当前分支专属 test 沙盒
make preview ENV=test       # 在沙盒自己的端口预览
make sandbox-list           # 查看活跃沙盒与端口
```

## 仓库结构

```
ic/                 核心代码：config / store / tables / registry / runner / graphops / studio / mcp / serve / capabilities
tools/              门禁、CI 变更分类、沙盒、CD、备份、种子与 MCP 凭证管理工具
experts/            全局专家类型注册表：profile（方法/动作/复核资格/competency）与通用 playbook
domains/            领域包（默认 ai-compute）：词表、规则权重、职责矩阵 responsibilities.json 与合成种子
                    ai-compute/ 另含领域 playbooks/ 与 sources.toml；其他领域可沿用全局通用 playbook
capabilities.toml   能力清单与依赖拓扑
web/                静态前端（React + Vite）
tests/              架构断言、数据语义与流程测试
docs/               协作、数据、工作流、前端与路线图文档
```

git 里只有代码与契约：`data/`、`derived/`、`raw/` 等策展数据与产物不会入库。

## 文档地图

| 文档 | 回答什么问题 |
|---|---|
| [AGENTS.md](AGENTS.md) | agent 入口契约：角色分流、禁区、不可违反的硬规矩 |
| [docs/COLLAB.md](docs/COLLAB.md) | 谁负责写什么、谁能复核什么、三个复核 scope 的封闭清单 |
| [docs/WORKFLOW.md](docs/WORKFLOW.md) | 环境与沙盒、开发 worktree、CI/CD、备份、本地服务 |
| [docs/DATA.md](docs/DATA.md) | 存储分层、数据模型、字段规范、评分标准、硬规则 |
| [docs/WEB.md](docs/WEB.md) | 前端视图、原始凭证页、导出与只读发布 |
| [docs/DOMAIN.md](docs/DOMAIN.md) | 领域包：内核与领域边界、新增领域、一致性测试 |
| [docs/EXPERTS.md](docs/EXPERTS.md) | 专家类型与领域 M:N 维护：全局 experts/、领域 responsibilities、competency、specialty |
| [docs/MCP.md](docs/MCP.md) | Studio 服务端 MCP 交界面：传输、凭证、工具清单、返回契约与部署 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 通用缺口入口与内核路线；领域路线在 `domains/<domain>/ROADMAP.md` |
| `.workbuddy/skills/` | 内容席位的 MCP skill 封装：路由、生产、盲态复核 |

## 设计底线

- **数据在代码仓外**：`prod` 是唯一正式环境，`test/<sandbox-id>` 是每分支一次性隔离沙盒；
  prod 策展区默认只读，写入需显式 `IC_ALLOW_PROD_WRITE=1`。
- **运行时零第三方依赖**：仅 Python 标准库；开发期才用 `ruff`、Node。
- **唯一真源**：路径在 `ic/config.py`，写入走 `ic/store.py`／`ic/tables.py`，
  专家类型在全局 `experts/`，领域职责在 `domains/<domain>/responsibilities.json`，能力清单在 `capabilities.toml`。
- **领域事实留在领域包**：仓库入口文档与内核只描述引擎；具体产业名称、词表与检索来源只在 `domains/<domain>/`。
- **能力之间不横向引用**：依赖只经 `capabilities.toml` 声明。
- **无核验不升级**：`promote` 必须锚定 `raw/` 原件与逐字原文摘录；复核只追加、不覆盖。
- **两交界面**：前端与 MCP 都由 Studio 服务端承载、共用同一应用层；读页面无需凭证，写入在
  前端绑定 MCP 凭证后经 `/mcp`，与 agent 共用凭证绑定的 principal、写锁与 `published`/`publish_error` 语义。
