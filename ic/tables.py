"""表结构声明与结构校验。

设计要点：
- 列顺序必须与声明完全一致。列错位是本项目已经踩过的坑（多一个逗号导致
  status 与 source_expect 互换），必须硬失败，不允许静默容忍。
- 结构校验（本模块）与语义校验（capabilities/graph_validate.py）分离：
  本模块只管"表长什么样"，语义规则随业务演进，不塞进 schema。

知识体系分四层，表的归属如下（稳定性决定核验投入，见 README）：
    能力依赖         capabilities / capability_edges
    能力持有         capability_holders
    公司关系         nodes / edges / shadow_edges / buffers
    状态观测         status_log / state_vars
    推导与自检       predictions / assumptions / reviews / amendments / evidence_links
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import config, domain, store


@dataclass(frozen=True)
class Col:
    name: str
    kind: str = "str"          # str | int
    required: bool = False
    enum: str | None = None    # enums.json 的 key
    ref: str | None = None     # "table.column"，配合 multi 支持 "; " 分隔的多值
    multi: bool = False        # 该列是 "; " 分隔的多值引用
    # 跨表引用：该列可以指向多张表之一（"hbm" 是能力、"SV001" 是状态变量、
    # "H033" 是持有关系）。单表 ref 表达不了这种"引用宇宙"，
    # 于是 basis_refs / depends_on_refs 长期完全不校验——写进去的 id 是不是存在，
    # 只有等到有人真去追溯时才发现是空的。校验必须与口径同宽，否则等于没校验。
    ref_any: tuple[str, ...] | None = None


@dataclass(frozen=True)
class Table:
    name: str
    key: str | None
    cols: tuple[Col, ...]
    db: str = "store"          # store -> data/store.sqlite | marts -> marts/marts.sqlite

    @property
    def header(self) -> list[str]:
        return [c.name for c in self.cols]

    @property
    def path(self) -> str:
        """人读定位：<相对数据根的数据库文件>#<表名>。"""
        rel = "marts/marts.sqlite" if self.db == "marts" else "data/store.sqlite"
        return f"{rel}#{self.name}"


# 推导层可以引用哪些表的 id。素质上这些 id 空间互不重叠（能力 hbm / 边 CE25 /
# 公司 sk-hynix / 状态变量 SV001 / 持有关系 H033 / 自身 A001），所以一个
# "任选其一"的并集就够了；分表声明会逼人先知道该引哪张表，而那正是判断的一部分。
REF_UNIVERSE = (
    "capabilities", "capability_edges", "capability_holders",
    "nodes", "edges", "shadow_edges", "state_vars", "assumptions",
)

