"""内容编辑操作：核验写回、候选判决。

## 为什么单独一个模块

这些动作的语义（"什么算核验通过"、"note 怎么留痕"、"人工字段能否被覆盖"）
是**判断资产的一部分**，不是某个接口的实现细节。此前它们只存在于 `ic/serve.py`，
于是"通过网页核验"和"通过命令行核验"迟早会变成两套口径——这正是本项目反复
强调要避免的双份真源。

`ic/serve.py`（网页写回）与 `ic/desk.py`（命令行工作台）都调用这里，
写回语义只有一份。

## 边界：这里只做内容，不做架构

本模块**只允许**修改策展数据（`data/` `fin/` `work/`）里的人工判断字段。
不得修改代码、契约（`domains/` `capabilities.toml`）、能力实现或前端——
那些是架构动作，走 `make ci` 与 git 流程。

内容编辑者的工作是：查资料 → 核对原文 → 填判断。
不是：改代码、调口径、加字段。
"""
from __future__ import annotations

from datetime import date

from . import actors, judgment, seats, tables
from . import raw as raw_evidence

# tier -> 承载核验结果的表。三层是三套不同的对象，不能混写：
#   capability 能力依赖（能力→能力）、holder 能力持有（公司→能力）、company 公司关系（公司→公司）。
TIER_TABLE = {"capability": "capability_edges", "holder": "capability_holders",
              "company": "edges"}
TIER_ORDER = ("capability", "holder", "company")
TIER_LABELS = {"capability": "能力依赖", "holder": "能力持有", "company": "公司关系"}
VALID_DECISIONS = ("promote", "reject", "hold")
VALID_CANDIDATE_DECISIONS = ("accept", "merge", "split", "reject")
VALID_REVIEW_SCOPES = ("evidence", "technical", "structural")

# 候选判决的人工字段。与 capability_seed.HUMAN_FIELDS 保持一致。
CANDIDATE_HUMAN_FIELDS = ("decision", "capability_id", "merge_into", "spec", "note")

# 内容侧可直接填写的列。**结构列不在其中**（id / src / dst / type / subst_level /
# relation / role / evidence / last_verified）：
#   - 改结构等于改判断体系本身，不是"填内容"，必须交回架构侧；
#   - `evidence` 决定记录留在核心表还是影子图，改它等于做升降级——按规则必须人工；
#   - `last_verified` 只能经 verify() 写，否则会绕过"必须附证据摘录"的硬约束。
EDITABLE_FIELDS = {
    "edges": ("alt_suppliers", "strength", "strength_basis", "source_expect",
              "verifiability", "verify_by", "note"),
    "capability_edges": ("alt_capabilities", "lead_time_months", "verifiability",
                         "source_expect", "verify_by", "note"),
    "capability_holders": ("share", "share_basis", "verifiability", "source_expect",
                           "verify_by", "note"),
    "capabilities": ("spec", "source_expect", "verify_by", "note"),
    "nodes": ("name_zh", "segments", "ticker", "role", "note"),
    "shadow_edges": ("claim_source", "claim_date", "note"),
    "buffers": ("inventory_months", "contract_cover_months", "dual_source_ratio",
                "source_expect", "note"),
}

# 允许内容侧新增整行的表。都是**增量记录**性质：状态观测、自检层与缓冲参数。
# 新增节点/边不在此列——那是结构变更，走 STRUCTURAL_ADDS。
APPENDABLE_TABLES = ("status_log", "state_vars", "predictions", "assumptions", "buffers")

# 结构表：新增一行会改动骨架（谁依赖谁、谁具备什么能力）。
# 与 APPENDABLE_TABLES 的差别是语义，不是实现——同样要过枚举、必填、引用完整性，
# 另加结构规则（不许自环、D/E 级不许进核心表、sole 不许重复）。
#
# 为什么必须开放：不给这条路，人要加一个能力节点就只能直接改数据库，
# 而绕过工作台改库会跳过全部校验——那比"改结构"危险得多。守门逻辑要写进代码，
# 不能指望角色约定（"请你别直接改库"）。
STRUCTURAL_ADDS = ("nodes", "edges", "shadow_edges", "capabilities",
                   "capability_edges", "capability_holders")

# amend 能改的表：有主键、且每行是"一条判断"。
# reviews 不在其中：复核是 append-only 的第二意见，能改就等于允许改口。
# status_log / fin_quarterly 没有主键，无法定位单行（日志写错就再追加一条更正）。
AMENDABLE_TABLES = ("nodes", "edges", "shadow_edges", "buffers", "capabilities",
                    "capability_edges", "capability_holders", "state_vars",
                    "predictions", "assumptions")

# 任何表都不能用 amend 改的列。
# last_verified 只能经 verify 写，否则绕过「必须附证据摘录」的硬约束。
AMEND_BLOCKED_COLUMNS = {
    "last_verified": "只能经 verify 写——直填会绕过「必须附证据原文摘录」的硬约束",
}
# 按表拦截的列：edges.status 是结构表上的状态字段，
# 规则 1 要求状态变化走状态观测（status_log 追加一条带 trigger 与 source_url）。
AMEND_BLOCKED_FIELDS = {
    ("edges", "status"): "状态变化必须走状态观测：append status_log 一条（带 trigger 与 "
                         "source_url），amend 不提供直接改 status 的路。",
}

# 复核结论。刻意只有三个取值：不需要「修改原结论」这个选项——
# 复核与核验是两个问题，改结论是核验者的动作，reviewer 只能表达第二意见。
VALID_REVIEW_VERDICTS = ("uphold", "challenge", "insufficient")

# 成对约束：填了值就必须填依据（规则 7）。数字没有依据等于噪音。
BASIS_PAIR = {
    ("edges", "strength"): ("strength_basis", "规模/集中度数字"),
    ("capability_holders", "share"): ("share_basis", "份额数字"),
}


