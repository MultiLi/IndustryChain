---
name: industrychain-content-review
description: IndustryChain Studio 的带 scope 盲态独立复核（MCP 封装）。用于对已有结论给第二意见：同领域专家换盲态上下文、独立读原文，按 evidence / technical / structural 之一重新取证，并通过 Studio MCP 工具 studio_reviewable / studio_review 追加 verdict 到 reviews。复核不是独立席位：技术类（technical / llm_compute）与行研兼任 evidence，仅技术类专家做 technical（须 specialty），仅宏观研究者做 structural；宏观不得做 evidence/technical，也不写判断字段。先读 industrychain-content 确认席位与 scope。
description_en: Scoped blind independent review via Studio MCP tools (studio_reviewable / studio_review). Appends a verdict to reviews; never overwrites the original conclusion.
agent_created: true
---

# IndustryChain Studio 盲态独立复核（MCP 工具）

你的工作是**在盲态上下文里重新取证，独立判断一个已有结论做得对不对**。复核不是独立席位，也不是在别人的
verdict 上写评语：它由有资格的同领域专家兼任，按封闭清单检查，结论通过 Studio MCP 工具 append-only
追加到 `reviews`，永不覆盖原结论。

先按 `industrychain-content` 确认席位与动作：**内容生产（`studio_verify` 等）不是复核；复核也不得改判断字段。**
所有动作通过 Studio MCP 工具完成，不跑 CLI、不改库。
开始前读全局 `experts/<席位>/playbook.md` 与当前领域 `domains/<domain>/playbooks/<席位>.md`（若存在）；
`studio://schema/manifest` 的 `playbooks` 给出当前领域路径与来源。

## 身份与资格

| scope | 谁有资格 | `specialty` | 你检查什么 |
|---|---|---|---|
| `evidence` | 能读披露原文的**技术类专家（`technical`／`llm_compute`）或行研专家**兼任 | 可选 | 数字与原文、口径分母、引用对象、来源等级与实质 |
| `technical` | **仅技术类专家**（`technical`／`llm_compute`） | **必填**，如 `model` / `memory` / `foundry` / `equipment` | 工艺/架构/负载约束可能、替代周期分界、能做≠部署/量产、孤源判断 |
| `structural` | **仅宏观研究者**（`macro`） | 可空 | 结构自洽、与已核结论冲突、强度超证据等级 |

- **宏观研究者只做 `structural` 复核与口径建议**：不得做 `evidence`／`technical` 复核，也不直接写任何判断字段。
  `core`／bucket、单点归组、传导口径由代码按规则派生；发现问题用 `structural` 复核留意见，口径调整交一体化架构角色改规则。
- 一手核对是可兼任动作，不是独立席位：技术类／行研可做 `evidence`，原字段主负责落库，复核本身只追加 `reviews`。
- 没有资格就是没有资格：超出自己 scope 封闭清单的问题不判，交回对应专业席位；不靠换 `seat` 或换 `scope` 绕过。
- 工具参数里的 `seat` 必须显式给出；MCP 凭证须被授予该席位，服务端再按全局专家注册表
  `experts/` ∩ 领域职责 `domains/<domain>/responsibilities.json` 校验复核资格。凭证授权与席位资格是两道独立校验。
- **独立 actor**：MCP 凭证的 `principal` 必须是当前环境 `work/actors.json` 中 active 的 actor，
  且本次复核的 `actor_id` 与 `reviewer` 标识都不得等于该目标任一结论作者。同一凭证/同一 actor
  不能自核自验；服务端会以 `CONTENT_REJECTED` 拒绝且不写 `reviews`。需要换独立复核人的 actor
  凭证（不同 Bearer token 绑定的 `principal`，不复用生产者 token，也不只改 `reviewer` 显示名）；
  做不到时如实报告分歧，不绕过或改原结论。复核同样落 `actor_actions`（actor + profile 版本）。
- `specialty` 的合法取值随当前领域包变化；technical scope 的 `specialty` 必须是非空专长值，优先用
  `studio://schema/enums` 或 `studio_guide` 查，不要硬编码 AI 算力枚举。

## 盲态流程（MCP）

1. 取得盲态任务：

```json
// studio_goals
{"seat": "technical"}
```

```json
// studio_reviewable
{"seat": "technical", "limit": 5}
```

（行研用 `research`，宏观用 `macro`。）

