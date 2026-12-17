"""生成核验任务队列：能力依赖 + 能力持有 + 公司关系 -> store.sqlite#verify_queue。

这是人机协作的入口。核验预算按**稳定性**分配，是本项目最贵的一笔开销，
因此排序口径必须经得起推敲：

    priority = 分层权重 + 不可替代性 × 100 + 可核验性 + min(下游可达, 20)

- 分层权重：能力依赖 +1000，能力持有 +500，公司关系 +0。
  能力依赖一次核验管多年（技术依赖以 5–10 年计），公司关系按季度变化且最容易被公开信息覆盖。
  能力持有介于两者之间：持有关系按季度到年变化，但**它决定「某能力断供后谁能补位」**，
  错一条传导就错一片，因此排在能力依赖之后、公司关系之前。
  预算按稳定性分配，而不是按"看起来重要"分配。
- 不可替代性：能力依赖/公司关系用边的 `subst_level`；能力持有不是供给依赖，
  改用 `role` 折算——`sole` 错一条，该能力的单点判定就整个翻转。
  **不虚构 subst_level**：能力持有行的该列留空，由 role 单独计分。
- 可核验性：disclosed +60 / semi +30 / opaque +0 / 未登记 +0。
  蔡司 SMT 是私有公司、无公开披露，把它排在 ASML→台积电 之前是浪费核验预算。
  未登记不加分也不减分——不因"还没判断"而惩罚，但也不假装它可核验。
- 下游可达**封顶 20**，只做同分 tiebreak。
  旧公式（不可替代性×10 + 下游可达）让链长当关键性：可达规模无上限，链越长分越高，
  于是蔡司 SMT 压过 ASML→台积电。封顶后它无法翻转排序。

人工填写的字段（证据摘录、复核人、结论）必须跨次运行保留，重跑不得覆盖人的工作。
已核验且未过复验周期的记录自动移出队列；verify_by 过期的重新入队（reason=expired）。
"""
from __future__ import annotations

from datetime import date

from .. import config, graphops, tables

HUMAN_FIELDS = ("evidence_excerpt", "reviewer", "decision", "decided_at")
HEADER = tables.WORK_TABLES["verify_queue"].header

TIER_WEIGHT = {"capability": 1000, "holder": 500, "company": 0}
VERIFIABILITY_WEIGHT = {"disclosed": 60, "semi": 30, "opaque": 0, "": 0}
REACH_CAP = 20

# 能力持有关系没有 subst_level（它不是供给依赖），用 role 折算不可替代性。
# sole = 唯一持有者：这条错了，该能力的单点判定整个翻转，与 subst=5 同级。
# 刻意不写进 subst_level 列——那个字段的语义是"替代需多久"，role 回答的是"有几个持有者"。
ROLE_WEIGHT = {"sole": 500, "primary": 300, "secondary": 100, "qualified": 100, "developing": 100}


def _iso(v: str) -> date | None:
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def _is_expired(row: dict) -> bool:
    d = _iso(row.get("verify_by", ""))
    return d is not None and d < date.today()


def _pending(row: dict) -> str:
    """返回入队原因，空串表示无需核验。"""
    if not row["last_verified"]:
        return "unverified"
    if _is_expired(row):
        return "expired"
    return ""


def _priority(tier: str, row: dict, reach: int) -> int:
    # 能力持有用 role 折算；能力依赖/公司关系用边自身的 subst_level。
    criticality = (ROLE_WEIGHT.get(row.get("role", ""), 0) if tier == "holder"
                   else int(row["subst_level"]) * 100)
    return (TIER_WEIGHT[tier]
            + criticality
            + VERIFIABILITY_WEIGHT.get(row.get("verifiability", ""), 0)
            + min(reach, REACH_CAP))


def _holder_row(h: dict, caps: dict[str, dict], reason: str, reach: int, prior: dict) -> list:
    """能力持有行：src=公司、dst=能力，与能力依赖/公司关系的「上游→下游」方向一致。

    只写 id 不写名字：名称由前端按 id 解析，这里写死一份必然与 nodes/capabilities 漂移。
    """
    cap = caps.get(h["capability_id"], {})
    role = h.get("role", "")
    return [
        "holder", h["id"], reason, _priority("holder", h, reach),
        h["node_id"], h["capability_id"],
        f"持有「{cap.get('name_zh') or cap.get('name') or h['capability_id']}」"
        f"（{role}）",
        "",  # subst_level 对持有关系无意义，留空而非虚构
        h["evidence"], h.get("verifiability", ""), h.get("source_expect", ""),
        h.get("verify_by", ""),
        *[prior.get(f, "") for f in HUMAN_FIELDS],
    ]


