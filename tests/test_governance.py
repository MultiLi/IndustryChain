"""席位资格、核验修订、复核范围与统一判断投影。

这些是新协作模型真正会出事故的边界：
- 核验结论被静默覆盖；
- 复核人点名不存在的/尚未有结论的对象；
- 复核 scope 与席位不匹配；
- 欠账只数了 core，漏掉单点候选与 sole；或只看不同 scope 数，漏掉 structural。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import config, content, judgment, raw, seats, tables


class _TempEnv(unittest.TestCase):
    """把 test 环境的表复制到临时目录，测试里所有写入都不碰共享数据。"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        orig_rows = {name: tables.read_table(name) for name in tables.TABLES}
        orig_queue = tables.read_table("verify_queue")
        self.db = self.dir / "store.sqlite"
        patcher = mock.patch.object(tables, "table_path", return_value=self.db)
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, rows in orig_rows.items():
            tables.write_table(name, rows)
        tables.write_table("verify_queue", orig_queue)
        self.queue = orig_queue
        # raw 凭证写到临时目录：测试不污染共享 test 环境的 raw/。
        self.raw_root = self.dir / "raw"
        p3 = mock.patch.object(config, "RAW", self.raw_root)
        p3.start()
        self.addCleanup(p3.stop)

    def capture_text(self, text: str, name: str = "source.txt") -> str:
        """把一段文本作为「原件」捕获进临时 raw/，返回 raw id。"""
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return raw.capture_file(str(p), "research", actor="research-1")["id"]

    def pending_company(self) -> str:
        row = next(r for r in self.queue if r.get("tier") == "company"
                   and not (r.get("decision") or "").strip())
        return row["ref_id"]

    def data(self) -> dict:
        d = {n: tables.read_table(n) for n in tables.TABLES}
        d["_queue"] = content.queue_rows()
        return d


class VerifyRevision(_TempEnv):
    def test_overwriting_promoted_conclusion_requires_explicit_revise(self):
        ref = self.pending_company()
        rid = self.capture_text("第一次原文摘录\n第二次原文摘录")
        content.verify("company", ref, "promote", "第一次原文摘录", "核验人A",
                       seat="research", raw_id=rid, actor="research-1")
        row = next(r for r in tables.read_table("edges") if r["id"] == ref)
        self.assertIn("第一次原文摘录", row["note"])
        self.assertIn(f"raw {rid}", row["note"])
        self.assertEqual(row["last_verified"], content.date.today().isoformat())

        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", ref, "promote", "第二次原文摘录", "核验人B",
                           seat="research", raw_id=rid, actor="research-2")
        self.assertIn("--revise", str(ctx.exception))
        row2 = next(r for r in tables.read_table("edges") if r["id"] == ref)
        self.assertEqual(row2["note"], row["note"], "被拒的重复核验不能改 note")

        content.verify("company", ref, "promote", "第二次原文摘录", "核验人B",
                       seat="research", revise=True, raw_id=rid, actor="research-2")
        row3 = next(r for r in tables.read_table("edges") if r["id"] == ref)
        self.assertIn("第一次原文摘录", row3["note"])
        self.assertIn("第二次原文摘录", row3["note"])
        self.assertIn("核验人A", row3["note"])
        self.assertIn("核验人B", row3["note"])
        links = [x for x in tables.read_table("evidence_links") if x["ref_id"] == ref]
        self.assertEqual(len(links), 2, "每次成功 promote/revise 追加一条证据链")
        self.assertTrue(all(x["raw_id"] == rid and x["seat"] == "research" for x in links))

    def test_promoted_cannot_be_downgraded_via_verify(self):
        ref = self.pending_company()
        rid = self.capture_text("原文\n新证据")
        content.verify("company", ref, "promote", "原文", "核验人A", seat="research",
                       raw_id=rid, actor="research-1")
        for decision in ("hold", "reject"):
            with self.assertRaises(content.ContentError) as ctx:
                content.verify("company", ref, decision, "新证据", "核验人B",
                               seat="research", revise=True, actor="research-2")
            self.assertIn("不能经 verify 改成", str(ctx.exception))

    def test_wrong_seat_cannot_verify(self):
        ref = self.pending_company()
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", ref, "hold", "", "技术", seat="technical")
        self.assertIn("research", str(ctx.exception))
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", ref, "hold", "", "行研", seat="macro")
            self.assertIn("research", str(ctx.exception))


