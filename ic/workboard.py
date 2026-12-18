"""按 (domain, expert_type, specialty) 切片的 goals 与质量看板。

数据来源全部现算：
- 切片定义域：全局 ``experts/`` 的专家顺序 × 当前领域包 ``specialties``；
  按专长授权/复核的专家类型（technical、llm_compute …）每个 specialty 一片；
  其余类型（research/macro …）是全域切片（specialty 为空），未按专长声明时不制造假专长。
- 待核/结论/复核欠账：统一判断投影 + 当前领域 ``layer`` 映射的记录专长。
- 实际产出：``actor_actions``（新写回，带 actor + profile_version）与历史
  ``evidence_links``/``reviews``（无 actor 时按 seat/scope 兼容归位）。

不写判断资产、不算新事实；只供 `ic.desk board/goals --group-by slice` 与
前端协作看板导出消费。
"""
from __future__ import annotations

from . import actors, config, domain, experts, judgment, seats, tables


class SpecialtyIndex:
    """当前数据下：能力/持有/公司关系/状态观测等记录所属领域专长（layer 枚举）。"""

    def __init__(self, data: dict[str, list[dict]]):
        self.valid = set(seats.specialties())
        self.caps = {r["id"]: r for r in data.get("capabilities", [])}
        self.nodes = {r["id"]: r for r in data.get("nodes", [])}
        self.edges = {r["id"]: r for r in data.get("edges", [])}
        self.cap_edges = {r["id"]: r for r in data.get("capability_edges", [])}
        self.holders = {r["id"]: r for r in data.get("capability_holders", [])}
        self.state_vars = {r["id"]: r for r in data.get("state_vars", [])}

    def _clean(self, value: str) -> str:
        v = str(value or "").strip()
        return v if v in self.valid else ""

    def cap_specialty(self, cap_id: str) -> str:
        cap = self.caps.get(cap_id)
        return self._clean(cap.get("layer", "")) if cap else ""

    def node_specialty(self, node_id: str) -> str:
        node = self.nodes.get(node_id)
        return self._clean(node.get("layer", "")) if node else ""

    def edge_specialty(self, edge: dict | None) -> str:
        if not edge:
            return ""
        return self.node_specialty(edge.get("dst", "")) or self.node_specialty(edge.get("src", ""))

    def target_specialty(self, tier: str, ref_id: str) -> str:
        if tier in ("capability",):
            e = self.cap_edges.get(ref_id)
            if e:
                return self.cap_specialty(e.get("dst", "")) or self.cap_specialty(e.get("src", ""))
            return self.cap_specialty(ref_id)
        if tier == "holder":
            h = self.holders.get(ref_id)
            return self.cap_specialty(h.get("capability_id", "")) if h else ""
        if tier == "company":
            return self.edge_specialty(self.edges.get(ref_id))
        return ""

    def ref_specialty(self, ref_id: str) -> str:
        if ref_id in self.caps:
            return self.cap_specialty(ref_id)
        if ref_id in self.cap_edges:
            return self.target_specialty("capability", ref_id)
        if ref_id in self.holders:
            return self.target_specialty("holder", ref_id)
        if ref_id in self.nodes:
            return self.node_specialty(ref_id)
        if ref_id in self.edges:
            return self.target_specialty("company", ref_id)
        if ref_id in self.state_vars:
            return self.row_specialty("state_vars", self.state_vars[ref_id])
        return ""

    def row_specialty(self, table: str, row: dict) -> str:
        if table == "capabilities":
            return self.cap_specialty(row.get("id", ""))
        if table == "nodes":
            return self.node_specialty(row.get("id", ""))
        if table == "capability_edges":
            return self.target_specialty("capability", row.get("id", ""))
        if table == "edges":
            return self.edge_specialty(row)
        if table == "shadow_edges":
            return self.node_specialty(row.get("dst", "")) or self.node_specialty(row.get("src", ""))
        if table == "capability_holders":
            return self.cap_specialty(row.get("capability_id", ""))
        if table == "buffers":
            return self.edge_specialty(self.edges.get(row.get("edge_id", "")))
        if table == "status_log":
            return self.edge_specialty(self.edges.get(row.get("edge_id", "")))
        if table == "state_vars":
            tt = row.get("target_type", "")
            tid = row.get("target_id", "")
            if tt == "capability":
                return self.cap_specialty(tid)
            if tt == "node":
                return self.node_specialty(tid)
            if tt == "edge":
                return self.edge_specialty(self.edges.get(tid))
            return ""
        if table in ("predictions", "assumptions"):
            field = "basis_refs" if table == "predictions" else "depends_on_refs"
            for ref in tables._split_multi(row.get(field, "")):
                spec = self.ref_specialty(ref)
                if spec:
                    return spec
            return ""
        if table == "capability_candidates":
            return self._clean(row.get("layer_hint", ""))
        if table == "verify_queue":
            return self.target_specialty(row.get("tier", ""), row.get("ref_id", ""))
        return ""

    # ---- 归属与专长：由职责矩阵现算，不在看板里硬编码专家 id ----

    def owner_type_for_layer(self, layer: str) -> str:
        """某能力层（layer）的能力定义归属哪个专家类型（来自 responsibilities）。"""
        layer = self._clean(layer)
        if not layer:
            return ""
        owners = seats.row_owners("capabilities", {"layer": layer})
        return owners[0] if owners else ""

    def owner_type(self, tier: str, ref_id: str) -> str:
        """该目标在生效矩阵下的归属专家类型。

        capability 层按能力依赖 src（需方能力）的 layer 归属，其次 dst；
        没有可判定 layer 的旧记录回退到该层 verify 的第一位责任席位。
        holder/company 等按 verify 层归属。
        """
        if tier == "capability":
            e = self.cap_edges.get(ref_id)
            if e:
                for layer in (self.cap_specialty(e.get("src", "")),
                              self.cap_specialty(e.get("dst", ""))):
                    owner = self.owner_type_for_layer(layer)
                    if owner:
                        return owner
                return ""
            cap = self.caps.get(ref_id)
            if cap:
                return self.owner_type_for_layer(cap.get("layer", ""))
            return ""
        owners = seats.verify_owners(tier)
        return owners[0] if owners else ""

    def specialty_for(self, tier: str, ref_id: str, expert_type: str) -> str:
        """某专家类型负责该目标时对应的领域专长（特殊专长按归属层判定）。

        对不按专长授权的类型返回空串。capability 层优先取该专家类型确实拥有的
        layer（dst 优先，保持既有 technical 口径），否则回退记录本身 layer。
        """
        if not seats.requires_specialty(expert_type):
            return ""
        if tier == "capability":
            e = self.cap_edges.get(ref_id)
            if e:
                dst = self.cap_specialty(e.get("dst", ""))
                src = self.cap_specialty(e.get("src", ""))
                for layer in (dst, src):
                    if layer and expert_type in seats.row_owners(
                            "capabilities", {"layer": layer}):
                        return layer
                return dst or src
            return self.cap_specialty(ref_id)
        if tier == "holder":
            h = self.holders.get(ref_id)
            return self.cap_specialty(h.get("capability_id", "")) if h else ""
        if tier == "company":
            return self.edge_specialty(self.edges.get(ref_id))
        return self.target_specialty(tier, ref_id)


