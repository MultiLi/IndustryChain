# 前端视图与导出

本文件描述静态前端的数据来源、页面分区与只读发布行为；命令与环境见
[WORKFLOW.md](WORKFLOW.md)，字段口径见 [DATA.md](DATA.md)。

一份产物两种模式：`web.export` 把派生库导出为静态 JSON（含盲态复核任务 `reviewable`、统一判断投影
`judgment` 的 `summary` 与 `evidence`、`state_vars` 观测、`predictions` 与 `assumptions` 等，
见下方「导出数据」）→ `vite build` 出纯静态包；读页面与静态快照无需凭证。本地
`python3 -m ic.serve`（或 `make preview`）额外提供本机只读接口与同一服务端的 `POST /mcp`：
页面右上角「绑定凭证」粘贴管理员/运维发放的 Studio MCP token 后，以该 Bearer 调 `/mcp` 的
`studio_*` 工具写回；未绑定 token、凭证无效或 MCP 未启用时保持只读。纯只读发布版没有本地服务，
页面仍只展示静态快照。本地测的就是发布的那个包，不存在两套行为。

```
python3 -m ic run web.export && (cd web && npm run build)
python3 -m ic.serve 8788        # 本地服务：读页面 + 绑定凭证后经 /mcp 写回
```

**写入与凭证绑定**：前端所有写操作只走同一服务端的 `POST /mcp`（Bearer 凭证 → principal →
`StudioService`），与 agent 共用同一应用层、写锁、错误码和 `published`/`publish_error` 语义；
旧的 `/api/verify`、`/api/review` 无认证写接口已从 `ic/serve.py` 移除（POST 返回 404）。
页面右上角「绑定凭证」接收管理员/运维发放的 Studio MCP token，token 只保存在浏览器
`sessionStorage`（关闭标签页失效），不进入静态产物或 git；绑定后页面显示当前 principal（即运行期
`actor_id`）、凭证被授予的 `allowed_seats`、运行期 actor 指派与由此得到的可写席位。`actor`/`reviewer`
不再由表单自报（服务端默认使用已认证 principal）。本地探测接口 `GET /api/ping` 返回
`{mode:"local", mcp:<是否启用MCP>, write_requires_token:true}`，页面据此判断本地服务与写入通道是否可用；
`GET /health` 的 `mcp.enabled` 仍是公开契约。

目前页面可直接完成的人工写入闭环：`原始凭证` 页与核验详情直接调用 `studio_capture`（URL 或本地路径，
需 technical/research 写席位与必要 `specialty`）；核验表单支持 `promote`/`reject`/`hold` 与 `revise`
（修订已有 promote 结论，必须附新 raw 与逐字摘录）；复核页按盲态任务投影提交 `studio_review`；
候选能力页支持技术专家调用 `studio_decide` 记录判决（改判亦同，落库仍需 `studio_add`）；顶栏
「重建发布」可显式调用 `studio_publish`；`核验 → 写入表单` 由 MCP `studio://schema/manifest`
与 `framework.json` 表结构驱动，提供 `studio_set`（补空列，选中行后已有值列自动禁用并提示走 amend）、
`studio_append`（追加增量表）、`studio_add`（新增结构表）与 `studio_amend`（修订，reason 必填）
的结构化表单，字段/枚举/必填来源服务端真源，提交前做必填与多专长检查。`工作台 → MCP 工具台`
绑定凭证后直接读取服务端
`tools/list`，按当前契约 schema 生成参数模板并调用全部 `studio_*` 工具（含 `set`/`append`/
`append_batch`/`verify_batch` 等批量动作与只读诊断工具），与 agent 使用同一
`/mcp` 端点、同一 principal/写锁/错误码；常用动作仍优先提供专用表单。写回成功后页面显示服务端
`message` 与 `published`/`publish_error`，发布失败可重试 `studio_publish`（写回已落库时不要重跑写操作）。

依赖图为纵向分层布局（上游在上），层内用重心法降交叉。两种读法：

- **上下游探索**：选中节点高亮其全部上游与下游。
- **断供推演**：把选中节点当作断供点，分三档给出影响——
  `彻底失联`（从任何供给源头不可达）、`关键投入中断`（仍可达但失去 `subst_level` 4/5 的关键投入）、
  `一般冲击`（仅失去 `subst_level` 3 及以下）。三档而非一档，是因为“从源头可达”这个判据太弱：
  台积电有 15 个供应商，几乎永远不会失联，但丢了 EUV 光刻机就是致命打击。

选中与模式写入 URL hash（`#sel=asml&mode=disrupt`），推演视图可直接分享。

