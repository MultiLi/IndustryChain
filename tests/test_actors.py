"""运行期 actor 指派、写回归因、复核人分离与领域资产/看板切片。"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import actors, config, content, desk, domain, raw, seats, tables, workboard


class _ActorsFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name) / "env"
        patcher = mock.patch.object(config, "BASE", self.base)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(config, "ACTORS_FILE", self.base / "work" / "actors.json")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_control_plane_is_empty_and_requires_registration(self):
        self.assertEqual(actors.assignments(), [])
        self.assertTrue(actors.validation_errors() == [])
        with self.assertRaises(actors.ActorError) as ctx:
            actors.authorize("nobody", "research")
        self.assertIn("尚未", str(ctx.exception))
        self.assertIn("actors set", str(ctx.exception))

    def test_single_specialty_auto_selects_and_multiple_requires_explicit(self):
        rec = actors.upsert("tech-a", "technical", ["memory"])
        self.assertEqual(rec["specialties"], ["memory"])
        auth = actors.authorize("tech-a", "technical")
        self.assertEqual(auth["specialty"], "memory")
        self.assertEqual(auth["profile_version"], 1)
        self.assertEqual(auth["expert_registry_version"], 1)
        actors.upsert("tech-b", "technical", ["memory", "foundry"])
        with self.assertRaises(actors.ActorError) as ctx:
            actors.authorize("tech-b", "technical")
        self.assertIn("多个专长", str(ctx.exception))
        auth = actors.authorize("tech-b", "technical", "foundry")
        self.assertEqual(auth["specialty"], "foundry")
        with self.assertRaises(actors.ActorError):
            actors.authorize("tech-b", "technical", "equipment")

    def test_research_and_macro_assignments_without_specialty(self):
        actors.upsert("res-a", "research")
        actors.upsert("macro-a", "macro")
        self.assertEqual(actors.authorize("res-a", "research")["specialty"], "")
        self.assertEqual(actors.authorize("macro-a", "macro")["expert_type"], "macro")
        with self.assertRaises(actors.ActorError):
            actors.authorize("res-a", "research", specialty="memory")
        with self.assertRaises(actors.ActorError):
            actors.authorize("res-a", "technical")

    def test_inactive_assignment_is_rejected(self):
        actors.upsert("res-a", "research")
        actors.upsert("res-a", "research", active=False)
        with self.assertRaises(actors.ActorError) as ctx:
            actors.authorize("res-a", "research")
        self.assertIn("停用", str(ctx.exception))

    def test_llm_compute_is_regular_technical_specialty_not_a_new_seat(self):
        rec = actors.upsert("llm-a", "technical", ["llm_compute"])
        self.assertEqual(rec["expert_type"], "technical")
        self.assertEqual(rec["specialties"], ["llm_compute"])
        auth = actors.authorize("llm-a", "technical")
        self.assertEqual((auth["actor_id"], auth["expert_type"], auth["specialty"],
                          auth["profile_version"], auth["expert_registry_version"]),
                         ("llm-a", "technical", "llm_compute", 1, 1))
        with self.assertRaises(actors.ActorError):
            actors.upsert("llm-a", "llm_compute", ["llm_compute"])

    def test_invalid_actor_or_specialty_is_rejected(self):
        for bad in ("", "Alice", "../x"):
            with self.assertRaises(actors.ActorError):
                actors.upsert(bad, "research")
        with self.assertRaises(actors.ActorError):
            actors.upsert("tech-a", "technical", [])
        with self.assertRaises(actors.ActorError):
            actors.upsert("tech-a", "technical", ["no-such-specialty"])
        with self.assertRaises(actors.ActorError):
            actors.upsert("res-a", "unknown")

    def test_remove_and_duplicate_upsert(self):
        actors.upsert("res-a", "research")
        actors.upsert("res-a", "research")
        self.assertEqual(len(actors.assignments()), 1)
        self.assertTrue(actors.remove("res-a", "research"))
        self.assertFalse(actors.remove("res-a", "research"))
        self.assertEqual(actors.assignments(), [])

    def test_control_file_pins_domain_registry_version_and_schema(self):
        actors.upsert("res-a", "research")
        data = json.loads(config.ACTORS_FILE.read_text(encoding="utf-8"))
        data["experts_registry_version"] = 999
        config.ACTORS_FILE.write_text(json.dumps(data), encoding="utf-8")
        errs = actors.validation_errors()
        self.assertTrue(any("experts_registry_version" in e for e in errs), errs)
        data = actors.empty_data()
        data["domain"] = "other-domain"
        config.ACTORS_FILE.write_text(json.dumps(data), encoding="utf-8")
        self.assertTrue(any("domain" in e for e in actors.validation_errors()))
        config.ACTORS_FILE.write_text("{ not json", encoding="utf-8")
        self.assertTrue(actors.validation_errors())


class _WriteEnv(unittest.TestCase):
    """临时库 + 隔离 actor 文件；不碰共享 test 沙盒数据。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        orig_rows = {name: tables.read_table(name) for name in tables.STORE_TABLES}
        self.db = self.dir / "store.sqlite"
        self._patch(tables, "table_path", lambda _name: self.db)
        for name, rows in orig_rows.items():
            tables.write_table(name, rows)
        self.env_base = self.dir / "env"
        self._patch(config, "BASE", self.env_base)
        self._patch(config, "ACTORS_FILE", self.env_base / "work" / "actors.json")
        self._patch(config, "RAW", self.env_base / "raw")
        self._patch(config, "DERIVED", self.env_base / "derived")
        actors.upsert("research-a", "research")
        actors.upsert("research-b", "research")
        actors.upsert("macro-a", "macro")
        actors.upsert("tech-a", "technical", [seats.specialties()[0]])

    def _patch(self, obj, name, value):
        p = mock.patch.object(obj, name, value)
        p.start()
        self.addCleanup(p.stop)

    def capture(self, text: str) -> str:
        p = self.dir / "source.txt"
        p.write_text(text, encoding="utf-8")
        return raw.capture_file(str(p), "research", actor="research-a")["id"]

    def pending_company(self) -> str:
        return next(
            r["ref_id"] for r in tables.read_table("verify_queue")
            if r["tier"] == "company" and not (r.get("decision") or "").strip()
        )

    def actions(self) -> list[dict]:
        return tables.read_table("actor_actions")

    def test_write_actions_require_assignment_and_record_profile_version(self):
        ref = self.pending_company()
        rid = self.capture("披露原文：NVIDIA 依赖 TSMC 制造绝大部分晶圆。")
        captured = self.actions()
        self.assertEqual(captured[-1]["action"], "capture")
        self.assertEqual(captured[-1]["actor_id"], "research-a")
        self.assertEqual(captured[-1]["profile_version"], "1")
        self.assertEqual(captured[-1]["expert_registry_version"], "1")
        self.assertEqual(captured[-1]["specialty"], "")

        content.verify("company", ref, "promote", "NVIDIA 依赖 TSMC 制造绝大部分晶圆",
                       "核验人A", seat="research", raw_id=rid, actor="research-a")
        last = self.actions()[-1]
        self.assertEqual(last["action"], "verify")
        self.assertEqual(last["tier"], "company")
        self.assertEqual(last["ref_id"], ref)
        self.assertEqual(last["actor_id"], "research-a")
        self.assertEqual(last["profile_version"], "1")
        self.assertEqual(last["expert_registry_version"], "1")
        self.assertEqual(last["domain"], config.DOMAIN)

        # 无 actor / 未登记 actor 的写回在任何数据变更前被拒
        before_reviews = tables.read_table("reviews")
        with self.assertRaises(content.ContentError):
            content.review("company", ref, "uphold", "独立", "理由",
                           scope="evidence", seat="research")
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", ref, "uphold", "未知", "理由",
                           scope="evidence", seat="research", actor="ghost")
        self.assertIn("尚未", str(ctx.exception))
        self.assertEqual(tables.read_table("reviews"), before_reviews)

    def test_reviewer_must_differ_from_author_by_actor_and_display_identity(self):
        ref = self.pending_company()
        rid = self.capture("披露原文：NVIDIA 依赖 TSMC 制造绝大部分晶圆。")
        content.verify("company", ref, "promote", "NVIDIA 依赖 TSMC 制造绝大部分晶圆",
                       "Author A", seat="research", raw_id=rid, actor="research-a")
        before = tables.read_table("reviews")
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", ref, "uphold", "Different Name", "试图自复核",
                           scope="evidence", seat="research", actor="research-a")
        self.assertIn("不得是原结论作者", str(ctx.exception))
        with self.assertRaises(content.ContentError) as ctx:
            content.review("company", ref, "uphold", "Author A", "同显示名复核",
                           scope="structural", seat="macro", actor="macro-a")
        self.assertIn("不得是原结论作者", str(ctx.exception))
        self.assertEqual(tables.read_table("reviews"), before)

        msg = content.review("company", ref, "uphold", "Macro B", "结构自洽",
                             scope="structural", seat="macro", actor="macro-a")
        self.assertIn("已记录", msg)
        reviews = tables.read_table("reviews")
        self.assertEqual(len(reviews), len(before) + 1)
        last = self.actions()[-1]
        self.assertEqual((last["action"], last["actor_id"], last["expert_type"], last["tier"],
                          last["ref_id"]), ("review", "macro-a", "macro", "company", ref))

    def test_technical_write_records_explicit_specialty_and_blocks_wrong_one(self):
        cand = tables.read_table("capability_candidates")
        cand_id = cand[0]["cand_id"] if cand else "NO_CAND"
        if cand:
            content.decide_candidate(cand_id, "reject", note="非独立能力",
                                     seat="technical", actor="tech-a",
                                     specialty=seats.specialties()[0])
            last = self.actions()[-1]
            self.assertEqual((last["action"], last["actor_id"], last["expert_type"],
                              last["specialty"]), ("decide", "tech-a", "technical",
                                                   seats.specialties()[0]))
            with self.assertRaises(content.ContentError):
                content.decide_candidate(cand_id, "reject", seat="technical",
                                         actor="tech-a", specialty="not-a-specialty")
        with self.assertRaises(content.ContentError):
            content.set_fields("edges", "E001", {"verifiability": "disclosed"},
                               seat="research", actor="tech-a")

    def test_workboard_slices_goals_and_quality_are_partitioned(self):
        ref = self.pending_company()
        rid = self.capture("披露原文：NVIDIA 依赖 TSMC 制造绝大部分晶圆。")
        content.verify("company", ref, "promote", "NVIDIA 依赖 TSMC 制造绝大部分晶圆",
                       "Author A", seat="research", raw_id=rid, actor="research-a")
        content.review("company", ref, "uphold", "Macro B", "结构自洽",
                       scope="structural", seat="macro", actor="macro-a")
        payload = workboard.dashboard(
            lambda et, spec: [{"goal_id": "slice-goal", "gap": 1}]
        )
        keys = {(s["expert_type"], s["specialty"]) for s in payload["slices"]}
        self.assertEqual(keys, {(et, spec) for _d, et, spec in workboard.slice_keys()})
        self.assertTrue(all(s["specialty"] in seats.specialties()
                            for s in payload["slices"] if s["expert_type"] == "technical"))
        self.assertTrue(any(s["actors"] == ["tech-a"] for s in payload["slices"]
                            if s["expert_type"] == "technical"))
        research = next(s for s in payload["slices"]
                        if s["expert_type"] == "research" and s["specialty"] == "")
        macro = next(s for s in payload["slices"]
                     if s["expert_type"] == "macro" and s["specialty"] == "")
        self.assertGreaterEqual(research["quality"]["verifications"], 1)
        self.assertGreaterEqual(research["quality"]["evidence_links"], 1)
        self.assertGreaterEqual(macro["quality"]["reviews_submitted"], 1)
        pending_total = sum(1 for r in tables.read_table("verify_queue")
                            if not (r.get("decision") or "").strip())
        self.assertEqual(sum(s["quality"]["pending"] for s in payload["slices"])
                         + payload["unattributed"]["pending"], pending_total)
        evidence_total = sum(
            len(tables.read_table(name))
            for name in ("capability_edges", "capability_holders", "edges")
        )
        self.assertEqual(
            sum(s["quality"]["evidence_total"] for s in payload["slices"])
            + payload["unattributed"]["evidence_total"],
            evidence_total,
        )
        self.assertEqual(payload["evidence"]["total"]["total"], evidence_total)
        self.assertTrue(all(s["goal_count"] == len(s["goals"]) == 1
                            for s in payload["slices"]))
        self.assertEqual(payload["actors"]["active_assignments"], 4)

        # CLI 同源 data: board_payload + goals --specialty 过滤
        board = desk.board_payload()
        self.assertEqual(len(board["slices"]), len(payload["slices"]))
        first_spec = seats.specialties()[0]
        filtered = desk.goals(first_spec)
        for g in filtered:
            self.assertEqual(g["domain"], config.DOMAIN)
            if g["seat"] != "all":
                self.assertEqual(g["specialty"], first_spec)


