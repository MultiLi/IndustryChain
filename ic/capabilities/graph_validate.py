"""结构 + 语义校验，证据分桶。

产出：
    marts/marts.sqlite#edge_buckets   每条边（能力依赖与公司关系）的分桶与理由
    reports/validation.md    人读报告
存在 error 时在写完报告后抛错，阻断下游能力。

校验按知识体系分层组织：能力依赖 / 能力持有 / 公司关系 /
状态观测 / 推导与自检。跨层一致性以警告暴露，不阻断——能力依赖仍在建设中，
用硬失败惩罚"还没建完"是错的。
"""
from __future__ import annotations

import collections
from datetime import date

from .. import judgment, registry, store, tables


def _bucket(e: dict, buckets: dict) -> tuple[str, str]:
    ev = e["evidence"]
    if ev in set(buckets["shadow_evidence"]):
        return "leak", f"证据 {ev} 不应出现在核心边表"
    if e["last_verified"]:
        return "core", f"证据 {ev} 且已核验"
    return "provisional", f"证据 {ev} 但未核验原文"


def _iso(v: str) -> date | None:
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def _check_expiry(tag: str, row: dict, warns: list[str]) -> None:
    """复验周期到期检查。核验没有失效期，久了等于没核验。"""
    vb = row.get("verify_by", "")
    if not vb:
        return
    d = _iso(vb)
    if d is None:
        warns.append(f"{tag} verify_by='{vb}' 不是 ISO 日期（YYYY-MM-DD）")
    elif d < date.today():
        warns.append(f"{tag} 核验已于 {vb} 过期，需重新核验")


def _at_or_above(value: str, threshold: int) -> bool:
    try:
        return int(value) >= int(threshold)
    except (TypeError, ValueError):
        return False


def _check_l2(data: dict, errors: list[str], warns: list[str], buckets: dict) -> None:
    shadow_evidence = set(buckets["shadow_evidence"])
    shadow_label = "/".join(buckets["shadow_evidence"])
    non_flow = set(buckets["non_flow_types"])
    sp_threshold = buckets["single_point_threshold"]
    logged = {r["edge_id"] for r in data["status_log"]}
    for e in data["edges"]:
        tag = f"[edges:{e['id']}]"
        if e["evidence"] in shadow_evidence:
            errors.append(f"{tag} {e['evidence']} 级证据属于影子分桶（{shadow_label}），不得出现在核心边表")
        if e["src"] == e["dst"]:
            errors.append(f"{tag} 自环")
        if e["strength"] and not e["strength_basis"]:
            errors.append(f"{tag} 有 strength 但无 strength_basis，口径不可追溯")
        if e["strength"] and not e["last_verified"]:
            warns.append(f"{tag} 有 strength 但未核验")
        if e["last_verified"] and not e["note"]:
            warns.append(f"{tag} 已核验但 note 无证据原文摘录")
        if e["subst_level"] in ("4", "5") and not e["alt_suppliers"]:
            warns.append(f"{tag} 不可替代性 {e['subst_level']} 但未登记 alt_suppliers")
        if not e["source_expect"]:
            warns.append(f"{tag} 未写 source_expect，核验时无定位依据")
        if not e["verifiability"]:
            warns.append(f"{tag} 未登记 verifiability，核验优先级只能按中性值排序")
        # 规则 1：信息层只改状态观测，不改结构。edges.status 是公司关系结构表上的字段，
        # 状态变化必须走 status_log（append-only，带 trigger 与 source_url）。
        # 直接改这里等于绕过状态观测入口，状态变化没有来源、无法复核、无法回溯。
        if e["status"] != "normal" and e["id"] not in logged:
            errors.append(
                f"{tag} status='{e['status']}' 但 status_log 无此边记录——"
                f"状态变化必须走状态观测（status_log 追加一条，带 trigger 与 source_url），"
                f"不得直接改结构表的 status 列"
            )
        # 非流关系（领域包 buckets.non_flow_types）打高不可替代性会污染单点清单
        if e["type"] in non_flow and _at_or_above(e["subst_level"], sp_threshold):
            errors.append(
                f"{tag} {e['type']} 边不可替代性 {e['subst_level']} 无意义："
                f"该类型不构成供给依赖（non_flow_types），会污染单点判定"
            )
        _check_expiry(tag, e, warns)

    for s in data["shadow_edges"]:
        tag = f"[shadow:{s['id']}]"
        if s["evidence"] not in shadow_evidence:
            errors.append(f"{tag} 影子边证据必须属于 {shadow_label}，实际 {s['evidence']}")
        if s["status"] == "promoted" and not s["promoted_to"]:
            errors.append(f"{tag} status=promoted 但 promoted_to 为空")
        if s["src"] == s["dst"]:
            errors.append(f"{tag} 自环。影子边同样必须是两个不同主体之间的关系；"
                           f"“主体自身的约束/行为”不属于边，应写进该节点的 note")
        if s["status"] == "refuted" and not s["note"]:
            errors.append(f"{tag} status=refuted 必须写明由谁在何时否认，"
                           f"否则无法与“尚未证实”区分")

    seen: dict[str, str] = {}
    for b in data["buffers"]:
        tag = f"[buffers:{b['id']}]"
        if b["edge_id"] in seen:
            warns.append(f"{tag} 与 {seen[b['edge_id']]} 重复登记同一条边的缓冲参数")
        seen[b["edge_id"]] = b["id"]
        if not any(b[k] for k in ("inventory_months", "contract_cover_months", "dual_source_ratio")):
            errors.append(f"{tag} 三个缓冲参数全为空——登记一条空记录等于没登记")
        if b["dual_source_ratio"] and not b["note"]:
            warns.append(f"{tag} dual_source_ratio 无口径说明")


