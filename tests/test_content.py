"""内容操作（ic/content.py）与工作台（ic/desk.py）的行为锁定。

这些函数直接改判断资产，而仓外数据没有版本历史——写错就是永久损失。
测试覆盖三条最容易出事的路径：
  1. merge_note 绝不能覆盖已有策展内容（历史上真丢过 54 条 note）。
  2. 核验写回不能因为条目已移出队列就拒绝修订。
  3. 候选判决的落点完整性——没落点的判决等于没判。
"""
from __future__ import annotations

import unittest

from ic import content


class MergeNote(unittest.TestCase):
    def test_preserves_existing_curation(self):
        """原有判断必须保留——这是修掉的那个 bug。

        失效模式：早期实现 `note = excerpt`，核验第一条边就把
        「三星在产机型为低 NA EUV」这类不可再生的判断抹掉了。
        """
        old = "三星在产机型为低 NA EUV；与 E001/E003 同属 ASML 唯一供应"
        out = content.merge_note(old, "Samsung 年报原文摘录", "Moss", "2026-12-06")
        self.assertIn(old, out)
        self.assertIn("Samsung 年报原文摘录", out)
        self.assertIn("2026-12-06", out)
        self.assertIn("Moss", out)

    def test_empty_note_gets_single_entry(self):
        out = content.merge_note("", "摘录", "Moss", "2026-12-06")
        self.assertEqual(out.count("\n"), 0)
        self.assertTrue(out.startswith("[核验 2026-12-06"))

    def test_same_day_replaces_not_appends(self):
        """同一天重复核验替换当天那行，不无限追加。"""
        out = content.merge_note("", "第一次", "Moss", "2026-12-06")
        out = content.merge_note(out, "第二次", "Moss", "2026-12-06")
        self.assertIn("第二次", out)
        self.assertNotIn("第一次", out)
        self.assertEqual(len(out.splitlines()), 1)

    def test_different_days_accumulate(self):
        out = content.merge_note("", "第一次", "Moss", "2026-12-06")
        out = content.merge_note(out, "第二次", "Moss", "2027-01-15")
        self.assertEqual(len(out.splitlines()), 2)
        self.assertIn("第一次", out)
        self.assertIn("第二次", out)

    def test_reviewer_optional(self):
        out = content.merge_note("", "摘录", "", "2026-12-06")
        self.assertNotIn("·", out)

    def test_blank_lines_dropped(self):
        out = content.merge_note("第一行\n\n\n第二行", "摘录", "Moss", "2026-12-06")
        self.assertEqual(len(out.splitlines()), 3)