class ContentError(Exception):
    """内容操作被拒绝。消息面向内容编辑者，必须说清"为什么"和"该怎么做"。"""


def _authorize_writer(action: str, actor: str, seat: str, specialty: str = "") -> dict:
    """运行期 actor 指派校验；返回当前专家 profile 的授权上下文。"""
    try:
        return actors.authorize(actor, seat, specialty=specialty)
    except actors.ActorError as e:
        raise ContentError(str(e)) from e


def _with_action(changes: dict[str, list[dict]], auth: dict, action: str,
                 tier: str = "", ref_id: str = "") -> dict[str, list[dict]]:
    """把 actor_actions 追加行并入同一事务的写表集合。"""
    rows = list(changes.get("actor_actions", tables.read_table("actor_actions")))
    rows.append(actors.action_row(auth, action, tier=tier, ref_id=ref_id))
    return {**changes, "actor_actions": rows}


def _author_identities(tier: str, ref_id: str) -> set[str]:
    """当前/历史判断作者标识集合：actor_id（新）与 reviewer（兼容历史）。"""
    ids: set[str] = set()
    for a in actors.read_actions():
        if a.get("action") == "verify" and a.get("tier") == tier and a.get("ref_id") == ref_id:
            ids.add((a.get("actor_id") or "").strip())
    links = [link for link in tables.read_table("evidence_links")
             if link.get("tier") == tier and link.get("ref_id") == ref_id]
    if links:
        ids.add((links[-1].get("reviewer") or "").strip())
    queue_hits = [q for q in queue_rows() if q.get("tier") == tier
                  and q.get("ref_id") == ref_id and (q.get("decision") or "").strip()]
    if queue_hits:
        ids.add((queue_hits[-1].get("reviewer") or "").strip())
    return {x for x in ids if x}


def merge_note(old: str, excerpt: str, reviewer: str, today: str,
               preserve_history: bool = False, raw_id: str = "") -> str:
    """把核验摘录**追加**进 note，不覆盖已有策展内容。

    失效模式：`note` 是人工判断资产（54 条公司关系边已写「三星在产机型为低 NA EUV」
    这类不可再生的判断）。早期实现直接 `note = excerpt`，核验第一条边就把原有判断
    抹掉了——而仓外数据没有版本历史，覆盖即丢失。

    格式：原有内容原样保留，核验记录另起一行，带日期与复核人，便于日后复验时
    看出这条结论是谁在什么时候给的。同一天重复核验替换当天那一行，不无限追加。
    """
    raw_part = f" · raw {raw_id}" if raw_id else ""
    head = f"[核验 {today}" + (f" · {reviewer}" if reviewer else "") + raw_part + "]"
    entry = f"{head} {excerpt}"
    lines = [ln for ln in (old or "").splitlines() if ln.strip()]
    kept = lines if preserve_history else [ln for ln in lines if not ln.startswith(f"[核验 {today}")]
    kept.append(entry)
    return "\n".join(kept)


def promote(tier: str, ref_id: str, excerpt: str, reviewer: str,
            revise: bool = False, raw_id: str = "", seat: str = "",
            audit: dict | None = None) -> None:
    """核验通过：写 last_verified，把摘录追加进 note，并登记 raw 证据链。

    不填 `verify_by`：复验周期是编辑者的判断（规则 16 要求核验有失效期），
    脚本不替人决定一条核验能管多久。核验后请自行补上。

    raw 原件是升级的锚点：没有 raw、原件不存在、摘录在原件里找不到，
    一律拒绝——而且必须在改任何判断字段之前拒绝。

    目标表与 evidence_links 在同一个 SQLite 事务里写入：证据链与判断不会半写。
    """
    name = TIER_TABLE.get(tier)
    if name is None:
        raise ContentError(f"未知知识层 '{tier}'，只支持 {list(TIER_TABLE)}")
    try:
        raw_evidence.require_excerpt(raw_id, excerpt)
    except raw_evidence.RawError as e:
        raise ContentError(str(e)) from e
    rows = tables.read_table(name)
    for e in rows:
        if e["id"] == ref_id:
            today = date.today().isoformat()
            e["last_verified"] = today
            e["note"] = merge_note(e.get("note", ""), excerpt, reviewer, today,
                                   preserve_history=revise, raw_id=raw_id)
            links = tables.read_table("evidence_links")
            links.append({
                "verified_at": today, "raw_id": raw_id, "tier": tier, "ref_id": ref_id,
                "reviewer": reviewer, "seat": seat, "excerpt": excerpt,
            })
            changes: dict[str, list[dict]] = {name: rows, "evidence_links": links}
            if audit is not None:
                actions = list(tables.read_table("actor_actions"))
                actions.append(audit)
                changes["actor_actions"] = actions
            tables.write_tables(changes)
            return
    raise ContentError(f"{tier} 记录 {ref_id} 不存在")


def write_queue(tier: str, ref_id: str, excerpt: str, reviewer: str, decision: str,
                audit: dict | None = None) -> bool:
    """把结论写回协作队列。人工字段跨次运行保留，重跑不得覆盖。

    返回 False 表示该条目已不在队列（已核验并移出），此时结构表仍可修订。
    """
    rows = tables.read_table("verify_queue")
    if not rows:
        return False
    for r in rows:
        # `or` 而非 get 默认值：ref_id 存在但为空时 get 会返回空串，导致匹配失败。
        ref = r.get("ref_id") or r.get("edge_id") or ""
        if r.get("tier") == tier and ref == ref_id:
            r["evidence_excerpt"] = excerpt
            r["reviewer"] = reviewer
            r["decision"] = decision
            r["decided_at"] = date.today().isoformat()
            changes: dict[str, list[dict]] = {"verify_queue": rows}
            if audit is not None:
                actions = list(tables.read_table("actor_actions"))
                actions.append(audit)
                changes["actor_actions"] = actions
            tables.write_tables(changes)
            return True
    return False


