# 路线图与缺口

## 缺口：从当前数据现算

本文不维护缺口快照——哪些层待核、哪些列空、哪些判决缺理由、单点/传导还有哪些盲区，
都是随数据变化的变量。实时缺口与下一步：

```bash
python3 -m ic.desk status --json                     # 统一投影：核验进度、复核欠账、候选、空列
python3 -m ic.desk goals --json --group-by slice     # 按 domain × expert_type × specialty 的目标/缺口
python3 -m ic.desk board --json                      # 协作质量看板（actor 指派 + 切片质量）
```

内容侧通过 Studio 前端或 MCP 工具（`studio_goals`、`studio_board`、`studio_status`、
`studio_next`、`studio_reviewable`）读取同一份投影；协议见 [MCP.md](MCP.md)。

具体到单条数据的问题写回对应记录（`note` / `assumptions` / `state_vars`），不写进文档。

## 领域路线

领域目标、阶段性判断任务与产业口径属于领域包，不写在通用文档里：

- `ai-compute`（默认领域包）：[domains/ai-compute/ROADMAP.md](../domains/ai-compute/ROADMAP.md)
- 其他领域：各自维护 `domains/<domain>/ROADMAP.md`（可选）

## 内核/架构路线

已落地：领域包可配置（词表、规则权重、职责矩阵）、全局专家注册表与领域职责分离、运行期 actor
指派控制面（`work/actors.json` + `actor_actions`）、按 `(domain, expert_type, specialty)` 的
goals 切片与协作质量看板、领域 playbooks/sources、Studio MCP 服务端。

后续候选：多领域数据根显式命名与迁移工具、pack 版本升级的结论兼容策略、深度前端视图继续去掉
语义字面量与领域叙事（见 [DOMAIN.md](DOMAIN.md) 当前边界）。