TABLES: dict[str, Table] = {
    # ---------- 公司关系 ----------
    "nodes": Table(
        "nodes", "id",
        (
            Col("id", required=True),
            Col("name", required=True),
            Col("name_zh"),
            Col("layer", required=True, enum="layer"),
            Col("segments"),
            Col("region", required=True),
            Col("listed", required=True, enum="listed"),
            Col("ticker"),
            Col("role"),
            Col("last_verified"),
            Col("note"),
        ),
    ),
    "edges": Table(
        "edges", "id",
        (
            Col("id", required=True),
            Col("src", required=True, ref="nodes.id"),
            Col("dst", required=True, ref="nodes.id"),
            Col("type", required=True, enum="edge_type"),
            Col("item", required=True),
            Col("subst_level", "int", required=True),
            Col("alt_suppliers", ref="nodes.id", multi=True),
            Col("evidence", required=True, enum="evidence"),
            Col("strength"),
            Col("strength_basis"),
            Col("status", required=True, enum="status"),
            Col("source_expect"),
            Col("last_verified"),
            Col("note"),
            Col("verifiability", enum="verifiability"),
            Col("verify_by"),
        ),
    ),
    "shadow_edges": Table(
        "shadow_edges", "id",
        (
            Col("id", required=True),
            Col("src", required=True, ref="nodes.id"),
            Col("dst", required=True, ref="nodes.id"),
            Col("type", required=True, enum="edge_type"),
            Col("item", required=True),
            Col("evidence", required=True, enum="evidence"),
            Col("claim_source"),
            Col("claim_date"),
            Col("status", required=True, enum="shadow_status"),
            Col("promoted_to", ref="edges.id"),
            Col("note"),
        ),
    ),
    # 缓冲参数：物理依赖存在 ≠ 商业影响兑现。缺了这张表，断供推演会系统性高估冲击。
    "buffers": Table(
        "buffers", "id",
        (
            Col("id", required=True),
            Col("edge_id", required=True, ref="edges.id"),
            Col("inventory_months", "int"),
            Col("contract_cover_months", "int"),
            Col("dual_source_ratio"),
            Col("evidence", required=True, enum="evidence"),
            Col("source_expect"),
            Col("last_verified"),
            Col("note"),
        ),
    ),
    # ---------- 能力依赖 ----------
    "capabilities": Table(
        "capabilities", "id",
        (
            Col("id", required=True),
            Col("name", required=True),
            Col("name_zh"),
            Col("kind", required=True, enum="capability_kind"),
            Col("layer", required=True, enum="layer"),
            Col("spec"),
            Col("source_expect"),
            Col("last_verified"),
            Col("verify_by"),
            Col("note"),
        ),
    ),
    "capability_edges": Table(
        "capability_edges", "id",
        (
            Col("id", required=True),
            Col("src", required=True, ref="capabilities.id"),
            Col("dst", required=True, ref="capabilities.id"),
            Col("relation", required=True, enum="relation"),
            Col("item", required=True),
            Col("subst_level", "int", required=True),
            Col("alt_capabilities", ref="capabilities.id", multi=True),
            Col("evidence", required=True, enum="evidence"),
            Col("lead_time_months", "int"),
            Col("verifiability", enum="verifiability"),
            Col("source_expect"),
            Col("last_verified"),
            Col("verify_by"),
            Col("note"),
        ),
    ),
    # ---------- 能力持有 ----------
    "capability_holders": Table(
        "capability_holders", "id",
        (
            Col("id", required=True),
            Col("capability_id", required=True, ref="capabilities.id"),
            Col("node_id", required=True, ref="nodes.id"),
            Col("role", required=True, enum="holder_role"),
            Col("share"),
            Col("share_basis"),
            Col("evidence", required=True, enum="evidence"),
            Col("verifiability", enum="verifiability"),
            Col("source_expect"),
            Col("last_verified"),
            Col("verify_by"),
            Col("note"),
        ),
    ),
    # ---------- 状态观测：增量信息的唯一入口 ----------
    "status_log": Table(
        "status_log", None,
        (
            Col("date", required=True),
            Col("edge_id", required=True, ref="edges.id"),
            Col("status", required=True, enum="status"),
            Col("trigger"),
            Col("source_url"),
            Col("note"),
        ),
    ),
    "state_vars": Table(
        "state_vars", "id",
        (
            Col("id", required=True),
            Col("date", required=True),
            Col("target_type", required=True, enum="target_type"),
            Col("target_id", required=True),
            Col("var", required=True, enum="state_var"),
            Col("value", required=True),
            Col("unit"),
            # 口径标签：这个数在数什么（投片 / 位元 / 收入 / 价格…）。
            # 没有它，"47 万片/月"与"300 万片/年"这类互斥值只能靠 unit 里的
            # 括号和 note 区分——机器读不出它们是不是同一套口径，
            # 引用它们的预测也就无法判定。口径必须结构化，不能写在备注里。
            Col("basis", enum="state_basis"),
            Col("evidence", required=True, enum="evidence"),
            Col("source_url"),
            Col("note"),
        ),
    ),
    # ---------- 推导与自检 ----------
    "predictions": Table(
        "predictions", "id",
        (
            Col("id", required=True),
            Col("created", required=True),
            Col("tier_basis", required=True, enum="tier_basis"),
            Col("basis_refs", required=True, multi=True, ref_any=REF_UNIVERSE),
            Col("trigger"),
            Col("claim", required=True),
            Col("mechanism", required=True),
            Col("horizon_date", required=True),
            Col("falsifier", required=True),
            Col("confidence", required=True, enum="confidence"),
            Col("status", required=True, enum="prediction_status"),
            Col("resolved_at"),
            Col("outcome"),
            Col("postmortem"),
        ),
    ),
    "assumptions": Table(
        "assumptions", "id",
        (
            Col("id", required=True),
            Col("statement", required=True),
            Col("tier", required=True, enum="tier_basis"),
            Col("depends_on_refs", multi=True, ref_any=REF_UNIVERSE),
            Col("breaks_if", required=True),
            Col("watch_signals"),
            Col("status", required=True, enum="assumption_status"),
            Col("last_reviewed"),
            Col("note"),
        ),
    ),
    # 复核记录：append-only，永不覆盖原结论。
    # 核验结论（verify_queue.decision）是"这条证据成立吗"的判断，复核是
    # "这个判断本身做得对不对"的第二意见——两者是不同的问题，不能写进同一格。
    # 早期没有这张表，reviewer 不同意只能再跑一次 verify，直接覆盖原复核人的
    # decision / reviewer / evidence_excerpt：与已修的 note 覆盖 bug 同一类。
    "reviews": Table(
        "reviews", "id",
        (
            Col("id", required=True),
            Col("reviewed_at", required=True),
            Col("tier", required=True, enum="review_tier"),
            Col("ref_id", required=True),
            Col("scope", required=True, enum="review_scope"),
            Col("verdict", required=True, enum="review_verdict"),
            Col("reviewer", required=True),
            Col("reviewer_domain", enum="layer"),
            Col("reason", required=True),
            Col("note"),
        ),
    ),
    # 修改记录：`amend` 的审计面。
    #
    # 为什么必须落库而不是只写 note：append-only 的表（predictions / state_vars）
    # 此前没有任何纠正路径，写错一个 basis_refs 就只能从备份整表恢复。
    # 而"改得动"与"改得可追溯"是同一个问题的两面——只开放改、不留旧值，
    # 半年后没人能回答"这条预测的依据为什么变了"。旧值必须留在库里，
    # 因为策展数据在代码仓之外，没有 git 可查。
    "amendments": Table(
        "amendments", "id",
        (
            Col("id", required=True),
            Col("amended_at", required=True),
            Col("table", required=True),
            Col("row_id", required=True),
            Col("column", required=True),
            Col("old_value"),
            # 允许为空：amend 也能把一列改回空（清除错误登记）。
            # 强制非空会逼人给"清除"编一个占位值，那比空更假。
            Col("new_value"),
            Col("amended_by", required=True),
            Col("reason", required=True),
        ),
    ),
    # 证据链：哪一条 raw 原件的哪段原文，支撑了哪条判断的哪次 promote。
    #
    # 为什么不能只把 raw id 写进 note：note 是给人看的自由文本，机器做不了
    # "这条 raw 支撑了哪些结论 / 哪些 promote 没有原件"的反查；而原件与
    # 判断之间的绑定关系和 reviews 一样是事实记录，追加后不应被后续改写。
    # 每次成功 promote（含 --revise）追加一行；写入口是 content.promote，
    # 不走通用 append。表无主键：它是事件日志，不是可定位修改的实体表。
    "evidence_links": Table(
        "evidence_links", None,
        (
            Col("verified_at", required=True),
            Col("raw_id", required=True),
            Col("tier", required=True, enum="review_tier"),
            Col("ref_id", required=True),
            Col("reviewer", required=True),
            Col("seat", required=True),
            Col("excerpt", required=True),
        ),
    ),
    # 运行期 actor 动作审计：每次成功写回都追加 actor_id 与所用专家 profile 版本。
    # MCP 的 actor_id 来自已认证 principal；CLI/网页是显式自报标识（防误用与追溯，
    # 不是身份认证）。与 actor 指派文件 work/actors.json 一起回答「谁以哪类专家身份
    # 在哪个领域/专长写了什么」；历史结论因此可解释，不覆盖任何判断字段。
    "actor_actions": Table(
        "actor_actions", None,
        (
            Col("recorded_at", required=True),
            Col("action", required=True),
            Col("actor_id", required=True),
            Col("expert_type", required=True),
            Col("domain", required=True),
            Col("specialty"),
            Col("profile_version", "int", required=True),
            Col("expert_registry_version", "int", required=True),
            Col("tier"),
            Col("ref_id"),
        ),
    ),
    # ---------- 财务 ----------
    "fin_quarterly": Table(
        "fin_quarterly", None,
        (
            Col("node_id", required=True, ref="nodes.id"),
            Col("period", required=True),
            Col("revenue_usd_m"),
            Col("rev_yoy"),
            Col("gross_margin"),
            Col("op_margin"),
            Col("rd_ratio"),
            Col("capex_usd_m"),
            Col("backlog_usd_m"),
            Col("dio_days"),
            Col("cr5"),
            Col("ocf_to_ni"),
            Col("source"),
            Col("source_date"),
        ),
    ),
}

