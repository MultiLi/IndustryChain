# 路线图与缺口

## 缺口

不在文档里维护缺口快照——哪些层待核、哪些列空、哪些判决缺理由、单点/传导还有哪些盲区，
都是随数据变化的变量。**实时缺口与下一步**：

```bash
python3 -m ic.desk goals --json --seat technical   # 按本席位目标列出实时缺口与完成判据
python3 -m ic.desk status --json                   # 统一投影：核验进度、复核欠账、候选判决、空列填充率
python3 -m ic.desk next 5 --json --seat technical  # 按核验预算排序的本席位待办
```

具体到单条数据的问题写回对应记录（`note` / `assumptions` / `state_vars`），不写进文档。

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
