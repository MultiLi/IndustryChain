"""信息流转状态大盘投影（ic/flowboard.py）的计数与口径测试。

覆盖：raw 引用/未引用/坏 meta、证据链缺口分解、队列待核、复核欠账与异议、
候选缺理由、协作动作、发布链最近状态、告警、时间线分桶、最近流转按类型均衡、
以及输出确定性与空环境安全。全部在临时数据根与 mock 表路径上运行，不触碰真实数据。
"""
from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import config, flowboard, tables


class FlowFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.db = self.tmp / "store.sqlite"
        self.raw_root = self.tmp / "raw"
        self.raw_root.mkdir()
        self.runlog = self.tmp / "runs.jsonl"
        self.actors_file = self.tmp / "actors.json"

        patchers = [
            mock.patch.object(tables, "table_path", return_value=self.db),
            mock.patch.object(config, "RAW", self.raw_root),
            mock.patch.object(config, "RUNLOG", self.runlog),
            mock.patch.object(config, "ACTORS_FILE", self.actors_file),
        ]
        for p in patchers:
            p.start()
            self.addCleanup(p.stop)

        rows = {
            "nodes": [{"id": "n1", "name": "N1"}, {"id": "n2", "name": "N2"}],
            "edges": [
                {"id": "E1", "src": "n1", "dst": "n2", "type": "compat",
                 "item": "适配", "subst_level": "2", "evidence": "A",
                 "last_verified": "2026-12-01", "note": "已核验"},
                {"id": "E2", "src": "n2", "dst": "n1", "type": "compat",
                 "item": "反向适配", "subst_level": "1", "evidence": "C"},
            ],
            "capabilities": [
                {"id": "C1", "name": "Cap1", "kind": "process"},
                {"id": "C2", "name": "Cap2", "kind": "material"},
            ],
            "capability_edges": [
                {"id": "CE1", "src": "C1", "dst": "C2", "relation": "enables",
                 "item": "技术一", "subst_level": "3", "evidence": "B"},
                {"id": "CE2", "src": "C2", "dst": "C1", "relation": "enables",
                 "item": "技术二", "subst_level": "2", "evidence": "A",
                 "last_verified": "2026-12-02"},
            ],
            "capability_holders": [
                {"id": "H1", "capability_id": "C1", "node_id": "n1",
                 "role": "primary", "evidence": "B"},
            ],
            "verify_queue": [
                {"tier": "company", "ref_id": "E1", "priority": "100",
                 "decision": "promote", "reviewer": "research-1",
                 "decided_at": "2026-12-01"},
                {"tier": "company", "ref_id": "E2", "priority": "250",
                 "reason": "unverified", "decision": ""},
                {"tier": "capability", "ref_id": "CE1", "priority": "1200",
                 "decision": "hold", "reviewer": "tech-1",
                 "decided_at": "2026-12-02"},
                {"tier": "holder", "ref_id": "H1", "priority": "500",
                 "decision": "promote", "reviewer": "research-2",
                 "decided_at": "2026-12-03"},
            ],
            "reviews": [
                {"id": "RV1", "reviewed_at": "2026-12-01", "tier": "company",
                 "ref_id": "E1", "scope": "evidence", "verdict": "uphold",
                 "reviewer": "rv1", "reviewer_domain": ""},
                {"id": "RV2", "reviewed_at": "2026-12-02", "tier": "company",
                 "ref_id": "E1", "scope": "structural", "verdict": "uphold",
                 "reviewer": "rv2", "reviewer_domain": ""},
                {"id": "RV3", "reviewed_at": "2026-12-04", "tier": "capability",
                 "ref_id": "CE2", "scope": "structural", "verdict": "uphold",
                 "reviewer": "rv3", "reviewer_domain": ""},
                {"id": "RV4", "reviewed_at": "2026-12-05", "tier": "capability",
                 "ref_id": "CE1", "scope": "technical", "verdict": "challenge",
                 "reviewer": "rv4", "reviewer_domain": "foundry"},
            ],
            "evidence_links": [
                {"verified_at": "2026-12-01", "raw_id": "R-0000000000000001",
                 "tier": "company", "ref_id": "E1", "reviewer": "research-1",
                 "seat": "research", "excerpt": "x"},
                {"verified_at": "2026-12-02", "raw_id": "R-0000000000000002",
                 "tier": "capability", "ref_id": "CE2", "reviewer": "tech-1",
                 "seat": "technical", "excerpt": "y"},
                {"verified_at": "2026-12-03", "raw_id": "R-0000000000000002",
                 "tier": "holder", "ref_id": "H1", "reviewer": "research-2",
                 "seat": "research", "excerpt": "z"},
            ],
            "capability_candidates": [
                {"cand_id": "K1", "item": "候选一", "decision": "accept",
                 "capability_id": "C1", "note": "有依据"},
                {"cand_id": "K2", "item": "候选二", "decision": "reject",
                 "note": ""},
                {"cand_id": "K3", "item": "候选三", "decision": ""},
            ],
            "actor_actions": [
                {"recorded_at": "2026-12-01T10:00:00+08:00", "action": "capture",
                 "actor_id": "research-1", "expert_type": "research"},
                {"recorded_at": "2026-12-01T11:00:00+08:00", "action": "verify",
                 "actor_id": "research-1", "expert_type": "research"},
                {"recorded_at": "2026-12-02T09:00:00+08:00", "action": "review",
                 "actor_id": "tech-1", "expert_type": "technical",
                 "specialty": "foundry"},
                {"recorded_at": "2026-12-02T11:00:00+08:00", "action": "append",
                 "actor_id": "tech-1", "expert_type": "technical",
                 "specialty": "foundry", "tier": "", "ref_id": "state_vars:SV1"},
            ],
            "amendments": [
                {"id": "AM1", "amended_at": "2026-12-03", "table": "edges",
                 "row_id": "E1", "column": "note", "old_value": "a",
                 "new_value": "b", "amended_by": "research-3", "reason": "修正"},
            ],
            "status_log": [
                {"date": "2026-12-04", "edge_id": "E1", "status": "tight",
                 "trigger": "供给受限", "source_url": "", "note": ""},
            ],
            "state_vars": [
                {"id": "SV1", "date": "2026-12-02", "target_type": "capability",
                 "target_id": "C1", "var": "capacity", "value": "10",
                 "unit": "万片", "basis": "monthly", "evidence": "A"},
            ],
            "predictions": [
                {"id": "P1", "status": "open", "claim": "测试", "falsifier": "反例"},
            ],
            "assumptions": [
                {"id": "A1", "status": "standing", "statement": "测试假设"},
            ],
            "shadow_edges": [
                {"id": "S1", "src": "n1", "dst": "n2", "type": "supply",
                 "status": "watch", "promoted_to": ""},
            ],
        }
        for name, data in rows.items():
            tables.write_table(name, data)

        self._write_raw("R-0000000000000001", {
            "media_type": "text/html", "captured_at": "2026-12-01T10:00:00+08:00",
            "captured_by": "research", "source_kind": "url",
        })
        self._write_raw("R-0000000000000002", {
            "media_type": "application/pdf", "captured_at": "2026-12-02T09:00:00+08:00",
            "captured_by": "technical", "source_kind": "file",
        })
        self._write_raw("R-0000000000000003", {
            "media_type": "text/plain", "captured_at": "2026-12-04T08:00:00+08:00",
            "captured_by": "research", "source_kind": "file",
        })
        bad = self.raw_root / "R-0000000000000004"
        bad.mkdir()
        (bad / "meta.json").write_text("{not-json", encoding="utf-8")

        self.runlog.write_text("\n".join(json.dumps(r) for r in [
            {"ts": "2026-12-04T10:00:00+08:00", "id": "derived.build",
             "status": "ok", "seconds": 0.1, "notes": []},
            {"ts": "2026-12-04T10:00:01+08:00", "id": "web.export",
             "status": "ok", "seconds": 0.2, "notes": ["提示"]},
            {"ts": "2026-12-04T10:00:02+08:00", "id": "docs.export",
             "status": "error", "seconds": 0.3, "notes": []},
            {"ts": "2026-12-04T10:00:03+08:00", "id": "derived.build",
             "status": "ok", "seconds": 0.05, "notes": ["latest"]},
        ]) + "\n", encoding="utf-8")

    def _write_raw(self, rid: str, extra: dict) -> None:
        d = self.raw_root / rid
        d.mkdir()
        meta = {"id": rid, "sha256": "0" * 64, "size": 1, "charset": "utf-8",
                "extension": "txt", "original_file": "original.txt", **extra}
        (d / "meta.json").write_text(json.dumps(meta), encoding="utf-8")
        (d / "original.txt").write_text("x", encoding="utf-8")