# ---------- 工作台队列表（与 curated 同库；原 work/*.csv） ----------
WORK_TABLES: dict[str, Table] = {
    "verify_queue": Table(
        "verify_queue", None,
        (
            Col("tier", required=True),
            Col("ref_id", required=True),
            Col("reason", required=True),
            Col("priority"),
            Col("src"),
            Col("dst"),
            Col("item"),
            Col("subst_level"),
            Col("evidence"),
            Col("verifiability"),
            Col("source_expect"),
            Col("verify_by"),
            Col("evidence_excerpt"),
            Col("reviewer"),
            Col("decision"),
            Col("decided_at"),
        ),
    ),
    "capability_candidates": Table(
        "capability_candidates", "cand_id",
        (
            Col("cand_id", required=True),
            Col("proposed_cap_id"),
            Col("item"),
            Col("kind_hint"),
            Col("layer_hint"),
            Col("max_subst"),
            Col("n_edges"),
            Col("suppliers"),
            Col("consumers"),
            Col("edge_ids"),
            Col("evidence"),
            Col("decision"),
            Col("capability_id"),
            Col("merge_into"),
            Col("spec"),
            Col("note"),
        ),
    ),
}

# ---------- 派生分析表（marts/marts.sqlite；原 marts/*.csv） ----------
MART_TABLES: dict[str, Table] = {
    "edge_buckets": Table(
        "edge_buckets", None,
        (
            Col("tier"), Col("edge_id"), Col("src"), Col("dst"),
            Col("item"), Col("evidence"), Col("bucket"), Col("reason"),
        ),
        db="marts",
    ),
    "bridges": Table(
        "bridges", None,
        (
            Col("src"), Col("dst"), Col("items"),
            Col("max_subst_level"), Col("is_bridge"),
        ),
        db="marts",
    ),
    "single_point": Table(
        "single_point", None,
        (
            Col("tier"), Col("group_id"), Col("src"), Col("item"),
            Col("subst_level"), Col("n_consumers"), Col("consumers"),
            Col("edge_ids"), Col("alt"), Col("verdict"),
        ),
        db="marts",
    ),
}