def _check_l0(data: dict, errors: list[str], warns: list[str], buckets: dict) -> None:
    shadow_evidence = set(buckets["shadow_evidence"])
    soft_relations = set(buckets["soft_relations"])
    sole_roles = set(buckets["sole_roles"])
    sp_threshold = buckets["single_point_threshold"]
    holders = collections.defaultdict(list)
    for h in data["capability_holders"]:
        holders[h["capability_id"]].append(h)

    for c in data["capabilities"]:
        tag = f"[capabilities:{c['id']}]"
        if not c["spec"]:
            warns.append(f"{tag} 未写 spec——关键规格是能力依赖存在的意义，缺了就退化成公司别名")
        if c["last_verified"] and not c["note"]:
            warns.append(f"{tag} 已核验但 note 无证据原文摘录")
        if not c["source_expect"]:
            warns.append(f"{tag} 未写 source_expect，核验时无定位依据")
        if c["id"] not in holders:
            warns.append(f"{tag} 无任何 holder——悬空能力，无法映射到公司层")
        _check_expiry(tag, c, warns)

    for e in data["capability_edges"]:
        tag = f"[capability_edges:{e['id']}]"
        if e["evidence"] in shadow_evidence:
            errors.append(f"{tag} {e['evidence']} 级证据属于影子分桶，不得出现在核心边表")
        if e["src"] == e["dst"]:
            errors.append(f"{tag} 自环")
        # 软关系（enables/substitutes 等由领域包声明）缺失不构成硬约束，
        # 标不可替代性会污染单点判定。
        if e["relation"] in soft_relations and _at_or_above(e["subst_level"], sp_threshold):
            errors.append(f"{tag} relation={e['relation']} 不可替代性 {e['subst_level']} 无意义："
                           f"该关系不是硬依赖，会污染单点判定")
        for alt in tables._split_multi(e["alt_capabilities"]):
            if alt in (e["src"], e["dst"]):
                errors.append(f"{tag} alt_capabilities 引用了本边端点 '{alt}'")
        if not e["lead_time_months"]:
            warns.append(f"{tag} 未登记 lead_time_months——缺时间常数则只能推方向，推不出时间窗")
        if e["last_verified"] and not e["note"]:
            warns.append(f"{tag} 已核验但 note 无证据原文摘录")
        if not e["source_expect"]:
            warns.append(f"{tag} 未写 source_expect，核验时无定位依据")
        if not e["verifiability"]:
            warns.append(f"{tag} 未登记 verifiability，核验优先级只能按中性值排序")
        _check_expiry(tag, e, warns)

    for h in data["capability_holders"]:
        tag = f"[capability_holders:{h['id']}]"
        if h["evidence"] in shadow_evidence:
            errors.append(f"{tag} {h['evidence']} 级证据属于影子分桶，不得出现在核心边表")
        if h["share"] and not h["share_basis"]:
            errors.append(f"{tag} 有 share 但无 share_basis，口径不可追溯")
        if h["role"] in sole_roles and sum(
                1 for x in holders[h["capability_id"]] if x["role"] in sole_roles) > 1:
            errors.append(f"{tag} 同一能力登记了多个唯一来源角色（{sorted(sole_roles)}）的持有者")
        if h["last_verified"] and not h["note"]:
            warns.append(f"{tag} 已核验但 note 无证据原文摘录")
        _check_expiry(tag, h, warns)


