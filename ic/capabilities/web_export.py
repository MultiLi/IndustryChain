"""导出前端静态数据：派生库 -> <数据根>/web-public/data/*.json。

发布版前端是纯静态的，没有后端，因此所有数据在构建期固化。
导出内容必须带 bucket（core/provisional/shadow），前端不得隐藏核验状态。
meta.json 记录构建时间与输入指纹，用于判断"这个页面基于哪版数据"。
"""
from __future__ import annotations

from datetime import UTC, datetime

from .. import config, content, flowboard, graphops, judgment, seats, store, tables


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
                         "capabilities", "reviews", "evidence_links")
        }
    finally:
        con.close()

    queue_raw = tables.read_table("verify_queue")
    # 队列保留已结论行以保存人工字段（摘录/复核人/decision），但 reason 是生成队列时
    # 的入队原因：写入后不会回写 reason，63 条已 promote 且有 raw 链的行仍带
    # reason=unverified。发布的队列快照把已结论行的 reason 清空，避免被当成实时欠账；
    # 待核仍只认 decision 为空的行（与统一判断投影同口径）。
    queue = []
    for row in queue_raw:
        item = dict(row)
        if (item.get("decision") or "").strip():
            item["reason"] = ""
        queue.append(item)
    # 队列在 work/（策展区），已结论的行只有 make data 才会清掉——核验写回只重建
    # 派生库与页面产物。待核只认 decision 为空的行，与统一判断投影同口径。
    pending = [r for r in queue if not (r.get("decision") or "").strip()]
    raw["_queue"] = queue_raw
    review_view = judgment.projection(raw)
    evidence = review_view["evidence"]
    # 前端主包只需要汇总与证据覆盖；逐条 target 的原 verdict / 核验人 / 摘录
    # 不进入主 JSON，避免盲态复核页面顺手加载原判断。复核任务另走盲态投影
    # `reviewable.json`（与 MCP `studio_reviewable` 同源）。
    judgment_summary = {
        "summary": review_view["summary"],
        "evidence": evidence,
    }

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
    _dump("judgment", judgment_summary)
    _dump("reviewable", {
        "blind": True,
        "by_seat": {
            seat: judgment.for_reviewable(review_view, seat)
            for seat in seats.content_seats()
        },
    })
    # 协作台账：MCP studio_records 能读的工作表，人也应能读到明细（不只状态大盘的聚合）。
    # 全部是当前环境数据根只读快照；分页/搜索由前端完成，不另造口径。
    _dump("ledger", {
        name: tables.read_table(name)
        for name in ("actor_actions", "amendments", "status_log", "buffers", "fin_quarterly")
    })
    # 状态观测按 (target, var, basis) 分组的同口径冲突投影：与 MCP studio_state 同源，
    # 页面据 multi_valued 标出「同口径多值冲突」，不把不同口径合并/平均。
    _dump("state_groups", content.state_groups(rows=state_vars))
    # 协作看板：按 (domain, expert_type, specialty) 的目标切片与质量指标。
    # 复用同一份 desk.goals/workboard 计算，不在前端另造口径；actor 文件缺失时
    # 仍导出空指派与待办缺口（页面可查，不假装有人已上岗）。
    from .. import desk as content_desk

    _dump("board", content_desk.board_payload())
    # 状态大盘：从 raw 原件到核验/复核/发布的信息流转投影（纯读派生快照）。
    # 与上面的判断投影、证据覆盖共用同一份口径；页面只读 flow.json，不在前端重算。
    _dump("flow", flowboard.build())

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
        "evidence_total": evidence["total"]["total"],
        "evidence_covered": evidence["total"]["covered"],
        "evidence_missing": evidence["total"]["missing"],
        "evidence_by_tier": evidence["by_tier"],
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
    if counts["evidence_missing"] > 0:
        ev = counts["evidence_by_tier"]
        ctx.note(
            f"原文证据链缺口 {counts['evidence_missing']} 条"
            f"（能力依赖 {ev['capability']['missing']}／能力持有 {ev['holder']['missing']}／"
            f"公司关系 {ev['company']['missing']}；hold "
            f"{evidence['total']['missing_by_decision']['hold']} · reject "
            f"{evidence['total']['missing_by_decision']['reject']}）。"
            "队列待核与复核欠账是另外两个口径，不等于原文已全部核对。"
        )
    return counts