class DomainAssets(unittest.TestCase):
    def test_ai_compute_has_playbooks_sources_and_manifest_refs(self):
        self.assertEqual(domain.asset_errors(), [])
        pbs = domain.playbooks()
        self.assertEqual(set(pbs), {"technical", "research", "macro"})
        for meta in pbs.values():
            self.assertTrue(meta["path"].endswith(".md"))
        srcs = domain.sources()
        self.assertGreaterEqual(len(srcs), 8)
        self.assertEqual(len({s["id"] for s in srcs}), len(srcs))
        self.assertTrue(all(s["url"].startswith(("http://", "https://")) for s in srcs))
        memory_sources = {s["id"] for s in domain.sources_for("technical", "memory")}
        self.assertIn("skhynix-ir", memory_sources)
        self.assertNotIn("tsmc-ir", memory_sources)
        self.assertIn("tsmc-ir", {s["id"] for s in domain.sources_for("research", "memory")})
        llm_sources = {s["id"] for s in domain.sources_for("technical", "llm_compute")}
        self.assertIn("model-technical-reports", llm_sources)
        self.assertIn("datacenter-engineering", llm_sources)
        self.assertIn("nvidia-ir", llm_sources)
        self.assertIn("tsmc-ir", llm_sources)

        m = desk.agent_manifest()
        self.assertIn("actor_control_plane", m)
        self.assertIn("llm_compute", m["specialties"])
        self.assertNotIn("llm_compute", m["expert_registry"]["order"])
        self.assertTrue(m["playbooks"]["technical"]["global"].endswith("experts/technical/playbook.md"))
        self.assertTrue(m["playbooks"]["technical"]["domain"].endswith(
            "domains/ai-compute/playbooks/technical.md"))
        self.assertTrue(m["playbooks"]["technical"]["sources"])

    def test_invalid_optional_assets_are_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "domain"
            shutil.copytree(config.DOMAIN_DIR, dst)
            with mock.patch.object(config, "DOMAIN_DIR", dst):
                (dst / "playbooks" / "unknown.md").write_text("x" * 80, encoding="utf-8")
                self.assertTrue(any("未在全局" in e for e in domain.asset_errors()))
                (dst / "playbooks" / "unknown.md").unlink()
                (dst / "playbooks" / "macro.md").write_text("太短", encoding="utf-8")
                self.assertTrue(any("过短" in e for e in domain.asset_errors()))
                (dst / "playbooks" / "macro.md").write_text("x" * 80, encoding="utf-8")
                src = dst / "sources.toml"
                body = src.read_text(encoding="utf-8")
                src.write_text(body.replace('url = "https://www.sec.gov/edgar/search/"',
                                            'url = "ftp://bad"'), encoding="utf-8")
                self.assertTrue(any("http" in e for e in domain.asset_errors()))

    def test_domain_fingerprint_includes_assets(self):
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "domain"
            shutil.copytree(config.DOMAIN_DIR, dst)
            with mock.patch.object(config, "DOMAIN_DIR", dst):
                before = domain.fingerprint()
                pb = dst / "playbooks" / "technical.md"
                pb.write_text(pb.read_text(encoding="utf-8") + "\n补充领域战术。\n",
                              encoding="utf-8")
                after_pb = domain.fingerprint()
                src = dst / "sources.toml"
                src.write_text(src.read_text(encoding="utf-8") + "\n# comment\n",
                               encoding="utf-8")
                after_src = domain.fingerprint()
        self.assertNotEqual(before, after_pb)
        self.assertNotEqual(after_pb, after_src)