def _check_l3(data: dict, errors: list[str], warns: list[str], buckets: dict) -> None:
    shadow_evidence = set(buckets["shadow_evidence"])
    valid = {
        "capability": {c["id"] for c in data["capabilities"]},
        "node": {n["id"] for n in data["nodes"]},
        "edge": {e["id"] for e in data["edges"]},
    }
    for v in data["state_vars"]:
        tag = f"[state_vars:{v['id']}]"
        if v["target_id"] not in valid[v["target_type"]]:
            errors.append(f"{tag} target_id '{v['target_id']}' 不是有效的 {v['target_type']} id")
        if not _iso(v["date"]):
            errors.append(f"{tag} date='{v['date']}' 不是 ISO 日期（YYYY-MM-DD）")
        if v["evidence"] in shadow_evidence and not v["source_url"]:
            errors.append(f"{tag} 影子分桶证据的观测必须给出 source_url，否则无法复核")
        if not v["unit"]:
            warns.append(f"{tag} 未写 unit，数值口径不明")
        # 口径（在数什么）没登记，这个数就与同目标的其它数字不可比：
        # 「47 万片/月」与「300 万片/年」是互斥值，靠备注区分等于让机器瞎猜。
        if not v["basis"]:
            warns.append(f"{tag} 未登记 basis（这个数在数什么）——"
                         f"与同目标的其它数字不可比，引用它的预测无法判定")


def _check_derivations(data: dict, errors: list[str], warns: list[str]) -> None:
    # 引用完整性（basis_refs / depends_on_refs）在 tables.validate 里按 ref_any 校验。
    # 这里**不再**另写一份：两份实现迟早漂移，而漂移后一份报错、一份放行，
    # 人会照着不报错的那份继续写。
    for p in data["predictions"]:
        tag = f"[predictions:{p['id']}]"
        if not _iso(p["created"]):
            errors.append(f"{tag} created='{p['created']}' 不是 ISO 日期")
        horizon = _iso(p["horizon_date"])
        if horizon is None:
            errors.append(f"{tag} horizon_date='{p['horizon_date']}' 不是 ISO 日期")
        if p["status"] == "open":
            if p["resolved_at"] or p["outcome"]:
                errors.append(f"{tag} status=open 但已填 resolved_at/outcome")
            if horizon and horizon < date.today():
                warns.append(f"{tag} 已过 horizon_date 但仍为 open——必须回填 outcome 并写 postmortem")
        else:
            if not p["resolved_at"]:
                errors.append(f"{tag} status={p['status']} 但未填 resolved_at")
            if not p["outcome"]:
                errors.append(f"{tag} status={p['status']} 但未填 outcome")
            if p["status"] in ("miss", "partial") and not p["postmortem"]:
                warns.append(f"{tag} 未命中却未写 postmortem——错在哪不记录，下次还会错")

    for a in data["assumptions"]:
        tag = f"[assumptions:{a['id']}]"
        if a["status"] != "standing" and not a["last_reviewed"]:
            warns.append(f"{tag} status={a['status']} 但未记录 last_reviewed")
        if not a["watch_signals"]:
            warns.append(f"{tag} 未写 watch_signals——没有观测信号就无法及时发现它被推翻")


