"""表结构守卫：验证"该硬失败的时候真的会硬失败"。

这个项目最贵的资产是"不许静默错位"这条纪律。测试要证明的是：
一旦表头错位、列数不符、枚举非法、引用悬空，read_table / validate 会拒绝继续——
而不是产出一份看起来正常的错数据。历史上真的踩过：多一个逗号导致
status 与 source_expect 互换，整份分桶结论全错而无人察觉。
"""
from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import tables


class ReadTableGuards(unittest.TestCase):
    """read_table 的硬失败：表结构不符必须拒绝；缺库/缺表返回空表由 validate 报。"""

    def _db_with_columns(self, cols: list[str], table: str = "edges") -> Path:
        d = Path(tempfile.mkdtemp())
        p = d / "store.sqlite"
        con = sqlite3.connect(p)
        ddl = ", ".join(f'"{c}" TEXT NOT NULL DEFAULT \'\'' for c in cols)
        con.execute(f'CREATE TABLE "{table}" ({ddl})')
        con.commit()
        con.close()
        return p

    def test_schema_mismatch_is_hard_failure(self):
        """表结构与声明不一致必须拒绝，不能"按名字取列"凑合读。

        失效模式：若按列名取值，声明里没有的列会被忽略、顺序错位会被名字掩盖，
        于是"少几列"这类错误变成静默的数据错位。
        """
        p = self._db_with_columns(["id", "src", "dst"])  # 远少于声明的 16 列
        with mock.patch.object(tables, "table_path", return_value=p), \
             self.assertRaises(SystemExit) as cm:
            tables.read_table("edges")
        self.assertIn("表结构与声明不一致", str(cm.exception))

    def test_column_count_mismatch_is_hard_failure(self):
        """缺列的旧表必须拒绝读取。

        失效模式：某列缺失或被改名，后续按位置/名字取值就会错位，
        分桶结论全错，且不会报任何错。
        """
        header = tables.TABLES["edges"].header
        p = self._db_with_columns(header[:-1])
        with mock.patch.object(tables, "table_path", return_value=p), \
             self.assertRaises(SystemExit) as cm:
            tables.read_table("edges")
        self.assertIn("表结构与声明不一致", str(cm.exception))

    def test_missing_db_returns_empty_not_crash(self):
        """库不存在返回空列表，由 validate 的表存在守卫统一报错。

        这里是刻意的分工：read_table 只管读，validate 管"空是否合法"。
        混在一起会让"尚未策展"与"表被截断"无法区分。
        """
        with mock.patch.object(tables, "table_path", return_value=Path("/nonexistent/x.sqlite")):
            self.assertEqual(tables.read_table("edges"), [])

    def test_values_are_stripped(self):
        """单元格首尾空格必须去掉。

        失效模式：' A' 与 'A' 被当成两个枚举值，引用校验报"不存在"，
        而人眼看数据完全正常。
        """
        header = tables.TABLES["nodes"].header
        row = dict.fromkeys(header, "")
        row.update(id="  asml  ", name="ASML", layer=" equipment ",
                   region="荷兰", listed="Y")
        p = self._db_with_columns(header, table="nodes")
        with mock.patch.object(tables, "table_path", return_value=p):
            tables.write_table("nodes", [row])
            rows = tables.read_table("nodes")
        self.assertEqual(rows[0]["id"], "asml")
        self.assertEqual(rows[0]["layer"], "equipment")