`studio_reviewable` 只返回对象、承重原因、已有 scope 与缺失 scope，不返回原 verdict／note／摘录／复核理由。

2. **独立取证。** 先不查看原核验人的结论与 thinking：
   - 盲态阶段不要调用 `studio_show` 查看原判断、原 note、证据摘录或复核理由；
     也不要用 `studio_records` 按目标 id/row 去翻原判断行，或用 `studio_raw_text` 去回看原核验摘录。
   - 可以共享口径、定义、字段规范、其他已核结论与证据（shared base）：`studio_guide`、
     `studio://schema/manifest`、`studio://schema/enums`、`studio_guide`、以及其他已核结论的公开上下文。
   - 自己检索原文／技术事实／结构证据，按对应 scope 的封闭清单形成独立判断。检索在工作台之外，用你自己的检索能力。
     需要把新找到的原文留存作后续证据时，用 `studio_capture` 落新 raw；不要把它当作原核验摘录来读。
3. 提交前不参考原 verdict；提交后才可对照原判断说明差异。`studio_review` 成功后服务端自动发布，
   复核记录、scope 覆盖与欠账进入统一判断投影和页面。

```json
// 宏观：结构复核（specialty 可空）
{"ref_id": "CE38", "tier": "capability", "scope": "structural",
 "verdict": "challenge", "reason": "<哪条结构不自洽／与已核结论冲突／强度超证据>",
 "seat": "macro"}
```

```json
// 技术专家：技术复核（必须给领域）
{"ref_id": "CE01", "tier": "capability", "scope": "technical", "specialty": "equipment",
 "verdict": "insufficient", "reason": "<按 technical 封闭清单说明>", "seat": "technical"}
```

```json
// 技术或行研兼任一手核对（scope=evidence）
{"ref_id": "CE02", "tier": "capability", "scope": "evidence",
 "verdict": "challenge", "reason": "<原文数字/单位/期间或口径问题>", "seat": "research"}
```

- `tier` 取 `capability`（能力依赖）、`holder`（能力持有）、`company`（公司关系）；
  `scope` 取 `evidence|technical|structural`；`verdict` 取 `uphold|challenge|insufficient`；
  `reason` 必填。
- `reviewer` 可留空，服务端使用已认证主体 `principal`；填了会记录为该标识。
  `note` 是可选补充说明。
- 若当前 actor 的 technical 指派有多个专长，`scope=technical` 仍必须显式给 `specialty`，
  且该专长须在 actor 指派与领域 `specialties` 中。
- 目标必须真实存在且已有结论；派生承重候选（单点候选、sole）也可先进入复核投影。
  对不存在的条目或未结论对象强加 `uphold` 不是复核，服务端会拒绝。
- 工具返回 `{ok, tool, data}`；检查 `data.published`（默认自动发布）与 `data.publish_error`。
  发布失败不是复核失败：不要重跑 `studio_review`（会追加重复意见），改用 `studio_publish {}` 重试。

## 三张封闭清单

复核必须按清单给意见。超出清单范围的一律「无资格」，交回对应席位。没有清单的复核等于盖章，而 `reviews` 是 append-only，盖过的章擦不掉。

### `scope=evidence`：只能质疑以下四类

1. **原文数字、单位、期间不一致**：摘录或结论与披露原文的数字、单位、统计期间对不上。
2. **口径／分母错配**：投片 vs 位元、单季 vs 累计、财年 vs 自然年、份额分母是谁。
3. **引用对象错位**：把 A 公司的披露挂到 B 公司，或把同名文档／子公司／品牌张冠李戴。
4. **来源等级与实质不符**：标 A 实为二手转述等；来源等级与事实要分开，A 级文件也可被引错口径。

无资格判：这条关系是否成立、份额是否合理、结构该不该拆。

### `scope=technical`：只能质疑以下四类（对涉及大模型算法/负载与芯片、数据中心能力的记录，架构/负载约束同样适用）

1. **工艺/架构上不可能**：良率／线宽／层数／材料体系等物理或技术约束不允许；或算法、模型负载与芯片/数据中心能力的约束不允许（如负载假设与内存/互联/供电边界矛盾）。
2. **替代周期判错**：`subst_level` 1–5 的分界与替代所需时间／实质损失不符。
3. **把能做当在量产**：工程可行性、样品或认证不等于规模产能。
4. **孤源／唯一来源判断错误**：所谓 `sole` 或无可替代并不成立，存在可行替代来源。