class VerifyValidation(unittest.TestCase):
    """校验必须在写任何数据之前失败——写一半比不写更糟。"""

    def test_promote_requires_excerpt(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", "E001", "promote", "   ", "Moss", seat="research")
        self.assertIn("摘录", str(ctx.exception))

    def test_requires_reviewer(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", "E001", "promote", "摘录", "  ", seat="research")
        self.assertIn("核验人", str(ctx.exception))

    def test_unknown_decision_rejected(self):
        with self.assertRaises(content.ContentError):
            content.verify("company", "E001", "upgrade", "摘录", "Moss", seat="research")

    def test_unknown_layer_rejected(self):
        with self.assertRaises(content.ContentError):
            content.verify("L9", "E001", "hold", "", "Moss", seat="research")


class CandidateValidation(unittest.TestCase):
    def test_accept_requires_capability_id(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.decide_candidate("K001", "accept", seat="technical")
        self.assertIn("capability_id", str(ctx.exception))

    def test_merge_requires_merge_into(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.decide_candidate("K001", "merge", seat="technical")
        self.assertIn("merge_into", str(ctx.exception))

    def test_split_requires_note(self):
        """split 拆成多个能力，落点不在单列里——note 是唯一可追溯处。"""
        with self.assertRaises(content.ContentError) as ctx:
            content.decide_candidate("K001", "split", seat="technical")
        self.assertIn("note", str(ctx.exception))

    def test_reject_needs_nothing(self):
        """reject 是「它不是能力」，不需要落点。"""
        try:
            content.decide_candidate("K001", "reject", note="购电合同不构成物理能力",
                                     seat="technical", actor="ci-technical")
        except content.ContentError as e:
            # 只会因为候选不存在而失败，不该是落点校验
            self.assertNotIn("capability_id", str(e))
            self.assertNotIn("merge_into", str(e))
            self.assertNotIn("note", str(e))


class TierTable(unittest.TestCase):
    def test_three_tiers_are_distinct_tables(self):
        """三层是三套对象，混写会让公司 id 写进能力表。"""
        self.assertEqual(set(content.TIER_TABLE), {"capability", "holder", "company"})
        self.assertEqual(len(set(content.TIER_TABLE.values())), 3)


class EditableBoundary(unittest.TestCase):
    """内容侧能填什么、不能填什么——这是 agent 不越界的机械保证。"""

    def test_structural_columns_are_not_editable(self):
        """改结构等于改判断体系，不是填内容。"""
        for table, fields in content.EDITABLE_FIELDS.items():
            for structural in ("id", "src", "dst", "type", "subst_level",
                               "relation", "evidence", "last_verified"):
                self.assertNotIn(
                    structural, fields,
                    f"{table}.{structural} 是结构列或核验列，不该开放给内容侧")

    def test_holder_role_not_set_editable_but_research_can_amend(self):
        """持有 role 是结构判定，不开放给通用 set；但按 COLLAB 归行研 amend。"""
        self.assertNotIn("role", content.EDITABLE_FIELDS["capability_holders"])
        self.assertIn("role", content.EDITABLE_FIELDS["nodes"])

    def test_last_verified_only_via_verify(self):
        """last_verified 直填会绕过「必须附证据摘录」的硬约束。"""
        for fields in content.EDITABLE_FIELDS.values():
            self.assertNotIn("last_verified", fields)

    def test_every_editable_field_exists_in_schema(self):
        """清单里的列必须真实存在——否则 agent 会拿到一套不存在的口径。"""
        from ic import tables
        for table, fields in content.EDITABLE_FIELDS.items():
            declared = {c.name for c in tables.TABLES[table].cols}
            for f in fields:
                self.assertIn(f, declared, f"{table}.{f} 不在表结构声明里")

    def test_basis_pairs_are_themselves_editable(self):
        """成对约束的 basis 列必须也可填，否则约束无法满足。"""
        for (table, field), (basis, _label) in content.BASIS_PAIR.items():
            self.assertIn(field, content.EDITABLE_FIELDS[table])
            self.assertIn(basis, content.EDITABLE_FIELDS[table],
                          f"{table}.{basis} 不可填 → {field} 永远写不进去")

    def test_appendable_excludes_structure_tables(self):
        """新增节点/边是结构变更，不该开放给内容侧。"""
        for t in ("nodes", "edges", "capability_edges", "capability_holders",
                  "capabilities"):
            self.assertNotIn(t, content.APPENDABLE_TABLES)

    def test_structural_adds_and_appends_are_disjoint(self):
        """「追加观测」与「新增结构」是两条通道，不能有交集。

        交集意味着同一张表既能被当增量表写、又能被当结构表写，
        两条路的校验口径就会分叉——而分叉的那条一定更宽松。
        """
        self.assertEqual(set(content.STRUCTURAL_ADDS) & set(content.APPENDABLE_TABLES),
                         set())
        from ic import tables
        for t in content.STRUCTURAL_ADDS:
            self.assertIn(t, tables.TABLES)

    def test_reviews_are_never_amendable(self):
        """复核是 append-only：只能经 review 追加，不走通用 append/amend。"""
        self.assertNotIn("reviews", content.AMENDABLE_TABLES)
        self.assertNotIn("reviews", content.APPENDABLE_TABLES)

    def test_last_verified_is_amend_blocked(self):
        """amend 也不许绕 verify：核验必须附摘录。"""
        self.assertIn("last_verified", content.AMEND_BLOCKED_COLUMNS)

    def test_amendable_tables_have_primary_keys(self):
        """amend 按主键定位单行，没主键的表无从下手（日志写错就再追加一条）。"""
        from ic import tables
        for t in content.AMENDABLE_TABLES:
            self.assertTrue(tables.TABLES[t].key, f"{t} 无主键却开放了 amend")


class SetFields(unittest.TestCase):
    """填列的四道保护。任一道失效都会让脏数据或丢失的判断进表。"""

    def _first_row(self, table):
        from ic import tables
        rows = tables.read_table(table)
        return rows[0] if rows else None

    def test_rejects_unknown_table(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "E001", {"x": "y"})
        self.assertIn("不可由内容侧填写", str(ctx.exception))

    def test_rejects_non_editable_column(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "E001", {"src": "tsmc"})
        self.assertIn("不可由内容侧填写", str(ctx.exception))

    def test_rejects_bad_enum(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "E001", {"verifiability": "很高"}, seat="research")
        self.assertIn("不在枚举", str(ctx.exception))

    def test_rejects_missing_row(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", "NO_SUCH_ID", {"verifiability": "disclosed"},
                               seat="research")
        self.assertIn("不存在", str(ctx.exception))

    def test_basis_pair_enforced(self):
        """填了 strength 却没有 strength_basis 必须被拒（规则 7）。"""
        row = self._first_row("edges")
        if row is None or (row.get("strength_basis") or "").strip():
            self.skipTest("当前数据首行已有 strength_basis，无法验证缺依据路径")
        with self.assertRaises(content.ContentError) as ctx:
            content.set_fields("edges", row["id"], {"strength": "90%"}, seat="research")
        self.assertIn("strength_basis", str(ctx.exception))


class AppendRow(unittest.TestCase):
    def test_rejects_structure_table(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.append_row("edges", {"id": "E999"})
        self.assertIn("不支持内容侧追加", str(ctx.exception))

    def test_rejects_unknown_column(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.append_row("predictions", {"no_such_col": "x"})
        self.assertIn("没有这些列", str(ctx.exception))

    def test_rejects_missing_required(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.append_row("predictions", {"id": "P_TEST"})
        self.assertIn("必填", str(ctx.exception))


class VerifyBatch(unittest.TestCase):
    def test_failures_do_not_abort_the_batch(self):
        """单条失败不能整批回滚——否则 agent 要重跑前 N 条的检索。"""
        items = [
            {"ref_id": "NO_SUCH", "tier": "company", "decision": "hold", "reviewer": "t"},
            {"ref_id": "NO_SUCH2", "tier": "company", "decision": "hold", "reviewer": "t"},
        ]
        results = content.verify_batch(items, default_seat="research")
        self.assertEqual(len(results), 2)
        self.assertTrue(all(not r["ok"] for r in results))

    def test_hold_on_missing_entry_is_not_silent_success(self):
        """hold 只写队列，条目不在队列就没有落点——不能报成功。"""
        results = content.verify_batch([
            {"ref_id": "DEFINITELY_NOT_THERE", "tier": "company",
             "decision": "hold", "reviewer": "t", "actor": "research-1"},
        ], default_seat="research")
        self.assertFalse(results[0]["ok"])
        self.assertIn("队列中不存在", results[0]["error"])

    def test_missing_seat_is_rejected_per_item(self):
        results = content.verify_batch([
            {"ref_id": "E001", "tier": "company", "decision": "hold", "reviewer": "t"},
        ])
        self.assertFalse(results[0]["ok"])
        self.assertIn("席位", results[0]["error"])


class Review(unittest.TestCase):
    """复核语义：带 scope 的盲态独立再取证、append-only、不改原结论。"""

    def setUp(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        from ic import tables

        self.dir = Path(tempfile.mkdtemp())
        self.db = self.dir / "store.sqlite"
        edge = {c.name: "" for c in tables.TABLES["edges"].cols}
        edge.update({"id": "E001", "src": "n1", "dst": "n2", "type": "supply",
                     "item": "x", "subst_level": "4", "alt_suppliers": "", "evidence": "A",
                     "strength": "", "strength_basis": "", "status": "normal",
                     "source_expect": "", "last_verified": "2026-12-01", "note": "",
                     "verifiability": "disclosed", "verify_by": "2031-12-31"})
        unverified = {**edge, "id": "E002", "last_verified": "", "subst_level": "3"}
        seed = {"edges": [edge, unverified], "reviews": []}
        patcher = mock.patch.object(tables, "table_path", return_value=self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("edges", "reviews"):
            tables.write_table(name, seed[name])

    def test_verdicts_and_scopes_are_closed(self):
        self.assertEqual(set(content.VALID_REVIEW_VERDICTS),
                         {"uphold", "challenge", "insufficient"})
        self.assertEqual(set(content.VALID_REVIEW_SCOPES),
                         {"evidence", "technical", "structural"})

    def test_rejects_unknown_tier(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("L9", "E001", "uphold", "r", "理由", scope="evidence", seat="research")
        self.assertIn("未知知识层", str(ctx.exception))

    def test_rejects_bad_verdict(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "推翻", "r", "理由", scope="evidence", seat="research")
        self.assertIn("verdict 必须是", str(ctx.exception))

    def test_requires_scope(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "uphold", "r", "理由", seat="research")
        self.assertIn("scope", str(ctx.exception))

    def test_requires_reason(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "challenge", "r", "  ", scope="evidence", seat="research")
        self.assertIn("理由", str(ctx.exception))

    def test_requires_reviewer(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "uphold", "  ", "理由", scope="evidence", seat="research")
        self.assertIn("复核人", str(ctx.exception))

    def test_rejects_nonexistent_target(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "NO_SUCH_RECORD", "uphold", "r", "理由",
                           scope="evidence", seat="research")
        self.assertIn("不存在", str(ctx.exception))

    def test_tier_and_id_must_match(self):
        with self.assertRaises(content.ContentError):
            content.review("capability", "E001", "uphold", "r", "理由",
                           scope="evidence", seat="research")

    def test_requires_existing_conclusion(self):
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E002", "uphold", "r", "理由",
                           scope="evidence", seat="research")
        self.assertIn("尚无核验结论", str(ctx.exception))

    def test_seat_scope_qualification(self):
        # technical scope 仅技术且必须给领域
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "uphold", "r", "理由",
                           scope="technical", seat="research", specialty="memory")
        self.assertIn("technical", str(ctx.exception))
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "uphold", "r", "理由",
                           scope="technical", seat="technical")
        self.assertIn("domain", str(ctx.exception))
        # macro 只做 structural，不能做 evidence/technical
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "uphold", "r", "理由",
                           scope="evidence", seat="macro")
        self.assertIn("evidence", str(ctx.exception))
        # research 不能做 structural
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", "E001", "uphold", "r", "理由",
                           scope="structural", seat="research")
        self.assertIn("structural", str(ctx.exception))

    def test_review_is_append_only_and_touches_no_existing_record(self):
        from ic import tables
        before = next(r for r in tables.read_table("edges") if r["id"] == "E001")
        content.review("company", "E001", "challenge", "tester", "摘录与结论不匹配",
                       scope="evidence", seat="research", note="独立复核",
                       actor="reviewer")
        after = next(r for r in tables.read_table("edges") if r["id"] == "E001")
        self.assertEqual(after, before, "复核不得改动被复核的记录")
        reviews = tables.read_table("reviews")
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["tier"], "company")
        self.assertEqual(reviews[0]["scope"], "evidence")
        self.assertEqual(reviews[0]["verdict"], "challenge")
        self.assertEqual(reviews[0]["reviewer_domain"], "")

    def test_technical_and_structural_return_distinct_scope_rows(self):
        from ic import tables
        content.review("company", "E001", "uphold", "tech", "工艺可行", scope="technical",
                       seat="technical", specialty="memory", actor="reviewer")
        content.review("company", "E001", "uphold", "macro", "结构自洽", scope="structural",
                       seat="macro", actor="reviewer")
        rows = tables.read_table("reviews")
        self.assertEqual({(r["scope"], r["reviewer_domain"]) for r in rows},
                         {("technical", "memory"), ("structural", "")})


class Goals(unittest.TestCase):
    """席位 → 目标映射；缺口与权限由实时数据与 experts/ + responsibilities.json 编译矩阵决定。"""

    def test_every_goal_has_required_fields(self):
        from ic import desk, seats
        for g in desk.goals():
            for key in ("goal_id", "goal", "seat", "commands", "done_when", "not_this"):
                self.assertIn(key, g, f"{g.get('goal_id')} 缺少 {key}")
            self.assertTrue(g["commands"], f"{g['goal_id']} 没有给出命令序列")
            self.assertIn(g["seat"], (*seats.content_seats(), "all"))

    def test_seat_filter_keeps_shared_readonly_goals(self):
        from ic import desk, seats
        for seat in seats.content_seats():
            items = [g for g in desk.goals() if g["seat"] in (seat, "all")]
            self.assertTrue(items, f"{seat} 没有任何目标")
            self.assertTrue(all(g["seat"] in (seat, "all") for g in items))

    def test_macro_only_structural_review_and_readonly(self):
        from ic import desk
        macro = [g for g in desk.goals() if g["seat"] in ("macro", "all")]
        ids = {g["goal_id"] for g in macro}
        self.assertIn("review-structural", ids)
        self.assertNotIn("fill-owned-fields", ids)
        self.assertNotIn("review-technical", ids)
        g = next(x for x in macro if x["goal_id"] == "review-structural")
        for cmd in g["commands"]:
            if cmd.startswith("python3"):
                self.assertNotIn(" verify ", f" {cmd} ")
        self.assertIn("verify", g["not_this"])

    def test_goals_have_no_write_commands_for_macro(self):
        """复核目标必须提醒不用 verify；宏观目标不出现任何写命令。"""
        from ic import desk
        for g in desk.goals():
            if g["seat"] == "macro":
                for cmd in g["commands"]:
                    if cmd.startswith("python3"):
                        self.assertNotIn(" verify ", f" {cmd} ")
        self.assertTrue(any(g["goal_id"] == "review-technical" and "verify" in g["not_this"]
                            for g in desk.goals()))

    def test_commands_referenced_by_goals_all_exist(self):
        """目标里写的命令必须真实存在——否则 agent 会照着不存在的命令去猜。"""
        import re
        import subprocess
        import sys

        from ic import config, desk
        help_text = subprocess.run(
            [sys.executable, "-m", "ic.desk", "--help"],
            cwd=config.ROOT, capture_output=True, text=True, check=False).stdout
        for g in desk.goals():
            for c in g["commands"]:
                m = re.match(r"\s*python3 -m ic\.desk (\w+)", c)
                if m:
                    self.assertIn(m.group(1), help_text,
                                  f"{g['goal_id']} 引用了不存在的命令 {m.group(1)}")
                self.assertNotIn("--layer", c)
                self.assertNotIn("--role", c)
                self.assertNotIn("--overwrite", c)


if __name__ == "__main__":
    unittest.main()