class ValidateGuards(unittest.TestCase):
    """validate 的语义守卫：必填、枚举、引用、主键重复、空表。"""

    def setUp(self):
        self.E = tables.enums()
        self.empty = {n: [] for n in tables.TABLES}

    def _nodes_row(self, **over) -> dict:
        row = {c.name: "" for c in tables.TABLES["nodes"].cols}
        row.update(id="asml", name="ASML", layer="equipment", region="荷兰", listed="Y")
        row.update(over)
        return row

    def _edges_row(self, **over) -> dict:
        row = {c.name: "" for c in tables.TABLES["edges"].cols}
        row.update(id="e1", src="asml", dst="tsmc", type="supply", item="EUV",
                   subst_level="5", evidence="A", status="normal")
        row.update(over)
        return row

    def _validate(self, data: dict) -> tuple[list[str], list[str]]:
        """validate 会先跑 framework 校验并检查表存在性，这里隔离掉。"""
        with mock.patch.object(tables, "validate_framework", return_value=([], [])), \
             mock.patch.object(tables, "table_exists", return_value=True):
            return tables.validate(data)

    def test_missing_required_column_is_error(self):
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row(name="")]  # name 必填但为空
        data["edges"] = [self._edges_row()]
        errors, _ = self._validate(data)
        self.assertTrue(any("必填列 name 为空" in e for e in errors), errors)

    def test_illegal_enum_is_error(self):
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row(layer="wafer")]  # 不在 layer 枚举里
        data["edges"] = [self._edges_row()]
        errors, _ = self._validate(data)
        self.assertTrue(any("不在枚举 layer" in e for e in errors), errors)

    def test_dangling_reference_is_error(self):
        """引用不存在的节点必须报错。

        失效模式：src 拼错成 'asml2'，图里就凭空多出一个孤立节点，
        拓扑分析照跑不误，割边数量随之失真。
        """
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row()]
        data["edges"] = [self._edges_row(src="asml2")]
        errors, _ = self._validate(data)
        self.assertTrue(any("引用不存在的 nodes.id: 'asml2'" in e for e in errors), errors)

    def test_multi_value_reference_checks_each_item(self):
        """alt_suppliers 是 '; ' 分隔的多值引用，必须逐个校验。

        失效模式：只校验整串，'asml; typo' 会被当成一个整体去匹配，
        于是拼错的替代供应商静默通过——而这张表正是单点判定的依据。
        """
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row(), self._nodes_row(id="tsmc", name="TSMC")]
        data["edges"] = [self._edges_row(dst="tsmc", alt_suppliers="asml; typo")]
        errors, _ = self._validate(data)
        self.assertTrue(any("'typo'" in e for e in errors), errors)

    def test_duplicate_primary_key_is_error(self):
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row(), self._nodes_row()]
        data["edges"] = [self._edges_row()]
        errors, _ = self._validate(data)
        self.assertTrue(any("主键 id 重复" in e for e in errors), errors)

    def test_empty_core_table_is_error(self):
        """核心表为空必须硬失败。

        失效模式：edges 表被清空，若放行，下游会基于"零条边"
        产出"没有单点、没有割边"的报告——一份彻底错误但格式完好的结论。
        """
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row()]
        errors, _ = self._validate(data)
        self.assertTrue(any("[edges] 表为空" in e for e in errors), errors)

    def test_empty_optional_table_is_warning_only(self):
        """非核心表为空只警告：能力依赖尚未策展是合法状态。"""
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row()]
        data["edges"] = [self._edges_row()]
        errors, warns = self._validate(data)
        self.assertFalse([e for e in errors if "capabilities" in e], errors)
        self.assertTrue(any("[capabilities] 表为空" in w for w in warns), warns)

    def test_non_integer_in_int_column_is_error(self):
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row()]
        data["edges"] = [self._edges_row(subst_level="high")]
        errors, _ = self._validate(data)
        self.assertTrue(any("subst_level 应为整数" in e for e in errors), errors)

    def _prediction(self, **over) -> dict:
        row = {c.name: "" for c in tables.TABLES["predictions"].cols}
        row.update(id="P001", created="2026-12-01", tier_basis="capability",
                   basis_refs="hbm", claim="c", mechanism="m",
                   horizon_date="2027-12-31", falsifier="f",
                   confidence="medium", status="open")
        row.update(over)
        return row

    def test_ref_any_accepts_any_of_the_universe(self):
        """basis_refs 可以指向能力 / 状态变量 / 持有关系 —— 引用宇宙是并集。

        失效模式（启用前）：depends_on_refs 完全不校验，写进去的 id 是不是
        存在没人知道。承重假设 A001 靠的正是一批状态变量，引用悬空时
        「这条假设凭什么成立」就永久丢失了。
        """
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row()]
        data["edges"] = [self._edges_row(dst="asml", src="asml")]
        data["capabilities"] = [{**{c.name: "" for c in tables.TABLES["capabilities"].cols},
                                 "id": "hbm", "name": "HBM", "kind": "process",
                                 "layer": "memory"}]
        data["state_vars"] = [{**{c.name: "" for c in tables.TABLES["state_vars"].cols},
                               "id": "SV001", "date": "2026-12-01",
                               "target_type": "capability", "target_id": "hbm",
                               "var": "capacity", "value": "470",
                               "basis": "wafer_starts", "evidence": "B"}]
        data["predictions"] = [self._prediction(basis_refs="hbm;SV001")]
        errors, _ = self._validate(data)
        self.assertFalse([e for e in errors if "basis_refs" in e], errors)

    def test_ref_any_rejects_unknown_id(self):
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row()]
        data["edges"] = [self._edges_row(dst="asml", src="asml")]
        data["predictions"] = [self._prediction(basis_refs="hbm;H999")]
        errors, _ = self._validate(data)
        self.assertTrue(any("H999" in e and "basis_refs" in e for e in errors), errors)

    def test_status_log_mismatch_is_warning(self):
        """edges.status 与最新日志不一致只警告。

        刻意如此：日志是 append-only 的历史，人可能正在过渡一条边的状态。
        但派生库会以日志为准，所以必须提示。
        """
        data = dict(self.empty)
        data["nodes"] = [self._nodes_row(), self._nodes_row(id="tsmc", name="TSMC")]
        data["edges"] = [self._edges_row(dst="tsmc", status="normal")]
        data["status_log"] = [{
            "date": "2026-12-01", "edge_id": "e1", "status": "tight",
            "trigger": "", "source_url": "", "note": "",
        }]
        _, warns = self._validate(data)
        self.assertTrue(any("与最新日志" in w for w in warns), warns)