# 结构化信息全表索引。TABLES 仍只放知识层表（framework / validate 用）。
ALL_TABLES: dict[str, Table] = {**TABLES, **WORK_TABLES, **MART_TABLES}
STORE_TABLES: dict[str, Table] = {**TABLES, **WORK_TABLES}


# 空表是否合法。核心策展表为空几乎必然是文件截断或写坏，必须硬失败；
# 其余表当前设计允许为空（尚未开始策展），但表必须存在——缺失同样硬失败。
MUST_NOT_BE_EMPTY = ("nodes", "edges")


def enums() -> dict:
    """领域包词表。schema 不再藏在代码仓的固定目录：由 IC_DOMAIN 选择。"""
    return domain.enums()


def framework() -> dict:
    """领域包框架：分层、规则与权重。前端展示与后端计算必须读同一份。"""
    return domain.framework()


def buckets() -> dict:
    """证据分桶与关系语义分桶。内核按它判断谁参与传导/单点/承重。"""
    return domain.framework()["buckets"]


def priority() -> dict:
    """核验队列权重。排序口径只此一份，不再有代码常量镜像。"""
    return domain.framework()["priority"]


# 内核依赖的六个知识层 id。领域包可以改它们的名称、说明与权重，
# 但不能删除或改名——它们对应固定的表结构与推理原语。
KERNEL_TIER_IDS = ("capability", "holder", "company", "state", "self", "fin")


def _nonneg_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _pos_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v > 0


def _is_str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x for x in v)