def verify(tier: str, ref_id: str, decision: str, excerpt: str, reviewer: str,
           seat: str = "", revise: bool = False, raw_id: str = "",
           actor: str = "", specialty: str = "") -> str:
    """一次完整的核验写回。返回给编辑者的一句话结果。

    reject / hold 只记录结论，不改结构表：证据不成立与关系不存在是两件事，
    降级到影子图必须由人手动执行。

    已核验并移出队列的条目仍可修订：核验结论会随新披露变化，
    不允许更正等于把第一次核验变成不可动摇的教条。

    `promote` 必须给 `raw_id`（先经 capture 落地的原件）：摘录必须是该原件
    里真实存在的文字。`hold` / `reject` 不改判断，不需要 raw。
    """
    if decision not in VALID_DECISIONS:
        raise ContentError(f"decision 必须是 {VALID_DECISIONS} 之一，实际 {decision!r}")
    if tier not in TIER_TABLE:
        raise ContentError(f"未知知识层 '{tier}'，只支持 {list(TIER_TABLE)}")
    if decision == "promote" and not excerpt.strip():
        raise ContentError("升级为 core 必须填写证据原文摘录——没有摘录的核验无法复核")
    if not reviewer.strip():
        raise ContentError("必须填写核验人：日后复验时需要知道这条结论是谁给的")
    try:
        seats.ensure_verify(tier, seat)
    except seats.SeatError as e:
        raise ContentError(str(e)) from e
    auth = _authorize_writer("verify", actor, seat, specialty)

    rec = record_of(tier, ref_id)
    queue_hit = next((r for r in queue_rows()
                      if r.get("tier") == tier and r.get("ref_id") == ref_id
                      and (r.get("decision") or "").strip()), None)
    already_promoted = bool((rec or {}).get("last_verified", "").strip()) or (
        (queue_hit or {}).get("decision") == "promote")
    if already_promoted:
        if decision != "promote":
            raise ContentError(
                f"{tier} {ref_id} 已有 promote 核验结论，不能经 verify 改成 {decision}——"
                f"复核不同意请用 review --verdict challenge；降级/移出核心表需人工处理。")
        if not revise:
            raise ContentError(
                f"{tier} {ref_id} 已有核验结论。覆盖原结论必须显式加 --revise 并附新证据摘录；"
                f"不同意请用 review，不要重跑 verify 覆盖原核验人记录。")
        if not excerpt.strip():
            raise ContentError("verify --revise 必须附新的证据原文摘录，旧摘录保留在 note。")

    if decision == "promote":
        audit = actors.action_row(auth, "verify", tier=tier, ref_id=ref_id)
        promote(tier, ref_id, excerpt, reviewer, revise=revise, raw_id=raw_id, seat=seat,
                audit=audit)
        in_queue = write_queue(tier, ref_id, excerpt, reviewer, decision)
    else:
        audit = actors.action_row(auth, "verify", tier=tier, ref_id=ref_id)
        in_queue = write_queue(tier, ref_id, excerpt, reviewer, decision, audit=audit)

    # reject / hold 只写队列，因此条目必须真在队列里。早期实现忽略 write_queue
    # 的返回值，对一个不存在的 ref_id 也报「已记录」——agent 会据此认为结论已落库，
    # 而实际什么都没写。promote 例外：它已写结构表，已核验项允许修订。
    if decision != "promote" and not in_queue:
        raise ContentError(
            f"队列中不存在 {tier} 条目 {ref_id}——{decision} 只记录结论，"
            f"不在队列就没有落点。确认 id 与 tier 是否匹配（show <ref_id> 可查）。")

    if decision == "promote":
        tail = "" if in_queue else "（该条已不在队列，本次为修订）"
        kind = "修订" if revise else "核验"
        return (f"{tier} {ref_id} 已{kind}并升级为 core{tail}。"
                f"请补 verify_by（复验到期日）——没有失效期的核验，久了等于没核验。")
    if decision == "reject":
        return (f"{tier} {ref_id} 记为「证据不成立」。结构表未改动："
                f"若确认关系不存在，需手动降级到 shadow_edges。")
    return f"{tier} {ref_id} 记为暂缓，保留在队列中。"


def decide_candidate(cand_id: str, decision: str, capability_id: str = "",
                     merge_into: str = "", spec: str = "", note: str = "",
                     seat: str = "", actor: str = "", specialty: str = "") -> str:
    """候选能力判决。机器只提议，落库由人确认。

    落点完整性在这里强制：accept 必须给 capability_id，merge 必须给 merge_into。
    split 只要求 note——它拆成多个能力，落点本就不在单列里，写清"拆为 A / B"
    即可复原当时的判断。
    """
    if decision not in VALID_CANDIDATE_DECISIONS:
        raise ContentError(f"decision 必须是 {VALID_CANDIDATE_DECISIONS} 之一")
    if decision == "accept" and not capability_id.strip():
        raise ContentError("accept 必须给 capability_id——否则判决无法落库")
    if decision == "merge" and not merge_into.strip():
        raise ContentError("merge 必须给 merge_into——否则判决无法落库")
    if decision == "split" and not note.strip():
        raise ContentError("split 必须写 note 说明拆成了哪几个能力——"
                           "否则下次重跑候选时无人知道当时的判断")
    try:
        seats.ensure_decide_candidate(seat)
    except seats.SeatError as e:
        raise ContentError(str(e)) from e
    auth = _authorize_writer("decide", actor, seat, specialty)

    rows = tables.read_table("capability_candidates")
    if not rows:
        raise ContentError("候选清单为空——先运行 `python3 -m ic run capability.seed_candidates`")
    for r in rows:
        if r["cand_id"] == cand_id:
            r["decision"] = decision
            r["capability_id"] = capability_id
            r["merge_into"] = merge_into
            r["spec"] = spec or r.get("spec", "")
            r["note"] = note
            changes = {"capability_candidates": rows}
            changes = _with_action(changes, auth, "decide", ref_id=cand_id)
            tables.write_tables(changes)
            return (f"候选 {cand_id} 记为 {decision}。"
                    f"注意：候选表只是判决记录，落库仍需人工写入 "
                    f"capabilities 与 capability_holders 表（add 命令）。")
    raise ContentError(f"候选 {cand_id} 不存在")


