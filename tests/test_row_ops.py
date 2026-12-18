"""行级写入的三条通道：amend / add / append-batch。

锁的性质只有一条：**判断只能从工具台进库，而工具台不许伪造校验**。
具体到每种动作：

1. `amend` 让"写错了"有正规出口——但旧值必须留下来（amendments）。
   失效模式：没有纠正路径的表，人会干脆不填，或者绕过去直接改库。
2. `add` 让结构变更不必直接改库——但枚举、必填、引用完整性、结构规则
   一条都不能少。失效模式：门只在文档里，代码里没有。
3. `append-batch` 让 26 条观测成一次调用——但单条失败不能拖垮整批。

这些都不测"能不能跑通"，而是测**该拒绝的时候真的拒绝了**，
以及拒绝之后表有没有被写了一半。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import content, tables


def _row(table: str, **kw) -> dict:
    return {c.name: kw.get(c.name, "") for c in tables.TABLES[table].cols}


NODES = [
    _row("nodes", id="n1", name="N1", layer="equipment", region="CN", listed="N"),
    _row("nodes", id="n2", name="N2", layer="memory", region="KR", listed="Y"),
]
CAPABILITIES = [
    _row("capabilities", id="cap-a", name="Cap A", kind="process", layer="memory"),
    _row("capabilities", id="cap-b", name="Cap B", kind="packaging", layer="memory"),
]
HOLDERS = [
    _row("capability_holders", id="H001", capability_id="cap-a", node_id="n1",
         role="sole", evidence="B"),
]
STATE_VARS = [
    _row("state_vars", id="SV001", date="2026-12-01", target_type="capability",
         target_id="cap-a", var="capacity", value="470", unit="千片/月",
         basis="wafer_starts", evidence="B"),
    _row("state_vars", id="SV002", date="2026-12-01", target_type="capability",
         target_id="cap-a", var="capacity", value="300", unit="万片/年",
         basis="wafer_starts", evidence="C"),
    _row("state_vars", id="SV003", date="2026-12-01", target_type="capability",
         target_id="cap-a", var="capacity", value="9", unit="% of 位元",
         basis="bits", evidence="B"),
    _row("state_vars", id="SV004", date="2026-12-01", target_type="capability",
         target_id="cap-a", var="price", value="100", unit="美元",
         basis="price", evidence="B"),
    _row("state_vars", id="SV005", date="2026-12-01", target_type="capability",
         target_id="cap-a", var="inventory", value="8", unit="周",
         basis="time", evidence="B"),
]
PREDICTIONS = [
    _row("predictions", id="P001", created="2026-12-01", tier_basis="capability",
         basis_refs="cap-a;SV001", claim="c", mechanism="m",
         horizon_date="2027-12-31", falsifier="f", confidence="medium",
         status="open"),
    _row("predictions", id="P002", created="2026-12-01", tier_basis="company",
         basis_refs="SV001", claim="c", mechanism="m",
         horizon_date="2027-12-31", falsifier="f", confidence="medium",
         status="open"),
    _row("predictions", id="P003", created="2026-12-01", tier_basis="state",
         basis_refs="SV001", claim="c", mechanism="m",
         horizon_date="2027-12-31", falsifier="f", confidence="medium",
         status="open"),
]
EDGES = [
    _row("edges", id="E001", src="n1", dst="n2", type="supply", item="x",
         subst_level="4", alt_suppliers="", evidence="B", strength="",
         strength_basis="", status="normal", source_expect="", last_verified="",
         note="", verifiability="", verify_by=""),
]
CAPABILITY_EDGES = [
    _row("capability_edges", id="CE01", src="cap-a", dst="cap-b", relation="requires",
         item="y", subst_level="3", alt_capabilities="", evidence="B",
         lead_time_months="", verifiability="", source_expect="", last_verified="",
         verify_by="", note=""),
]


class _Fixture(unittest.TestCase):
    """在临时目录里搭一张最小自洽的数据面，patch 掉 table_path。

    不往 test 环境的真实数据里写：这些用例故意制造非法行，
    写进共享数据会让后面的用例凭空多出一堆错误。
    """

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        seed = {
            "nodes": NODES, "capabilities": CAPABILITIES,
            "capability_holders": HOLDERS, "state_vars": STATE_VARS,
            "predictions": PREDICTIONS, "edges": EDGES,
            "capability_edges": CAPABILITY_EDGES,
        }
        patcher = mock.patch.object(tables, "table_path",
                                    return_value=self.dir / "store.sqlite")
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, rows in seed.items():
            tables.write_table(name, rows)

    def rows(self, table: str) -> list[dict]:
        return tables.read_table(table)

    def by_id(self, table: str, key: str) -> dict:
        key_col = tables.TABLES[table].key
        return next(r for r in self.rows(table) if r[key_col] == key)


class Amend(_Fixture):
    """纠正已写入的行，并把旧值留下来。"""

    def test_changes_value_and_records_old_value(self):
        content.amend_row("predictions", "P001", {"falsifier": "f2"},
                          reason="证伪条件写偏了", by="moss", seat="technical",
                          actor="ci-technical")
        self.assertEqual(self.by_id("predictions", "P001")["falsifier"], "f2")
        rec = self.rows("amendments")
        self.assertEqual(len(rec), 1)
        self.assertEqual(rec[0]["table"], "predictions")
        self.assertEqual(rec[0]["row_id"], "P001")
        self.assertEqual(rec[0]["column"], "falsifier")
        self.assertEqual(rec[0]["old_value"], "f")     # 旧值必须留
        self.assertEqual(rec[0]["new_value"], "f2")
        self.assertEqual(rec[0]["amended_by"], "moss")
        self.assertIn("证伪条件", rec[0]["reason"])

    def test_multiple_columns_get_one_record_each(self):
        content.amend_row("predictions", "P001", {"claim": "c2", "mechanism": "m2"},
                          reason="结论与机制都写反了", by="moss", seat="technical",
                          actor="ci-technical")
        cols = sorted(r["column"] for r in self.rows("amendments"))
        self.assertEqual(cols, ["claim", "mechanism"])
        ids = [r["id"] for r in self.rows("amendments")]
        self.assertEqual(len(set(ids)), len(ids), "修改记录 id 不能重复")

    def test_requires_reason(self):
        """没有理由的修改等于把历史抹掉——半年后没人知道为什么变。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("predictions", "P001", {"claim": "c2"}, reason="  ", by="moss",
                              seat="technical")
        self.assertIn("reason", str(ctx.exception))

    def test_requires_by(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("predictions", "P001", {"claim": "c2"}, reason="r", by="",
                              seat="technical")
        self.assertIn("by", str(ctx.exception))

    def test_noop_is_rejected(self):
        """值没变就不该留一条修改记录——那会让审计表变成噪音。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("predictions", "P001", {"claim": "c"}, reason="r", by="moss",
                              seat="technical")
        self.assertIn("相同", str(ctx.exception))

    def test_key_change_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("predictions", "P001", {"id": "P002"}, reason="r", by="moss",
                              seat="technical")
        self.assertIn("主键", str(ctx.exception))

    def test_last_verified_cannot_be_amended(self):
        """last_verified 只能经 verify 写，否则绕过「必须附摘录」。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("nodes", "n1", {"last_verified": "2026-12-12"},
                              reason="r", by="moss", seat="research")
        self.assertIn("verify", str(ctx.exception))

    def test_edges_status_must_go_through_status_log(self):
        """规则 1：状态变化走状态观测（status_log），不允许直接改结构表。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("edges", "E001", {"status": "tight"}, reason="r", by="moss",
                              seat="research")
        self.assertIn("status_log", str(ctx.exception))

    def test_reviews_are_not_amendable(self):
        """复核是 append-only 的第二意见：能改就等于允许改口。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("reviews", "RV001", {"reason": "x"}, reason="r", by="moss")
        self.assertIn("append-only", str(ctx.exception))

    def test_bad_enum_is_rejected_before_write(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("state_vars", "SV001", {"basis": "我觉得"}, reason="r", by="moss",
                              seat="technical")
        self.assertIn("枚举", str(ctx.exception))
        self.assertEqual(self.by_id("state_vars", "SV001")["basis"], "wafer_starts")

    def test_dangling_ref_is_rejected_before_write(self):
        """引用悬空等于这条判断无处可查——必须写盘前拦。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("predictions", "P001", {"basis_refs": "cap-a;E999"},
                              reason="补依据", by="moss", seat="technical")
        self.assertIn("E999", str(ctx.exception))
        self.assertEqual(self.by_id("predictions", "P001")["basis_refs"], "cap-a;SV001")

    def test_basis_refs_may_point_at_state_vars(self):
        """basis_refs 要能引用状态变量：承重假设靠的就是产能与位元序列。"""
        content.amend_row("predictions", "P001", {"basis_refs": "cap-a;SV001;SV003"},
                          reason="依据要挂到状态变量上，不要塞进正文", by="moss",
                          seat="technical", actor="ci-technical")
        self.assertEqual(self.by_id("predictions", "P001")["basis_refs"],
                         "cap-a;SV001;SV003")

    def test_untouched_columns_survive(self):
        before = dict(self.by_id("state_vars", "SV001"))
        content.amend_row("state_vars", "SV001", {"value": "480"}, reason="口径修正", by="moss",
                          seat="technical", actor="ci-technical")
        after = self.by_id("state_vars", "SV001")
        for k, value in before.items():
            if k != "value":
                self.assertEqual(after[k], value, f"{k} 不该被改动")


class SeatOwnership(_Fixture):
    """席位矩阵必须真的拦越权写入，而不只在文档里写分工。"""

    def test_missing_or_unknown_seat_is_rejected(self):
        for seat in ("", "reviewer", "architecture"):
            with self.assertRaises(content.ContentError) as ctx:
                content.set_fields("edges", "E001", {"verifiability": "disclosed"}, seat=seat)
            self.assertIn("席位", str(ctx.exception))

    def test_research_owns_research_fields_but_not_technical_fields(self):
        content.set_fields("edges", "E001",
                           {"strength": "90%", "strength_basis": "10-K",
                            "verifiability": "disclosed"}, seat="research",
                           actor="research-1")
        self.assertEqual(self.by_id("edges", "E001")["strength"], "90%")
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "E001", {"alt_suppliers": "n1"}, seat="research")
        self.assertIn("technical", str(ctx.exception))
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("edges", "E001", {"subst_level": "5"},
                              reason="r", by="r", seat="research")
        self.assertIn("technical", str(ctx.exception))

    def test_technical_can_amend_only_technical_edge_fields(self):
        content.amend_row("edges", "E001", {"subst_level": "5"},
                          reason="替代周期重判", by="tech", seat="technical",
                          actor="ci-technical")
        self.assertEqual(self.by_id("edges", "E001")["subst_level"], "5")
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("edges", "E001", {"strength": "70%"},
                              reason="r", by="tech", seat="technical")
        self.assertIn("research", str(ctx.exception))
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("shadow_edges", {"id": "S1", "src": "n1", "dst": "n2",
                                             "type": "supply", "item": "x",
                                             "evidence": "D", "status": "watch"},
                            seat="technical")
        self.assertIn("research", str(ctx.exception))

    def test_research_owns_l1_whole_row_and_cannot_write_l0(self):
        content.amend_row("capability_holders", "H001", {"role": "primary"},
                          reason="改为主供", by="res", seat="research",
                          actor="research-1")
        content.set_fields("capability_holders", "H001",
                           {"share": "40%", "share_basis": "10-K"}, seat="research",
                           actor="research-1")
        self.assertEqual(self.by_id("capability_holders", "H001")["share"], "40%")
        with self.assertRaises(content.ContentError) as ctx:
            content.amend_row("capability_holders", "H001", {"share": "10%"},
                              reason="r", by="tech", seat="technical")
        self.assertIn("research", str(ctx.exception))
        with self.assertRaises(content.ContentError):
            content.add_row("capability_holders", {"id": "H2", "capability_id": "cap-a",
                                                   "node_id": "n2", "role": "primary",
                                                   "evidence": "B"}, seat="technical")
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("capability_edges", "CE01", {"lead_time_months": "12"},
                               seat="research")
        self.assertIn("technical", str(ctx.exception))

    def test_verifiability_on_l0_belongs_to_research(self):
        content.set_fields("capability_edges", "CE01", {"verifiability": "disclosed"},
                           seat="research", actor="research-1")
        self.assertEqual(self.by_id("capability_edges", "CE01")["verifiability"], "disclosed")
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("capability_edges", "CE01", {"verifiability": "opaque"},
                               seat="technical")
        self.assertIn("research", str(ctx.exception))

    def test_state_vars_are_split_by_var(self):
        content.amend_row("state_vars", "SV001", {"value": "480"},
                          reason="修正", by="tech", seat="technical",
                          actor="ci-technical")
        with self.assertRaises(content.ContentError):
            content.amend_row("state_vars", "SV001", {"value": "481"},
                              reason="r", by="res", seat="research")
        content.amend_row("state_vars", "SV004", {"value": "110"},
                          reason="修正", by="res", seat="research",
                          actor="research-1")
        with self.assertRaises(content.ContentError):
            content.amend_row("state_vars", "SV004", {"value": "111"},
                              reason="r", by="tech", seat="technical")
        # inventory 两席共写
        content.amend_row("state_vars", "SV005", {"value": "9"},
                          reason="修正", by="tech", seat="technical",
                          actor="ci-technical")
        content.amend_row("state_vars", "SV005", {"value": "10"},
                          reason="修正", by="res", seat="research",
                          actor="research-1")
        self.assertEqual(self.by_id("state_vars", "SV005")["value"], "10")

    def test_predictions_are_split_by_tier_basis(self):
        content.amend_row("predictions", "P001", {"claim": "c2"},
                          reason="r", by="tech", seat="technical",
                          actor="ci-technical")
        with self.assertRaises(content.ContentError):
            content.amend_row("predictions", "P001", {"claim": "c3"},
                              reason="r", by="res", seat="research")
        content.amend_row("predictions", "P002", {"claim": "c2"},
                          reason="r", by="res", seat="research",
                          actor="research-1")
        with self.assertRaises(content.ContentError):
            content.amend_row("predictions", "P002", {"claim": "c3"},
                              reason="r", by="tech", seat="technical")
        # state 跨层两席共写
        content.amend_row("predictions", "P003", {"claim": "c2"},
                          reason="r", by="tech", seat="technical",
                          actor="ci-technical")
        content.amend_row("predictions", "P003", {"claim": "c3"},
                          reason="r", by="res", seat="research",
                          actor="research-1")

    def test_cannot_move_prediction_into_another_seat_by_amending_tier(self):
        with self.assertRaises(content.ContentError):
            content.amend_row("predictions", "P001", {"tier_basis": "company"},
                              reason="r", by="tech", seat="technical")
        self.assertEqual(self.by_id("predictions", "P001")["tier_basis"], "capability")

    def test_annotation_fields_are_public(self):
        content.set_fields("edges", "E001", {"source_expect": "年报"}, seat="research",
                           actor="research-1")
        self.assertEqual(self.by_id("edges", "E001")["source_expect"], "年报")
        content.set_fields("edges", "E001", {"note": "待补充"}, seat="technical",
                           actor="ci-technical")
        self.assertEqual(self.by_id("edges", "E001")["note"], "待补充")
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "E001", {"note": "宏观越权"}, seat="macro")
        self.assertIn("note", str(ctx.exception))

    def test_set_never_overwrites_existing_value(self):
        content.set_fields("edges", "E001", {"verifiability": "disclosed"}, seat="research",
                           actor="research-1")
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "E001", {"verifiability": "opaque"}, seat="research")
        self.assertIn("amend", str(ctx.exception))
        self.assertEqual(self.by_id("edges", "E001")["verifiability"], "disclosed")

    def test_reviews_cannot_use_generic_append(self):
        with self.assertRaises(content.ContentError):
            content.append_row("reviews", {"id": "RV999"}, seat="research")


class Add(_Fixture):
    """结构新增：门必须在代码里，而不是在文档里。"""

    def _cap(self, **kw):
        values = {"id": "cap-c", "name": "Cap C", "kind": "packaging",
                  "layer": "memory", **kw}
        return content.add_row("capabilities", values, seat="technical",
                               actor="ci-technical")

    def test_adds_row(self):
        self._cap()
        self.assertEqual(self.by_id("capabilities", "cap-c")["kind"], "packaging")

    def test_duplicate_id_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            self._cap(id="cap-a")
        self.assertIn("已存在", str(ctx.exception))

    def test_missing_required_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("capabilities", {"id": "cap-d", "name": "D"}, seat="technical")
        self.assertIn("必填", str(ctx.exception))

    def test_bad_enum_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            self._cap(kind="说不上来")
        self.assertIn("枚举", str(ctx.exception))

    def test_dangling_ref_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("capability_edges", {
                "id": "CE99", "src": "cap-a", "dst": "cap-none",
                "relation": "requires", "item": "x", "subst_level": "3",
                "evidence": "B"}, seat="technical")
        self.assertIn("cap-none", str(ctx.exception))

    def test_self_loop_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("capability_edges", {
                "id": "CE98", "src": "cap-a", "dst": "cap-a",
                "relation": "requires", "item": "x", "subst_level": "3",
                "evidence": "B"}, seat="technical")
        self.assertIn("自环", str(ctx.exception))

    def test_substitutes_with_high_subst_level_is_rejected(self):
        """替代关系标"几乎不可替代"自相矛盾，会污染单点判定。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("capability_edges", {
                "id": "CE97", "src": "cap-a", "dst": "cap-b",
                "relation": "substitutes", "item": "x", "subst_level": "5",
                "evidence": "B"}, seat="technical")
        self.assertIn("不可替代性", str(ctx.exception))

    def test_shadow_evidence_cannot_enter_core_table(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("edges", {
                "id": "E999", "src": "n1", "dst": "n2", "type": "supply",
                "item": "x", "subst_level": "3", "evidence": "D", "status": "normal"},
                seat="research")
        self.assertIn("影子", str(ctx.exception))

    def test_core_evidence_cannot_enter_shadow_table(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("shadow_edges", {
                "id": "S99", "src": "n1", "dst": "n2", "type": "supply",
                "item": "x", "evidence": "A", "status": "watch"}, seat="research")
        self.assertIn("D/E", str(ctx.exception))

    def test_second_sole_holder_is_rejected(self):
        """同一能力只能有一个唯一来源：两个 sole 会让单点判定翻转。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("capability_holders", {
                "id": "H002", "capability_id": "cap-a", "node_id": "n2",
                "role": "sole", "evidence": "B"}, seat="research")
        self.assertIn("sole", str(ctx.exception))

    def test_non_structural_table_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("state_vars", {"id": "SV999"}, seat="technical")
        self.assertIn("不支持结构新增", str(ctx.exception))

    def test_share_without_basis_is_rejected(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.add_row("capability_holders", {
                "id": "H003", "capability_id": "cap-b", "node_id": "n2",
                "role": "primary", "share": "30%", "evidence": "B"}, seat="research")
        self.assertIn("share_basis", str(ctx.exception))


class AppendBatch(_Fixture):
    def _item(self, i: int, **kw) -> dict:
        base = {"table": "state_vars", "seat": "technical", "id": f"SV9{i:02d}", "date": "2026-12-02",
                "target_type": "capability", "target_id": "cap-a", "var": "capacity",
                "value": "1", "unit": "片", "basis": "wafer_starts", "evidence": "B",
                "actor": "ci-technical"}
        return {**base, **kw}

    def test_partial_failure_does_not_abort_the_batch(self):
        """单条失败不整批回滚——否则要重跑前面所有条。"""
        results = content.append_batch([
            self._item(1),
            self._item(2, basis="乱填"),
            self._item(3),
        ])
        self.assertEqual([r["ok"] for r in results], [True, False, True])
        self.assertIn("枚举", results[1]["error"])
        ids = {r["id"] for r in self.rows("state_vars")}
        self.assertTrue({"SV901", "SV903"} <= ids)
        self.assertNotIn("SV902", ids, "失败的一条不能留下半截行")

    def test_missing_table_field_is_reported(self):
        results = content.append_batch([{"id": "SV999"}])
        self.assertFalse(results[0]["ok"])
        self.assertIn("table", results[0]["error"])

    def test_writes_all_rows_in_one_pass(self):
        results = content.append_batch([self._item(i) for i in range(1, 4)])
        self.assertTrue(all(r["ok"] for r in results))
        self.assertEqual(len(self.rows("state_vars")), 8)


class StateGroups(_Fixture):
    def test_groups_by_basis_and_flags_multi_valued(self):
        groups = content.state_groups("cap-a", "capacity")
        by_basis = {g["basis"]: g for g in groups}
        self.assertEqual(set(by_basis), {"wafer_starts", "bits"})
        # SV001 470 千片/月 与 SV002 300 万片/年 同口径不同值：必须挂出来给人判
        self.assertTrue(by_basis["wafer_starts"]["multi_valued"])
        self.assertFalse(by_basis["bits"]["multi_valued"])

    def test_unknown_target_returns_nothing(self):
        self.assertEqual(content.state_groups("no-such-target"), [])


if __name__ == "__main__":
    unittest.main()
