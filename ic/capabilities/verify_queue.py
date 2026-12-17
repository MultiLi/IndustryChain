"""生成核验任务队列：能力依赖 + 能力持有 + 公司关系 -> store.sqlite#verify_queue。

这是人机协作的入口。核验预算按**稳定性**分配，是本项目最贵的一笔开销，
因此排序口径必须经得起推敲。公式与全部权重**只写在领域包** framework.json：

    priority = 分层 queue_weight + 不可替代性 × subst_weight + 可核验性权重
               + min(下游可达, reach_cap)

- 分层权重按稳定性分配（AI 算力链默认：能力依赖 > 能力持有 > 公司关系）；
- 能力依赖/公司关系用边的 `subst_level`；能力持有用 `role_weight` 折算，
  **不虚构 subst_level**（该列留空）；
- 可核验性按 `verifiability_weight` 加分，未登记用空串键（默认 0）；
- 下游可达由 `reach_cap` 封顶，只做同分 tiebreak，不能让链长冒充关键性；
- 哪些边类型是非流关系、哪些 relation 算硬依赖，同样由领域包 buckets 决定。

代码不保留任何权重常量镜像——过去 framework.json 只是说明书、要和代码常量对账，
改配置换领域会直接不一致。现在配置即执行口径。

人工填写的字段（证据摘录、复核人、结论）必须跨次运行保留，重跑不得覆盖人的工作。
已核验且未过复验周期的记录自动移出队列；verify_by 过期的重新入队（reason=expired）。
"""
from __future__ import annotations

from datetime import date

from .. import graphops, tables

HUMAN_FIELDS = ("evidence_excerpt", "reviewer", "decision", "decided_at")
HEADER = tables.WORK_TABLES["verify_queue"].header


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


def _priority(tier: str, row: dict, reach: int, P: dict, tier_weights: dict[str, int]) -> int:
    # 能力持有用 role_weight 折算；其余层用边自身的 subst_level × subst_weight。
    criticality = (P["role_weight"].get(row.get("role", ""), 0) if tier == "holder"
                   else int(row["subst_level"]) * P["subst_weight"])
    return (tier_weights[tier]
            + criticality
            + P["verifiability_weight"].get(row.get("verifiability", ""), 0)
            + min(reach, P["reach_cap"]))


def _holder_row(h: dict, caps: dict[str, dict], reason: str, reach: int, prior: dict,
                P: dict, tier_weights: dict[str, int]) -> list:
    """能力持有行：src=公司、dst=能力，与能力依赖/公司关系的「上游→下游」方向一致。

    只写 id 不写名字：名称由前端按 id 解析，这里写死一份必然与 nodes/capabilities 漂移。
    """
    cap = caps.get(h["capability_id"], {})
    role = h.get("role", "")
    return [
        "holder", h["id"], reason, _priority("holder", h, reach, P, tier_weights),
        h["node_id"], h["capability_id"],
        f"持有「{cap.get('name_zh') or cap.get('name') or h['capability_id']}」"
        f"（{role}）",
        "",  # subst_level 对持有关系无意义，留空而非虚构
        h["evidence"], h.get("verifiability", ""), h.get("source_expect", ""),
        h.get("verify_by", ""),
        *[prior.get(f, "") for f in HUMAN_FIELDS],
    ]


def run(ctx) -> dict:
    F = tables.framework()
    B = F["buckets"]
    P = F["priority"]
    tier_weights = {t["id"]: t["queue_weight"] for t in F["tiers"]}
    non_flow = set(B["non_flow_types"])
    hard_relations = set(B["hard_relations"])

    edges = ctx.table("edges")
    cap_edges = ctx.table("capability_edges")
    holders = ctx.table("capability_holders")
    caps = {c["id"]: c for c in ctx.table("capabilities")}
    existing: dict[tuple[str, str], dict] = {}
    for r in tables.read_table("verify_queue"):
        ref = r.get("ref_id") or r.get("edge_id") or ""
        if ref:
            existing[(r.get("tier") or "company", ref)] = r

    # 公司关系图：排除领域包声明的非流类型（适配/资本等不是供给关系）。
    g2 = graphops.build_graph([e for e in edges if e["type"] not in non_flow])
    # 能力依赖图：只有领域包声明的硬依赖参与传导；软关系不构成硬约束。
    g0 = graphops.build_graph([e for e in cap_edges if e["relation"] in hard_relations])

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
                _priority("capability", e, len(graphops.downstream(g0, e["src"])), P, tier_weights),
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
                 _holder_row(h, caps, r, reach, p, P, tier_weights))

    for e in edges:
        reason = _pending(e)
        if reason:
            emit("company", e["id"], lambda p, e=e, r=reason: [
                "company", e["id"], r,
                _priority("company", e, len(graphops.downstream(g2, e["src"])), P, tier_weights),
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
