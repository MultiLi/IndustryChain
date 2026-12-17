"""预测台账与承重假设检查 -> reports/predictions.md。

只读，不改数据。存在意义是**让结构可被证伪**：
没有台账，"持续积累优化"会退化成"持续积累未经检验的信念"——
结构错了也不会有人知道，因为没人在记录"基于这个结构推了什么、后来对不对"。

三个自检口径：
1. 逾期未回填：过了 horizon_date 还是 open，等于把错判藏起来。必须回填 outcome + postmortem。
2. 按知识层归因：能力依赖推导与公司关系推导的命中率分开看。
   能力依赖是物理层，命中率应该显著高于公司关系；若相反，说明能力依赖建错了，
   或者推导时没有真正用到能力依赖。
3. 置信度校准：high 置信度却频繁 miss，是结构本身有问题的最强信号——
   比任何单条 miss 都严重。
"""
from __future__ import annotations

import collections
from datetime import date, timedelta

from .. import registry, store

TIER_MEANING = {
    "capability": "能力依赖（物理/工艺依赖）",
    "holder": "能力持有（谁具备什么能力）",
    "company": "公司关系（供货/订单/股权）",
    "state": "状态观测（产能/交期/价格等观测）",
}


def _iso(v: str) -> date | None:
    try:
        return date.fromisoformat(v)
    except ValueError:
        return None


def _rate(rows: list[dict]) -> str:
    hit = sum(1 for r in rows if r["status"] == "hit")
    miss = sum(1 for r in rows if r["status"] == "miss")
    if hit + miss == 0:
        return "—"
    return f"{hit / (hit + miss) * 100:.0f}%（{hit}/{hit + miss}）"