def validate_framework() -> tuple[list[str], list[str]]:
    """校验领域包自洽：pack.toml / framework.json / enums.json 与 TABLES 必须一致。

    这是**执行配置**的校验，不再拿代码里的权重常量对账——权重只写在领域包里。
    全部硬失败：元信息错位不会报错，只会让人对着假框架做判断。
    """
    errors: list[str] = []
    warns: list[str] = []
    try:
        domain.pack()
        E = enums()
        F = framework()
    except domain.PackError as e:
        return [f"[pack] {e}"], warns

    # 1) tiers：内核层齐全、表归属唯一、每层有合法的 queue_weight
    tiers = F.get("tiers")
    if not isinstance(tiers, list) or not tiers:
        errors.append("[framework] tiers 必须是非空数组")
        tiers = []
    claimed: dict[str, str] = {}
    tier_ids: list[str] = []
    for t in tiers:
        if not isinstance(t, dict) or not isinstance(t.get("id"), str) or not t["id"].strip():
            errors.append(f"[framework] tier 缺少合法 id: {t!r}")
            continue
        tid = t["id"]
        tier_ids.append(tid)
        if not isinstance(t.get("queue_weight"), int) or isinstance(t.get("queue_weight"), bool):
            errors.append(f"[framework] tier {tid} 缺少整数 queue_weight")
        if not _is_str_list(t.get("tables")) or not t.get("tables"):
            errors.append(f"[framework] tier {tid} 未声明任何表")
        for name in t.get("tables", []):
            if name not in TABLES:
                errors.append(f"[framework] tier {tid} 归属了未定义的表: {name}")
            elif name in claimed:
                errors.append(f"[framework] 表 {name} 被 {claimed[name]} 与 {tid} 重复归属")
            else:
                claimed[name] = tid
    if len(set(tier_ids)) != len(tier_ids):
        errors.append(f"[framework] tiers id 重复: {tier_ids}")
    missing_kernel = [t for t in KERNEL_TIER_IDS if t not in tier_ids]
    if missing_kernel:
        errors.append(f"[framework] 缺少内核必需的知识层 id {missing_kernel}")
    for name in TABLES:
        if name not in claimed:
            errors.append(f"[framework] 表 {name} 未归属任何 tier——前端会漏掉这张表")

    # 2) enum_labels 必须覆盖 enums.json 每个枚举的全部取值，派生口径除外。
    labels = F.get("enum_labels", {})
    derived = set(F.get("derived_enums", []))
    unknown_derived = sorted(derived - set(E))
    if unknown_derived:
        errors.append(f"[framework] derived_enums 声明了 enums.json 中不存在的枚举 {unknown_derived}")
    numeric_cols = {c.name for t in TABLES.values() for c in t.cols if c.kind == "int"}
    for key in sorted(derived & set(E)):
        vals = {str(v) for v in E[key]}
        is_subset = any(k != key and vals < {str(v) for v in E[k]} for k in E)
        if not (is_subset or key in numeric_cols):
            errors.append(
                f"[framework] 枚举 '{key}' 声明为派生口径，但它既不是任何枚举的子集，"
                f"也不是数值列——派生必须可验证，请补 enum_labels 而非声明 derived"
            )
    for key, values in E.items():
        if key in derived:
            if key in labels:
                errors.append(f"[framework] 枚举 '{key}' 已声明为派生口径，不应再有 enum_labels")
            continue
        if key not in labels:
            errors.append(f"[framework] enum_labels 缺少枚举 '{key}'（若确无标签，请加入 derived_enums）")
            continue
        vals = [str(v) for v in values]
        missing = [v for v in vals if v not in labels[key]]
        extra = [v for v in labels[key] if v not in vals]
        if missing:
            errors.append(f"[framework] enum_labels['{key}'] 缺少取值 {missing}")
        if extra:
            errors.append(f"[framework] enum_labels['{key}'] 出现 enums.json 中不存在的取值 {extra}")

    # 3) subst_meaning 覆盖 subst_level 全部取值，且不夹带未知等级
    sm = F.get("subst_meaning", {})
    subst_vals = [str(v) for v in E.get("subst_level", [])]
    missing_subst = [v for v in subst_vals if v not in sm]
    if missing_subst:
        errors.append(f"[framework] subst_meaning 缺少 {missing_subst}")
    for k in sm:
        if k not in subst_vals:
            errors.append(f"[framework] subst_meaning 含未知等级 '{k}'")
        elif not isinstance(sm[k], str) or not sm[k].strip():
            errors.append(f"[framework] subst_meaning['{k}'] 不能为空")

    # 4) 核验优先级：权重是执行配置，必须完整、非负且引用真实枚举
    p = F.get("priority")
    if not isinstance(p, dict):
        errors.append("[framework] priority 必须是对象")
        p = {}
    if not isinstance(p.get("formula"), str) or not p.get("formula", "").strip():
        errors.append("[framework] priority.formula 不能为空")
    if not _pos_int(p.get("reach_cap")):
        errors.append(f"[framework] priority.reach_cap 必须是正整数，实际 {p.get('reach_cap')!r}")
    if not _pos_int(p.get("subst_weight")):
        errors.append(f"[framework] priority.subst_weight 必须是正整数，实际 {p.get('subst_weight')!r}")
    vw = p.get("verifiability_weight")
    if not isinstance(vw, dict):
        errors.append("[framework] priority.verifiability_weight 必须是对象")
        vw = {}
    verif_vals = [str(v) for v in E.get("verifiability", [])]
    for v in vw:
        if v != "" and v not in verif_vals:
            errors.append(f"[framework] priority.verifiability_weight 含未知取值 '{v}'")
    for v in verif_vals:
        if v not in vw:
            errors.append(f"[framework] priority.verifiability_weight 缺少取值 '{v}'")
    for v, w in vw.items():
        if not _nonneg_int(w):
            errors.append(f"[framework] priority.verifiability_weight['{v}'] 必须是非负整数，实际 {w!r}")
    role_vals = [str(v) for v in E.get("holder_role", [])]
    rw = p.get("role_weight")
    if not isinstance(rw, dict):
        errors.append("[framework] priority.role_weight 必须是对象")
        rw = {}
    for k in rw:
        if k not in role_vals:
            errors.append(f"[framework] priority.role_weight 含未知 holder_role '{k}'")
    for k in role_vals:
        if k not in rw:
            errors.append(f"[framework] priority.role_weight 缺少 holder_role '{k}'")
    for k, w in rw.items():
        if not _nonneg_int(w):
            errors.append(f"[framework] priority.role_weight['{k}'] 必须是非负整数，实际 {w!r}")

    # 5) buckets：分桶必须是枚举的合法子集；证据与关系分类必须互斥且穷尽
    b = F.get("buckets")
    if not isinstance(b, dict):
        errors.append("[framework] buckets 必须是对象")
        b = {}
    evidence_all = {str(v) for v in E.get("evidence", [])}
    core = b.get("core_evidence")
    shadow = b.get("shadow_evidence")
    if not _is_str_list(core) or not core:
        errors.append("[framework] buckets.core_evidence 必须是非空字符串数组")
        core = []
    if not _is_str_list(shadow) or not shadow:
        errors.append("[framework] buckets.shadow_evidence 必须是非空字符串数组")
        shadow = []
    if len(set(core)) != len(core) or len(set(shadow)) != len(shadow):
        errors.append("[framework] core_evidence/shadow_evidence 不允许重复取值")
    if set(core) & set(shadow):
        errors.append(f"[framework] core_evidence 与 shadow_evidence 重叠: {sorted(set(core) & set(shadow))}")
    if set(core) | set(shadow) != evidence_all:
        errors.append(
            f"[framework] core/shadow 证据分桶必须恰好覆盖 evidence 枚举 {sorted(evidence_all)}，"
            f"实际 core={core} shadow={shadow}"
        )
    edge_vals = [str(v) for v in E.get("edge_type", [])]
    nft = b.get("non_flow_types")
    if not _is_str_list(nft):
        errors.append("[framework] buckets.non_flow_types 必须是字符串数组")
        nft = []
    for v in nft:
        if v not in edge_vals:
            errors.append(f"[framework] buckets.non_flow_types 含未知 edge_type '{v}'")
    if len(set(nft)) != len(nft):
        errors.append("[framework] buckets.non_flow_types 不允许重复取值")
    rel_vals = {str(v) for v in E.get("relation", [])}
    hard = b.get("hard_relations")
    soft = b.get("soft_relations")
    if not _is_str_list(hard) or not hard:
        errors.append("[framework] buckets.hard_relations 必须是非空字符串数组")
        hard = []
    if not _is_str_list(soft):
        errors.append("[framework] buckets.soft_relations 必须是字符串数组")
        soft = []
    if len(set(hard)) != len(hard) or len(set(soft)) != len(soft):
        errors.append("[framework] hard_relations/soft_relations 不允许重复取值")
    if set(hard) & set(soft):
        errors.append(f"[framework] hard_relations 与 soft_relations 重叠: {sorted(set(hard) & set(soft))}")
    if set(hard) | set(soft) != rel_vals:
        errors.append(
            f"[framework] hard/soft 关系分类必须恰好覆盖 relation 枚举 {sorted(rel_vals)}，"
            f"实际 hard={hard} soft={soft}"
        )
    role_set = set(role_vals)
    sole = b.get("sole_roles")
    if not _is_str_list(sole):
        errors.append("[framework] buckets.sole_roles 必须是字符串数组")
        sole = []
    for v in sole:
        if v not in role_set:
            errors.append(f"[framework] buckets.sole_roles 含未知 holder_role '{v}'")
    if len(set(sole)) != len(sole):
        errors.append("[framework] buckets.sole_roles 不允许重复取值")
    threshold = b.get("single_point_threshold")
    subst_nums = [int(v) for v in E.get("subst_level", []) if str(v).lstrip("-").isdigit()]
    if not isinstance(threshold, int) or isinstance(threshold, bool) or threshold not in subst_nums:
        errors.append(
            f"[framework] buckets.single_point_threshold 必须是 subst_level 的合法取值，实际 {threshold!r}"
        )

    # 6) hints：只影响候选起草的提示，但错值同样会静默污染建议
    hints = F.get("hints", {})
    if not isinstance(hints, dict):
        errors.append("[framework] hints 必须是对象")
        hints = {}
    l2k = hints.get("layer_to_kind", {})
    if not isinstance(l2k, dict):
        errors.append("[framework] hints.layer_to_kind 必须是对象")
        l2k = {}
    layer_vals = {str(v) for v in E.get("layer", [])}
    kind_vals = {str(v) for v in E.get("capability_kind", [])}
    for k, v in l2k.items():
        if k not in layer_vals:
            errors.append(f"[framework] hints.layer_to_kind 含未知 layer '{k}'")
        if v not in kind_vals:
            errors.append(f"[framework] hints.layer_to_kind 含未知 capability_kind '{v}'")

    # 7) field_notes 必须指向真实的表或列
    known_keys = set(TABLES) | {f"{t.name}.{c.name}" for t in TABLES.values() for c in t.cols}
    for key in F.get("field_notes", {}):
        if key not in known_keys:
            errors.append(f"[framework] field_notes 的键 '{key}' 不是已声明的表或列")

    # 8) 说明性字段形状：前端与工作台直接消费，类型错会运行时炸
    if not isinstance(F.get("rules"), list) or not F.get("rules"):
        errors.append("[framework] rules 必须是非空数组")
    if not isinstance(F.get("pipeline"), list) or not F.get("pipeline"):
        errors.append("[framework] pipeline 必须是非空数组")
    if not isinstance(F.get("principle"), str) or not F.get("principle", "").strip():
        errors.append("[framework] principle 不能为空")
    if not isinstance(F.get("field_notes", {}), dict):
        errors.append("[framework] field_notes 必须是对象")
    return errors, warns


