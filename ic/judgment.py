"""判断与复核的统一投影。

核验结论分散在三类位置：verify_queue 的 decision、结构表的 last_verified、
reviews 的复核记录。status / goals / reviewable / validate / web.export
必须从这一份投影读取，否则「已结论 / 已复核 / 欠账」会各算各的。

复核口径（docs/COLLAB.md）：
- 承重目标 = core ∪ 单点候选 ∪ role=sole；
- 承重目标要覆盖至少 2 个不同 scope，且其中至少 1 个是 structural；
- 非承重目标单尺度即可（这里只用于待办展示，不计欠账）；
- 只有靶向已有判断目标的记录才进入投影。weight-bearing 但尚未显式核验的
  派生候选（单点/sole）也算已有判断，可被复核。
"""
from __future__ import annotations

from . import graphops, tables

EVIDENCE_TIERS = (
    ("capability", "capability_edges"),
    ("holder", "capability_holders"),
    ("company", "edges"),
)
MISSING_DECISIONS = ("hold", "reject", "promote", "undecided")


def _blank_target(tier: str, ref: str) -> dict:
    return {"tier": tier, "ref_id": ref, "src": "", "dst": "", "item": "",
            "concluded": False, "decision": "", "verifier": "", "decided_at": "",
            "evidence_excerpt": ""}


def weight_bearing_map(data: dict[str, list[dict]] | None = None) -> dict[tuple[str, str], list[str]]:
    """承重目标 -> 原因列表。全部由当前数据现算，不维护人工名单。"""
    if data is None:
        data = {n: tables.read_table(n) for n in tables.TABLES}
    B = tables.buckets()
    core_evidence = set(B["core_evidence"])
    non_flow = set(B["non_flow_types"])
    hard_relations = set(B["hard_relations"])
    sole_roles = set(B["sole_roles"])
    sp_threshold = B["single_point_threshold"]
    reasons: dict[tuple[str, str], set[str]] = {}

    def add(tier: str, ref: str, why: str) -> None:
        reasons.setdefault((tier, ref), set()).add(why)

    for e in data["edges"]:
        if e.get("last_verified") and e.get("evidence") in core_evidence:
            add("company", e["id"], "core")
    for e in data["capability_edges"]:
        if e.get("last_verified") and e.get("evidence") in core_evidence:
            add("capability", e["id"], "core")

    flow = [e for e in data["edges"] if e["type"] not in non_flow]
    for g in graphops.single_point_groups(flow, threshold=sp_threshold):
        if not g["alt_suppliers"]:
            for eid in g["edge_ids"]:
                add("company", eid, "single_point")

    requires = [e for e in data["capability_edges"] if e["relation"] in hard_relations]
    for g in graphops.single_point_groups(
            requires, threshold=sp_threshold, alt_field="alt_capabilities"):
        if not g["alt_suppliers"]:
            for eid in g["edge_ids"]:
                add("capability", eid, "single_point")

    for h in data["capability_holders"]:
        if h.get("role") in sole_roles:
            add("holder", h["id"], "sole")

    return {k: sorted(v) for k, v in reasons.items()}


def _scope_gaps(scopes: list[str], weight_bearing: bool) -> list[str]:
    scopes = sorted(set(scopes))
    if weight_bearing:
        if len(scopes) >= 2 and "structural" in scopes:
            return []
        missing: list[str] = []
        if "structural" not in scopes:
            missing.append("structural")
        if len(scopes) + len(missing) < 2:
            missing.append("evidence_or_technical")
        return missing
    return [] if scopes else ["any_scope"]