def queue_rows() -> list[dict]:
    return tables.read_table("verify_queue")


def candidate_rows() -> list[dict]:
    return tables.read_table("capability_candidates")


# ------------------------------------------------------------------ 行级校验
#
# 四条写入路径（set / append / add / amend）共用同一套行级校验。
# 各写一份的失效模式很具体：set 校验了枚举、add 忘了校验引用，
# 于是"数据干不干净"取决于从哪条路进来——而人只会选最省事的那条路。


def _cached_keys(name: str, cache: dict[str, set[str]]) -> set[str]:
    """某张表的主键集合（按需读盘并缓存）。"""
    if name not in cache:
        key = tables.TABLES[name].key
        cache[name] = {r[key] for r in tables.read_table(name)} if key else set()
    return cache[name]


def _ref_targets(col) -> list[str]:
    """该列的引用目标表。ref 是单表，ref_any 是"任选其一"的并集。"""
    if col.ref:
        return [col.ref.split(".")[0]]
    return list(col.ref_any or ())


def _check_refs(table: str, row: dict, fields: set[str] | None = None) -> None:
    """引用完整性。`fields` 为 None 时校验整行，否则只校验被改动的列。

    只校验被改动的列是刻意的：历史数据里可能存在当时合法、现在已失效的引用
    （节点被合并、能力被改名）。改 A 列时因为 B 列的旧引用悬空而整条拒绝，
    等于把"修一处"变成"先修全部"——人就会放弃修正，或者绕过工作台。
    """
    cache: dict[str, set[str]] = {}
    for c in tables.TABLES[table].cols:
        if fields is not None and c.name not in fields:
            continue
        v = (row.get(c.name) or "").strip()
        if not v:
            continue
        targets = _ref_targets(c)
        if not targets:
            continue
        items = tables._split_multi(v) if (c.multi or c.ref_any) else [v]
        for item in items:
            if any(item in _cached_keys(t, cache) for t in targets):
                continue
            raise ContentError(
                f"{table}.{c.name} 引用了不存在的 id: '{item}'——"
                f"可引用 {' / '.join(targets)} 中的 id。悬空引用等于这条判断无处可查。")


def _check_cell(table: str, col, value: str) -> str:
    """单格校验：枚举与整数。返回 strip 后的值。"""
    v = (value or "").strip()
    E = tables.enums()
    if col.enum and v and v not in [str(x) for x in E[col.enum]]:
        raise ContentError(f"{table}.{col.name}='{v}' 不在枚举 {col.enum}: {E[col.enum]}")
    if col.kind == "int" and v:
        try:
            int(v)
        except ValueError:
            raise ContentError(f"{table}.{col.name} 应为整数，实际 '{v}'") from None
    return v


def _check_pairs(table: str, row: dict, fields) -> None:
    """成对约束：填了值就必须有依据（规则 7）。"""
    for field in fields:
        pair = BASIS_PAIR.get((table, field))
        if pair and (row.get(field) or "").strip() \
                and not (row.get(pair[0]) or "").strip():
            raise ContentError(
                f"填了 {table}.{field} 就必须同时填 {pair[0]}——"
                f"没有依据的{pair[1]}等于噪音（规则 7）。"
                f"请在同一条命令里补上：{pair[0]}='<依据>'")


def _seat_guard(fn, *args) -> None:
    """把席位错误转成内容错误，保持 CLI 的统一 JSON 信封。"""
    try:
        fn(*args)
    except seats.SeatError as e:
        raise ContentError(str(e)) from e


# ------------------------------------------------------------------ 填列


def set_field(table: str, row_id: str, field: str, value: str,
              seat: str = "", actor: str = "", specialty: str = "") -> str:
    """填写某条记录的人工判断列（单列）。多列请用 set_fields。"""
    return set_fields(table, row_id, {field: value}, seat, actor=actor, specialty=specialty)