def _split_multi(v: str) -> list[str]:
    return [x.strip() for x in v.split(";") if x.strip()]


def table_path(name: str) -> Path:
    """表所在 SQLite 文件路径。锚定 config 环境常量，不拼仓内路径。"""
    t = ALL_TABLES[name]
    return config.MARTS_DB if t.db == "marts" else config.STORE_DB


def _create_table_sql(t: Table) -> str:
    defs = []
    for c in t.cols:
        typ = "INTEGER" if c.kind == "int" else "TEXT"
        defs.append(f'"{c.name}" {typ} NOT NULL DEFAULT \'\'')
    if t.key:
        defs.append(f'PRIMARY KEY ("{t.key}")')
    return f'CREATE TABLE IF NOT EXISTS "{t.name}" ({", ".join(defs)})'


def init_schema(con, db: str = "store") -> None:
    """在给定连接上建出全部声明表（幂等）。只建结构，不碰数据。"""
    group = MART_TABLES if db == "marts" else STORE_TABLES
    for t in group.values():
        con.execute(_create_table_sql(t))


def _has_table(con, table: str) -> bool:
    return con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def table_exists(name: str) -> bool:
    """该表在所属 SQLite 库中存在（库或表缺失都返回 False）。"""
    path = table_path(name)
    if not path.is_file():
        return False
    con = store.open_db(path)
    try:
        return _has_table(con, ALL_TABLES[name].name)
    finally:
        con.close()


