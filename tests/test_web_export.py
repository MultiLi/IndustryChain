"""页面导出的待核数：只数 decision 为空的行。

失效模式（真实发生过）：web.export 把核验队列的总行数当待核数，
按层统计也不看 decision。队列已结论的行只有 `make data` 才会清掉，
而核验写回只重建派生库与页面产物——于是「概览」长期显示
合计 205、能力依赖待核 17，而 ic.desk status 是 103、0。
"""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import config, tables
from ic.capabilities import web_export


class PendingCounts(unittest.TestCase):
    def test_decided_rows_are_not_pending(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            db = root / "store.sqlite"
            graph = root / "graph.sqlite"
            rows = [
                {"tier": "capability", "ref_id": "CE1", "decision": "promote",
                 "reason": "unverified"},
                {"tier": "holder", "ref_id": "H1", "decision": "hold",
                 "reason": "unverified"},
                {"tier": "company", "ref_id": "E2", "decision": "",
                 "reason": "unverified"},
                {"tier": "company", "ref_id": "E3", "decision": "  ",
                 "reason": "expired"},
            ]
            with mock.patch.object(tables, "table_path", return_value=db):
                tables.write_table("verify_queue", rows)
                tables.write_table("capability_holders", [
                    {"id": "H9", "capability_id": "hbm", "node_id": "skhynix",
                     "role": "primary"},
                ])
            con = sqlite3.connect(graph)
            try:
                for name in ("nodes", "edge_current", "shadow_edges", "capabilities",
                             "capability_edge_current",
                             "predictions", "assumptions", "reviews",
                             "edges", "capability_edges", "evidence_links"):
                    con.execute(f'CREATE TABLE "{name}" (x TEXT)')
                con.execute('CREATE TABLE "capability_holders" (id TEXT)')
                con.execute('INSERT INTO "capability_holders" VALUES (?)', ("H9",))
                con.execute(
                    'CREATE TABLE "state_vars" (id TEXT, date TEXT, target_type TEXT, '
                    "target_id TEXT, var TEXT, value TEXT, unit TEXT, basis TEXT, "
                    "evidence TEXT, source_url TEXT, note TEXT)"
                )
                con.execute(
                    'INSERT INTO "state_vars" VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    ("SV001", "2026-12-12", "capability", "hbm", "capacity", "470",
                     "千片/月", "wafer_starts", "B", "", "示例口径"),
                )
                con.commit()
            finally:
                con.close()

            with mock.patch.object(config, "WEB_PUBLIC", root / "web-public"), \
                    mock.patch.object(config, "DB", graph), \
                    mock.patch.object(config, "RAW", root / "raw"), \
                    mock.patch.object(config, "RUNLOG", root / "runs.jsonl"), \
                    mock.patch.object(tables, "table_path", return_value=db):
                counts = web_export.run(mock.Mock())

            # 已结论的能力依赖/能力持有不算待核；空白 decision 算待核。
            self.assertEqual(counts["pending_verify"], 2)
            self.assertEqual(counts["pending_verify_capability"], 0)
            self.assertEqual(counts["evidence_total"], 1)
            self.assertEqual(counts["evidence_covered"], 0)
            self.assertEqual(counts["evidence_missing"], 1)
            self.assertEqual(
                counts["evidence_by_tier"]["holder"]["missing_by_decision"]["undecided"],
                1,
            )

            meta = json.loads(
                (root / "web-public" / config.DATA_DIR / "meta.json").read_text(encoding="utf-8")
            )
            self.assertEqual(meta["counts"]["pending_verify"], 2)
            self.assertEqual(meta["counts"]["pending_verify_capability"], 0)
            self.assertEqual(meta["counts"]["evidence_missing"], 1)
            self.assertEqual(meta["counts"]["evidence_by_tier"]["holder"]["total"], 1)

            # 已结论行保留在队列供修订，但发布快照不得把入队 reason 当成实时欠账。
            queue = json.loads(
                (root / "web-public" / config.DATA_DIR / "queue.json")
                .read_text(encoding="utf-8")
            )
            by_ref = {r["ref_id"]: r for r in queue}
            self.assertEqual(by_ref["CE1"]["reason"], "")
            self.assertEqual(by_ref["H1"]["reason"], "")
            self.assertEqual(by_ref["E2"]["reason"], "unverified")
            self.assertEqual(by_ref["E3"]["reason"], "expired")

            # 科技观测必须随页面快照导出：页面「科技观测」与能力档案依赖它。
            vars_payload = json.loads(
                (root / "web-public" / config.DATA_DIR / "state_vars.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual([v["id"] for v in vars_payload], ["SV001"])
            self.assertEqual(vars_payload[0]["var"], "capacity")
            self.assertEqual(vars_payload[0]["basis"], "wafer_starts")
            self.assertEqual(meta["counts"]["state_vars"], 1)

            # 状态大盘快照由 web.export 同步导出，旧前端忽略新文件，新前端只读它。
            flow = json.loads(
                (root / "web-public" / config.DATA_DIR / "flow.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(flow["raw"]["total"], 0)
            self.assertEqual(flow["conclusions"]["total_records"], 1)
            self.assertEqual(flow["evidence"]["total"]["missing"], 1)

            # 盲态复核任务独立导出：与 MCP studio_reviewable 同源，只含对象/承重/scope 缺口。
            reviewable = json.loads(
                (root / "web-public" / config.DATA_DIR / "reviewable.json")
                .read_text(encoding="utf-8")
            )
            self.assertTrue(reviewable["blind"])
            self.assertEqual(set(reviewable["by_seat"]), {"technical", "research", "macro"})
            forbidden = {"decision", "verifier", "evidence_excerpt", "reviews", "note",
                         "reason", "verdict"}
            for items in reviewable["by_seat"].values():
                for item in items:
                    self.assertEqual(set(item) & forbidden, set())
                    self.assertIn("missing_scopes", item)
                    self.assertIn("weight_reasons", item)

            # 主判断快照只留 summary / evidence：不把逐条原判断 verdict / 摘录 / 核验人送到前端。
            judgment = json.loads(
                (root / "web-public" / config.DATA_DIR / "judgment.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(set(judgment), {"summary", "evidence"})
            self.assertNotIn("targets", judgment)

            # 复核理由台账不再导出到前端；需要读 reviews 表走 MCP studio_records/reviewable 权限面。
            self.assertFalse(
                (root / "web-public" / config.DATA_DIR / "reviews.json").exists()
            )

            # 工作台账明细导出：actor_actions / amendments / status_log / buffers / fin_quarterly
            ledger = json.loads(
                (root / "web-public" / config.DATA_DIR / "ledger.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(
                set(ledger),
                {"actor_actions", "amendments", "status_log", "buffers", "fin_quarterly"},
            )
            for rows in ledger.values():
                self.assertIsInstance(rows, list)

            # 状态观测分组：与 MCP studio_state 同源，带同口径多值标记。
            state_groups = json.loads(
                (root / "web-public" / config.DATA_DIR / "state_groups.json")
                .read_text(encoding="utf-8")
            )
            self.assertEqual(len(state_groups), 1)
            self.assertEqual(state_groups[0]["target_id"], "hbm")
            self.assertEqual(state_groups[0]["var"], "capacity")
            self.assertEqual(state_groups[0]["basis"], "wafer_starts")
            self.assertFalse(state_groups[0]["multi_valued"])


if __name__ == "__main__":
    unittest.main()