页面强制暴露核验状态：core=0 时顶部常驻未核验横幅，每条边标 bucket，图中未核验边用虚线。

一级导航按读者问题排：**总览 → 状态大盘 → 关键技术 → 依赖网络 → 核验 → 协作看板 → 体系 → 工作台**。
前三区是人读知识，后四区是生产与参考；总览顶部直接给出「关键瓶颈技术」速览，再列**原文证据链覆盖**
（按能力依赖／能力持有／公司关系三层，来自 `evidence_links`，区分 hold / reject / promote 无链 / 未结论）
与状态分布。「队列待核」只数 `decision` 为空的待办，「复核欠账」只数承重目标的 scope 覆盖；
两个指标为 0 都不代表全部判断已核对原文，页面明确并列展示而不混算。

**「状态大盘」把整条信息流转摊开成一页**：数据由 `ic/flowboard.py` 纯读投影，经发布链的
`web.export` 导出为 `web-public/data/flow.json`，前端 `StatusBoard.tsx` 只渲染这份快照，
不在前端另造口径；经 `/mcp` 的写回触发自动发布后随重建刷新。

- **主链路五段**：原始凭证（已捕获／被判断引用／未引用）→ 原文证据链（绑定数、当前记录覆盖率、
  缺链分解）→ 核验结论（已结论、待核、promote/hold/reject）→ 复核（提交数、承重覆盖、欠账、
  challenge/insufficient）→ 发布链（`PUBLISH_CHAIN` 能力声明与产物构建指纹）。
- **需要关注**：把原文证据链缺口、队列待核、复核欠账、复核异议、候选判决缺理由、未被引用的原件、
  坏原件按严重度分列（danger / warn / info），每条可跳到对应工作区；
  不合并成一个“健康分”。
- **分层质量矩阵**：能力依赖／能力持有／公司关系三行并排「记录、已结论、原文证据链、复核覆盖、
  复核欠账」；三列分别来自统一判断投影、`evidence_links` 覆盖与承重 scope 覆盖，口径互不替代。
- **流转趋势与最近流转**：近 14 天按日分桶原件捕获、证据链绑定、核验结论、复核提交与写入动作
  （可点图例开关序列、悬停看当天明细）；最近流转按 kind 各取最近 8 条再按时间合并（上限 40），
  避免高频捕获把复核/核验事件挤出，可按事件类型筛选。
- **决策复核构成 / 协作与写入动作 / 发布链**：核验与复核分布、候选判决分布、`actor_actions`
  按动作与 actor 切片、`amendments`、在岗 actor/active 指派，以及 `PUBLISH_CHAIN` 各能力声明。
- **其他判断资产**：状态观测（`state_vars`）、可证伪预测、承重假设、影子边、修订记录、
  状态日志与缓冲参数的数量与状态构成。

`flow.json` 只读当前表与 raw 元信息，不写判断资产；字段说明与测试见 `ic/flowboard.py` 与
`tests/test_flowboard.py`。旧发布产物缺 `flow.json` 时页面显示重建提示，不拖垮其它视图。

「协作看板」读取 `web-public/data/board.json`（`ic/workboard.py` + `desk.goals` 现算）：展示运行期 actor
指派（actor/专家类型/领域/专长/profile 版本/active）、按 `(domain, expert_type, specialty)` 切片的
goals 与质量（待核、已结论、承重覆盖、复核欠账、实际核验/复核产出、证据链），以及未归位说明。
前端写表单不再自报运行期 `actor_id`：页面绑定 MCP 凭证后经 `/mcp` 写入，`actor_id` 即凭证已认证
principal；未绑定或 MCP 未启用时页面只读。「协作台账」子页读取 `ledger.json`，把 MCP
`studio_records` 能读的工作表明细同样展开给人：`actor_actions`、`amendments`、`status_log`、
`buffers`、`fin_quarterly`（任意列子串搜索、默认按时间倒序、最多显示最近 300 条；空表不补造）。

「核验 → 复核覆盖」页读取 `web-public/data/reviewable.json`：这是与 MCP `studio_reviewable` 同源的
按席位盲态任务投影（`{blind:true, by_seat:{<席位>:[...]}}`），只含对象、承重原因、已有/缺失 scope 等，
不含原 verdict／note／摘录／复核理由。页面按席位展示盲态任务并提交 `studio_review`，不再加载或展示
原判断 targets 与复核理由台账；数据库 `reviews` 表与 MCP 读接口不变。

**「关键技术」是独立的一级区，把能力依赖对应的关键技术、科技信息拎到页面最前。** 四个子视图：