class CliSurface(unittest.TestCase):
    def test_actors_cli_is_isolated_to_data_root_and_honors_inactive(self):
        with tempfile.TemporaryDirectory() as td:
            env = os.environ.copy()
            for key in ("IC_ALLOW_PROD_WRITE", "IC_SEAT", "IC_ACTOR", "IC_DOMAIN", "IC_DOMAIN_DIR"):
                env.pop(key, None)
            env.update({"IC_ENV": "test", "IC_DATA_ROOT": td, "IC_TEST_SANDBOX": "cli"})

            def run(*args):
                r = subprocess.run(
                    [sys.executable, "-m", "ic.desk", *args],
                    cwd=config.ROOT, env=env, capture_output=True, text=True, check=False,
                )
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                return json.loads(r.stdout)

            payload = run("actors", "set", "cli-tech", "--expert", "technical",
                          "--specialty", "equipment", "--specialty", "memory",
                          "--no-publish", "--json")
            self.assertTrue(payload["ok"])
            self.assertEqual(payload["data"]["assignment"]["specialties"],
                             ["equipment", "memory"])
            file = Path(td) / "test" / "cli" / "work" / "actors.json"
            self.assertTrue(file.is_file())
            inactive = run("actors", "set", "cli-tech", "--expert", "technical",
                           "--inactive", "--no-publish", "--json")
            self.assertFalse(inactive["data"]["assignment"]["active"])
            self.assertEqual(inactive["data"]["assignment"]["specialties"],
                             ["equipment", "memory"], "停用不丢原专长")
            listing = run("actors", "list", "--json")
            self.assertEqual(len(listing["data"]["assignments"]), 1)
            removed = run("actors", "remove", "cli-tech", "--expert", "technical",
                          "--no-publish", "--json")
            self.assertTrue(removed["ok"])
            self.assertEqual(run("actors", "list", "--json")["data"]["assignments"], [])

    def test_cli_goals_group_by_slice_and_board(self):
        if config.ENV != "test":
            self.skipTest("requires hermetic test environment")
        env = os.environ.copy()
        for args in (
            ["goals", "--json", "--group-by", "slice", "--seat", "technical", "--specialty", "memory"],
            ["board", "--json", "--seat", "research"],
        ):
            r = subprocess.run(
                [sys.executable, "-m", "ic.desk", *args],
                cwd=config.ROOT, env=env, capture_output=True, text=True, check=False,
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            payload = json.loads(r.stdout)
            self.assertTrue(payload["ok"])
            data = payload["data"]
            self.assertTrue(data["slices"])
            self.assertTrue(all(s["expert_type"] == ("technical" if args[0] == "goals" else "research")
                                for s in data["slices"]))
            if args[0] == "goals":
                self.assertEqual([s["specialty"] for s in data["slices"]], ["memory"])
                self.assertTrue(all("domain" in g for g in data["slices"][0]["goals"]))


if __name__ == "__main__":
    unittest.main()
