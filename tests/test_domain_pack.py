"""领域包（Domain Pack）一致性：换领域只改配置，不改内核 Python。

两层验证：
1. 默认包（ai-compute）的 framework 是执行配置：权重/分桶只写在包里，内核不再有常量镜像。
2. 一个非 AI 的合成包（tests/fixtures/domains/biopharma-cdmo）在**不修改任何内核代码**
   的前提下，完整跑通 seed -> check -> arch -> run-all -> publish，并且：
   - 换了一套 layer / capability_kind / edge_type / state_var / state_basis 词表与标签；
   - non_flow_types 换成 license/equity，拓扑报告按包排除并说明；
   - 优先级权重换成包里的 subst_weight=80、reach_cap=3、tier queue_weight=900/600/50，
     队列 priority 逐项等于按包计算的结果（若代码里还留着旧常量，这组断言必红）；
   - responsibilities.json 的 state_vars 条件归属跟着包的 state_var 键变化（新变量 backlog 归 research）。
"""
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

from ic import config, domain, tables

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "domains" / "biopharma-cdmo"
PACK_ID = "biopharma-cdmo"


def _clean_env(**overrides: str) -> dict[str, str]:
    env = os.environ.copy()
    for key in ("IC_ALLOW_PROD_WRITE", "IC_SEAT", "IC_DOMAIN", "IC_DOMAIN_DIR",
                "IC_TEST_SANDBOX", "IC_DATA_ROOT"):
        env.pop(key, None)
    env.update(overrides)
    return env


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    r = subprocess.run(args, cwd=ROOT, env=env, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise AssertionError(
            f"命令失败（exit {r.returncode}）：{' '.join(args)}\n"
            f"--- stdout ---\n{r.stdout[-2500:]}\n--- stderr ---\n{r.stderr[-2500:]}"
        )
    return r


class DefaultPackIsExecutableConfig(unittest.TestCase):
    def test_default_pack_metadata(self):
        p = domain.pack()
        self.assertEqual(p["id"], config.DEFAULT_DOMAIN)
        self.assertEqual(config.DOMAIN, config.DEFAULT_DOMAIN)
        self.assertGreaterEqual(p["version"], 1)
        self.assertEqual(len(domain.fingerprint()), 16)

    def test_fingerprint_changes_when_pack_contract_changes(self):
        """指纹必须覆盖权重/词表文件：只改 framework 也必须改变指纹。"""
        with tempfile.TemporaryDirectory() as td:
            dst = Path(td) / "pack"
            shutil.copytree(config.DOMAIN_DIR, dst)
            orig = config.DOMAIN_DIR
            try:
                config.DOMAIN_DIR = dst
                before = domain.fingerprint()
                F = json.loads((dst / "framework.json").read_text(encoding="utf-8"))
                F["priority"]["subst_weight"] = 999
                (dst / "framework.json").write_text(json.dumps(F, ensure_ascii=False), encoding="utf-8")
                after = domain.fingerprint()
            finally:
                config.DOMAIN_DIR = orig
        self.assertNotEqual(before, after)

    def test_evidence_grade_labels_match_data_doc(self):
        """DATA.md 的证据等级表是口径真源；framework 展示标签不得与其漂移。"""
        import re

        doc = (ROOT / "docs" / "DATA.md").read_text(encoding="utf-8")
        section = doc.split("### 证据等级", 1)[1].split("\n### ", 1)[0]
        rows = {}
        for line in section.splitlines():
            m = re.match(r"^\|\s*([A-E])\s*\|\s*(.+?)\s*\|\s*$", line)
            if m:
                rows[m.group(1)] = m.group(2)
        self.assertEqual(set(rows), {"A", "B", "C", "D", "E"})
        expected = {grade: f"{grade} 级 · {desc}" for grade, desc in rows.items()}
        self.assertEqual(tables.framework()["enum_labels"]["evidence"], expected)

    def test_priority_helper_consumes_pack_weights(self):
        """_priority 只从传入的领域包口径取权重；换权重结果立即变化。"""
        from ic.capabilities import verify_queue as vq

        F = tables.framework()
        P = F["priority"]
        tier_w = {t["id"]: t["queue_weight"] for t in F["tiers"]}
        row = {"subst_level": "4", "verifiability": "disclosed"}
        base = vq._priority("company", row, 99, P, tier_w)
        self.assertEqual(base, tier_w["company"] + 4 * P["subst_weight"]
                         + P["verifiability_weight"]["disclosed"] + P["reach_cap"])

        P2 = json.loads(json.dumps(P))
        P2["subst_weight"] = 7
        P2["reach_cap"] = 1
        P2["verifiability_weight"]["disclosed"] = 3
        tier_w2 = {**tier_w, "company": 2}
        self.assertEqual(vq._priority("company", row, 99, P2, tier_w2), 2 + 4 * 7 + 3 + 1)

        holder = {"role": "sole", "verifiability": "semi"}
        self.assertEqual(
            vq._priority("holder", holder, 5, P2, tier_w2),
            tier_w2["holder"] + P2["role_weight"]["sole"]
            + P2["verifiability_weight"]["semi"] + 1,
        )

    def test_non_default_domain_requires_explicit_data_root(self):
        """领域与数据根绑定：换非默认包却复用默认数据根必须拒绝启动。"""
        env = _clean_env(IC_ENV="test", IC_DOMAIN=PACK_ID, IC_DOMAIN_DIR=str(FIXTURE))
        r = subprocess.run([sys.executable, "-c", "from ic import config"],
                           cwd=ROOT, env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0, "非默认领域未显式指定 IC_DATA_ROOT 应拒绝启动")
        self.assertIn("IC_DATA_ROOT", r.stderr)

    def test_bad_domain_id_is_rejected(self):
        env = _clean_env(IC_ENV="test", IC_DATA_ROOT=tempfile.gettempdir(), IC_DOMAIN="../evil")
        r = subprocess.run([sys.executable, "-c", "from ic import config"],
                           cwd=ROOT, env=env, capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("IC_DOMAIN", r.stderr)


class FrameworkAsExecutableConfigMustBeValidated(unittest.TestCase):
    """framework.json 从说明书升格为执行配置后，错配置必须在校验阶段硬失败。"""

    def _errors(self, mutate) -> list[str]:
        F = json.loads(json.dumps(tables.framework()))
        E = json.loads(json.dumps(tables.enums()))
        mutate(F, E)
        with mock.patch.object(tables, "framework", return_value=F), \
                mock.patch.object(tables, "enums", return_value=E):
            errors, _warns = tables.validate_framework()
        return errors

    def test_unknown_non_flow_type_is_rejected(self):
        errors = self._errors(lambda F, E: F["buckets"]["non_flow_types"].append("nonsense"))
        self.assertTrue(any("non_flow_types" in e and "nonsense" in e for e in errors), errors)

    def test_evidence_buckets_must_partition_evidence_levels(self):
        def overlap(F, E):
            F["buckets"]["shadow_evidence"].append("A")
        errors = self._errors(overlap)
        self.assertTrue(any("重叠" in e for e in errors), errors)
        errors = self._errors(lambda F, E: F["buckets"]["shadow_evidence"].remove("E"))
        self.assertTrue(any("恰好覆盖" in e for e in errors), errors)

    def test_missing_priority_weight_is_rejected(self):
        def drop(F, E):
            F["priority"]["verifiability_weight"].pop("disclosed")
            F["priority"]["role_weight"].pop("sole")
        errors = self._errors(drop)
        self.assertTrue(any("verifiability_weight" in e and "disclosed" in e for e in errors), errors)
        self.assertTrue(any("role_weight" in e and "sole" in e for e in errors), errors)

    def test_negative_or_non_int_weight_is_rejected(self):
        def bad(F, E):
            F["priority"]["subst_weight"] = -1
            F["priority"]["reach_cap"] = "20"
            F["priority"]["role_weight"]["primary"] = True
        errors = self._errors(bad)
        self.assertTrue(any("subst_weight" in e for e in errors), errors)
        self.assertTrue(any("reach_cap" in e for e in errors), errors)
        self.assertTrue(any("role_weight['primary']" in e for e in errors), errors)

    def test_hard_and_soft_relations_must_cover_relation_enum(self):
        def drop_soft(F, E):
            F["buckets"]["soft_relations"].remove("substitutes")
        errors = self._errors(drop_soft)
        self.assertTrue(any("hard/soft" in e for e in errors), errors)

    def test_layer_to_kind_hint_must_use_declared_enums(self):
        def bad(F, E):
            F["hints"]["layer_to_kind"]["foundry"] = "not-a-kind"
        errors = self._errors(bad)
        self.assertTrue(any("layer_to_kind" in e and "not-a-kind" in e for e in errors), errors)


class SecondDomainPackRunsWithoutCodeChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="ic-pack-"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        cls.base = cls.tmp / "test" / "pack"
        cls.env = _clean_env(
            IC_ENV="test",
            IC_DATA_ROOT=str(cls.tmp),
            IC_TEST_SANDBOX="pack",
            IC_ALLOW_PROD_WRITE="0",
            IC_DOMAIN=PACK_ID,
            IC_DOMAIN_DIR=str(FIXTURE),
        )
        py = sys.executable
        cls.seed = _run([py, "tools/seed_env.py", "test"], cls.env)
        cls.check = _run([py, "-m", "ic", "check"], cls.env)
        cls.arch = _run([py, "tools/arch_check.py"], cls.env)
        cls.run_all = _run([py, "-m", "ic", "run-all"], cls.env)
        cls.publish = _run([py, "-m", "ic.desk", "publish", "--json"], cls.env)
        cls.data = cls.base / "web-public" / "data"

    def _json(self, name: str):
        return json.loads((self.data / name).read_text(encoding="utf-8"))

    def test_pack_identity_and_labels_reach_exports(self):
        fw = self._json("framework.json")
        self.assertEqual(fw["domain"]["id"], PACK_ID)
        self.assertRegex(fw["domain"]["fingerprint"], r"^[0-9a-f]{16}$")
        self.assertEqual(fw["domain"]["version"], 1)
        self.assertIn("cmo", fw["enum_labels"]["layer"])
        self.assertNotIn("foundry", fw["enum_labels"]["layer"])
        self.assertEqual(fw["enum_labels"]["edge_type"]["license"], "许可授权")
        self.assertEqual(fw["priority"]["subst_weight"], 80)
        self.assertEqual(fw["priority"]["reach_cap"], 3)
        tiers = {t["id"]: t for t in fw["tiers"]}
        self.assertEqual(tiers["capability"]["queue_weight"], 900)
        self.assertEqual(tiers["holder"]["queue_weight"], 600)
        self.assertEqual(tiers["company"]["queue_weight"], 50)
        self.assertEqual(tiers["company"]["name"], "商业关系")
        self.assertEqual(fw["buckets"]["non_flow_types"], ["license", "equity"])

    def test_validate_reports_zero_errors(self):
        self.assertIn('"errors": 0', self.check.stdout.replace("'", '"'))
        self.assertIn("架构约束全部满足", self.arch.stdout)

    def test_seed_and_run_work(self):
        self.assertIn("5 节点 / 6 边 / 1 影子边", self.seed.stdout)
        self.assertIn("领域 biopharma-cdmo", self.seed.stdout)
        # run-all 里 graph.validate / topology / publish 链都必须成功
        self.assertIn("graph.validate", self.run_all.stdout)
        self.assertIn("graph.topology", self.run_all.stdout)
        pub = json.loads(self.publish.stdout)
        self.assertTrue(pub["ok"])
        for built in ("derived.build", "web.export", "framework.export", "evidence.export", "docs.export"):
            self.assertIn(built, pub["data"]["rebuilt"])

    def test_queue_priorities_come_from_pack_weights(self):
        """逐项断言：任何旧硬编码权重残留都会让这里失败。"""
        queue = self._json("queue.json")
        got = {r["ref_id"]: int(r["priority"]) for r in queue}
        expected = {
            # 能力依赖：900 + subst*80 + semi(20) + min(reach,3)
            "CE001": 900 + 4 * 80 + 20 + 1,   # 1241
            "CE002": 900 + 3 * 80 + 20 + 1,   # 1161
            "CE003": 900 + 2 * 80 + 20 + 0,   # 1080（软关系不传导，但自身仍入队）
            # 能力持有：600 + role_weight + semi(20) + min(reach,3)
            "H003": 600 + 400 + 20 + 1,       # 1021
            "H001": 600 + 400 + 20 + 0,       # 1020
            "H002": 600 + 250 + 20 + 1,       # 871
            # 商业关系：50 + subst*80 + semi(20) + min(reach,3)
            "E001": 50 + 4 * 80 + 20 + 2,     # 392
            "E002": 50 + 4 * 80 + 20 + 1,     # 391
            "E003": 50 + 3 * 80 + 20 + 1,     # 311
            "E004": 50 + 2 * 80 + 20 + 1,     # 231
            "E005": 50 + 2 * 80 + 20 + 0,     # 230（license 被排除出图）
            "E006": 50 + 1 * 80 + 20 + 2,     # 152（equity 被排除出图）
        }
        self.assertEqual(got, expected)

    def test_topology_excludes_pack_declared_non_flow_types(self):
        topo = (self.base / "reports" / "topology.md").read_text(encoding="utf-8")
        self.assertIn("非流关系 equity 1 / license 1", topo)
        self.assertIn("非流类型（equity、license）", topo)
        self.assertIn("领域包声明的硬关系（requires）", topo)
        self.assertIn("## 非流关系（equity · 股权关系", topo)
        self.assertIn("## 非流关系（license · 许可授权", topo)
        self.assertNotIn("compat（能用）", topo)

    def test_state_vars_ownership_follows_pack_seat_matrix(self):
        """新领域变量 backlog 的归属来自包的 responsibilities.json，而不是内核里写死的 var 表。"""
        common = [
            "--no-publish", "--json",
            "--col", "date", "2026-12-02",
            "--col", "target_type", "capability",
            "--col", "target_id", "adc-conjugation",
            "--col", "var", "backlog",
            "--col", "value", "20",
            "--col", "unit", "个月",
            "--col", "basis", "orders",
            "--col", "evidence", "B",
            "--col", "source_url", "https://example.invalid/2",
        ]
        py = sys.executable
        ok = _run([py, "-m", "ic.desk", "append", "state_vars", "--seat", "research",
                   "--actor", "research-1", "--col", "id", "SV002", *common], self.env)
        self.assertTrue(json.loads(ok.stdout)["ok"])

        denied = subprocess.run(
            [py, "-m", "ic.desk", "append", "state_vars", "--seat", "technical",
             "--actor", "ci-technical", "--col", "id", "SV003", *common],
            cwd=ROOT, env=self.env, capture_output=True, text=True, check=False,
        )
        self.assertNotEqual(denied.returncode, 0, "technical 不应能写归 research 的 backlog 变量")
        self.assertIn("backlog", denied.stdout + denied.stderr)

    def test_desk_agent_publishes_pack_vocabulary(self):
        r = _run([sys.executable, "-m", "ic.desk", "agent", "--json", "--seat", "research"], self.env)
        payload = json.loads(r.stdout)
        self.assertTrue(payload["ok"])
        data = payload["data"]
        serialized = json.dumps(data, ensure_ascii=False)
        self.assertIn("backlog", serialized)
        self.assertIn("biotech", serialized)
        # 职责只引用全局专家注册表；agent 清单应能直接看到专家类型与其 competency/profile 版本
        self.assertEqual(data["expert_registry"]["order"],
                         ["technical", "research", "macro", "llm_compute"])
        self.assertIn("tech.capability_definition",
                      {c["id"] for c in data["expert_registry"]["profiles"]["technical"]["competencies"]})
        self.assertEqual(data["specialties"], ["biotech", "api", "cmo", "fill_finish", "clinical"])
        self.assertTrue(data["playbooks"]["technical"]["global"].endswith(
            "experts/technical/playbook.md"))
        self.assertEqual(data["playbooks"]["technical"]["domain"], "",
                         "合成包没有领域 playbook 时应回退全局通用 playbook")
        self.assertEqual(data["actor_control_plane"]["file"], "work/actors.json")

    def test_runlog_records_domain_and_pack_fingerprint(self):
        runs = (self.base / "runs" / "runs.jsonl").read_text(encoding="utf-8").splitlines()
        recs = [json.loads(x) for x in runs if x.strip()]
        self.assertTrue(recs)
        self.assertTrue(all(r["domain"] == PACK_ID for r in recs))
        self.assertTrue(all(len(r["pack"]) == 16 for r in recs))
        self.assertTrue(all(len(r["experts"]) == 16 for r in recs))
        self.assertTrue(all(len(r["actors"]) == 16 for r in recs))

    def test_board_export_slices_catalog_with_fixture_pack(self):
        board = self._json("board.json")
        self.assertEqual(board["domain"]["id"], PACK_ID)
        self.assertTrue(all(s["domain"] == PACK_ID for s in board["slices"]))
        self.assertEqual({s["specialty"] for s in board["slices"]
                          if s["expert_type"] == "technical"},
                         {"biotech", "api", "cmo", "fill_finish", "clinical"})


if __name__ == "__main__":
    unittest.main()