- **关键技术（默认）**：把 `capability_edges` 每条依赖还原成一项关键技术条目——`item` 是技术名称，
  两端是供给/使用它的能力及其 `spec` 规格，旁边给专家解读、证据等级、核验状态、交付/扩产周期与替代能力。
  硬依赖按不可替代性 `subst_level` 分组（5 级唯一来源 → 4 级 → 3 级 → 2 级），替代关系单列；支持搜索与级别筛选。
  未核验条目明确标「待核验」，不当作已逐字核对的事实。
- **科技观测**：`web.export` 导出的状态观测按目标能力/公司归组，每条保留指标、数值、单位、**口径 `basis`**、
  日期、证据等级与原始备注（不同口径分列、不合并、不取平均）；下方并列承重假设（含推翻条件与被盯信号）
  与可证伪预测（含判定口径、到期日与证伪条件），引用编号可点回能力档案。公司侧观测归公司目标，不改写能力判断。
  同目标同指标同口径出现多个不同数值（`multi_valued`）时，页面用 `state_groups.json`（与 MCP `studio_state`
  同源）显式标出「同口径多值冲突」及全部取值，提示待判/修订，不自动合并或取平均。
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
以及引用它的 `evidence_links` 判断与摘录，可搜索并按「已绑定 / 尚未绑定 / 校验失败」筛选。核验队列保留已结论条目供修订，
对已结论行不展示入队 `reason`（发布快照清空），缺原文链的行显式标记；展开条目时
也显示其 raw 证据链并可跳到原件。绑定凭证后可在该页或核验详情直接调用 `studio_capture`（URL 或
本地路径，需 technical/research 写席位与必要 `specialty`，经同一 `/mcp`）；原件本身不可编辑，
未绑定或 MCP 未启用时页面只读。核验表单支持 `promote`/`reject`/`hold`/`revise`，`revise` 用于修订
已有 promote 结论且必须附新 raw 与逐字摘录；`actor`/`reviewer` 由服务端绑定 principal，不由表单自报。

数据由 `evidence.export` 能力导出到 `web-public/data/evidence.json`（发布链成员；`capture` 与 `promote`
写回都会自动重建）。真实年报原件可达数十 MB、抽取文本百万字符，所以页面快照只带元信息 + 前 4000 字符预览，
绝不把全文塞进 JSON；抽取结果缓存在派生区 `derived/raw_text_v1/`（可删重建）。本地模式选中凭证时由
`GET /api/raw/<raw_id>/text` 按需读取并校验哈希后的完整文本（`ic serve` 需重启到当前代码）；纯只读发布版
显示预览并提示完整原件在本机。被篡改/缺失的原件与缺失原件的证据链会明确标红，不隐藏；
有文本层的 PDF 与 HTML/TXT 一样可预览、检索、参与摘录比对；扫描件 PDF 等不可抽取类型可看元信息并明确提示原因
（需 OCR 或文字版）。

「核验」区的「待补判断列」一节不写死待办：判断列清单来自领域包 `framework.json` 的 `field_notes`，
填充率与已核验数由数据实算，补满即从清单消失。空列的口径说明若指向不存在的表/列，
`validate_framework()` 硬失败——键写错只会让说明静默消失，页面又变回一串没有意义的数字。

**导出数据**：`web.export` 写出的前端 JSON 契约同步为：

- `reviewable.json`：盲态复核任务 `{blind:true, by_seat:{technical, research, macro:[...]}}`，每条含
  `tier/ref_id/item/src/dst/concluded/weight_bearing/weight_reasons/scopes/missing_scopes/required`，
  与 MCP `studio_reviewable` 同源（`judgment.for_reviewable`），不含原 verdict/note/摘录/复核人/复核理由。
- `judgment.json`：只导出统一判断投影的 `summary` 与 `evidence`，不再包含逐条 target 的 verdict、
  核验人、摘录等原判断字段。
- `reviews.json`：不再作为前端导出文件（数据库 `reviews` 表与 MCP 读接口不变）。
- `ledger.json`：协作台账明细 `{actor_actions, amendments, status_log, buffers, fin_quarterly}`，
  直接来自当前环境策展库的工作表，供「协作看板 → 协作台账」只读展示。
- `state_groups.json`：状态观测按 `(target_id, var, basis)` 分组的 `{target_id,var,basis,count,multi_valued,rows}`，
  与 MCP `studio_state` 同源，供科技观测页标出同口径多值冲突。
- `tools/smoke_dist.py` 的产物必需数据列表已由 `reviews.json` 改为 `reviewable.json`，并新增
  `ledger.json` 与 `state_groups.json`。