def set_fields(table: str, row_id: str, values: dict[str, str],
               seat: str = "", actor: str = "", specialty: str = "") -> str:
    """一次填写同一记录的多列，**整条原子生效**。

    为什么必须支持多列：规则 7 要求 strength 与 strength_basis 成对出现。
    若只能单列填写，agent 先填 strength 会被拒（缺依据），先填 basis 再填
    strength 则中间态是不完整的——命令设计逼着人制造半成品记录。

    刻意保守：
    - 只允许 EDITABLE_FIELDS 里的列，并且席位必须拥有该字段；
    - 枚举值与整数类型按 schema 校验，不让脏值进表；
    - **不覆盖已有值**。改已写入的值只能走 amend（旧值进入 amendments）；
    - 全部校验通过才写盘，失败时表不变。
    """
    if table not in EDITABLE_FIELDS:
        raise ContentError(
            f"表 '{table}' 不支持内容侧填列。可填的表：{sorted(EDITABLE_FIELDS)}。"
            f"新增节点/边走 add，改已写入的值走 amend。")
    if not values:
        raise ContentError("没有要写的列")
    for field in values:
        if field not in EDITABLE_FIELDS[table]:
            raise ContentError(
                f"{table}.{field} 不可由内容侧填写。可填列：{list(EDITABLE_FIELDS[table])}。"
                f"结构列与 last_verified 必须走 add / amend / verify 命令。")

    t = tables.TABLES[table]
    cols = {c.name: c for c in t.cols}
    clean: dict[str, str] = {}
    for field, raw in values.items():
        col = cols.get(field)
        if col is None:
            raise ContentError(f"{table} 没有列 '{field}'")
        clean[field] = _check_cell(table, col, raw)

    rows = tables.read_table(table)
    row = next((r for r in rows if r[t.key] == row_id), None)
    if row is None:
        raise ContentError(f"{table} 中不存在 {t.key}='{row_id}' 的记录")
    _seat_guard(seats.ensure_seat, seat)
    for field in clean:
        _seat_guard(seats.ensure_field, table, field, row, seat)
    for field, v in clean.items():
        old = (row.get(field) or "").strip()
        if old and old != v:
            raise ContentError(
                f"{table}.{row_id}.{field} 已有值 '{old}'。覆盖会丢失原有判断，"
                f"改已写入的值请用 amend（会留修改记录）。")
        row[field] = v
    _check_refs(table, row, set(clean))
    _check_pairs(table, row, set(clean))
    auth = _authorize_writer("set", actor, seat, specialty)
    changes = {table: rows}
    changes = _with_action(changes, auth, "set", ref_id=f"{table}:{row_id}")
    tables.write_tables(changes)
    msg = f"{table}.{row_id} 已写入 {len(clean)} 列：{'、'.join(sorted(clean))}"
    return msg + "。判断字段请在 note 或 source_expect 留出处。"


def append_row(table: str, values: dict[str, str], seat: str = "",
               actor: str = "", specialty: str = "") -> str:
    """向增量表追加一整行（状态观测与推导自检）。

    只开放 APPENDABLE_TABLES：这些表的语义就是"记录一条新观测/一条新预测"，
    追加不会改动既有结构。新增节点或边走 add。
    """
    if table not in APPENDABLE_TABLES:
        raise ContentError(
            f"表 '{table}' 不支持内容侧追加。可追加：{list(APPENDABLE_TABLES)}。"
            f"新增节点/边走 add，改已有行走 amend / set。")
    t = tables.TABLES[table]
    unknown = set(values) - {c.name for c in t.cols}
    if unknown:
        raise ContentError(f"{table} 没有这些列：{sorted(unknown)}。可用：{t.header}")

    row: dict[str, str] = {}
    for c in t.cols:
        v = _check_cell(table, c, values.get(c.name) or "")
        if c.required and not v:
            raise ContentError(f"{table}.{c.name} 是必填列，不能为空")
        row[c.name] = v
    _seat_guard(seats.ensure_row, table, row, seat, "追加")
    for field, value in row.items():
        if value:
            _seat_guard(seats.ensure_field, table, field, row, seat)
    _check_refs(table, row)
    _check_pairs(table, row, set(row))

    rows = tables.read_table(table)
    if t.key and any(r[t.key] == row[t.key] for r in rows):
        raise ContentError(f"{table} 已存在 {t.key}='{row[t.key]}'——"
                           f"要改请用 amend，不要重复追加")
    auth = _authorize_writer("append", actor, seat, specialty)
    rows.append(row)
    changes = {table: rows}
    changes = _with_action(changes, auth, "append",
                           ref_id=f"{table}:{row.get(t.key or 'id') or row.get('date', '')}")
    tables.write_tables(changes)
    return f"{table} 已追加 1 行（{row.get(t.key) or row.get('date')}）"


def append_batch(items: list[dict], default_seat: str = "",
                 default_actor: str = "", default_specialty: str = "") -> list[dict]:
    """批量追加。逐条独立成败，单条失败不影响其余。

    为什么必须有：26 条状态变量等于 26 次调用，每次整表读取-修改-写回，
    中途失败就留下半截状态。批量入口把这一串收成一次调用、一份结果清单，
    失败项带原因，人只需补那几条。

    每行格式：`{"table": "state_vars", "id": "SV027", "date": "...", ...}`
    （列直接在顶层；也接受 `{"table": ..., "values": {...}}`）。
    """
    out = []
    for i, it in enumerate(items, 1):
        table = str(it.get("table") or "").strip()
        try:
            if not table:
                raise ContentError('每行必须带 "table" 字段，例如 '
                                   '{"table":"state_vars","id":"SV027",...}')
            payload = it.get("values") if isinstance(it.get("values"), dict) else {
                k: v for k, v in it.items() if k not in ("table", "seat", "actor", "specialty")}
            values = {str(k): ("" if v is None else str(v)) for k, v in payload.items()}
            seat = str(it.get("seat") or default_seat or "").strip()
            actor = str(it.get("actor") or default_actor or "").strip()
            specialty = str(it.get("specialty") or default_specialty or "").strip()
            msg = append_row(table, values, seat, actor=actor, specialty=specialty)
            out.append({"index": i, "table": table,
                        "key": values.get("id", ""), "ok": True, "message": msg})
        except (ContentError, SystemExit) as e:
            out.append({"index": i, "table": table, "ok": False, "error": str(e)})
    return out


# ------------------------------------------------------------------ 结构新增


