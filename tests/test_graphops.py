"""图算法口径。这些函数是纯的，因此可以脱离数据直接验证口径。

方向约定：src 上游 -> dst 下游。
路径不可替代度 = 路径上各边 subst_level 的最小值（木桶短板）。
割边判定在"关系对"粒度进行，同对多条边视为一体。
"""
from __future__ import annotations

import unittest

from ic import graphops


def E(src, dst, subst=3, **over):
    return {"src": src, "dst": dst, "subst_level": subst, **over}


class BuildGraph(unittest.TestCase):
    def test_same_pair_keeps_highest_subst(self):
        """同一关系对多条边时，邻接表取最高 subst_level。

        失效模式：取最后一条，同一对里"有一条不可替代"的信息被弱边覆盖，
        单点候选随之漏报。
        """
        g = graphops.build_graph([E("a", "b", 2), E("a", "b", 5), E("a", "b", 3)])
        self.assertEqual(g["a"]["b"], 5)

    def test_direction_is_preserved(self):
        g = graphops.build_graph([E("up", "down")])
        self.assertIn("down", g["up"])
        self.assertNotIn("up", g.get("down", {}))


class Downstream(unittest.TestCase):
    def test_hop_count(self):
        g = graphops.build_graph([E("a", "b"), E("b", "c"), E("a", "d")])
        d = graphops.downstream(g, "a")
        self.assertEqual(d, {"b": 1, "c": 2, "d": 1})

    def test_start_node_excluded(self):
        g = graphops.build_graph([E("a", "b")])
        self.assertNotIn("a", graphops.downstream(g, "a"))

    def test_cycle_terminates(self):
        """有环图不能死循环。真实数据里 compat 边与双向持股都可能成环。"""
        g = graphops.build_graph([E("a", "b"), E("b", "a")])
        self.assertEqual(graphops.downstream(g, "a"), {"b": 1})


class PairBridges(unittest.TestCase):
    def test_direct_only_edge_is_bridge(self):
        g = graphops.build_graph([E("a", "b")])
        self.assertEqual(graphops.pair_bridges(g, [("a", "b")]), [("a", "b", True)])

    def test_alternate_path_breaks_bridge(self):
        """有替代路径就不是割边。

        失效模式：只在直接边上判割边，会把"有替代供应商"的关系误报为单点。
        """
        g = graphops.build_graph([E("a", "b"), E("a", "c"), E("c", "b")])
        self.assertEqual(graphops.pair_bridges(g, [("a", "b")]), [("a", "b", False)])

    def test_whole_pair_removed_not_single_edge(self):
        """割边判定在关系对粒度：去掉 src->dst 的全部直接边。

        失效模式：只去掉一条，同对另一条边仍连通，割边被误判为非割边。
        """
        g = graphops.build_graph([E("a", "b"), E("a", "b")])
        self.assertEqual(graphops.pair_bridges(g, [("a", "b")]), [("a", "b", True)])

    def test_bridge_is_directional(self):
        """割边判定带方向：a->b 有替代路径，不代表 b->a 有。"""
        g = graphops.build_graph([E("a", "b"), E("a", "c"), E("c", "b")])
        res = {(u, v): br for u, v, br in graphops.pair_bridges(g, [("a", "b"), ("b", "a")])}
        self.assertFalse(res[("a", "b")])
        self.assertTrue(res[("b", "a")])


class Betweenness(unittest.TestCase):
    def test_chain_middle_has_highest(self):
        g = graphops.build_graph([E("a", "b"), E("b", "c")])
        bc = graphops.betweenness(g, ["a", "b", "c"])
        self.assertGreater(bc["b"], bc["a"])
        self.assertGreater(bc["b"], bc["c"])

    def test_normalized_range(self):
        """归一化后必须落在 [0,1]。

        失效模式：未归一化的介数随图规模增长，跨版本无法比较枢纽排名。
        """
        g = graphops.build_graph([E("a", "b"), E("b", "c"), E("c", "d")])
        bc = graphops.betweenness(g, ["a", "b", "c", "d"])
        for v, x in bc.items():
            self.assertGreaterEqual(x, 0.0, v)
            self.assertLessEqual(x, 1.0, v)

    def test_isolated_nodes_are_safe(self):
        """孤立节点不能导致除零。真实数据里有大量无边节点。"""
        bc = graphops.betweenness({}, ["a", "b"])
        self.assertEqual(bc, {"a": 0.0, "b": 0.0})