class BuildPayload(FlowFixture):
    def test_flow_metrics_and_alerts(self):
        payload = flowboard.build()

        self.assertEqual(payload["raw"]["total"], 4)
        self.assertEqual(payload["raw"]["bound"], 2)
        self.assertEqual(payload["raw"]["unbound"], 2)
        self.assertEqual(payload["raw"]["broken_meta"], 1)
        self.assertEqual(payload["raw"]["extractable"], 3)
        self.assertEqual(payload["raw"]["by_seat"], {"research": 2, "technical": 1, "未登记": 1})
        self.assertEqual(payload["raw"]["by_source_kind"], {"file": 2, "url": 1, "未登记": 1})

        ev = payload["evidence"]
        self.assertEqual(ev["links"], 3)
        self.assertEqual(ev["linked_raws"], 2)
        self.assertEqual(ev["orphan_links"], 0)
        self.assertEqual(ev["coverage_rate"], 60)
        self.assertEqual(ev["total"]["total"], 5)
        self.assertEqual(ev["total"]["covered"], 3)
        self.assertEqual(ev["total"]["missing"], 2)
        self.assertEqual(ev["total"]["missing_by_decision"], {
            "hold": 1, "reject": 0, "promote": 0, "undecided": 1,
        })
        self.assertEqual(ev["by_tier"]["company"]["total"], 2)
        self.assertEqual(ev["by_tier"]["company"]["covered"], 1)
        self.assertEqual(ev["by_tier"]["company"]["missing_by_decision"]["undecided"], 1)
        self.assertEqual(ev["by_tier"]["capability"]["missing_by_decision"]["hold"], 1)
        self.assertEqual(ev["by_tier"]["holder"]["covered"], 1)
        self.assertEqual(ev["link_seats"], {"research": 2, "technical": 1})

        conc = payload["conclusions"]
        self.assertEqual(conc["total_records"], 5)
        self.assertEqual(conc["concluded"], 4)
        self.assertEqual(conc["by_decision"], {"promote": 3, "hold": 1, "reject": 0})
        self.assertEqual(conc["weight_bearing"], 2)
        self.assertEqual(conc["covered"], 1)
        self.assertEqual(conc["debt"], 1)
        q = conc["queue"]
        self.assertEqual(q["total"], 4)
        self.assertEqual(q["decided"], 3)
        self.assertEqual(q["pending"], 1)
        self.assertEqual(q["max_pending_priority"], 250)
        self.assertEqual(q["by_tier"]["company"], {"pending": 1, "decided": 1})
        rows = {r["tier"]: r for r in conc["tiers"]}
        self.assertEqual(rows["capability"]["concluded"], 2)
        self.assertEqual(rows["capability"]["review_debt"], 1)
        self.assertEqual(rows["capability"]["reviews"], 2)
        self.assertEqual(rows["company"]["evidence_missing"], 1)
        self.assertEqual(rows["holder"]["weight_bearing"], 0)

        rev = payload["reviews"]
        self.assertEqual(rev["total"], 4)
        self.assertEqual(rev["by_scope"], {"evidence": 1, "technical": 1, "structural": 2})
        self.assertEqual(rev["by_verdict"], {"uphold": 3, "challenge": 1, "insufficient": 0})
        self.assertEqual(rev["distinct_reviewers"], 4)
        self.assertEqual(rev["weight_bearing"], 2)
        self.assertEqual(rev["covered"], 1)
        self.assertEqual(rev["debt"], 1)
        self.assertEqual(rev["debt_by_tier"]["capability"]["debt"], 1)

        cand = payload["candidates"]
        self.assertEqual(cand["total"], 3)
        self.assertEqual(cand["decided"], 2)
        self.assertEqual(cand["pending"], 1)
        self.assertEqual(cand["no_reason"], 1)
        self.assertEqual(cand["by_decision"], {
            "accept": 1, "merge": 0, "split": 0, "reject": 1,
        })

        obs = payload["observations"]
        self.assertEqual(obs["state_vars"], 1)
        self.assertEqual(obs["state_targets"], 1)
        self.assertEqual(obs["state_by_var"], {"capacity": 1})
        self.assertEqual(obs["predictions"]["by_status"]["open"], 1)
        self.assertEqual(obs["assumptions"]["by_status"]["standing"], 1)
        self.assertEqual(obs["shadow"]["by_status"]["watch"], 1)
        self.assertEqual(obs["status_log"], 1)
        self.assertEqual(obs["buffers"], 0)
        self.assertEqual(obs["amendments"], 1)

        collab = payload["collaboration"]
        self.assertEqual(collab["actions_total"], 4)
        self.assertEqual(collab["actions_by_type"],
                         {"append": 1, "capture": 1, "review": 1, "verify": 1})
        self.assertEqual(collab["top_actors"][0]["actor_id"], "research-1")
        self.assertEqual(collab["active_assignments"], 0)
        self.assertEqual(collab["amendments"], 1)

        pub = payload["publish"]
        self.assertEqual(pub["total"], len(config.PUBLISH_CHAIN))
        self.assertEqual(pub["active"], len(config.PUBLISH_CHAIN))
        self.assertEqual(pub["planned"], 0)
        by_id = {c["id"]: c for c in pub["chain"]}
        self.assertEqual(by_id["derived.build"]["state"], "active")
        self.assertEqual(by_id["web.export"]["kind"], "builder")
        self.assertEqual([c["id"] for c in pub["chain"]], list(config.PUBLISH_CHAIN))

        alerts = {a["id"]: a for a in payload["alerts"]}
        self.assertEqual(set(alerts), {
            "raw_broken", "evidence_missing", "queue_pending", "review_debt",
            "review_challenge", "candidate_no_reason", "raw_unbound",
        })
        self.assertNotIn("promote_without_link", alerts)
        self.assertEqual(alerts["raw_broken"]["severity"], "danger")
        self.assertEqual(alerts["queue_pending"]["severity"], "warn")
        self.assertEqual(alerts["review_debt"]["severity"], "warn")
        self.assertEqual(alerts["review_challenge"]["severity"], "info")
        self.assertEqual(alerts["raw_broken"]["nav"], {"area": "verify", "sub": "evidence"})
        self.assertEqual(alerts["queue_pending"]["nav"], {"area": "verify", "sub": "queue"})
        self.assertIn("1 个承重目标", alerts["review_debt"]["title"])
        self.assertIn("capability", alerts["review_debt"]["title"])

        tl = payload["timeline"]
        self.assertEqual(len(tl["days"]), 14)
        self.assertEqual(tl["days"][-1], "2026-12-05")
        self.assertEqual(sum(tl["series"]["raw"]), 3)
        self.assertEqual(sum(tl["series"]["links"]), 3)
        self.assertEqual(sum(tl["series"]["decisions"]), 4)
        self.assertEqual(sum(tl["series"]["reviews"]), 4)
        self.assertEqual(sum(tl["series"]["actions"]), 4)

        recent = payload["recent"]
        self.assertLessEqual(len(recent), flowboard.RECENT_LIMIT)
        self.assertTrue({"raw", "link", "review", "decision", "action", "amend"} <= {
            it["kind"] for it in recent
        })
        action_items = [it for it in recent if it["kind"] == "action"]
        self.assertTrue(action_items)
        self.assertTrue(all(it["action"] == "append" for it in action_items))

    def test_output_is_deterministic(self):
        self.assertEqual(flowboard.build(), flowboard.build())

    def test_publish_section_does_not_depend_on_run_log(self):
        # 运行日志随每次 run-all 变化；发布链声明不应把瞬时执行状态带进导出快照。
        before = flowboard.build()
        self.runlog.unlink()
        self.assertEqual(before, flowboard.build())
        self.assertNotIn("publish_degraded", {a["id"] for a in before["alerts"]})


class EmptyEnvironment(FlowFixture):
    def setUp(self):
        super().setUp()
        # 全新空库 + 空 raw + 无运行日志：缺库/缺表应安全降级为空，而不是报错。
        self.db.unlink()
        shutil.rmtree(self.raw_root)
        self.raw_root.mkdir()
        self.runlog.unlink()

    def test_empty_dashboard_is_safe(self):
        payload = flowboard.build()
        self.assertEqual(payload["raw"]["total"], 0)
        self.assertEqual(payload["evidence"]["links"], 0)
        self.assertEqual(payload["conclusions"]["total_records"], 0)
        self.assertEqual(payload["reviews"]["total"], 0)
        self.assertEqual(payload["alerts"], [])
        self.assertEqual(payload["timeline"]["days"], [])
        self.assertEqual(payload["timeline"]["series"]["raw"], [])
        self.assertEqual(payload["recent"], [])
        self.assertEqual(payload["publish"]["active"], len(config.PUBLISH_CHAIN))
        self.assertEqual(payload["observations"]["state_vars"], 0)


if __name__ == "__main__":
    unittest.main()