class RawEvidenceGate(_TempEnv):
    """promote 的锚点是 raw 原件：无原件、假摘录、改字都必须拒绝且不落任何判断。"""

    def _pending_row(self, ref: str) -> dict:
        return next(r for r in tables.read_table("edges") if r["id"] == ref)

    def test_promote_without_raw_is_rejected_before_any_write(self):
        ref = self.pending_company()
        before = self._pending_row(ref)
        links_before = tables.read_table("evidence_links")
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", ref, "promote", "原文摘录", "核验人A", seat="research",
                           actor="research-1")
        self.assertIn("raw", str(ctx.exception))
        self.assertIn("capture", str(ctx.exception))
        self.assertEqual(self._pending_row(ref), before, "被拒的 promote 不得改判断")
        self.assertEqual(tables.read_table("evidence_links"), links_before)

    def test_nonexistent_raw_is_rejected(self):
        ref = self.pending_company()
        before = self._pending_row(ref)
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", ref, "promote", "原文摘录", "核验人A",
                           seat="research", raw_id="R-0000000000000000", actor="research-1")
        self.assertIn("不存在", str(ctx.exception))
        self.assertEqual(self._pending_row(ref), before)

    def test_excerpt_must_appear_in_the_raw_original(self):
        ref = self.pending_company()
        rid = self.capture_text("NVIDIA 10-K FY2025: TSMC manufactures substantially all of our wafers.")
        before = self._pending_row(ref)
        links_before = tables.read_table("evidence_links")
        with self.assertRaises(content.ContentError) as ctx:
            content.verify("company", ref, "promote", "TSMC manufactures some of our wafers",
                           "核验人A", seat="research", raw_id=rid, actor="research-1")
        self.assertIn("找不到", str(ctx.exception))
        self.assertEqual(self._pending_row(ref), before, "摘录对不上时不得升级")
        self.assertEqual(tables.read_table("evidence_links"), links_before)

    def test_successful_promote_records_raw_provenance(self):
        ref = self.pending_company()
        rid = self.capture_text("披露原文：NVIDIA 依赖 TSMC 制造绝大部分晶圆。")
        content.verify("company", ref, "promote", "NVIDIA 依赖 TSMC 制造绝大部分晶圆",
                       "核验人A", seat="research", raw_id=rid, actor="research-1")
        row = self._pending_row(ref)
        self.assertEqual(row["last_verified"], content.date.today().isoformat())
        self.assertIn(rid, row["note"])
        links = [x for x in tables.read_table("evidence_links") if x["ref_id"] == ref]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["raw_id"], rid)
        self.assertEqual(links[0]["tier"], "company")
        self.assertEqual(links[0]["reviewer"], "核验人A")
        self.assertEqual(links[0]["seat"], "research")
        self.assertIn("TSMC", links[0]["excerpt"])

    def test_hold_still_works_without_raw(self):
        ref = self.pending_company()
        before = tables.read_table("evidence_links")
        msg = content.verify("company", ref, "hold", "", "核验人A", seat="research",
                             actor="research-1")
        self.assertIn("暂缓", msg)
        self.assertEqual(tables.read_table("evidence_links"), before)

    def test_batch_promote_carries_raw_per_item(self):
        ref = self.pending_company()
        rid = self.capture_text("年报原文：HBM3E 已向主要客户量产出货。")
        results = content.verify_batch([{
            "ref_id": ref, "tier": "company", "decision": "promote", "raw": rid,
            "excerpt": "HBM3E 已向主要客户量产出货", "reviewer": "核验人A",
            "actor": "research-1",
        }], default_seat="research")
        self.assertTrue(results[0]["ok"], results[0].get("error"))
        links = [x for x in tables.read_table("evidence_links") if x["ref_id"] == ref]
        self.assertEqual([x["raw_id"] for x in links], [rid])

    def test_batch_promote_without_raw_fails_that_item_only(self):
        ref = self.pending_company()
        results = content.verify_batch([{
            "ref_id": ref, "tier": "company", "decision": "promote",
            "excerpt": "原文摘录", "reviewer": "核验人A", "actor": "research-1",
        }], default_seat="research")
        self.assertFalse(results[0]["ok"])
        self.assertIn("raw", results[0]["error"])