def _check_schema(con, t: Table) -> None:
    info = [r[1] for r in con.execute(f'PRAGMA table_info("{t.name}")')]
    if info != t.header:
        raise SystemExit(
            f"[{t.name}] 表结构与声明不一致\n  声明: {t.header}\n  实际: {info}\n"
            f"  差异: 缺 {sorted(set(t.header) - set(info))} / 多 {sorted(set(info) - set(t.header))}"
        )


def _clean(v) -> str:
    return "" if v is None else str(v).strip()


def _replace_rows(con, t: Table, rows: list[dict]) -> None:
    con.execute(f'DELETE FROM "{t.name}"')
    if not rows:
        return
    cols = t.header
    col_sql = ", ".join(f'"{c}"' for c in cols)
    ph = ", ".join("?" for _ in cols)
    payload = []
    for r in rows:
        payload.append([
            "" if r.get(c) is None else str(r.get(c, ""))
            for c in cols
        ])
    con.executemany(f'INSERT INTO "{t.name}" ({col_sql}) VALUES ({ph})', payload)


def read_table(name: str) -> list[dict]:
    """严格读取：表结构必须与声明一致，不一致直接抛错；缺库/缺表返回空表。"""
    t = ALL_TABLES[name]
    path = table_path(name)
    if not path.is_file():
        return []
    con = store.open_db(path)
    try:
        if not _has_table(con, t.name):
            return []
        _check_schema(con, t)
        return [
            {c.name: _clean(row[c.name]) for c in t.cols}
            for row in con.execute(f'SELECT * FROM "{t.name}" ORDER BY rowid')
        ]
    finally:
        con.close()