class FrameworkConsistency(unittest.TestCase):
    """framework.json 必须与 TABLES / enums.json / verify_queue 实现一致。

    失效模式：前端展示的框架与实际口径漂移，页面会一本正经地
    展示一套不存在的优先级公式——比没有框架更糟。
    """

    def test_framework_is_consistent(self):
        errors, warns = tables.validate_framework()
        self.assertEqual(errors, [], f"framework.json 与真源不一致: {errors}")
        self.assertEqual(warns, [], warns)

    def test_every_table_belongs_to_exactly_one_tier(self):
        F = tables.framework()
        claimed = [t for tier in F["tiers"] for t in tier.get("tables", [])]
        self.assertEqual(sorted(claimed), sorted(tables.TABLES),
                         "表与 tier 的归属必须一一对应")
        self.assertEqual(len(claimed), len(set(claimed)), "表被重复归属")

    def test_field_notes_must_point_to_real_column(self):
        """field_notes 的键写错必须硬失败。

        失效模式：空列的口径说明因为键名拼错而静默消失，前端只剩一串
        没有意义的「0 / 110」——说明还在，只是永远不显示。
        """
        F = dict(tables.framework())
        F["field_notes"] = {"edges.no_such_column": "说明"}
        with mock.patch.object(tables, "framework", return_value=F):
            errors, _ = tables.validate_framework()
        self.assertTrue(any("field_notes" in e for e in errors), errors)


class CurrentDataPasses(unittest.TestCase):
    """真实数据必须通过校验——这是 CI 的底线断言。"""

    def test_real_data_has_no_errors(self):
        data = tables.load_all()
        errors, _ = tables.validate(data)
        self.assertEqual(errors, [], f"当前策展数据存在结构错误: {errors[:10]}")

    def test_no_evidence_leak_into_core(self):
        """D/E 级证据不得出现在核心表。

        失效模式：研报口径的边混进 edges 表，被当成可核验关系参与传导。
        """
        data = tables.load_all()
        B = tables.buckets()
        for e in data["edges"]:
            self.assertIn(e["evidence"], B["core_evidence"],
                          f"核心边 {e['id']} 使用了 {e['evidence']} 级证据，应在 shadow_edges")
        for s in data["shadow_edges"]:
            self.assertIn(s["evidence"], B["shadow_evidence"],
                          f"影子边 {s['id']} 使用了 {s['evidence']} 级证据，应升级到核心表")


if __name__ == "__main__":
    unittest.main()