def run(ctx) -> dict:
    data = {n: ctx.table(n) for n in tables.TABLES}
    F = tables.framework()
    B = F["buckets"]
    errors, warns = tables.validate(data)
    edges, shadow = data["edges"], data["shadow_edges"]

    _check_l2(data, errors, warns, B)
    _check_l0(data, errors, warns, B)
    _check_l3(data, errors, warns, B)
    _check_derivations(data, errors, warns)
    review_summary = judgment.projection(data)["summary"]
    if review_summary["debt"]:
        warns.append(
            f"[复核欠账] {review_summary['debt']} 个承重目标复核覆盖不足："
            f"需至少 2 个不同 scope 且含 structural（当前 "
            + "／".join(f"{t} {v['debt']}" for t, v in review_summary["debt_by_tier"].items())
            + "，仅警告不拦写）"
        )

    bucket_rows = [("company", e, *_bucket(e, B)) for e in edges]
    bucket_rows += [("capability", e, *_bucket(e, B)) for e in data["capability_edges"]]
    counts = collections.Counter(b for _, _, b, _ in bucket_rows)

    tables.write_table("edge_buckets", [
        {"tier": tier, "edge_id": e["id"], "src": e["src"], "dst": e["dst"],
         "item": e["item"], "evidence": e["evidence"], "bucket": b, "reason": r}
        for tier, e, b, r in bucket_rows
    ])

    connected = {e["src"] for e in edges} | {e["dst"] for e in edges}
    isolated = sorted({n["id"] for n in data["nodes"]} - connected)
    prov = [(tier, e) for tier, e, b, _ in bucket_rows if b == "provisional"]

    out = ["# 数据校验报告\n"]
    out.append("## 规模\n")
    out.append("| 层 | 表 | 行数 |")
    out.append("|---|---|---|")
    for label, names in (
        ("能力依赖", ("capabilities", "capability_edges")),
        ("能力持有", ("capability_holders",)),
        ("公司关系", ("nodes", "edges", "shadow_edges", "buffers")),
        ("状态观测", ("status_log", "state_vars")),
        ("推导与自检", ("predictions", "assumptions")),
        ("财务", ("fin_quarterly",)),
    ):
        for n in names:
            out.append(f"| {label} | {tables.TABLES[n].path} | {len(data[n])} |")
    out.append("")

    out.append("## 分桶\n")
    out.append("| 桶 | 数量 | 含义 |")
    out.append("|---|---|---|")
    core_label = "/".join(B["core_evidence"])
    shadow_label = "/".join(B["shadow_evidence"])
    out.append(f"| core | {counts['core']} | 证据 {core_label} 且已核验原文，可参与定量分析 |")
    out.append(f"| provisional | {counts['provisional']} | 证据 {core_label} 但未核验，仅可用于拓扑推断 |")
    out.append(f"| leak | {counts['leak']} | 证据 {shadow_label} 出现在核心边表（必须为 0） |")
    out.append("")

    out.append("## 分布\n")
    out.append("| 维度 | 分布 |")
    out.append("|---|---|")
    out.append("| 产业环节 | " + "，".join(f"{k} {v}" for k, v in collections.Counter(n["layer"] for n in data["nodes"]).most_common()) + " |")
    out.append("| 公司关系边类型 | " + "，".join(f"{k} {v}" for k, v in collections.Counter(e["type"] for e in edges).most_common()) + " |")
    out.append("| 公司关系证据 | " + "，".join(f"{k} {v}" for k, v in sorted(collections.Counter(e["evidence"] for e in edges).items())) + " |")
    out.append("| 公司关系不可替代性 | " + "，".join(f"{k} {v}" for k, v in sorted(collections.Counter(int(e["subst_level"]) for e in edges).items(), reverse=True)) + " |")
    if data["capabilities"]:
        out.append("| 能力类型 | " + "，".join(f"{k} {v}" for k, v in collections.Counter(c["kind"] for c in data["capabilities"]).most_common()) + " |")
        out.append("| 能力依赖关系 | " + "，".join(f"{k} {v}" for k, v in collections.Counter(e["relation"] for e in data["capability_edges"]).most_common()) + " |")
    if data["state_vars"]:
        # 口径分布是状态观测的可读性前提：不看这一行，读者会以为表里的数可以互相加减。
        out.append("| 状态观测口径 | " + "，".join(
            f"{k or '（未登记）'} {v}" for k, v in
            collections.Counter(v["basis"] for v in data["state_vars"]).most_common()) + " |")
    out.append("")

    out.append("## 缺口\n")
    if not data["capabilities"]:
        out.append("- **能力依赖为空**：所有关系都挂在公司上，没有物理层骨架。"
                   "运行 `capability.seed_candidates` 生成候选清单，人工策展后落库。")
    if not data["buffers"]:
        out.append("- **缓冲参数全空**：库存/长协/双源比例未登记，断供推演会系统性高估冲击。")
    if not data["predictions"]:
        out.append("- **预测台账为空**：结构无法被证伪，「持续优化」缺少方向。")
    if not data["assumptions"]:
        out.append("- **承重假设清单为空**：结构可能变成教条而无人察觉。")
    out.append(f"- 孤立公司节点 {len(isolated)} 个" + ("：" + "、".join(isolated) if isolated else ""))
    out.append(f"- 未核验边 {len(prov)} 条 → 定量结论暂不可用")
    out.append(f"- 无 strength 的边 {sum(1 for e in edges if not e['strength'])} 条 → 传导分析未做规模加权")
    out.append(f"- 不可替代性 ≥4 但未登记 alt_suppliers：{sum(1 for e in edges if e['subst_level'] in ('4','5') and not e['alt_suppliers'])} 条")
    out.append(f"- 未登记 verifiability 的边：公司关系 {sum(1 for e in edges if not e['verifiability'])} 条"
               f"／能力依赖 {sum(1 for e in data['capability_edges'] if not e['verifiability'])} 条")
    out.append(f"- 财务层 {len(data['fin_quarterly'])} 行；状态日志 {len(data['status_log'])} 行；状态变量 {len(data['state_vars'])} 行")
    out.append("")

    if data["capability_edges"]:
        out.append("## 能力依赖\n")
        out.append("| 上游能力 | 关系 | 下游能力 | 依赖内容 | 不可替代性 | 替代周期(月) | 证据 |")
        out.append("|---|---|---|---|---|---|---|")
        for e in data["capability_edges"]:
            out.append(f"| {e['src']} | {e['relation']} | {e['dst']} | {e['item']} | "
                       f"{e['subst_level']} | {e['lead_time_months'] or '—'} | {e['evidence']} |")
        out.append("")

    if data["capability_holders"]:
        out.append("## 能力持有\n")
        out.append("| 能力 | 持有者 | 角色 | 份额 | 口径 |")
        out.append("|---|---|---|---|---|")
        for h in data["capability_holders"]:
            out.append(f"| {h['capability_id']} | {h['node_id']} | {h['role']} | "
                       f"{h['share'] or '—'} | {h['share_basis'] or '—'} |")
        out.append("")

    out.append("## 待核清单（provisional）\n")
    if prov:
        out.append("| 层 | 边 | 依赖内容 | 等级 | 应查出处 |")
        out.append("|---|---|---|---|---|")
        for tier, e in prov:
            out.append(f"| {tier} | {e['src']} → {e['dst']} | {e['item']} | "
                       f"{e['evidence']} | {e['source_expect'] or '（未写）'} |")
    else:
        out.append("无。")
    out.append("")

    out.append("## 错误\n")
    out += [f"- {x}" for x in errors] or ["无。"]
    out.append("\n## 警告\n")
    out += [f"- {x}" for x in warns] or ["无。"]
    out.append("")

    store.write_text(registry.artifact_path("reports.validation"), "\n".join(out))

    stats = {
        "nodes": len(data["nodes"]), "edges": len(edges), "shadow": len(shadow),
        "capabilities": len(data["capabilities"]),
        "capability_edges": len(data["capability_edges"]),
        "holders": len(data["capability_holders"]),
        "predictions": len(data["predictions"]),
        "assumptions": len(data["assumptions"]),
        "core": counts["core"], "provisional": counts["provisional"], "leak": counts["leak"],
        "errors": len(errors), "warnings": len(warns),
        "review_debt": review_summary["debt"],
    }
    if errors:
        raise SystemExit(f"{len(errors)} 个结构/语义错误，详见 reports/validation.md")
    return stats