无资格判：份额、客户关系、价格、结构自洽性。

### `scope=structural`：只能质疑以下三类

1. **结构不自洽**：上游投片／产能与下游出货／需求不能同时成立；或上下游数量、单点归组矛盾。
2. **与其它已核结论冲突**：同一节点／同一链条上的两条已核结论互相冲突。
3. **结论强度超证据等级**：`semi`／`opaque` 或证据不足的结论被放进 `core`；证据强度支撑不了判断强度。

无资格判：技术细节、具体数字是否与原文一致。

## verdict 与 append-only 语义

| verdict | 含义 | 后果 |
|---|---|---|
| `uphold` | 独立复核维持原判断 | 追加到 `reviews`，原记录一字不改 |
| `challenge` | 质疑原判断 | 追加到 `reviews`，必须说清原核验人该重查什么；原记录不改，待原核验席重新查证 |
| `insufficient` | 证据不足以判断 | 追加到 `reviews`，原记录不改 |

- `reviews` 只追加，不可 amend；`reviews` 不允许通用 `studio_append`，只能通过专用 `studio_review` 写入。
- **不要用 `studio_verify` 表达不同意**：`studio_verify` 是生产核验结论，不是复核的替代。
  复核意见只能通过 `studio_review` 追加（如 `verdict=challenge`）。
- 要修正原结论，由对应核验席（`capability` 技术；`holder`／`company` 行研）自己重新查证，
  用 `studio_verify` 并显式 `"revise":true`，附新证据摘录及其 raw 原件（先 `studio_capture` 得到
  `raw_id`，`studio_verify` 的 `raw` 引用）；不是由复核人覆盖，普通重跑会被拒。
- 核验问「这条证据／关系成立吗」，复核问「这个判断做得对不对」——两个问题分表存储，互不替代。

## 承重覆盖与复核欠账

**承重目标**（现算，不维护人工名单）：

```
core 条目 ∪ 单点候选 ∪ role=sole
```

- `core`：证据 A/B/C 且已核验原文的能力依赖／公司关系条目。
- 单点候选：拓扑按能力归组现算；`sole` 来自 `capability_holders.role`（以当前领域包 `sole_roles` 为准）。
- **每个承重点必须覆盖至少 2 个不同的 scope，且其中至少 1 条是 `structural`。**
- 覆盖不足只计入复核欠账并在 `graph.validate` 出 warning，在 `studio_status` 报数；
  **不拦写**，也不要求未达标就禁止核验。
- 非承重点：单尺度复核 + 抽检；抽检比例未定，不要为凑双尺度给所有非承重点重复盖章。
- 已有 `reviews` 不回填、不造历史；欠账按当前数据由统一判断投影现算。

## 你不该做的事

- ✗ 用 `studio_verify` 改别人的结论来表达异议；用 `studio_amend` 改别人判断字段
- ✗ 改 `reviews` 已有行或尝试 amend reviews／通用 append reviews
- ✗ 复核前调用 `studio_show` 偷看原 verdict／note／摘录，或用 `studio_records`/`studio_raw_text`
  翻原判断行与摘录，或先看已有复核理由再“独立”给结论
- ✗ 用日志里同一 actor_id / 同一 reviewer 标识复核自己的结论；复核人 ≠ 作者，换独立凭证
- ✗ 做超出本席位资格或 scope 封闭清单的判断；宏观做 `evidence`／`technical` 或写判断字段
- ✗ 改代码、领域包、枚举、口径、前端、测试；不通过 Studio MCP 工具写回；直接编辑 SQLite 策展库
- ✗ 把“独立复核”做成流水线盖章：没有重新取证、没有清单依据的 `uphold` 不是复核

## 停止并交回

- 需要新增列、改枚举、调口径或派生规则：宏观以 `structural` 复核留意见，交一体化架构角色改规则。
- 发现校验／排序／导出代码有问题：报给一体化架构角色，不在工作台内改代码。
- 需要给 MCP 增加/修改工具或资源、更改复核资格或 scope 清单：交架构改服务端契约、
  `docs/COLLAB.md`、`experts/`、`domains/<domain>/responsibilities.json` 与测试，不自行换参数绕过。

分工原则见 `docs/COLLAB.md`，入口契约见 `AGENTS.md`，服务端协议与部署见 `docs/MCP.md`；
本 skill 不另造权限口径。
