"""导出框架元信息与候选能力清单 -> <数据根>/web-public/data/{framework,candidates}.json。

前端要能看到「我们凭什么这么推」：四层怎么分、每层核验预算怎么配、优先级公式是什么、
每张表有哪些列与枚举约束、候选能力有哪些待人判断。这些全部来自真源
（domains/<domain>/framework.json + ic/tables.py + capabilities.toml），**不在前端硬编码**——
两份真源必然漂移，漂移后页面会一本正经地展示一套不存在的口径。

表结构从 TABLES 声明导出而非从数据库反射：声明才是「表应该长什么样」，
SQLite 表只是当前数据。两者不一致时 graph.validate 会报错，不会在这里静默产出。
"""
from __future__ import annotations

from .. import config, domain, registry, store, tables


def _dump(name: str, payload) -> None:
    store.write_json(config.WEB_PUBLIC / config.DATA_DIR / f"{name}.json", payload)


def _table_schema(name: str, rows: list[dict]) -> dict:
    t = tables.TABLES[name]
    has_verified = any(c.name == "last_verified" for c in t.cols)
    return {
        "name": name,
        "path": t.path,
        "key": t.key or "",
        "rows": len(rows),
        # 没有 last_verified 列的表（节点、财务、状态观测）不参与核验进度，用 None 区分
        # 「0 条已核验」与「这张表根本没有核验概念」。
        "verified": sum(1 for r in rows if (r.get("last_verified") or "").strip())
        if has_verified else None,
        "cols": [
            {
                "name": c.name,
                "kind": c.kind,
                "required": c.required,
                "enum": c.enum or "",
                "ref": c.ref or "",
                "multi": c.multi,
                # 填充率由数据实算：页面上的「还缺什么」必须是当前事实，
                # 不能由人写死——写死的缺口会随着数据补齐而变成谎言。
                "filled": sum(1 for r in rows if (r.get(c.name) or "").strip()),
            }
            for c in t.cols
        ],
    }


def run(ctx) -> dict:
    F = tables.framework()

    # 每张表当前的行数与列填充率：让前端能显示「这层建到哪了、哪一列还没人填」，
    # 而不是只显示表名。
    data = {name: ctx.table(name) for name in tables.TABLES}
    row_counts = {name: len(rows) for name, rows in data.items()}

    tiers = []
    for t in F["tiers"]:
        tabs = [_table_schema(n, data[n]) for n in t["tables"]]
        checkable = [x for x in tabs if x["verified"] is not None]
        tiers.append({
            **t,
            "tables": [{**x, "tier": t["id"]} for x in tabs],
            "rows": sum(row_counts[n] for n in t["tables"]),
            # 核验进度：只统计有 last_verified 列的表。
            "verified": sum(x["verified"] for x in checkable),
            "checkable": sum(x["rows"] for x in checkable),
        })

    caps = registry.load()
    capabilities = [
        {
            "id": c.id,
            "kind": c.kind,
            "title": c.title,
            "status": c.status,
            "schedule": c.schedule,
            "inputs": c.inputs,
            "outputs": c.outputs,
            "depends_on": c.depends_on,
            "idempotent": c.idempotent,
        }
        for c in caps.values()
    ]

    _dump("framework", {
        "version": F["version"],
        "principle": F["principle"],
        "domain": {**domain.pack(), "fingerprint": domain.fingerprint()},
        "tiers": tiers,
        "pipeline": F["pipeline"],
        "rules": F["rules"],
        "priority": F["priority"],
        "buckets": F["buckets"],
        "field_notes": F.get("field_notes", {}),
        "subst_meaning": F["subst_meaning"],
        "enum_labels": F["enum_labels"],
        "capabilities": capabilities,
        "total_rows": sum(row_counts.values()),
    })

    # 候选能力：机器提议、人判断。导出供前端审阅，不写 data/。
    cands = tables.read_table("capability_candidates")
    _dump("candidates", cands)

    decided = sum(1 for c in cands if c.get("decision"))
    empty_tiers = [t["id"] for t in tiers if t["rows"] == 0]
    if empty_tiers:
        ctx.note(f"以下层尚无数据：{', '.join(empty_tiers)}——前端会显示为空骨架")
    ctx.note(f"候选能力 {len(cands)} 项，已决策 {decided} 项，待人判断 {len(cands) - decided} 项")

    # 整列为空的判断列：这些是「还需要核对」的主清单，页面按实际填充率展示。
    blank = [
        f"{tb['name']}.{c['name']}"
        for t in tiers for tb in t["tables"] for c in tb["cols"]
        if tb["rows"] > 0 and c["filled"] == 0
    ]
    ctx.note(f"整列为空的列 {len(blank)} 个：{', '.join(blank)}")
    return {
        "tiers": len(tiers),
        "tables": len(row_counts),
        "capabilities": len(capabilities),
        "candidates": len(cands),
        "decided": decided,
        "empty_tiers": empty_tiers,
        "blank_columns": len(blank),
    }