def _structural_rules(table: str, row: dict, rows: list[dict]) -> None:
    """结构表独有的语义规则。这些规则 graph.validate 也会查，
    必须在写入前就拒绝——等到 check 报错时，脏行已经进了库。"""
    B = tables.buckets()
    shadow_evidence = set(B["shadow_evidence"])
    shadow_label = "/".join(B["shadow_evidence"])
    soft_relations = set(B["soft_relations"])
    sole_roles = set(B["sole_roles"])
    sp_threshold = int(B["single_point_threshold"])
    if table in ("edges", "shadow_edges") and row.get("src") == row.get("dst"):
        raise ContentError(f"{table} 不许自环：主体对自身的关系不是边，"
                           f"应写进该节点的 note")
    if table == "edges" and row.get("evidence") in shadow_evidence:
        raise ContentError(
            f"edges 是核心边表，证据 {row['evidence']} 属于影子图——"
            f"先用 add shadow_edges 登记，佐证后再升级")
    if table == "shadow_edges" and row.get("evidence") not in shadow_evidence:
        raise ContentError(
            f"shadow_edges 的证据必须是 {shadow_label}"
            f"（单一信源/传闻）；够得着核心表的走 add edges")
    if table == "capability_edges":
        if row.get("src") == row.get("dst"):
            raise ContentError("capability_edges 不许自环")
        try:
            high_subst = int(row.get("subst_level") or 0) >= sp_threshold
        except ValueError:
            high_subst = False
        if row.get("relation") in soft_relations and high_subst:
            raise ContentError(
                f"relation={row['relation']} 却标不可替代性 {row['subst_level']}——"
                f"该关系不是硬依赖，高不可替代性会污染单点判定")
    if table == "capability_holders" and row.get("role") in sole_roles and any(
            r.get("capability_id") == row.get("capability_id") and r.get("role") in sole_roles
            for r in rows):
        raise ContentError(
            f"{row.get('capability_id')} 已登记唯一来源角色（{row.get('role')}）的持有者——"
            f"同一能力只能有一个唯一来源；若原登记有误，先 amend 改回原行")


def add_row(table: str, values: dict[str, str], seat: str = "",
            actor: str = "", specialty: str = "") -> str:
    """新增一行结构数据（节点 / 边 / 能力 / 能力边 / 持有关系 / 影子边）。

    为什么这属于内容侧：判断"这也算一项能力""这条依赖成立"是内容工作，
    不是写代码。但**没有校验的新增等于把校验绕过去**——不提供这条路，
    人就只能直接改数据库，那才是真正危险的门。
    """
    if table not in STRUCTURAL_ADDS:
        raise ContentError(
            f"表 '{table}' 不支持结构新增。可增：{list(STRUCTURAL_ADDS)}。"
            f"状态观测与预测走 append，改已有行走 amend。")
    t = tables.TABLES[table]
    unknown = set(values) - {c.name for c in t.cols}
    if unknown:
        raise ContentError(f"{table} 没有这些列：{sorted(unknown)}。可用：{t.header}")

    row: dict[str, str] = {}
    for c in t.cols:
        v = _check_cell(table, c, values.get(c.name) or "")
        if c.required and not v:
            raise ContentError(f"{table}.{c.name} 是必填列，不能为空")
        row[c.name] = v
    if t.key and not row[t.key]:
        raise ContentError(f"{table} 主键 {t.key} 不能为空")
    _seat_guard(seats.ensure_row, table, row, seat, "新增")
    cols = {c.name: c for c in t.cols}
    for field, value in row.items():
        # 新增时必填字段由建行的表主笔席位填写（如行研建公司关系必须给 subst_level）；
        # 可选字段的跨席归属仍按 field_overrides 校验（如 verifiability 归行研）。
        if value and not cols[field].required:
            _seat_guard(seats.ensure_field, table, field, row, seat)

    rows = tables.read_table(table)
    if t.key and any(r[t.key] == row[t.key] for r in rows):
        raise ContentError(f"{table} 已存在 {t.key}='{row[t.key]}'——"
                           f"改已有行用 amend，不要重复新增")
    _check_refs(table, row)
    _check_pairs(table, row, set(row))
    _structural_rules(table, row, rows)

    auth = _authorize_writer("add", actor, seat, specialty)
    rows.append(row)
    changes = {table: rows}
    changes = _with_action(changes, auth, "add",
                           ref_id=f"{table}:{row.get(t.key or 'id', '')}")
    tables.write_tables(changes)
    return (f"{table} 已新增 1 行（{row.get(t.key)}）。"
            f"结构变更请把判断依据写进 note：半年后没人能回答『它为什么会出现』。")


# ------------------------------------------------------------------ 纠正


def _with_amendments(rows: list[dict], table: str, row_id: str,
                     changes: dict[str, tuple[str, str]],
                     by: str, reason: str) -> tuple[list[dict], list[str]]:
    """在 amendments 行列表上追加修改记录（旧值与新值都留）。"""
    today = date.today().isoformat()
    ids: list[str] = []
    n = len(rows) + 1
    for field, (old, new) in sorted(changes.items()):
        aid = f"AM{n:03d}"
        while any(r["id"] == aid for r in rows):
            n += 1
            aid = f"AM{n:03d}"
        rows.append({
            "id": aid, "amended_at": today, "table": table, "row_id": row_id,
            "column": field, "old_value": old, "new_value": new,
            "amended_by": by.strip(), "reason": reason.strip(),
        })
        ids.append(aid)
        n += 1
    return rows, ids