def run(ctx) -> dict:
    preds = ctx.table("predictions")
    assumptions = ctx.table("assumptions")
    today = date.today()

    open_ = [p for p in preds if p["status"] == "open"]
    overdue = [p for p in open_ if (_iso(p["horizon_date"]) or today) < today]
    due_soon = [p for p in open_
                if today <= (_iso(p["horizon_date"]) or today) <= today + timedelta(days=30)]
    resolved = [p for p in preds if p["status"] != "open"]

    out = ["# 预测台账与承重假设\n"]
    out.append(f"预测 {len(preds)} 条（未回填 {len(open_)}，已回填 {len(resolved)}）"
               f"｜承重假设 {len(assumptions)} 条\n")

    if not preds:
        out.append("> 台账为空。结构目前**无法被证伪**——这是当前最大的方法论缺口。\n"
                   "> 每条推导至少要写清：依据哪条结构、预期什么、何时兑现、**什么情况算我错**。\n"
                   "> `falsifier` 是必填字段，没有证伪条件的预测不是预测。\n")

    out.append("## 结构自检\n")
    out.append("| 维度 | 命中率 | 判读 |")
    out.append("|---|---|---|")
    for tier in ("capability", "holder", "company", "state"):
        rows = [p for p in resolved if p["tier_basis"] == tier]
        if not rows:
            continue
        out.append(f"| {TIER_MEANING[tier]} | {_rate(rows)} | "
                   f"已回填 {len(rows)} 条 |")
    for conf in ("high", "medium", "low"):
        rows = [p for p in resolved if p["confidence"] == conf]
        if not rows:
            continue
        out.append(f"| 置信度 {conf} | {_rate(rows)} | 已回填 {len(rows)} 条 |")
    out.append("")

    high = [p for p in resolved if p["confidence"] == "high"]
    high_miss = [p for p in high if p["status"] == "miss"]
    if high and len(high_miss) / len(high) > 0.3:
        out.append(f"> ⚠️ **高置信度预测的落空率 {len(high_miss) / len(high) * 100:.0f}%。**\n"
                   "> 这不是运气问题，是结构本身有错。逐条看 postmortem，"
                   "优先怀疑承重假设清单里的条目。\n")

    out.append("## 逾期未回填\n")
    if overdue:
        out.append(f"**{len(overdue)} 条已过 horizon_date 仍未回填。**不回填等于把错判藏起来。\n")
        out.append("| 预测 | 依据层 | 预期 | 应兑现日 | 证伪条件 |")
        out.append("|---|---|---|---|---|")
        for p in sorted(overdue, key=lambda x: x["horizon_date"]):
            out.append(f"| {p['id']} | {TIER_MEANING.get(p['tier_basis'], p['tier_basis'])} | {p['claim']} | "
                       f"{p['horizon_date']} | {p['falsifier']} |")
    else:
        out.append("无。")
    out.append("")

    out.append("## 30 天内到期\n")
    if due_soon:
        out.append("| 预测 | 依据层 | 预期 | 应兑现日 | 置信度 |")
        out.append("|---|---|---|---|---|")
        for p in sorted(due_soon, key=lambda x: x["horizon_date"]):
            out.append(f"| {p['id']} | {TIER_MEANING.get(p['tier_basis'], p['tier_basis'])} | {p['claim']} | "
                       f"{p['horizon_date']} | {p['confidence']} |")
    else:
        out.append("无。")
    out.append("")

    out.append("## 未回填（全部）\n")
    if open_:
        out.append("| 预测 | 依据 | 触发信息 | 预期 | 机制 | 应兑现日 | 证伪条件 | 置信度 |")
        out.append("|---|---|---|---|---|---|---|---|")
        for p in sorted(open_, key=lambda x: x["horizon_date"]):
            out.append(f"| {p['id']} | {TIER_MEANING.get(p['tier_basis'], p['tier_basis'])}：{p['basis_refs']} | "
                       f"{p['trigger'] or '—'} | {p['claim']} | {p['mechanism']} | "
                       f"{p['horizon_date']} | {p['falsifier']} | {p['confidence']} |")
    else:
        out.append("无。")
    out.append("")

    out.append("## 已回填\n")
    if resolved:
        out.append("| 预测 | 依据层 | 预期 | 结果 | 复盘 |")
        out.append("|---|---|---|---|---|")
        for p in sorted(resolved, key=lambda x: x["resolved_at"], reverse=True):
            out.append(f"| {p['id']} | {TIER_MEANING.get(p['tier_basis'], p['tier_basis'])} | {p['claim']} | "
                       f"**{p['status']}**：{p['outcome']} | {p['postmortem'] or '—'} |")
    else:
        out.append("无。")
    out.append("")

    out.append("## 承重假设\n")
    if assumptions:
        st = collections.Counter(a["status"] for a in assumptions)
        out.append("| 状态 | 数量 |")
        out.append("|---|---|")
        for k in ("standing", "cracking", "broken"):
            out.append(f"| {k} | {st.get(k, 0)} |")
        out.append("")
        if st.get("cracking") or st.get("broken"):
            out.append("**以下假设已出现裂痕或已被推翻，依赖它们的推导需要重做：**\n")
            out.append("| 假设 | 状态 | 什么会推翻它 | 观测信号 |")
            out.append("|---|---|---|---|")
            for a in assumptions:
                if a["status"] != "standing":
                    out.append(f"| {a['statement']} | **{a['status']}** | {a['breaks_if']} | "
                               f"{a['watch_signals'] or '（未写）'} |")
            out.append("")
        out.append("| 假设 | 层 | 什么会推翻它 | 观测信号 |")
        out.append("|---|---|---|---|")
        for a in assumptions:
            out.append(f"| {a['statement']} | {TIER_MEANING.get(a['tier'], a['tier'])} | {a['breaks_if']} | "
                       f"{a['watch_signals'] or '（未写）'} |")
    else:
        out.append("无。**承重假设清单为空意味着结构可能变成教条而无人察觉**——\n"
                   "技术路线切换（玻璃基板替代有机基板、光互联替代铜互联、CoWoS 不再是瓶颈）\n"
                   "是唯一能一次性作废积累的事件，必须显式列出并持续观察。")
    out.append("")

    store.write_text(registry.artifact_path("reports.predictions"), "\n".join(out))

    stats = {
        "predictions": len(preds), "open": len(open_), "resolved": len(resolved),
        "overdue": len(overdue), "due_soon": len(due_soon),
        "hit": sum(1 for p in resolved if p["status"] == "hit"),
        "miss": sum(1 for p in resolved if p["status"] == "miss"),
        "partial": sum(1 for p in resolved if p["status"] == "partial"),
        "assumptions": len(assumptions),
        "cracking": sum(1 for a in assumptions if a["status"] != "standing"),
    }
    if overdue:
        ctx.note(f"{len(overdue)} 条预测逾期未回填——不回填等于把错判藏起来")
    return stats