def run(ctx) -> dict:
    edges = ctx.table("edges")
    cap_edges = ctx.table("capability_edges")
    holders = ctx.table("capability_holders")
    caps = {c["id"]: c for c in ctx.table("capabilities")}
    existing: dict[tuple[str, str], dict] = {}
    for r in tables.read_table("verify_queue"):
        ref = r.get("ref_id") or r.get("edge_id") or ""
        if ref:
            existing[(r.get("tier") or "company", ref)] = r

    # 公司关系图：排除 compat（适配不是供给关系，见 config.NON_FLOW_TYPES）
    g2 = graphops.build_graph([e for e in edges if e["type"] not in config.NON_FLOW_TYPES])
    # 能力依赖图：只有 requires 构成硬依赖。enables 缺失不构成硬约束，substitutes 是替代关系，
    # 两者都不该参与传导——与公司关系排除 compat 同一道理。
    g0 = graphops.build_graph([e for e in cap_edges if e["relation"] == "requires"])

    rows, new, kept = [], 0, 0

    def emit(tier: str, ref: str, build) -> None:
        nonlocal new, kept
        prior = existing.get((tier, ref), {})
        if prior:
            kept += 1
        else:
            new += 1
        rows.append(build(prior))

    for e in cap_edges:
        reason = _pending(e)
        if reason:
            emit("capability", e["id"], lambda p, e=e, r=reason: [
                "capability", e["id"], r,
                _priority("capability", e, len(graphops.downstream(g0, e["src"]))),
                e["src"], e["dst"], e["item"], e["subst_level"], e["evidence"],
                e.get("verifiability", ""), e["source_expect"], e.get("verify_by", ""),
                *[p.get(f, "") for f in HUMAN_FIELDS],
            ])

    for h in holders:
        reason = _pending(h)
        if reason:
            # 可达取「该能力在能力依赖图里的下游」：持有关系错了，影响面就是这个能力的下游。
            reach = len(graphops.downstream(g0, h["capability_id"]))
            emit("holder", h["id"], lambda p, h=h, r=reason, reach=reach:
                 _holder_row(h, caps, r, reach, p))

    for e in edges:
        reason = _pending(e)
        if reason:
            emit("company", e["id"], lambda p, e=e, r=reason: [
                "company", e["id"], r,
                _priority("company", e, len(graphops.downstream(g2, e["src"]))),
                e["src"], e["dst"], e["item"], e["subst_level"], e["evidence"],
                e.get("verifiability", ""), e["source_expect"], e.get("verify_by", ""),
                *[p.get(f, "") for f in HUMAN_FIELDS],
            ])

    rows.sort(key=lambda r: (-int(r[3]), r[0], r[1]))
    tables.write_table(
        "verify_queue",
        [dict(zip(HEADER, r, strict=True)) for r in rows],
    )

    closed = len(existing) - kept
    expired = sum(1 for r in rows if r[2] == "expired")
    by_tier = {t: sum(1 for r in rows if r[0] == t)
               for t in ("capability", "holder", "company")}
    # 队列保留 hold/reject 的已结论行（人工字段不能丢）；真正待核只算 decision 为空的行。
    pending = sum(1 for r in rows if not (r[14] or "").strip())
    pending_by_tier = {t: sum(1 for r in rows
                              if r[0] == t and not (r[14] or "").strip())
                       for t in ("capability", "holder", "company")}
    ctx.note(f"队列 {len(rows)} 条（待核 {pending}：能力依赖 {pending_by_tier['capability']}／"
             f"能力持有 {pending_by_tier['holder']}／公司关系 {pending_by_tier['company']}；"
             f"保留已结论 {len(rows) - pending}；其中复验到期 {expired}）；"
             f"新增 {new}，保留人工字段 {kept}，本轮关闭 {closed}")
    return {"in_queue": len(rows), "pending": pending, **by_tier,
            "pending_by_tier": pending_by_tier,
            "expired": expired, "new": new, "kept": kept, "closed": closed}
