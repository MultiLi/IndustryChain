"""拓扑分析。只读派生库，口径与 graphops 一致。

产出：
    marts/marts.sqlite#bridges        关系对割边判定
    marts/marts.sqlite#single_point   单点候选（subst_level>=4 且未登记替代）
    reports/topology.md     人读报告
"""
from __future__ import annotations

import collections

from .. import config, graphops, registry, store, tables


def run(ctx) -> dict:
    F = tables.framework()
    B = F["buckets"]
    non_flow = set(B["non_flow_types"])
    hard_relations = set(B["hard_relations"])
    soft_relations = set(B["soft_relations"])
    sp_threshold = B["single_point_threshold"]
    subst_meaning = {int(k): v for k, v in F["subst_meaning"].items()}
    edge_type_labels = F.get("enum_labels", {}).get("edge_type", {})

    con = store.open_db(config.DB)
    try:
        all_edges = [dict(r) for r in con.execute("SELECT * FROM edge_current")]
        nodes = [dict(r) for r in con.execute("SELECT * FROM nodes")]
        shadow = [dict(r) for r in con.execute("SELECT * FROM shadow_edges")]
        cap_edges_all = [dict(r) for r in con.execute("SELECT * FROM capability_edge_current")]
        capabilities = [dict(r) for r in con.execute("SELECT * FROM capabilities")]
        holders = [dict(r) for r in con.execute("SELECT * FROM capability_holders")]
    finally:
        con.close()

    name = {n["id"]: (n["name_zh"] or n["name"]) for n in nodes}
    layer = {n["id"]: n["layer"] for n in nodes}
    ids = sorted(name)

    # 领域包声明的非流类型（适配/资本等）不是供给依赖，排除出全部拓扑推断
    # （割边、传导、中心性、单点）。
    edges = [e for e in all_edges if e["type"] not in non_flow]
    non_flow_edges = [e for e in all_edges if e["type"] in non_flow]

    g = graphops.build_graph(edges)
    pairs = sorted({(e["src"], e["dst"]) for e in edges})
    items = collections.defaultdict(list)
    for e in edges:
        items[(e["src"], e["dst"])].append(e)

    # ---------- 能力依赖 ----------
    # 只有领域包声明的硬依赖构成传导边；软关系不构成硬约束。
    cap_edges = [e for e in cap_edges_all if e["relation"] in hard_relations]
    g0 = graphops.build_graph(cap_edges)
    cap_name = {c["id"]: (c["name_zh"] or c["name"]) for c in capabilities}
    cap_ids = sorted(cap_name)
    cap_layer = {c["id"]: c["layer"] for c in capabilities}
    # 能力依赖单点：替代来源登记在 alt_capabilities，不是 alt_suppliers。
    cap_sp_groups = graphops.single_point_groups(
        cap_edges, threshold=sp_threshold, alt_field="alt_capabilities")
    # 能力 → 持有它的公司。断供推演要落到公司层，否则只能推出"某能力受影响"，
    # 而读者关心的是"哪家公司受影响"。
    holders_of = collections.defaultdict(list)
    for h in holders:
        holders_of[h["capability_id"]].append(h["node_id"])

    bridge = [(u, v) for u, v, b in graphops.pair_bridges(g, pairs) if b]
    tables.write_table("bridges", [
        {"src": u, "dst": v,
         "items": "；".join(e["item"] for e in items[(u, v)]),
         "max_subst_level": max(e["subst_level"] for e in items[(u, v)]),
         "is_bridge": 1 if (u, v) in bridge else 0}
        for u, v in pairs
    ])

    # 单点按「上游 + 依赖内容」归组：同一上游卖给 N 个客户是 1 个断点、N 个受害者。
    # 按边计数会让客户多的上游自动排到前面，用客户数量冒充关键性。
    sp_groups = graphops.single_point_groups(edges, threshold=sp_threshold)
    sp_rows = [
        {"tier": "company", "group_id": g["group_id"], "src": g["src"], "item": g["item"],
         "subst_level": g["subst_level"], "n_consumers": len(g["consumers"]),
         "consumers": ";".join(g["consumers"]), "edge_ids": ";".join(g["edge_ids"]),
         "alt": ";".join(g["alt_suppliers"]),
         "verdict": "单点候选" if not g["alt_suppliers"] else "已登记替代"}
        for g in sp_groups
    ] + [
        {"tier": "capability", "group_id": g["group_id"], "src": g["src"], "item": g["item"],
         "subst_level": g["subst_level"], "n_consumers": len(g["consumers"]),
         "consumers": ";".join(g["consumers"]), "edge_ids": ";".join(g["edge_ids"]),
         "alt": ";".join(g["alt_suppliers"]),
         "verdict": "单点候选" if not g["alt_suppliers"] else "已登记替代"}
        for g in cap_sp_groups
    ]
    tables.write_table("single_point", sp_rows)
    cands = [g for g in sp_groups if not g["alt_suppliers"]]
    cap_cands = [g for g in cap_sp_groups if not g["alt_suppliers"]]

    bc = graphops.betweenness(g, ids)
    indeg = collections.Counter()
    for u in g:
        for v in g[u]:
            indeg[v] += 1

    prov = sum(1 for e in edges if e["bucket"] == "provisional")
    non_flow_desc = " / ".join(
        f"{t} {sum(1 for e in non_flow_edges if e['type'] == t)}" for t in sorted(non_flow)
    ) or "无"
    hard_desc = "/".join(sorted(hard_relations))
    soft_desc = "/".join(sorted(soft_relations))
    out = ["# 拓扑分析\n"]
    out.append(f"节点 {len(nodes)}｜参与分析边 {len(edges)}（未核验 {prov}）"
               f"｜非流关系 {non_flow_desc}（不参与推断）"
               f"｜排除影子边 {len(shadow)}\n")
    out.append("> **口径警告**\n"
               "> 1. 本报告仅反映拓扑，未做规模加权（strength 未填充）。\n"
               "> 2. 「强绑定」用 max-min 路径瓶颈，会把链长误当关键性，**不可用于排序**。\n"
               "> 3. 割边数量是建模完整度的函数：替代供应商未建入图时，几乎所有关系都显得不可替代。\n"
               "> 4. 真单点只看「单点候选」一节，且按**能力**归组，不按边计数。\n"
               f"> 5. 领域包声明的非流类型（{'、'.join(sorted(non_flow)) or '无'}）不是供给依赖，"
               "已排除出割边、传导、中心性与单点判定——否则会把「能用/投钱」算成断供。\n")

    out.append(f"## 单点候选（subst_level ≥{sp_threshold}，按 上游+依赖内容 归组）\n")
    out.append(f"合计 {len(cands)} 组、{sum(len(g['edge_ids']) for g in cands)} 条边。"
               f"同一上游卖给多个客户是 1 个断点、N 个受害者，按边计数会放大成 N 个单点。\n"
               f"这是待补清单，不是结论——登记 alt_suppliers 后才可定性。\n")
    out.append("| 上游 | 依赖内容 | 不可替代性 | 受影响下游 | 下游 |")
    out.append("|---|---|---|---|---|")
    for g in cands:
        out.append(f"| {name[g['src']]} | {g['item']} | {g['subst_level']} | "
                   f"{len(g['consumers'])} | {'、'.join(name[c] for c in g['consumers'])} |")
    out.append("")

    registered = [g for g in sp_groups if g["alt_suppliers"]]
    if registered:
        out.append("## 已登记替代（不构成单点）\n")
        out.append("| 上游 | 依赖内容 | 受影响下游 | 替代来源 |")
        out.append("|---|---|---|---|")
        for g in registered:
            out.append(f"| {name[g['src']]} | {g['item']} | {len(g['consumers'])} | "
                       f"{'、'.join(name.get(a, a) for a in g['alt_suppliers'])} |")
        out.append("")

    out.append("## 唯一来源（存在 subst_level=5 出边）\n")
    out.append("| 节点 | 层级 | 唯一来源项 |")
    out.append("|---|---|---|")
    for n in ids:
        five = sorted({e["item"] for e in edges if e["src"] == n and e["subst_level"] == 5})
        if five:
            out.append(f"| {name[n]} | {layer[n]} | {'；'.join(five)} |")
    out.append("")

    out.append(f"## 割边（关系对 {len(pairs)}，其中割边 {len(bridge)}）\n")
    out.append("| 上游 | 下游 | 依赖内容 | 最高不可替代性 |")
    out.append("|---|---|---|---|")
    for u, v in sorted(bridge, key=lambda p: -max(e["subst_level"] for e in items[p])):
        es = items[(u, v)]
        out.append(f"| {name[u]} | {name[v]} | {'；'.join(e['item'] for e in es)} | "
                   f"{max(e['subst_level'] for e in es)} |")
    out.append("")

    out.append("## 断供传导（拓扑可达性，非关键性排序）\n")
    out.append("| 断供节点 | 层级 | 下游可达 | 下游层级分布 |")
    out.append("|---|---|---|---|")
    rows = []
    for n in ids:
        ds = graphops.downstream(g, n)
        if ds:
            rows.append((len(ds), n, ds))
    for nd, n, ds in sorted(rows, key=lambda r: -r[0]):
        dist = collections.Counter(layer[v] for v in ds)
        out.append(f"| {name[n]} | {layer[n]} | {nd} | "
                   + "，".join(f"{k} {v}" for k, v in dist.most_common()) + " |")
    out.append("")

    out.append("## 枢纽（介数中心性 Top 15）\n")
    out.append("| 节点 | 层级 | 介数中心性 | 出度 | 入度 |")
    out.append("|---|---|---|---|---|")
    for n, v in sorted(bc.items(), key=lambda kv: -kv[1])[:15]:
        out.append(f"| {name[n]} | {layer[n]} | {v:.4f} | {len(g.get(n, {}))} | {indeg[n]} |")
    out.append("")

    out.append("## 不可替代性分布\n")
    out.append("| subst_level | 边数 | 含义 |")
    out.append("|---|---|---|")
    cnt = collections.Counter(e["subst_level"] for e in edges)
    for lv in sorted(cnt, reverse=True):
        out.append(f"| {lv} | {cnt[lv]} | {subst_meaning[int(lv)]} |")
    out.append("")

    # ---------- 能力依赖：物理依赖传导 ----------
    # 这是 pipeline 第二步（能力持有/公司关系 → 能力依赖 传播）的落地。
    out.append("## 能力依赖传导（物理依赖，不受公司关系变化影响）\n")
    if not cap_edges:
        out.append("能力依赖为空。\n")
    else:
        cap_prov = sum(1 for e in cap_edges if e["bucket"] == "provisional")
        out.append(f"能力节点 {len(capabilities)}｜硬依赖边 {len(cap_edges)}"
                   f"（{hard_desc}；未核验 {cap_prov}）"
                   f"｜软关系 {soft_desc} 等 {len(cap_edges_all) - len(cap_edges)} 条不参与传导。\n")
        out.append(f"> 口径：只有领域包声明的硬关系（{hard_desc}）参与传导；"
                   f"其余关系（{soft_desc}）缺失不构成硬约束，与公司关系排除非流类型同一道理。\n"
                   "> 时间窗来自 `lead_time_months`（从决策到能力可用的月数），"
                   "缺它只能推方向、推不出时间窗。\n")

        out.append(f"### 能力依赖单点候选（subst_level ≥{sp_threshold}，按 上游能力+依赖内容 归组）\n")
        if cap_cands:
            out.append(f"合计 {len(cap_cands)} 组、"
                       f"{sum(len(g['edge_ids']) for g in cap_cands)} 条边。\n"
                       f"**`alt_capabilities` 目前全空**，因此这一节是待补清单而非结论："
                       f"登记替代能力后才会移出。\n")
            out.append("| 上游能力 | 依赖内容 | 不可替代性 | 受影响下游能力 | 下游持有者 |")
            out.append("|---|---|---|---|---|")
            for g in cap_cands:
                holders_txt = "；".join(
                    "、".join(name.get(h, h) for h in holders_of.get(c, [])) or "（未登记）"
                    for c in g["consumers"]
                )
                out.append(f"| {cap_name[g['src']]} | {g['item']} | {g['subst_level']} | "
                           f"{'、'.join(cap_name[c] for c in g['consumers'])} | {holders_txt} |")
            out.append("")
        else:
            out.append("无。\n")

        out.append("### 能力断供传导（拓扑可达性，非关键性排序）\n")
        out.append("| 断供能力 | 层级 | 下游能力数 | 下游能力 | 受影响公司 |")
        out.append("|---|---|---|---|---|")
        rows0 = []
        for c in cap_ids:
            ds = graphops.downstream(g0, c)
            if ds:
                rows0.append((len(ds), c, ds))
        for nd, c, ds in sorted(rows0, key=lambda r: (-r[0], r[1])):
            firms = sorted({h for v in ds for h in holders_of.get(v, [])})
            out.append(f"| {cap_name[c]} | {cap_layer[c]} | {nd} | "
                       f"{'、'.join(cap_name[v] for v in sorted(ds))} | "
                       f"{'、'.join(name.get(f, f) for f in firms) or '（未登记）'} |")
        out.append("")

        lt = [(e, int(e["lead_time_months"])) for e in cap_edges
              if e.get("lead_time_months")]
        if lt:
            out.append("### 替代时间常数（lead_time_months）\n")
            out.append("预测时间窗的唯一来源。缺它只能推方向。\n")
            out.append("| 依赖 | 替代周期(月) | 不可替代性 |")
            out.append("|---|---|---|")
            for e, m in sorted(lt, key=lambda x: -x[1]):
                out.append(f"| {cap_name[e['src']]} → {cap_name[e['dst']]}：{e['item']} | "
                           f"{m} | {e['subst_level']} |")
            out.append("")

    for typ in sorted(non_flow):
        group = [e for e in non_flow_edges if e["type"] == typ]
        label = edge_type_labels.get(typ, typ)
        out.append(f"## 非流关系（{typ} · {label}，不参与任何拓扑推断）\n")
        if group:
            out.append("该类型由领域包声明为非流关系，**不构成供给依赖**，"
                       "因此不进入割边、传导、中心性与单点判定。\n")
            out.append("| 上游 | 下游 | 内容 | 证据 |")
            out.append("|---|---|---|---|")
            for e in sorted(group, key=lambda x: x["id"]):
                out.append(f"| {name[e['src']]} | {name[e['dst']]} | {e['item']} | {e['evidence']} |")
        else:
            out.append("无。")
        out.append("")

    out.append("## 影子图观察（不参与结论）\n")
    st = collections.Counter(s["status"] for s in shadow)
    out.append("| 状态 | 数量 |")
    out.append("|---|---|")
    for k, v in st.most_common():
        out.append(f"| {k} | {v} |")
    out.append("\n| 影子边 | 声称内容 | 来源 | 声称日期 | 状态 |")
    out.append("|---|---|---|---|---|")
    for s in shadow:
        out.append(f"| {name[s['src']]} → {name[s['dst']]} | {s['item']} | "
                   f"{s['claim_source'] or '（未记）'} | {s['claim_date'] or '（未记）'} | {s['status']} |")
    out.append("")

    store.write_text(registry.artifact_path("reports.topology"), "\n".join(out))
    return {"edges": len(edges), "non_flow": len(non_flow_edges),
            "pairs": len(pairs), "bridges": len(bridge),
            "single_point_candidates": len(cands),
            "single_point_edges": sum(len(g["edge_ids"]) for g in cands),
            "cap_edges": len(cap_edges),
            "cap_single_point_candidates": len(cap_cands),
            "provisional": prov}
