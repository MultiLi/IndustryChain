"""信息流转状态大盘投影：从原件捕获到核验、复核与发布。

本模块是**纯读投影**：只读取当前环境的策展表、raw 元信息与运行日志，不写任何判断资产。
`web.export` 把它导出为 `web-public/data/flow.json`，前端「状态大盘」只渲染这份投影，
不在前端另抄一套口径。

口径边界（与 `judgment.projection()` / `evidence_coverage()` 同源）：
- 「当前记录」= 能力依赖、能力持有、公司关系三张判断表的全部行；
- 「已结论」= 队列 decision 或结构表 last_verified（统一判断投影）；
- 「原文证据链」= 当前记录在 evidence_links 至少绑定一条 raw（不代表队列待核或复核欠账）；
- 「复核欠账」= 承重目标未满足 scope 覆盖（≥2 个不同 scope 且含 structural）；
- 「原始凭证引用」= raw_id 是否出现在 evidence_links 中，未引用不代表缺口；
- 「写入动作」= actor_actions（运行期写回），是协作记录，不等于当前覆盖率。

产物必须幂等：不含当前时间、随机数或目录遍历顺序。运行日志里的 `ts` / `seconds`
是时间戳字段，仍按既有幂等规则归一化；其余字段仅由当前数据决定。
"""
from __future__ import annotations

from collections import Counter
from datetime import date, timedelta

from . import actors, config, judgment, raw, registry, tables

RECENT_LIMIT = 40
RECENT_PER_KIND = 8
TIMELINE_DAYS = 14