class NonFlowTypesExcluded(unittest.TestCase):
    """compat（能用）与 capital（投钱）都不参与任何拓扑推断——这条必须在算法层可验证。

    失效模式：把"模型适配某芯片"当成供给依赖，会推出"某国产 GPU 断供 -> 模型公司失联"；
    把股权投资当供给依赖，会推出"股东撤资 -> 被投公司断料"。两者都不发生物料流动。
    """

    def test_non_flow_excluded_by_caller(self):
        """调用方（topology 能力）负责过滤；这里验证过滤后口径正确。"""
        from ic import tables

        edges = [
            E("gpu", "model", 5, type="compat"),
            E("investor", "co", 4, type="capital"),
            E("fab", "gpu", 4, type="supply"),
        ]
        flow = [e for e in edges if e["type"] not in tables.buckets()["non_flow_types"]]
        g = graphops.build_graph(flow)
        self.assertNotIn("model", g.get("gpu", {}), "compat 边不得进入拓扑图")
        self.assertNotIn("co", g.get("investor", {}), "capital 边不得进入拓扑图")
        self.assertIn("gpu", g["fab"])


class SinglePointGroups(unittest.TestCase):
    """单点按能力归组，不按边计数。

    失效模式：把同一个上游对 N 个客户的 N 条边当成 N 个单点，排序时
    "客户多的上游"自动置顶——用客户数量冒充关键性，与"链长当关键性"同源。
    """

    def test_same_capability_is_one_breakpoint(self):
        edges = [
            E("asml", "tsmc", 5, id="E1", item="EUV 光刻机", alt_suppliers=""),
            E("asml", "intel", 5, id="E2", item="EUV 光刻机", alt_suppliers=""),
        ]
        groups = graphops.single_point_groups(edges)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["consumers"], ["tsmc", "intel"])
        self.assertEqual(groups[0]["edge_ids"], ["E1", "E2"])

    def test_alt_union_applies_to_whole_group(self):
        """替代关系挂在能力上，不会只对某个客户成立：一条登记即整组退出。"""
        edges = [
            E("sk", "nvidia", 4, id="E1", item="HBM", alt_suppliers="micron;samsung"),
            E("sk", "amd", 4, id="E2", item="HBM", alt_suppliers=""),
        ]
        groups = graphops.single_point_groups(edges)
        self.assertEqual(groups[0]["alt_suppliers"], ["micron", "samsung"])

    def test_different_item_stays_separate(self):
        """item 不同 = 不同能力。同为台积电，代工与封装不能合并。"""
        edges = [
            E("tsmc", "nvidia", 4, id="E1", item="先进制程晶圆代工", alt_suppliers=""),
            E("tsmc", "nvidia", 5, id="E2", item="CoWoS 先进封装", alt_suppliers=""),
        ]
        self.assertEqual(len(graphops.single_point_groups(edges)), 2)

    def test_threshold_excludes_substitutable(self):
        edges = [E("a", "b", 3, id="E1", item="x", alt_suppliers="")]
        self.assertEqual(graphops.single_point_groups(edges), [])

    def test_group_id_is_stable_and_order_independent(self):
        """group_id 必须与输入顺序无关，否则重跑会产生无意义 diff。"""
        a = E("asml", "tsmc", 5, id="E1", item="EUV 光刻机", alt_suppliers="")
        b = E("asml", "intel", 5, id="E2", item="EUV 光刻机", alt_suppliers="")
        self.assertEqual(
            graphops.single_point_groups([a, b])[0]["group_id"],
            graphops.single_point_groups([b, a])[0]["group_id"],
        )


if __name__ == "__main__":
    unittest.main()