def evidence_coverage(data: dict[str, list[dict]] | None = None) -> dict:
    """原文证据链覆盖（按知识层现算，不看队列 reason / 复核欠账）。

    口径：
    - 覆盖 = 当前知识表里的记录在 ``evidence_links`` 至少绑定一条 raw 证据链；
    - 缺链 = 还没有证据链的记录，按队列结论拆成 hold / reject / promote / undecided
      （已 promote 却无链是明确异常，单列在 promote 桶）；
    - ``verify_queue.reason`` 只是生成队列时的入队原因，随写入保留历史行而变旧，
      不能当成实时欠账清单；
    - ``review debt`` 只衡量承重目标的 scope 覆盖，同样不等于原文核对覆盖。

    覆盖按当前表全量行算，不只看 core/provisional 或承重点。
    """
    if data is None:
        data = {
            "capability_edges": tables.read_table("capability_edges"),
            "capability_holders": tables.read_table("capability_holders"),
            "edges": tables.read_table("edges"),
            "evidence_links": tables.read_table("evidence_links"),
            "verify_queue": tables.read_table("verify_queue"),
        }
    linked = {
        (str(link.get("tier") or "").strip(), str(link.get("ref_id") or "").strip())
        for link in data.get("evidence_links", [])
        if str(link.get("tier") or "").strip()
        and str(link.get("ref_id") or "").strip()
        and str(link.get("raw_id") or "").strip()
    }
    decisions = {
        (str(q.get("tier") or "").strip(), str(q.get("ref_id") or "").strip()):
            str(q.get("decision") or "").strip()
        for q in data.get("_queue", data.get("verify_queue", []))
    }
    by_tier: dict[str, dict] = {}
    for tier, table in EVIDENCE_TIERS:
        rows = data.get(table, [])
        covered = 0
        missing_by_decision = dict.fromkeys(MISSING_DECISIONS, 0)
        for row in rows:
            key = (tier, str(row.get("id") or "").strip())
            if key in linked:
                covered += 1
                continue
            decision = decisions.get(key, "")
            bucket = decision if decision in ("hold", "reject", "promote") else "undecided"
            missing_by_decision[bucket] += 1
        total = len(rows)
        by_tier[tier] = {
            "total": total,
            "covered": covered,
            "missing": total - covered,
            "missing_by_decision": missing_by_decision,
        }
    total = sum(v["total"] for v in by_tier.values())
    covered = sum(v["covered"] for v in by_tier.values())
    missing_by_decision = {
        bucket: sum(v["missing_by_decision"][bucket] for v in by_tier.values())
        for bucket in MISSING_DECISIONS
    }
    return {
        "by_tier": by_tier,
        "total": {
            "total": total,
            "covered": covered,
            "missing": total - covered,
            "missing_by_decision": missing_by_decision,
        },
    }


def projection(data: dict[str, list[dict]] | None = None) -> dict:
    """返回统一判断/复核状态。

    targets[].reviews 只含 scope/verdict/reviewed_at/reviewer/reviewer_domain；
    不把 reason/note 放进来——盲态待办自行裁掉 reviews。
    """
    if data is None:
        data = {n: tables.read_table(n) for n in tables.TABLES}
        data["_queue"] = tables.read_table("verify_queue")
    weight = weight_bearing_map(data)
    targets: dict[tuple[str, str], dict] = {}

    def get(tier: str, ref: str) -> dict:
        key = (tier, ref)
        if key not in targets:
            targets[key] = _blank_target(tier, ref)
        return targets[key]

    # 1) 队列里已有 decision 的（含 promote / reject / hold）
    for q in data.get("_queue", []):
        if not (q.get("decision") or "").strip():
            continue
        tier = q.get("tier", "")
        ref = q.get("ref_id", "")
        if not tier or not ref:
            continue
        t = get(tier, ref)
        t.update(concluded=True, decision=q["decision"],
                 verifier=q.get("reviewer", ""), decided_at=q.get("decided_at", ""),
                 evidence_excerpt=q.get("evidence_excerpt", ""))
        for k in ("src", "dst", "item"):
            if q.get(k):
                t[k] = q[k]

    # 2) 结构表里已写 last_verified 的（可能已移出队列）
    for tier, name in (("capability", "capability_edges"), ("holder", "capability_holders"),
                       ("company", "edges")):
        caps = {c["id"]: c for c in data.get("capabilities", [])}
        for r in data[name]:
            if not (r.get("last_verified") or "").strip():
                continue
            t = get(tier, r["id"])
            t["concluded"] = True
            t["decision"] = "promote"
            t["decided_at"] = t["decided_at"] or r.get("last_verified", "")
            if tier == "holder":
                cap = caps.get(r.get("capability_id", ""), {})
                t["src"] = r.get("node_id", "")
                t["dst"] = r.get("capability_id", "")
                t["item"] = t["item"] or (
                    f"持有「{cap.get('name_zh') or cap.get('name') or r.get('capability_id', '')}」"
                    f"（{r.get('role', '')}）")
            else:
                for k in ("src", "dst", "item"):
                    if r.get(k):
                        t[k] = r[k]

    # 3) 承重但尚无显式结论的派生候选：补上对象描述，盲态任务才知道在审什么
    caps = {c["id"]: c for c in data.get("capabilities", [])}
    by_tier = {
        "capability": {e["id"]: e for e in data.get("capability_edges", [])},
        "holder": {h["id"]: h for h in data.get("capability_holders", [])},
        "company": {e["id"]: e for e in data.get("edges", [])},
    }
    for tier, ref in weight:
        t = get(tier, ref)
        if t["item"] or t["src"] or t["dst"]:
            continue
        r = by_tier.get(tier, {}).get(ref)
        if not r:
            continue
        if tier == "holder":
            cap = caps.get(r.get("capability_id", ""), {})
            t.update(src=r.get("node_id", ""), dst=r.get("capability_id", ""),
                     item=f"持有「{cap.get('name_zh') or cap.get('name') or r.get('capability_id', '')}」"
                          f"（{r.get('role', '')}）")
        else:
            for k in ("src", "dst", "item"):
                if r.get(k):
                    t[k] = r[k]

    reviews_by: dict[tuple[str, str], list[dict]] = {}
    for r in data["reviews"]:
        key = (r.get("tier", ""), r.get("ref_id", ""))
        if key not in targets:
            continue
        reviews_by.setdefault(key, []).append({
            "scope": r.get("scope", ""),
            "verdict": r.get("verdict", ""),
            "reviewed_at": r.get("reviewed_at", ""),
            "reviewer": r.get("reviewer", ""),
            "reviewer_domain": r.get("reviewer_domain", ""),
        })

    out = []
    for key in sorted(targets):
        t = targets[key]
        revs = reviews_by.get(key, [])
        scopes = sorted({x["scope"] for x in revs if x["scope"]})
        wb = key in weight
        missing = _scope_gaps(scopes, wb)
        covered = not missing
        out.append({
            **t,
            "weight_bearing": wb,
            "weight_reasons": weight.get(key, []),
            "required": "two_scopes_with_structural" if wb else "single_scope",
            "scopes": scopes,
            "covered": covered,
            "missing_scopes": missing,
            "reviews": revs,
        })

    concluded = [t for t in out if t["concluded"]]
    wb_targets = [t for t in out if t["weight_bearing"]]
    debt = [t for t in wb_targets if not t["covered"]]
    by_tier = {}
    for tier in ("capability", "holder", "company"):
        ts = [t for t in wb_targets if t["tier"] == tier]
        by_tier[tier] = {
            "weight_bearing": len(ts),
            "covered": sum(1 for t in ts if t["covered"]),
            "debt": sum(1 for t in ts if not t["covered"]),
            "unconcluded": sum(1 for t in ts if not t["concluded"]),
        }
    return {
        "targets": out,
        "summary": {
            "concluded": len(concluded),
            "weight_bearing": len(wb_targets),
            "covered": len(wb_targets) - len(debt),
            "debt": len(debt),
            "debt_by_tier": by_tier,
            "reviewed_any": sum(1 for t in concluded if t["scopes"]),
            "total_reviews": len(data["reviews"]),
        },
        "evidence": evidence_coverage(data),
    }


