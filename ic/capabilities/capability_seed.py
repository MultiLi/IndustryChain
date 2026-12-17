"""从现有公司关系边的 item 抽取候选能力清单 -> store.sqlite#capability_candidates。

**机器只提议，不落库。** 能力节点是判断资产，必须由人确认后才写入
`capabilities` 表；本能力永远不写知识层表。

为什么需要这一步：能力依赖图要人工从零建大量节点，成本高到不会开始。
而现有 110 条边的 `item` 字段已经写明了"被供给的东西是什么"——那本身就是能力的描述。
把它们归并、去重、标上来源与证据等级，人只需要做判断（接受/合并/拒绝），不必做录入。

归并口径：按规范化后的 item 文本精确分组。**不做模糊合并**——
"EUV 光刻机" 与 "EUV/High-NA 光刻机" 是两代能力，模糊合并会把代际差异抹掉。
近似项由人用 merge_into 合并。

kind_hint / layer_hint 由供给方节点的 layer 推导，只是提示，人可推翻。
"""
from __future__ import annotations

import collections
import hashlib
import re

from .. import tables

HUMAN_FIELDS = ("decision", "capability_id", "merge_into", "spec", "note")
HEADER = tables.WORK_TABLES["capability_candidates"].header

# 供给方 layer -> 能力 kind 提示。能力是"能做什么"，公司是"谁在做"，
# 这层映射只是省录入，不构成结论。
LAYER_TO_KIND = {
    "equipment": "equipment", "material": "material", "substrate": "material",
    "foundry": "process", "osat": "packaging", "memory": "process",
    "design": "ip", "eda_ip": "ip", "interconnect": "interconnect",
    "system": "capacity", "thermal_power": "power", "utility": "power",
    "cloud": "capacity", "model": "capacity",
}

ASCII_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+]*")


def _norm(item: str) -> str:
    return re.sub(r"\s+", "", item).lower()


def _slug(item: str) -> str:
    """从 item 生成稳定且唯一的候选 id。

    ASCII 词元只用来提升可读性，**不能单独做 id**：仅取词元会让
    "EUV 光刻机"、"EUV 光学系统"、"EUV 掩模检测设备"、"EUV 光刻胶" 全部撞成 `euv`，
    "ABF 绝缘膜" 与 "ABF 封装基板" 撞成 `abf`——那是四代/四种不同能力，撞车等于静默合并。
    因此始终追加规范化 item 的哈希后缀：可读前缀 + 唯一性 + 跨次运行稳定。
    """
    toks = [t.lower().strip(".") for t in ASCII_TOKEN.findall(item)]
    toks = [t for t in toks if t]
    prefix = "-".join(toks)[:40].strip("-") if toks else "cap"
    return f"{prefix}-{hashlib.sha1(_norm(item).encode('utf-8')).hexdigest()[:4]}"


def run(ctx) -> dict:
    edges = ctx.table("edges")
    nodes = {n["id"]: n for n in ctx.table("nodes")}
    existing: dict[str, dict] = {}
    for r in tables.read_table("capability_candidates"):
        existing[r["item"]] = r

    groups: dict[str, dict] = {}
    for e in edges:
        if e["type"] in ("capital", "compat"):
            # capital 是股权关系、compat 是适配关系，两者都不描述"被供给的能力"
            continue
        key = _norm(e["item"])
        g = groups.setdefault(key, {
            "item": e["item"], "max_subst": 0, "edges": [],
            "suppliers": [], "consumers": [], "evidence": set(), "layers": [],
        })
        g["edges"].append(e["id"])
        g["max_subst"] = max(g["max_subst"], int(e["subst_level"]))
        g["evidence"].add(e["evidence"])
        for node_id, bucket in ((e["src"], g["suppliers"]), (e["dst"], g["consumers"])):
            if node_id not in bucket:
                bucket.append(node_id)
        layer = nodes.get(e["src"], {}).get("layer", "")
        if layer and layer not in g["layers"]:
            g["layers"].append(layer)

    rows, new, kept = [], 0, 0
    for key, g in sorted(groups.items(), key=lambda kv: (-kv[1]["max_subst"], kv[0])):
        item = g["item"]
        prior = existing.get(item, {})
        if prior:
            kept += 1
        else:
            new += 1
        layer_hint = g["layers"][0] if g["layers"] else ""
        rows.append([
            "K" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:6],
            _slug(item), item,
            LAYER_TO_KIND.get(layer_hint, ""), layer_hint,
            g["max_subst"], len(g["edges"]),
            ";".join(g["suppliers"]), ";".join(g["consumers"]),
            ";".join(sorted(g["edges"])), "".join(sorted(g["evidence"])),
            *[prior.get(f, "") for f in HUMAN_FIELDS],
        ])

    rows.sort(key=lambda r: (-int(r[5]), r[2]))
    dupes = [k for k, v in collections.Counter(r[1] for r in rows).items() if v > 1]
    if dupes:
        raise SystemExit(f"候选能力 id 撞车 {dupes}——拒绝产出，避免人工接受后静默合并不同能力")
    tables.write_table(
        "capability_candidates",
        [dict(zip(HEADER, r, strict=True)) for r in rows],
    )

    decided = sum(1 for r in rows if r[11])
    ctx.note(f"候选能力 {len(rows)} 项（新增 {new}，保留人工字段 {kept}，已决策 {decided}）"
             f"；确认后写入 capabilities 与 capability_holders 表")
    return {"candidates": len(rows), "new": new, "kept": kept, "decided": decided}