_DECISIONS = ("promote", "hold", "reject")
_SCOPES = ("evidence", "technical", "structural")
_VERDICTS = ("uphold", "challenge", "insufficient")
_CANDIDATE_DECISIONS = ("accept", "merge", "split", "reject")
_TIERS = ("capability", "holder", "company")
_PREDICTION_STATUS = ("open", "hit", "miss", "partial", "void")
_ASSUMPTION_STATUS = ("standing", "cracking", "broken")
_SHADOW_STATUS = ("watch", "corroborated", "refuted", "promoted")
# 已在 recent 中由各自的专表事件表示的动作不重复出现，避免同一件事刷两条。
_ACTION_DEDUP = {"capture", "verify", "review"}


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _day(stamp) -> str:
    s = str(stamp or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    return ""


def _fixed_counter(values, keys) -> dict[str, int]:
    c = Counter(values)
    return {k: int(c.get(k, 0)) for k in keys}


def _graph_data() -> dict[str, list[dict]]:
    names = (
        "edges", "capability_edges", "capability_holders", "capabilities",
        "reviews", "evidence_links", "actor_actions", "amendments",
        "status_log", "state_vars", "predictions", "assumptions", "shadow_edges",
        "nodes", "buffers", "verify_queue", "capability_candidates",
    )
    data = {n: tables.read_table(n) for n in names}
    data["_queue"] = data["verify_queue"]
    return data


def _raw_stats() -> tuple[list[dict], int]:
    """读取 raw/ 元信息（不重算原件哈希；完整性由 evidence.export 校验）。"""
    rows: list[dict] = []
    broken = 0
    for rid in raw.list_ids():
        try:
            rows.append(raw.load(rid))
        except (raw.RawError, OSError, ValueError):
            broken += 1
            rows.append({"id": rid, "captured_at": "", "captured_by": "",
                         "source_kind": "", "media_type": ""})
    return rows, broken


def _active_actor_stats() -> tuple[int, int]:
    try:
        rows = actors.assignments(include_inactive=True)
    except (actors.ActorError, OSError, ValueError):
        return 0, 0
    active = [a for a in rows if a.get("active")]
    return len(active), len({str(a.get("actor_id") or "") for a in active})


def _publish() -> dict:
    """发布链声明（capabilities.toml + PUBLISH_CHAIN）。不读运行日志：
    日志里的最近执行时间/秒数随每次 run-all 变化，会让导出快照失去幂等性；
    构建时间与数据指纹由 meta.json 单独承载（幂等校验按既有规则归一化）。"""
    caps = registry.load()
    chain = []
    for cid in config.PUBLISH_CHAIN:
        cap = caps.get(cid)
        state = "active" if getattr(cap, "status", "") == "active" else "inactive"
        chain.append({
            "id": cid,
            "title": getattr(cap, "title", cid),
            "kind": getattr(cap, "kind", ""),
            "state": state,
        })
    return {
        "chain": chain,
        "total": len(chain),
        "active": sum(1 for c in chain if c["state"] == "active"),
        "planned": sum(1 for c in chain if c["state"] != "active"),
    }


def _raw_section(raw_rows: list[dict], raw_broken: int, links: list[dict]) -> dict:
    ids = {str(r.get("id") or "") for r in raw_rows}
    linked = {
        str(link.get("raw_id") or "").strip()
        for link in links
        if str(link.get("raw_id") or "").strip()
    }
    bound_ids = ids & linked
    return {
        "total": len(raw_rows),
        "bound": len(bound_ids),
        "unbound": len(ids - bound_ids),
        "extractable": sum(
            1 for r in raw_rows if raw.supports_text(str(r.get("media_type") or ""))
        ),
        "broken_meta": raw_broken,
        "by_seat": dict(sorted(Counter(
            str(r.get("captured_by") or "未登记") for r in raw_rows
        ).items())),
        "by_source_kind": dict(sorted(Counter(
            str(r.get("source_kind") or "未登记") for r in raw_rows
        ).items())),
        "by_media": dict(sorted(Counter(
            str(r.get("media_type") or "未登记") for r in raw_rows
        ).items())),
    }


def _evidence_section(raw_rows: list[dict], links: list[dict], coverage: dict) -> dict:
    raw_ids = {str(r.get("id") or "") for r in raw_rows}
    referenced = set()
    orphan_links = 0
    for link in links:
        rid = str(link.get("raw_id") or "").strip()
        if rid in raw_ids:
            referenced.add(rid)
        else:
            orphan_links += 1
    total = coverage["total"]
    total_n = _int(total.get("total"))
    covered_n = _int(total.get("covered"))
    by_tier = {}
    for tier in _TIERS:
        v = (coverage.get("by_tier") or {}).get(tier) or {}
        by_tier[tier] = {
            "total": _int(v.get("total")),
            "covered": _int(v.get("covered")),
            "missing": _int(v.get("missing")),
            "missing_by_decision": {
                k: _int((v.get("missing_by_decision") or {}).get(k))
                for k in ("hold", "reject", "promote", "undecided")
            },
        }
    return {
        "links": len(links),
        "linked_raws": len(referenced),
        "orphan_links": orphan_links,
        "by_tier": by_tier,
        "total": {
            "total": total_n,
            "covered": covered_n,
            "missing": _int(total.get("missing")),
            "missing_by_decision": {
                k: _int((total.get("missing_by_decision") or {}).get(k))
                for k in ("hold", "reject", "promote", "undecided")
            },
        },
        "coverage_rate": round(covered_n / total_n * 100) if total_n else 0,
        "link_seats": dict(sorted(Counter(
            str(link.get("seat") or "未登记") for link in links
        ).items())),
        "link_tiers": dict(sorted(Counter(
            str(link.get("tier") or "未登记") for link in links
        ).items())),
    }


def _queue_section(data: dict) -> dict:
    rows = data.get("_queue", [])
    decided_rows = [r for r in rows if str(r.get("decision") or "").strip()]
    pending_rows = [r for r in rows if not str(r.get("decision") or "").strip()]
    by_tier = {}
    for tier in _TIERS:
        tr = [r for r in rows if r.get("tier") == tier]
        by_tier[tier] = {
            "pending": sum(1 for r in tr if not str(r.get("decision") or "").strip()),
            "decided": sum(1 for r in tr if str(r.get("decision") or "").strip()),
        }
    priorities = [_int(r.get("priority"), 0) for r in pending_rows if r.get("priority") != ""]
    return {
        "total": len(rows),
        "decided": len(decided_rows),
        "pending": len(pending_rows),
        "by_decision": _fixed_counter(
            [str(r.get("decision") or "").strip() for r in decided_rows], _DECISIONS
        ),
        "by_tier": by_tier,
        "max_pending_priority": max(priorities) if priorities else None,
    }


def _conclusions_section(data: dict, proj: dict, evidence: dict,
                         raw_review_by_tier: Counter) -> dict:
    targets = proj.get("targets", [])
    concluded_targets = [t for t in targets if t.get("concluded")]
    summary = proj.get("summary", {})
    tiers = []
    for tier in _TIERS:
        tt = [t for t in targets if t.get("tier") == tier]
        ev = evidence["by_tier"][tier]
        tiers.append({
            "tier": tier,
            "total": ev["total"],
            "concluded": sum(1 for t in tt if t.get("concluded")),
            "weight_bearing": sum(1 for t in tt if t.get("weight_bearing")),
            "review_covered": sum(
                1 for t in tt if t.get("weight_bearing") and t.get("covered")
            ),
            "review_debt": sum(
                1 for t in tt if t.get("weight_bearing") and not t.get("covered")
            ),
            "evidence_total": ev["total"],
            "evidence_covered": ev["covered"],
            "evidence_missing": ev["missing"],
            "evidence_missing_by_decision": ev["missing_by_decision"],
            "reviews": int(raw_review_by_tier.get(tier, 0)),
        })
    return {
        "total_records": sum(evidence["by_tier"][t]["total"] for t in _TIERS),
        "concluded": _int(summary.get("concluded")),
        "weight_bearing": _int(summary.get("weight_bearing")),
        "covered": _int(summary.get("covered")),
        "debt": _int(summary.get("debt")),
        "reviewed_any": _int(summary.get("reviewed_any")),
        "by_decision": _fixed_counter(
            [str(t.get("decision") or "").strip() for t in concluded_targets], _DECISIONS
        ),
        "queue": _queue_section(data),
        "tiers": tiers,
    }


def _reviews_section(data: dict, proj: dict) -> dict:
    rows = data.get("reviews", [])
    summary = proj.get("summary", {})
    matrix = {
        scope: _fixed_counter(
            [str(r.get("verdict") or "").strip() for r in rows
             if r.get("scope") == scope], _VERDICTS
        )
        for scope in _SCOPES
    }
    return {
        "total": len(rows),
        "by_scope": _fixed_counter([str(r.get("scope") or "").strip() for r in rows], _SCOPES),
        "by_verdict": _fixed_counter(
            [str(r.get("verdict") or "").strip() for r in rows], _VERDICTS
        ),
        "matrix": matrix,
        "by_tier": _fixed_counter([str(r.get("tier") or "").strip() for r in rows], _TIERS),
        "distinct_reviewers": len({
            str(r.get("reviewer") or "").strip() for r in rows
            if str(r.get("reviewer") or "").strip()
        }),
        "weight_bearing": _int(summary.get("weight_bearing")),
        "covered": _int(summary.get("covered")),
        "debt": _int(summary.get("debt")),
        "reviewed_any": _int(summary.get("reviewed_any")),
        "debt_by_tier": summary.get("debt_by_tier", {}),
    }


def _candidates_section(data: dict) -> dict:
    rows = data.get("capability_candidates", [])
    decided = [r for r in rows if str(r.get("decision") or "").strip()]
    no_reason = [r for r in decided if not str(r.get("note") or "").strip()]
    split_no_note = [
        r for r in decided
        if r.get("decision") == "split" and not str(r.get("note") or "").strip()
    ]
    return {
        "total": len(rows),
        "decided": len(decided),
        "pending": len(rows) - len(decided),
        "by_decision": _fixed_counter(
            [str(r.get("decision") or "").strip() for r in decided], _CANDIDATE_DECISIONS
        ),
        "no_reason": len(no_reason),
        "split_without_note": len(split_no_note),
    }


def _observations_section(data: dict) -> dict:
    state_vars = data.get("state_vars", [])
    predictions = data.get("predictions", [])
    assumptions = data.get("assumptions", [])
    shadow = data.get("shadow_edges", [])
    return {
        "state_vars": len(state_vars),
        "state_targets": len({
            (str(r.get("target_type") or ""), str(r.get("target_id") or ""))
            for r in state_vars
        }),
        "state_by_var": dict(sorted(Counter(
            str(r.get("var") or "未登记") for r in state_vars
        ).items())),
        "predictions": {
            "total": len(predictions),
            "by_status": _fixed_counter(
                [str(r.get("status") or "").strip() for r in predictions],
                _PREDICTION_STATUS,
            ),
        },
        "assumptions": {
            "total": len(assumptions),
            "by_status": _fixed_counter(
                [str(r.get("status") or "").strip() for r in assumptions],
                _ASSUMPTION_STATUS,
            ),
        },
        "shadow": {
            "total": len(shadow),
            "by_status": _fixed_counter(
                [str(r.get("status") or "").strip() for r in shadow], _SHADOW_STATUS
            ),
            "promoted": sum(
                1 for r in shadow if str(r.get("promoted_to") or "").strip()
            ),
        },
        "status_log": len(data.get("status_log", [])),
        "buffers": len(data.get("buffers", [])),
        "amendments": len(data.get("amendments", [])),
    }


def _collaboration_section(data: dict) -> dict:
    actions = data.get("actor_actions", [])
    actor_counter = Counter(
        (str(a.get("actor_id") or ""), str(a.get("expert_type") or ""),
         str(a.get("specialty") or ""))
        for a in actions
    )
    top_actors = [
        {"actor_id": aid, "expert_type": et, "specialty": spec, "count": n}
        for (aid, et, spec), n in sorted(
            actor_counter.items(), key=lambda kv: (-kv[1], kv[0])
        )[:6]
    ]
    active_assignments, active_actors = _active_actor_stats()
    return {
        "actions_total": len(actions),
        "actions_by_type": dict(sorted(Counter(
            str(a.get("action") or "未登记") for a in actions
        ).items(), key=lambda kv: (-kv[1], kv[0]))),
        "actions_by_expert_type": dict(sorted(Counter(
            str(a.get("expert_type") or "未登记") for a in actions
        ).items())),
        "top_actors": top_actors,
        "amendments": len(data.get("amendments", [])),
        "active_assignments": active_assignments,
        "active_actors": active_actors,
    }


def _alerts(raw_sec: dict, ev_sec: dict, conc: dict, rev: dict,
            cand: dict) -> list[dict]:
    out: list[dict] = []
    if raw_sec["broken_meta"] > 0:
        out.append({
            "id": "raw_broken",
            "severity": "danger",
            "title": f"原始凭证元信息损坏 {raw_sec['broken_meta']} 份",
            "detail": "原件目录中存在无法读取的 meta.json；需重新捕获或修复 raw 原件",
            "nav": {"area": "verify", "sub": "evidence"},
        })
    if ev_sec["orphan_links"] > 0:
        out.append({
            "id": "orphan_links",
            "severity": "danger",
            "title": f"证据链指向缺失原件 {ev_sec['orphan_links']} 条",
            "detail": "evidence_links 的 raw_id 在当前环境 raw/ 中不存在，不能作为核验凭证",
            "nav": {"area": "verify", "sub": "evidence"},
        })
    promote_no_link = ev_sec["total"]["missing_by_decision"].get("promote", 0)
    if promote_no_link > 0:
        out.append({
            "id": "promote_without_link",
            "severity": "danger",
            "title": f"已 promote 但无原文证据链 {promote_no_link} 条",
            "detail": "结论已升级却没有绑定 raw 证据链，属明确异常，需补齐证据链",
            "nav": {"area": "overview"},
        })
    missing = ev_sec["total"]["missing"]
    if missing > 0:
        md = ev_sec["total"]["missing_by_decision"]
        out.append({
            "id": "evidence_missing",
            "severity": "warn",
            "title": f"原文证据链缺口 {missing} 条",
            "detail": (
                f"已绑定 {ev_sec['total']['covered']} / {ev_sec['total']['total']} 条 · "
                f"hold {md.get('hold', 0)} / reject {md.get('reject', 0)} / "
                f"promote 无链 {md.get('promote', 0)} / 未结论 {md.get('undecided', 0)}"
            ),
            "nav": {"area": "overview"},
        })
    q = conc["queue"]
    if q["pending"] > 0:
        prio = q.get("max_pending_priority")
        extra = f" · 最高优先级 {prio}" if prio is not None else ""
        out.append({
            "id": "queue_pending",
            "severity": "warn",
            "title": f"核验队列待核 {q['pending']} 条",
            "detail": f"队列共 {q['total']} 条，已判决 {q['decided']} 条{extra}",
            "nav": {"area": "verify", "sub": "queue"},
        })
    if rev["debt"] > 0:
        debt_bits = []
        for tier in _TIERS:
            v = (rev.get("debt_by_tier") or {}).get(tier) or {}
            if _int(v.get("debt")) > 0:
                debt_bits.append(f"{tier} {_int(v.get('debt'))}")
        extra = "（" + " · ".join(debt_bits) + "）" if debt_bits else ""
        out.append({
            "id": "review_debt",
            "severity": "warn",
            "title": f"复核欠账 {rev['debt']} 个承重目标{extra}",
            "detail": (
                f"承重目标 {rev['weight_bearing']} 个，已覆盖 {rev['covered']} 个；"
                "承重要求 ≥2 个 scope 且含 structural"
            ),
            "nav": {"area": "verify", "sub": "review"},
        })
    challenge = rev["by_verdict"].get("challenge", 0)
    insufficient = rev["by_verdict"].get("insufficient", 0)
    if challenge + insufficient > 0:
        out.append({
            "id": "review_challenge",
            "severity": "info",
            "title": f"复核异议 {challenge} 次 · 证据不足 {insufficient} 次",
            "detail": (
                f"共 {rev['total']} 条复核（uphold {rev['by_verdict'].get('uphold', 0)}）；"
                "复核只追加不覆盖，需回到原结论与复核理由查看"
            ),
            "nav": {"area": "verify", "sub": "review"},
        })
    if cand["no_reason"] > 0:
        out.append({
            "id": "candidate_no_reason",
            "severity": "info",
            "title": f"候选判决未写理由 {cand['no_reason']} 条",
            "detail": (
                f"已判决 {cand['decided']} / {cand['total']} 项；"
                f"accept {cand['by_decision'].get('accept', 0)} · "
                f"merge {cand['by_decision'].get('merge', 0)} · "
                f"split {cand['by_decision'].get('split', 0)} · "
                f"reject {cand['by_decision'].get('reject', 0)}"
            ),
            "nav": {"area": "verify", "sub": "candidates"},
        })
    if raw_sec["unbound"] > 0:
        out.append({
            "id": "raw_unbound",
            "severity": "info",
            "title": f"未被证据链引用的原件 {raw_sec['unbound']} 份",
            "detail": (
                f"已捕获 {raw_sec['total']} 份，其中 {raw_sec['bound']} 份被 evidence_links 引用；"
                "未引用不代表缺口，可能是备选或重复来源"
            ),
            "nav": {"area": "verify", "sub": "evidence"},
        })
    return out


def _timeline(raw_rows: list[dict], links: list[dict], targets: list[dict],
              reviews: list[dict], actions: list[dict]) -> dict:
    series_days: dict[str, list[str]] = {
        "raw": [_day(r.get("captured_at")) for r in raw_rows],
        "links": [_day(r.get("verified_at")) for r in links],
        "decisions": [_day(t.get("decided_at")) for t in targets if t.get("concluded")],
        "reviews": [_day(r.get("reviewed_at")) for r in reviews],
        "actions": [_day(a.get("recorded_at")) for a in actions],
    }
    all_days = [d for vals in series_days.values() for d in vals if d]
    keys = tuple(series_days)
    if not all_days:
        return {"days": [], "series": {k: [] for k in keys}}
    try:
        end = max(date.fromisoformat(d) for d in all_days)
    except ValueError:
        return {"days": [], "series": {k: [] for k in keys}}
    days = [(end - timedelta(days=TIMELINE_DAYS - 1 - i)).isoformat()
            for i in range(TIMELINE_DAYS)]
    day_set = set(days)
    series = {}
    for k, vals in series_days.items():
        c = Counter(d for d in vals if d in day_set)
        series[k] = [int(c.get(d, 0)) for d in days]
    return {"days": days, "series": series}


def _recent(raw_rows: list[dict], links: list[dict], reviews: list[dict],
            targets: list[dict], actions: list[dict],
            amendments: list[dict], status_log: list[dict]) -> list[dict]:
    items: list[dict] = []

    def add(item: dict) -> None:
        items.append(item)

    for r in raw_rows:
        add({
            "at": str(r.get("captured_at") or ""),
            "kind": "raw",
            "subject": str(r.get("id") or ""),
            "detail": str(r.get("media_type") or ""),
            "actor": str(r.get("captured_by") or ""),
        })
    for link in links:
        add({
            "at": str(link.get("verified_at") or ""),
            "kind": "link",
            "subject": f"{link.get('tier', '')}:{link.get('ref_id', '')}",
            "detail": str(link.get("raw_id") or ""),
            "actor": str(link.get("reviewer") or link.get("seat") or ""),
        })
    for r in reviews:
        add({
            "at": str(r.get("reviewed_at") or ""),
            "kind": "review",
            "subject": f"{r.get('tier', '')}:{r.get('ref_id', '')}",
            "detail": str(r.get("scope") or ""),
            "outcome": str(r.get("verdict") or ""),
            "actor": str(r.get("reviewer") or ""),
        })
    for t in targets:
        if not t.get("concluded"):
            continue
        add({
            "at": str(t.get("decided_at") or ""),
            "kind": "decision",
            "subject": f"{t.get('tier', '')}:{t.get('ref_id', '')}",
            "outcome": str(t.get("decision") or ""),
            "actor": str(t.get("verifier") or ""),
        })
    for a in actions:
        action = str(a.get("action") or "")
        if action in _ACTION_DEDUP:
            continue
        tier = str(a.get("tier") or "")
        ref = str(a.get("ref_id") or "")
        subject = f"{tier}:{ref}" if tier and ref else ref
        add({
            "at": str(a.get("recorded_at") or ""),
            "kind": "action",
            "action": action,
            "subject": subject,
            "detail": str(a.get("specialty") or ""),
            "actor": str(a.get("actor_id") or ""),
            "seat": str(a.get("expert_type") or ""),
        })
    for a in amendments:
        add({
            "at": str(a.get("amended_at") or ""),
            "kind": "amend",
            "subject": f"{a.get('table', '')}:{a.get('row_id', '')}",
            "detail": str(a.get("column") or ""),
            "actor": str(a.get("amended_by") or ""),
        })
    for s in status_log:
        add({
            "at": str(s.get("date") or ""),
            "kind": "status",
            "subject": str(s.get("edge_id") or ""),
            "outcome": str(s.get("status") or ""),
            "detail": str(s.get("trigger") or ""),
        })
    def sort_key(it: dict) -> tuple:
        at = it["at"]
        day = _day(at)
        # 只有日期的记录（review/link/decision）按当天 00:00 参与排序；保留原值用于展示。
        stamp = at[:19] if len(at) >= 16 and at[10] == "T" else f"{day}T00:00:00"
        return (
            stamp, it["kind"], it.get("subject", ""), it.get("action", ""),
            it.get("outcome", ""), it.get("detail", ""), it.get("actor", ""),
        )

    items = [it for it in items if it["at"]]
    # 各类型各取最近 N 条再合并：避免某一类高频事件（原件捕获/追加动作）把
    # 核验、复核、证据链事件全部挤出「最近流转」，同时保留时间顺序。
    by_kind: dict[str, list[dict]] = {}
    for it in items:
        by_kind.setdefault(it["kind"], []).append(it)
    picked: list[dict] = []
    for bucket in by_kind.values():
        bucket.sort(key=sort_key, reverse=True)
        picked.extend(bucket[:RECENT_PER_KIND])
    picked.sort(key=sort_key, reverse=True)
    return picked[:RECENT_LIMIT]


def build() -> dict:
    """构造 `flow.json` 载荷。纯读当前环境数据，结果确定性可幂等。"""
    data = _graph_data()
    proj = judgment.projection(data)
    raw_rows, raw_broken = _raw_stats()
    links = data.get("evidence_links", [])
    raw_sec = _raw_section(raw_rows, raw_broken, links)
    ev_sec = _evidence_section(raw_rows, links, proj["evidence"])
    reviews_raw = data.get("reviews", [])
    review_by_tier = Counter(str(r.get("tier") or "") for r in reviews_raw)
    conc_sec = _conclusions_section(data, proj, ev_sec, review_by_tier)
    rev_sec = _reviews_section(data, proj)
    cand_sec = _candidates_section(data)
    obs_sec = _observations_section(data)
    collab_sec = _collaboration_section(data)
    pub_sec = _publish()
    alerts = _alerts(raw_sec, ev_sec, conc_sec, rev_sec, cand_sec)
    timeline = _timeline(raw_rows, links, proj.get("targets", []), reviews_raw,
                         data.get("actor_actions", []))
    recent = _recent(raw_rows, links, reviews_raw, proj.get("targets", []),
                     data.get("actor_actions", []), data.get("amendments", []),
                     data.get("status_log", []))
    return {
        "raw": raw_sec,
        "evidence": ev_sec,
        "conclusions": conc_sec,
        "reviews": rev_sec,
        "candidates": cand_sec,
        "observations": obs_sec,
        "collaboration": collab_sec,
        "publish": pub_sec,
        "alerts": alerts,
        "timeline": timeline,
        "recent": recent,
    }