def _data() -> dict:
    names = (
        "nodes", "edges", "shadow_edges", "capabilities", "capability_edges",
        "capability_holders", "status_log", "state_vars", "predictions", "assumptions",
        "reviews", "capability_candidates", "evidence_links", "actor_actions",
    )
    data: dict = {n: tables.read_table(n) for n in names}
    data["_queue"] = tables.read_table("verify_queue")
    return data


def _index(data: dict | None = None) -> SpecialtyIndex:
    if data is None:
        data = {n: tables.read_table(n) for n in
                ("nodes", "edges", "capabilities", "capability_edges",
                 "capability_holders", "state_vars")}
    return SpecialtyIndex(data)


def record_specialty(tier: str, ref_id: str, data: dict | None = None) -> str:
    """一条目标记录所属领域专长；未知/空返回空串。"""
    return _index(data).target_specialty(tier, ref_id)


def slice_keys() -> list[tuple[str, str, str]]:
    """按专家注册表顺序给出规范切片；按专长授权的类型每个领域 specialty 一片。"""
    reg = experts.load()
    specialty_types = set(seats.specialty_expert_types())
    out: list[tuple[str, str, str]] = []
    assigned_specs: dict[str, set[str]] = {}
    for a in actors.assignments(include_inactive=True):
        if a["expert_type"] not in specialty_types:
            assigned_specs.setdefault(a["expert_type"], set()).update(a["specialties"])
    for et in reg["order"]:
        if et in specialty_types:
            for spec in seats.specialties():
                out.append((config.DOMAIN, et, spec))
        else:
            out.append((config.DOMAIN, et, ""))
            for spec in sorted(assigned_specs.get(et, ())):
                if spec in seats.specialties():
                    out.append((config.DOMAIN, et, spec))
    return out


