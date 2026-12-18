"""导出前端静态数据：派生库 -> <数据根>/web-public/data/*.json。

发布版前端是纯静态的，没有后端，因此所有数据在构建期固化。
导出内容必须带 bucket（core/provisional/shadow），前端不得隐藏核验状态。
meta.json 记录构建时间与输入指纹，用于判断"这个页面基于哪版数据"。
"""
from __future__ import annotations

from datetime import UTC, datetime

from .. import config, graphops, judgment, store, tables


def _dump(name: str, payload) -> None:
    store.write_json(config.WEB_PUBLIC / config.DATA_DIR / f"{name}.json", payload)


def run(ctx) -> dict:
    B = tables.buckets()
    non_flow = set(B["non_flow_types"])
    sp_threshold = B["single_point_threshold"]
    con = store.open_db(config.DB)
    try:
        nodes = [dict(r) for r in con.execute("SELECT * FROM nodes")]
        edges = [dict(r) for r in con.execute("SELECT * FROM edge_current")]
        shadow = [dict(r) for r in con.execute("SELECT * FROM shadow_edges")]
        capabilities = [dict(r) for r in con.execute("SELECT * FROM capabilities")]
        capability_edges = [dict(r) for r in con.execute("SELECT * FROM capability_edge_current")]
        holders = [dict(r) for r in con.execute("SELECT * FROM capability_holders")]
        predictions = [dict(r) for r in con.execute("SELECT * FROM predictions")]
        assumptions = [dict(r) for r in con.execute("SELECT * FROM assumptions")]
        # 状态观测是能力/公司的科技与产业指标口径（产能、良率、交期、价格、capex）。
        # 它只进入派生的页面快照，不是判断资产；页面「科技观测」与能力档案都读它。
        state_vars = [dict(r) for r in con.execute("SELECT * FROM state_vars")]
        reviews = [dict(r) for r in con.execute("SELECT * FROM reviews")]
        raw = {
            name: [dict(r) for r in con.execute(f'SELECT * FROM "{name}"')]
            for name in ("edges", "capability_edges", "capability_holders",
                         "capabilities", "reviews")
        }
    finally:
        con.close()

    queue = tables.read_table("verify_queue")
    # 队列在 work/（策展区），已结论的行只有 make data 才会清掉——核验写回只重建
    # 派生库与页面产物。待核只认 decision 为空的行，与统一判断投影同口径。
    pending = [r for r in queue if not (r.get("decision") or "").strip()]
    raw["_queue"] = queue
    review_view = judgment.projection(raw)

    _dump("nodes", nodes)
    _dump("edges", edges)
    _dump("shadow", shadow)
    _dump("queue", queue)
    _dump("capabilities", capabilities)
    _dump("capability_edges", capability_edges)
    _dump("holders", holders)
    _dump("predictions", predictions)
    _dump("assumptions", assumptions)
    _dump("state_vars", state_vars)
    _dump("reviews", reviews)
    _dump("judgment", review_view)
    # 协作看板：按 (domain, expert_type, specialty) 的目标切片与质量指标。
    # 复用同一份 desk.goals/workboard 计算，不在前端另造口径；actor 文件缺失时
    # 仍导出空指派与待办缺口（页面可查，不假装有人已上岗）。
    from .. import desk as content_desk

    _dump("board", content_desk.board_payload())

    counts = {
        "nodes": len(nodes),
        "edges": len(edges),
        # core / provisional 只数公司关系。
        # 能力依赖单列两项：两层的节点语义不同（公司 vs 能力），
        # 混进同一个分母算出的「核验进度」没有可解释性——读者会以为是同一种东西。
        "core": sum(1 for e in edges if e["bucket"] == "core"),
        "provisional": sum(1 for e in edges if e["bucket"] == "provisional"),
        "capability_core": sum(1 for e in capability_edges if e["bucket"] == "core"),
        "capability_provisional": sum(1 for e in capability_edges if e["bucket"] == "provisional"),
        "shadow": len(shadow),
        "pending_verify": len(pending),
        "pending_verify_capability": sum(1 for r in pending if r.get("tier") == "capability"),
        # 与 graph.topology 同口径：供给边、subst≥4、按「上游+依赖内容」归组后计数。
        # 按边数会让导航上的数字虚高（一个客户一条边），与单点页行数对不上。
        "single_point_candidates": sum(
            1 for g in graphops.single_point_groups(
                [e for e in edges if e["type"] not in non_flow], threshold=sp_threshold
            ) if not g["alt_suppliers"]
        ),
        "capabilities": len(capabilities),
        "capability_edges": len(capability_edges),
        "holders": len(holders),
        "predictions": len(predictions),
        "assumptions": len(assumptions),
        "state_vars": len(state_vars),
        "reviews": len(reviews),
        "review_debt": review_view["summary"]["debt"],
    }
    _dump("meta", {
        "built_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        "db_fingerprint": __import__("hashlib").sha256(config.DB.read_bytes()).hexdigest()[:16],
        "counts": counts,
    })

    if counts["core"] == 0:
        # 只描述公司关系层。能力依赖的核验数在 capability_core 里，
        # 写成「全部关系未核验」是假话——能力依赖可能已经核了一大片。
        ctx.note(
            f"公司关系 core = 0（{counts['provisional']} 条待核验）；"
            f"能力依赖 core = {counts['capability_core']} / "
            f"{counts['capability_edges']}，两层分别统计"
        )
    if counts["capabilities"] == 0:
        ctx.note("能力依赖为空：所有关系仍挂在公司上，没有物理层骨架")
    return counts