class JudgmentProjection(_TempEnv):
    def test_evidence_coverage_is_separate_from_queue_reason_and_review_debt(self):
        data = {
            "capability_edges": [{"id": "CE1"}, {"id": "CE2"}],
            "capability_holders": [{"id": "H1"}, {"id": "H2"}],
            "edges": [{"id": "E1"}, {"id": "E2"}],
            "evidence_links": [
                {"tier": "capability", "ref_id": "CE1", "raw_id": "R-1"},
                {"tier": "holder", "ref_id": "H1", "raw_id": "R-2"},
                {"tier": "company", "ref_id": "E1", "raw_id": "R-3"},
                # raw 缺失的坏链不算覆盖
                {"tier": "holder", "ref_id": "H2", "raw_id": ""},
            ],
            "_queue": [
                {"tier": "company", "ref_id": "E1", "decision": "promote",
                 "reason": "unverified"},
                {"tier": "holder", "ref_id": "H2", "decision": "hold",
                 "reason": "unverified"},
                {"tier": "company", "ref_id": "E2", "decision": "reject",
                 "reason": "unverified"},
                {"tier": "capability", "ref_id": "CE2", "decision": "promote",
                 "reason": "unverified"},
            ],
        }
        ev = judgment.evidence_coverage(data)
        self.assertEqual(ev["by_tier"]["capability"], {
            "total": 2, "covered": 1, "missing": 1,
            "missing_by_decision": {"hold": 0, "reject": 0, "promote": 1, "undecided": 0},
        })
        self.assertEqual(ev["by_tier"]["holder"], {
            "total": 2, "covered": 1, "missing": 1,
            "missing_by_decision": {"hold": 1, "reject": 0, "promote": 0, "undecided": 0},
        })
        self.assertEqual(ev["by_tier"]["company"], {
            "total": 2, "covered": 1, "missing": 1,
            "missing_by_decision": {"hold": 0, "reject": 1, "promote": 0, "undecided": 0},
        })
        self.assertEqual(ev["total"]["total"], 6)
        self.assertEqual(ev["total"]["covered"], 3)
        self.assertEqual(ev["total"]["missing"], 3)
        self.assertEqual(ev["total"]["missing_by_decision"],
                         {"hold": 1, "reject": 1, "promote": 1, "undecided": 0})

    def test_projection_exposes_evidence_coverage_without_changing_review_debt(self):
        proj = judgment.projection(self.data())
        self.assertIn("evidence", proj)
        self.assertEqual(proj["evidence"], judgment.evidence_coverage(self.data()))
        self.assertIn("debt", proj["summary"])

    def test_core_single_point_and_sole_are_all_weight_bearing(self):
        proj = judgment.projection(self.data())
        # test 环境有单点候选（subst_level≥4 且未登记替代）
        company_sp = [t for t in proj["targets"]
                      if t["tier"] == "company" and "single_point" in t["weight_reasons"]]
        self.assertTrue(company_sp, "单点候选必须进承重集合")

        # 手工补一个 core / sole 场景，验证承重并集与缺口算法
        d = self.data()
        d["edges"][0]["last_verified"] = "2026-12-01"
        cap = "cap-test"
        node = d["nodes"][0]["id"]
        holder = {c.name: "" for c in tables.TABLES["capability_holders"].cols}
        holder.update({"id": "H_TEST_SOLE", "capability_id": cap, "node_id": node,
                       "role": "sole", "evidence": "B"})
        d["capability_holders"].append(holder)
        d["edges"][0]["alt_suppliers"] = d["nodes"][1]["id"]
        proj = judgment.projection(d)
        by = {(t["tier"], t["ref_id"]): t for t in proj["targets"]}
        eid = d["edges"][0]["id"]
        self.assertIn("core", by[("company", eid)]["weight_reasons"])
        self.assertIn("H_TEST_SOLE", [t["ref_id"] for t in proj["targets"]
                                      if t["tier"] == "holder"])
        self.assertIn("sole", by[("holder", "H_TEST_SOLE")]["weight_reasons"])
        self.assertEqual(by[("company", eid)]["missing_scopes"],
                         ["structural", "evidence_or_technical"])

    def test_two_scopes_without_structural_is_not_covered(self):
        d = self.data()
        d["edges"][0]["last_verified"] = "2026-12-01"
        d["edges"][0]["alt_suppliers"] = d["nodes"][1]["id"]
        eid = d["edges"][0]["id"]
        d["reviews"] = [
            {"id": "RV001", "reviewed_at": "2026-12-17", "tier": "company", "ref_id": eid,
             "scope": "evidence", "verdict": "uphold", "reviewer": "r1",
             "reviewer_domain": "", "reason": "数字一致", "note": ""},
            {"id": "RV002", "reviewed_at": "2026-12-17", "tier": "company", "ref_id": eid,
             "scope": "technical", "verdict": "uphold", "reviewer": "r2",
             "reviewer_domain": "memory", "reason": "工艺可行", "note": ""},
        ]
        t = next(x for x in judgment.projection(d)["targets"]
                 if x["tier"] == "company" and x["ref_id"] == eid)
        self.assertFalse(t["covered"])
        self.assertEqual(t["missing_scopes"], ["structural"])
        self.assertEqual(t["scopes"], ["evidence", "technical"])
        # 加一条 structural 后 covered
        d["reviews"].append({**d["reviews"][0], "id": "RV003", "scope": "structural",
                             "reviewer": "macro", "reviewer_domain": ""})
        t2 = next(x for x in judgment.projection(d)["targets"]
                  if x["tier"] == "company" and x["ref_id"] == eid)
        self.assertTrue(t2["covered"])
        self.assertEqual(t2["missing_scopes"], [])

    def test_debt_counts_all_weight_bearing_targets_once(self):
        d = self.data()
        d["edges"][0]["last_verified"] = "2026-12-01"
        d["edges"][0]["alt_suppliers"] = d["nodes"][1]["id"]
        # 用 queue 的 decision 模拟同一条既在队列又已 promote 的重复
        for q in d["_queue"]:
            if q["ref_id"] == d["edges"][0]["id"]:
                q.update(decision="promote", reviewer="r", decided_at="2026-12-01")
        proj = judgment.projection(d)
        keys = [(t["tier"], t["ref_id"]) for t in proj["targets"]]
        self.assertEqual(len(keys), len(set(keys)), "投影目标必须去重")
        self.assertEqual(proj["summary"]["debt"],
                         sum(1 for t in proj["targets"]
                             if t["weight_bearing"] and not t["covered"]))

    def test_reviewable_hides_original_verdict_and_only_offers_allowed_scopes(self):
        proj = judgment.projection(self.data())
        macro_tasks = judgment.for_reviewable(proj, "macro")
        self.assertTrue(macro_tasks)
        for t in macro_tasks:
            self.assertNotIn("decision", t)
            self.assertNotIn("evidence_excerpt", t)
            self.assertNotIn("verifier", t)
            self.assertNotIn("reviews", t)
            self.assertIn("structural", t["missing_scopes"])
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("evidence", "macro")
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("structural", "research")
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("technical", "technical", specialty="")
        seats.ensure_review("technical", "technical", specialty="memory")
        seats.ensure_review("technical", "llm_compute", specialty="model")
        seats.ensure_review("evidence", "research")
        seats.ensure_review("evidence", "technical")
        seats.ensure_review("evidence", "llm_compute")
        llm_tasks = judgment.for_reviewable(proj, "llm_compute")
        self.assertTrue(llm_tasks)
        for t in llm_tasks:
            self.assertNotIn("decision", t)
            self.assertNotIn("evidence_excerpt", t)
            self.assertNotIn("verifier", t)
            # 非宏观席位不应接到只剩 structural 缺口的承重任务
            self.assertNotEqual(t["missing_scopes"], ["structural"])