def amend_row(table: str, row_id: str, values: dict[str, str],
              reason: str, by: str, seat: str = "",
              actor: str = "", specialty: str = "") -> str:
    """纠正已写入的一行，并把旧值写进 amendments。

    为什么必须有这条口子：append-only 的表（predictions / state_vars）此前
    没有纠正路径——basis_refs 写错就只能从备份整表恢复，或者干脆不回填。
    没有纠正路径的表，人会不填，或者绕过去直接改库。

    与 set 的分工：set 填空列（默认不覆盖），amend 改已写入的值。
    amend 必须带 reason 与 by——改了什么、谁改的、为什么改，缺一项就无法追溯，
    而策展数据在代码仓之外，没有 git 能补这个账。
    """
    if table not in AMENDABLE_TABLES:
        raise ContentError(
            f"表 '{table}' 不支持 amend。可改：{list(AMENDABLE_TABLES)}。"
            f"reviews 是 append-only 的第二意见（改口即失真）；"
            f"status_log 无主键，日志写错请再追加一条更正记录。")
    if not values:
        raise ContentError("没有要改的列")
    if not str(reason).strip():
        raise ContentError("必须写 reason：半年后没人能回答『这条为什么变了』——"
                           "仓外数据没有版本历史，理由只留在这条记录里")
    if not str(by).strip():
        raise ContentError("必须写 by：修改记录的主体不能是空的")

    t = tables.TABLES[table]
    if not t.key:
        raise ContentError(f"{table} 没有主键，无法定位单行")
    if t.key in values:
        raise ContentError(f"主键 {t.key} 不可 amend——改 id 等于换一条记录，"
                           f"请新增一行并把旧的作废")

    cols = {c.name: c for c in t.cols}
    clean: dict[str, str] = {}
    for field, raw in values.items():
        col = cols.get(field)
        if col is None:
            raise ContentError(f"{table} 没有列 '{field}'。可用：{t.header}")
        if field in AMEND_BLOCKED_COLUMNS:
            raise ContentError(f"{table}.{field} 不可 amend：{AMEND_BLOCKED_COLUMNS[field]}")
        blocked = AMEND_BLOCKED_FIELDS.get((table, field))
        if blocked:
            raise ContentError(f"{table}.{field} 不可 amend：{blocked}")
        clean[field] = _check_cell(table, col, raw)

    rows = tables.read_table(table)
    row = next((r for r in rows if r[t.key] == row_id), None)
    if row is None:
        raise ContentError(f"{table} 中不存在 {t.key}='{row_id}' 的记录")
    _seat_guard(seats.ensure_seat, seat)

    changes: dict[str, tuple[str, str]] = {}
    for field, new in clean.items():
        old = (row.get(field) or "").strip()
        if old != new:
            changes[field] = (old, new)
    if not changes:
        raise ContentError("给出的值与表现有值完全相同——不写无改动的修改记录。"
                           "要改别的列请给出 列=值。")

    for field in changes:
        _seat_guard(seats.ensure_field, table, field, row, seat)
    candidate = {**row, **{f: n for f, (_o, n) in changes.items()}}
    cond = seats.matrix().get("conditional", {}).get(table)
    if cond and cond["column"] in changes:
        _seat_guard(seats.ensure_row, table, candidate, seat, "变更归属列的")

    for field, (_old, new) in changes.items():
        row[field] = new
    _check_refs(table, row, set(changes))
    _check_pairs(table, row, set(changes))
    amend_rows, ids = _with_amendments(
        tables.read_table("amendments"), table, row_id, changes, by, reason
    )
    auth = _authorize_writer("amend", actor, seat, specialty)
    out_changes = {table: rows, "amendments": amend_rows}
    out_changes = _with_action(out_changes, auth, "amend",
                               ref_id=f"{table}:{row_id}")
    tables.write_tables(out_changes)

    detail = "；".join(f"{f}: '{o}' → '{n}'" for f, (o, n) in sorted(changes.items()))
    return (f"{table}.{row_id} 已改 {len(changes)} 列（{detail}），席位 {seat}。"
            f"旧值与理由在 amendments：{', '.join(ids)}。")


# ------------------------------------------------------------------ 状态读回


def state_groups(target_id: str = "", var: str = "",
                 rows: list[dict] | None = None) -> list[dict]:
    """按 (目标, 变量, 口径) 归组读回状态变量。

    为什么不是简单列表：判读一个数之前必须先知道**它和谁可比**。
    HBM 产能有 47 万片/月（投片）与 300 万片/年（另一套统计）两个互斥值，
    平铺出来只是噪音；按 basis 归组后，"同口径下有几个值"才是能判的东西。

    `multi_valued` 只说明同一口径下出现了多个不同数值（不同来源、不同时点、
    或不同统计范围），**不是结论**——它把该判的冲突摊开给人，不替人判。
    """
    source = tables.read_table("state_vars") if rows is None else rows
    rows = [r for r in source
            if (not target_id or r["target_id"] == target_id)
            and (not var or r["var"] == var)]
    groups: dict[tuple[str, str, str], list[dict]] = {}
    for r in rows:
        groups.setdefault((r["target_id"], r["var"], r["basis"] or ""), []).append(r)
    out = []
    for (tid, v, basis), items in sorted(groups.items()):
        pairs = {(x["value"], x["unit"]) for x in items}
        out.append({
            "target_id": tid, "var": v, "basis": basis or "（未登记）",
            "count": len(items), "multi_valued": len(pairs) > 1,
            "rows": sorted(items, key=lambda x: x["date"]),
        })
    return out


def state_targets() -> list[str]:
    """有状态变量的目标 id，按出现顺序去重。"""
    seen: list[str] = []
    for r in tables.read_table("state_vars"):
        if r["target_id"] not in seen:
            seen.append(r["target_id"])
    return seen


# ------------------------------------------------------------------ 复核

def review_rows() -> list[dict]:
    return tables.read_table("reviews")


def has_conclusion(tier: str, ref_id: str) -> bool:
    """该记录是否已有核验结论（promote / hold / reject 任一）。"""
    rec = record_of(tier, ref_id)
    if rec is None:
        return False
    if (rec.get("last_verified") or "").strip():
        return True
    if any(
        r.get("tier") == tier and r.get("ref_id") == ref_id
        and (r.get("decision") or "").strip()
        for r in queue_rows()
    ):
        return True
    # 承重派生候选（单点候选 / sole）本身就是待复核判断，可先复核再回到核验。
    return (tier, ref_id) in judgment.weight_bearing_map()