def write_table(name: str, rows: list[dict]) -> None:
    """整表原子替换（SQLite 事务）。缺表时按声明建表。"""
    write_tables({name: rows})


def write_tables(changes: dict[str, list[dict]]) -> None:
    """一次事务替换多张表（同库）。跨表写回要么全成要么全不成。"""
    by_path: dict[Path, list[tuple[Table, list[dict]]]] = {}
    for name, rows in changes.items():
        t = ALL_TABLES[name]
        by_path.setdefault(table_path(name), []).append((t, rows))
    for path, items in by_path.items():
        con = store.open_db(path, write=True)
        try:
            with con:
                for t, rows in items:
                    if not _has_table(con, t.name):
                        con.execute(_create_table_sql(t))
                    _check_schema(con, t)
                    _replace_rows(con, t, rows)
        finally:
            con.close()


def load_all() -> dict[str, list[dict]]:
    return {n: read_table(n) for n in TABLES}


def validate(data: dict[str, list[dict]]) -> tuple[list[str], list[str]]:
    """结构校验。返回 (errors, warnings)。"""
    E = enums()
    errors: list[str] = []
    warns: list[str] = []

    # 框架元信息先校验：它是前端展示的口径来源，错了不会报错，只会让人对着假框架做判断
    f_err, f_warn = validate_framework()
    errors.extend(f_err)
    warns.extend(f_warn)

    # 空表守卫：区分"文件缺失"与"文件存在但无数据行"。前者一律硬失败，
    # 后者只对核心策展表硬失败——空表曾被当合法状态放行，实际是文件截断。
    for name, t in TABLES.items():
        if not table_exists(name):
            errors.append(f"[{name}] 表不存在：{t.path}")
        elif not data[name]:
            if name in MUST_NOT_BE_EMPTY:
                errors.append(f"[{name}] 表为空——策展数据缺失或文件被截断，拒绝继续")
            else:
                warns.append(f"[{name}] 表为空（尚无策展数据）")

    keysets = {n: {r[t.key] for r in rows} for n, (t, rows) in
               ((n, (TABLES[n], data[n])) for n in TABLES) if t.key}

    for name, t in TABLES.items():
        rows = data[name]
        for i, r in enumerate(rows, start=2):
            tag = f"[{name}:{i}]"
            if t.key:
                if not r[t.key]:
                    errors.append(f"{tag} 主键 {t.key} 为空")
                elif [x[t.key] for x in rows].count(r[t.key]) > 1:
                    errors.append(f"{tag} 主键 {t.key} 重复: {r[t.key]}")
            for c in t.cols:
                v = r[c.name]
                if c.required and not v:
                    errors.append(f"{tag} 必填列 {c.name} 为空")
                    continue
                if not v:
                    continue
                if c.kind == "int":
                    try:
                        int(v)
                    except ValueError:
                        errors.append(f"{tag} {c.name} 应为整数，实际 '{v}'")
                if c.enum and v not in E[c.enum]:
                    errors.append(f"{tag} {c.name}='{v}' 不在枚举 {c.enum}: {E[c.enum]}")
                if c.ref:
                    rt, _rc = c.ref.split(".")
                    valid = keysets.get(rt, set())
                    for item in (_split_multi(v) if c.multi else [v]):
                        if item not in valid:
                            errors.append(f"{tag} {c.name} 引用不存在的 {c.ref}: '{item}'")
                if c.ref_any:
                    # 引用宇宙：命中其中任意一张表的 id 即可。
                    valid = set().union(*(keysets.get(rt, set()) for rt in c.ref_any))
                    for item in (_split_multi(v) if c.multi else [v]):
                        if item not in valid:
                            errors.append(
                                f"{tag} {c.name} 引用了不存在的 id: '{item}'"
                                f"（可引用 {'/'.join(c.ref_any)} 之一）"
                            )

    # status 一致性：edges.status 应等于该边最新一条日志
    latest: dict[str, str] = {}
    for r in sorted(data["status_log"], key=lambda x: x["date"]):
        latest[r["edge_id"]] = r["status"]
    for e in data["edges"]:
        exp = latest.get(e["id"])
        if exp and exp != e["status"]:
            warns.append(f"[edges:{e['id']}] status='{e['status']}' 与最新日志 '{exp}' 不一致")

    return errors, warns
