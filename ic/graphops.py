"""图算法库。纯函数，无 IO。

口径（与 README 一致）：
- 方向：src 上游 -> dst 下游，物料/技术/资金顺向流动。
- 割边判定在"关系对"粒度进行，同对多条边视为一体。

已删除 `best_bottleneck`（max-min 路径瓶颈）：它随链长单调偏高，会把链长当关键性，
且生产代码零调用。关键性排序一律用 `single_point_groups`。
"""
from __future__ import annotations

import collections
import hashlib


def build_graph(edges: list[dict]) -> dict[str, dict[str, int]]:
    """邻接表：g[src][dst] = 该关系对中最高的 subst_level。"""
    g: dict[str, dict[str, int]] = collections.defaultdict(dict)
    for e in edges:
        s = int(e["subst_level"])
        if s > g[e["src"]].get(e["dst"], -1):
            g[e["src"]][e["dst"]] = s
    return g


def downstream(g, start: str) -> dict[str, int]:
    """从 start 出发可达的下游节点及其跳数。"""
    seen = {start: 0}
    q = collections.deque([start])
    while q:
        u = q.popleft()
        for v in g.get(u, {}):
            if v not in seen:
                seen[v] = seen[u] + 1
                q.append(v)
    seen.pop(start, None)
    return seen


def pair_bridges(g, pairs) -> list[tuple[str, str, bool]]:
    """关系对是否为割边：去掉 src->dst 全部直接边后，dst 能否仍从 src 到达。"""
    res = []
    for u, v in pairs:
        seen = {u}
        q = collections.deque([u])
        while q:
            x = q.popleft()
            for y in g.get(x, {}):
                if x == u and y == v:
                    continue
                if y not in seen:
                    seen.add(y)
                    q.append(y)
        res.append((u, v, v not in seen))
    return res


def single_point_groups(edges, threshold: int = 4, alt_field: str = "alt_suppliers") -> list[dict]:
    """按「上游节点 + 依赖内容」把单点候选归并成组。

    单点判定针对的是**能力**，不是合同：同一个上游把同一样东西卖给 3 个客户，
    是 1 个断点、3 个受害者，不是 3 个单点。按边计数会让客户多的上游自动排到
    前面——用客户数量冒充关键性，与"链长当关键性"是同一类错误。

    归并键 = (src, item)。`item` 就是该上游供给的能力，文案改动会生成新组，
    因此 item 应当描述能力而非合同（"先进制程晶圆代工"，不是"给 A 的订单"）。

    `alt_field` 取组内并集：组内任一条边登记了替代来源，整组即不再是
    单点候选——替代关系挂在能力上，不会只对某个客户成立。
    公司关系用 `alt_suppliers`（替代公司），能力依赖用 `alt_capabilities`（替代能力）。
    """
    groups: dict[tuple[str, str], dict] = {}
    for e in edges:
        if int(e["subst_level"]) < threshold:
            continue
        key = (e["src"], e["item"])
        g = groups.setdefault(key, {
            "src": e["src"],
            "item": e["item"],
            "subst_level": int(e["subst_level"]),
            "consumers": [],
            "edge_ids": [],
            "alt": set(),
        })
        g["subst_level"] = max(g["subst_level"], int(e["subst_level"]))
        if e["dst"] not in g["consumers"]:
            g["consumers"].append(e["dst"])
        g["edge_ids"].append(e["id"])
        for alt in str(e.get(alt_field) or "").split(";"):
            if alt.strip():
                g["alt"].add(alt.strip())

    out = []
    for (src, item), g in groups.items():
        digest = hashlib.sha1(item.encode("utf-8")).hexdigest()[:6]
        out.append({
            "group_id": f"{src}-{digest}",
            "src": src,
            "item": item,
            "subst_level": g["subst_level"],
            "consumers": g["consumers"],
            "edge_ids": g["edge_ids"],
            "alt_suppliers": sorted(g["alt"]),
        })
    # 不可替代性优先，其次受影响面（客户数），最后按 id 稳定排序
    return sorted(out, key=lambda x: (-x["subst_level"], -len(x["consumers"]), x["group_id"]))


def betweenness(g, nodes) -> dict[str, float]:
    """Brandes 介数中心性，有向无权图，已归一化。"""
    bc = dict.fromkeys(nodes, 0.0)
    for s in nodes:
        stack: list[str] = []
        pred = {v: [] for v in nodes}
        sigma = dict.fromkeys(nodes, 0.0)
        sigma[s] = 1.0
        dist = {s: 0}
        q = collections.deque([s])
        while q:
            v = q.popleft()
            stack.append(v)
            for w in g.get(v, {}):
                if w not in dist:
                    dist[w] = dist[v] + 1
                    q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)
        delta = dict.fromkeys(nodes, 0.0)
        while stack:
            w = stack.pop()
            for v in pred[w]:
                delta[v] += sigma[v] / sigma[w] * (1 + delta[w])
            if w != s:
                bc[w] += delta[w]
    n = len(nodes)
    if n > 2:
        bc = {k: v / ((n - 1) * (n - 2)) for k, v in bc.items()}
    return bc