def review(tier: str, ref_id: str, verdict: str, reviewer: str, reason: str,
           note: str = "", scope: str = "", specialty: str = "",
           seat: str = "", actor: str = "") -> str:
    """对一条**已有结论**的记录追加独立复核意见。append-only，永不覆盖原结论。

    复核不是独立席位：同领域专家换盲态上下文、按封闭清单独立再取证。
    `scope` 决定检查尺度与资格：evidence 一手核对、technical 技术判断、
    structural 结构自洽。核验原结论与追加复核结论始终分开存储。

    目标必须真实存在且已有核验结论。对未核验记录盖 uphold 不是复核。
    """
    if tier not in TIER_TABLE:
        raise ContentError(f"未知知识层 '{tier}'，只支持 {list(TIER_TABLE)}")
    if scope not in VALID_REVIEW_SCOPES:
        raise ContentError(f"scope 必须是 {VALID_REVIEW_SCOPES} 之一，实际 {scope!r}")
    if verdict not in VALID_REVIEW_VERDICTS:
        raise ContentError(f"verdict 必须是 {VALID_REVIEW_VERDICTS} 之一，实际 {verdict!r}")
    if not reviewer.strip():
        raise ContentError("必须填写复核人：独立复核需要知道是谁给的")
    if not reason.strip():
        raise ContentError("必须填写理由——没有理由的复核等于没复核，"
                           "尤其是 challenge：原核验人需要知道该重新查什么")
    spec = specialty.strip()
    if spec and spec not in seats.specialties():
        raise ContentError(
            f"specialty='{spec}' 不在本领域包 specialties 中（可选：{', '.join(seats.specialties())}）"
        )
    _seat_guard(seats.ensure_review, scope, seat, spec)

    if record_of(tier, ref_id) is None:
        raise ContentError(f"{tier} 记录 {ref_id} 不存在——复核对象必须是真实记录。"
                           f"确认 tier 与 id 是否匹配（show <ref_id> 可查）。")
    if not has_conclusion(tier, ref_id):
        raise ContentError(f"{tier} {ref_id} 尚无核验结论——复核只能针对已有结论的记录。")
    auth = _authorize_writer("review", actor, seat, spec)
    authors = _author_identities(tier, ref_id)
    reviewer_name = reviewer.strip()
    if auth["actor_id"] in authors or reviewer_name in authors:
        who = "、".join(sorted(authors))
        raise ContentError(
            f"复核人不得是原结论作者：{tier} {ref_id} 的作者为 {who}；"
            f"当前 actor={auth['actor_id']!r} / reviewer={reviewer_name!r}。"
            f"请由独立复核人（不同 actor_id 且不同 reviewer 标识）盲态重新取证。"
        )

    rows = tables.read_table("reviews")
    rid = f"RV{len(rows) + 1:03d}"
    while any(r["id"] == rid for r in rows):
        rid = f"RV{int(rid[2:]) + 1:03d}"
    rows.append({
        "id": rid,
        "reviewed_at": date.today().isoformat(),
        "tier": tier,
        "ref_id": ref_id,
        "scope": scope,
        "verdict": verdict,
        "reviewer": reviewer_name,
        # 列名 reviewer_domain 是历史存储字段（reviews 表已有列），语义是本领域包的专长 specialty。
        "reviewer_domain": spec,
        "reason": reason.strip(),
        "note": note.strip(),
    })
    changes = {"reviews": rows}
    changes = _with_action(changes, auth, "review", tier=tier, ref_id=ref_id)
    tables.write_tables(changes)

    tail = {
        "uphold": "原结论获得第二意见支持。",
        "challenge": "原结论被质疑——请核验人重新查证后再决定是否修订，"
                     "本条复核不会改动原记录。",
        "insufficient": "证据不足以判断。若要重新核验，请核验人补证据后重跑 verify。",
    }[verdict]
    return f"复核 {rid} 已记录：{tier} {ref_id} [{scope}] → {verdict}。{tail}"


def record_of(tier: str, ref_id: str) -> dict | None:
    """按知识层取一条原始记录。三层对象不同，id 空间不通用，必须带 tier。"""
    name = TIER_TABLE.get(tier)
    if name is None:
        return None
    for row in tables.read_table(name):
        if row["id"] == ref_id:
            return row
    return None


# ------------------------------------------------------------------ 批量

def verify_batch(items: list[dict], default_seat: str = "",
                 default_actor: str = "", default_specialty: str = "") -> list[dict]:
    """批量核验。逐条独立成败，单条失败不影响其余。

    为什么不做成原子事务：核验是逐条查证的结果，agent 一批提交 20 条时，
    因为第 3 条引文没找到就整批回滚，等于逼它重跑前 19 条的检索。
    失败项会在返回里带原因，agent 只需补那几条。
    """
    out = []
    for i, it in enumerate(items, 1):
        ref = str(it.get("ref_id") or it.get("edge_id") or "").strip()
        try:
            msg = verify(
                str(it.get("tier") or "company").strip(), ref,
                str(it.get("decision") or "").strip(),
                str(it.get("excerpt") or it.get("evidence_excerpt") or "").strip(),
                str(it.get("reviewer") or "").strip(),
                str(it.get("seat") or default_seat or "").strip(),
                bool(it.get("revise") or False),
                str(it.get("raw") or it.get("raw_id") or "").strip(),
                str(it.get("actor") or default_actor or "").strip(),
                str(it.get("specialty") or default_specialty or "").strip(),
            )
            out.append({"index": i, "ref_id": ref, "ok": True, "message": msg})
        except (ContentError, SystemExit) as e:
            out.append({"index": i, "ref_id": ref, "ok": False, "error": str(e)})
    return out