def _slice_match(a: dict, et: str, spec: str) -> bool:
    if a["expert_type"] != et or not a["active"]:
        return False
    if seats.requires_specialty(et):
        return spec in a["specialties"]
    if spec:
        return spec in a["specialties"]
    return not a["specialties"]


def _stat_for(stats: dict[tuple[str, str], dict], et: str, spec: str,
              domain_id: str = config.DOMAIN) -> dict | None:
    key = (et, spec)
    if key in stats:
        return stats[key]
    if not seats.requires_specialty(et):
        return stats.get((et, ""))
    return None


def dashboard(goals_provider=None) -> dict:
    """构造看板载荷；goals_provider(expert_type, specialty) 可注入租户 goals。"""
    data = _data()
    idx = SpecialtyIndex(data)
    proj = judgment.projection(data)
    assignments = actors.assignments(include_inactive=True)
    active = [a for a in assignments if a["active"]]
    reg = experts.load()
    profiles = reg["profiles"]
    specialty_types = set(seats.specialty_expert_types())

    stats: dict[tuple[str, str], dict] = {}
    for dom, et, spec in slice_keys():
        stats[(et, spec)] = {
            "domain": dom,
            "expert_type": et,
            "specialty": spec,
            "actors": sorted({a["actor_id"] for a in active if _slice_match(a, et, spec)}),
            "quality": {
                "pending": 0,
                "concluded": 0,
                "weight_bearing": 0,
                "covered": 0,
                "review_debt": 0,
                "verifications": 0,
                "reviews_submitted": 0,
                "evidence_links": 0,
                "evidence_total": 0,
                "evidence_covered": 0,
                "evidence_missing": 0,
                "actions": 0,
            },
        }

    unattributed = dict.fromkeys((
        "pending", "concluded", "weight_bearing", "covered", "review_debt",
        "verifications", "reviews_submitted", "evidence_links",
        "evidence_total", "evidence_covered", "evidence_missing", "actions",
    ), 0)
    # 非专长类别的 assigned spec 切片在 slice_keys 已加入；若 actor 在任务
    # 期间改变专长，历史动作仍按动作当时的 specialty 归到基础切片，不丢账。

    for q in data["_queue"]:
        if (q.get("decision") or "").strip():
            continue
        tier = q.get("tier", "")
        ref = q.get("ref_id", "")
        et = idx.owner_type(tier, ref)
        spec = idx.specialty_for(tier, ref, et) if et else ""
        stat = _stat_for(stats, et, spec) if et else None
        if stat is None:
            unattributed["pending"] += 1
        else:
            stat["quality"]["pending"] += 1

    structural_owners = seats.review_scope_owners("structural")
    macro_stat = stats.get((structural_owners[0], "")) if structural_owners else None
    for t in proj["targets"]:
        et = idx.owner_type(t["tier"], t["ref_id"])
        spec = idx.specialty_for(t["tier"], t["ref_id"], et) if et else ""
        stat = _stat_for(stats, et, spec) if et else None
        wb = bool(t["weight_bearing"])
        covered = bool(t["covered"])
        if stat is None:
            if t["concluded"]:
                unattributed["concluded"] += 1
            if wb:
                unattributed["weight_bearing"] += 1
                if covered:
                    unattributed["covered"] += 1
                if any(m in t["missing_scopes"] for m in ("evidence_or_technical", "any_scope")):
                    unattributed["review_debt"] += 1
                if macro_stat is not None and "structural" in t["missing_scopes"]:
                    macro_stat["quality"]["review_debt"] += 1
        else:
            quality = stat["quality"]
            if t["concluded"]:
                quality["concluded"] += 1
            if wb:
                quality["weight_bearing"] += 1
                if covered:
                    quality["covered"] += 1
                if any(m in t["missing_scopes"] for m in ("evidence_or_technical", "any_scope")):
                    quality["review_debt"] += 1
                if macro_stat is not None and "structural" in t["missing_scopes"]:
                    macro_stat["quality"]["review_debt"] += 1

    for a in data["actor_actions"]:
        et = a.get("expert_type", "")
        spec = a.get("specialty", "")
        stat = _stat_for(stats, et, spec)
        if stat is None:
            unattributed["actions"] += 1
            continue
        quality = stat["quality"]
        quality["actions"] += 1
        if a.get("action") == "verify":
            quality["verifications"] += 1
        elif a.get("action") == "review":
            quality["reviews_submitted"] += 1
            # 新复核事件同时计入总提交数（legacy 补差在后面）

    for link in data["evidence_links"]:
        et = link.get("seat", "")
        if et not in profiles:
            unattributed["evidence_links"] += 1
            continue
        spec = idx.specialty_for(link.get("tier", ""), link.get("ref_id", ""), et)
        stat = _stat_for(stats, et, spec)
        if stat is None:
            unattributed["evidence_links"] += 1
        else:
            stat["quality"]["evidence_links"] += 1

    # 当前记录的原文证据链覆盖（按知识层归属到切片）。与上面的历史 evidence_links
    # 动作数、队列待核、复核欠账都是不同口径：这里只数当前行是否有 raw 链。
    linked = {
        (str(link.get("tier") or "").strip(), str(link.get("ref_id") or "").strip())
        for link in data["evidence_links"]
        if str(link.get("tier") or "").strip()
        and str(link.get("ref_id") or "").strip()
        and str(link.get("raw_id") or "").strip()
    }
    for tier, table in judgment.EVIDENCE_TIERS:
        for row in data.get(table, []):
            ref = str(row.get("id") or "").strip()
            et = idx.owner_type(tier, ref)
            spec = idx.specialty_for(tier, ref, et) if et else ""
            stat = _stat_for(stats, et, spec) if et else None
            target = stat["quality"] if stat is not None else unattributed
            target["evidence_total"] += 1
            if (tier, str(row.get("id") or "").strip()) in linked:
                target["evidence_covered"] += 1
            else:
                target["evidence_missing"] += 1

    # 历史 reviews 没有 actor_actions：按 scope / actor_id / 专长兼容归位。
    # 新 review 已由 actor_actions 精确计入，legacy 只补差额（reviews 追加序）。
    action_reviews = sum(1 for a in data["actor_actions"] if a.get("action") == "review")
    legacy_n = max(0, len(data["reviews"]) - action_reviews)
    by_actor: dict[str, list[dict]] = {}
    for a in assignments:
        by_actor.setdefault(a["actor_id"], []).append(a)
    for r in data["reviews"][:legacy_n]:
        scope = r.get("scope", "")
        reviewer = (r.get("reviewer") or "").strip()
        et, spec = "", ""
        if scope == "technical":
            et = "technical"
            spec = (r.get("reviewer_domain") or "").strip()
        elif scope == "structural":
            et, spec = "macro", ""
        elif scope == "evidence":
            rows = by_actor.get(reviewer, [])
            for candidate in ("research", "technical", *reg["order"]):
                if any(x["expert_type"] == candidate for x in rows):
                    et = candidate
                    break
            spec = ""
        stat = _stat_for(stats, et, spec) if et else None
        if stat is None:
            unattributed["reviews_submitted"] += 1
        else:
            stat["quality"]["reviews_submitted"] += 1

    out_slices = []
    for key in sorted(stats, key=lambda k: (
        reg["order"].index(k[0]),
        seats.specialties().index(k[1]) if k[0] in specialty_types and k[1] else -1,
        k[1],
    )):
        item = stats[key]
        item["goal_count"] = 0
        item["goals"] = []
        if goals_provider is not None:
            gs = goals_provider(item["expert_type"], item["specialty"])
            item["goals"] = gs
            item["goal_count"] = len(gs)
        out_slices.append(item)

    roster_rows = sorted(
        ({**a, "profile_version": profiles[a["expert_type"]]["version"]} for a in assignments),
        key=lambda a: (a["actor_id"], a["expert_type"], a["domain"]),
    )
    return {
        "domain": {
            "id": config.DOMAIN,
            "name": domain.pack()["name"],
            "description": domain.pack().get("description", ""),
        },
        "expert_types": [
            {"id": et, "name": profiles[et]["name"], "version": profiles[et]["version"]}
            for et in reg["order"]
        ],
        "actors": {
            "control_file": config.ACTORS_FILE.relative_to(config.BASE).as_posix(),
            "fingerprint": actors.fingerprint(),
            "total_assignments": len(assignments),
            "active_assignments": len(active),
            "assignments": roster_rows,
        },
        "slices": out_slices,
        "evidence": judgment.evidence_coverage(data),
        "unattributed": unattributed,
    }