class SeatMatrixContract(unittest.TestCase):
    """全局专家注册表 + 领域职责矩阵必须覆盖所有可写内容表，不能有漏项默认放权。"""

    def test_matrix_covers_all_writable_tables_and_all_seats(self):
        self.assertEqual(seats.validation_errors(), [])
        m = seats.matrix()
        self.assertEqual(set(m["seats"]),
                         {"technical", "research", "macro", "llm_compute"})
        writable = (set(content.EDITABLE_FIELDS) | set(content.APPENDABLE_TABLES)
                    | set(content.STRUCTURAL_ADDS) | set(content.AMENDABLE_TABLES))
        self.assertTrue(writable <= set(m["table_owners"]),
                        f"缺席位归属的可写表：{sorted(writable - set(m['table_owners']))}")
        for owners in m["table_owners"].values():
            self.assertTrue(owners)
            self.assertTrue(set(owners) <= set(m["seats"]))
        for owners in m["actions"]["review_scopes"].values():
            self.assertTrue(set(owners) <= set(m["seats"]))
        self.assertEqual(m["public_field_owners"],
                         ["technical", "research", "llm_compute"])
        self.assertNotIn("macro", m["actions"]["review_scopes"]["evidence"])
        self.assertEqual(m["actions"]["review_scopes"]["structural"], ["macro"])

    def test_tiers_and_review_enums_are_semantic_not_numeric(self):
        enums = tables.enums()
        self.assertEqual(enums["tier_basis"],
                         ["capability", "holder", "company", "state"])
        self.assertEqual(enums["review_tier"], ["capability", "holder", "company"])
        self.assertEqual(enums["review_scope"], ["evidence", "technical", "structural"])
        self.assertNotIn("layer_basis", enums)
        self.assertNotIn("review_layer", enums)


if __name__ == "__main__":
    unittest.main()