def for_reviewable(proj: dict, seat: str, limit: int | None = None,
                   weight_only: bool = False) -> list[dict]:
    """按席位筛待复核任务；输出盲态字段（不含原 verdict/note/摘录、也不含已有复核理由）。

    资格由全局专家 profile 的 review_scopes 与领域职责编译的生效矩阵决定：
    evidence 由技术类/行研等具备该 scope 的席位兼任；technical 由技术类专家
    （technical / llm_compute … 须声明 specialty）承担；structural 由 macro 承担。
    不在这里硬编码专家 id——新增专家类型只改 profile 与领域职责。
    """
    from . import seats

    scope_owners = {
        scope: seats.review_scope_owners(scope)
        for scope in tables.enums().get("review_scope", [])
    }
    qualified = any(seat in owners for owners in scope_owners.values())

    def can_fill(missing: list[str]) -> bool:
        for scope in missing:
            if scope == "evidence_or_technical":
                if any(seat in scope_owners.get(x, ())
                       for x in ("evidence", "technical")):
                    return True
            elif scope == "any_scope":
                if qualified:
                    return True
            elif seat in scope_owners.get(scope, ()):
                return True
        return False

    out = []
    for t in proj["targets"]:
        if weight_only and not t["weight_bearing"]:
            continue
        missing = t["missing_scopes"]
        if not missing:
            continue
        if t["weight_bearing"]:
            # 只为本席位确实具备资格、且落在缺口里的 scope 出任务；
            # 只剩 structural 缺口时技术/行研类席位补不了，反之亦然。
            if not can_fill(missing):
                continue
        else:
            if not qualified:
                continue
        out.append({
            "tier": t["tier"],
            "ref_id": t["ref_id"],
            "item": t["item"],
            "src": t["src"],
            "dst": t["dst"],
            "concluded": t["concluded"],
            "weight_bearing": t["weight_bearing"],
            "weight_reasons": t["weight_reasons"],
            "scopes": t["scopes"],
            "missing_scopes": missing,
            "required": t["required"],
        })
    out.sort(key=lambda x: (not x["weight_bearing"], x["tier"], x["ref_id"]))
    return out[:limit] if limit is not None else out


def is_reviewable_target(tier: str, ref: str) -> bool:
    """已在结论里或属于承重派生候选，才可追加复核。"""
    proj = projection()
    return any(t["tier"] == tier and t["ref_id"] == ref and (t["concluded"] or t["weight_bearing"])
               for t in proj["targets"])
