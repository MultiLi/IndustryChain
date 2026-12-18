"""全局专家注册表与领域职责矩阵（M:N 权限模型）。

锁住三件事：
1. 专家类型（technical / research / macro）是全局、领域无关的仓内契约：
   profile + 通用 playbook + competencies；
2. 领域包 responsibilities.json 只引用专家 id 与 competency，不复制专家定义；错引用/漏覆盖必须硬失败；
3. 生效矩阵由两者编译，复核资格来自全局 profile，复核专长（specialty）来自领域包。
"""
from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import config, domain, experts, seats, tables


class _ExpertsCopy:
    def __enter__(self) -> Path:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "experts"
        shutil.copytree(config.EXPERTS, self.root)
        self._patch = mock.patch.object(config, "EXPERTS", self.root)
        self._patch.start()
        return self.root

    def __exit__(self, *exc):
        self._patch.stop()
        self._tmp.cleanup()
        return False


class RegistryContract(unittest.TestCase):
    def test_registry_loads_global_types_in_order(self):
        reg = experts.load()
        self.assertEqual(reg["order"], ["technical", "research", "macro", "llm_compute"])
        self.assertEqual(list(reg["profiles"]), ["technical", "research", "macro", "llm_compute"])
        self.assertEqual(reg["version"], 2)
        self.assertRegex(experts.fingerprint(), r"^[0-9a-f]{16}$")

    def test_profiles_are_method_only_and_declare_actions_scopes(self):
        p = experts.load()["profiles"]
        self.assertTrue(p["technical"]["writes"])
        self.assertTrue(p["research"]["writes"])
        self.assertFalse(p["macro"]["writes"])
        self.assertEqual(p["technical"]["actions"], ["capture", "decide_candidate"])
        self.assertEqual(p["research"]["actions"], ["capture"])
        self.assertEqual(p["macro"]["actions"], [])
        self.assertEqual(p["technical"]["review_scopes"], ["evidence", "technical"])
        self.assertEqual(p["technical"]["review_scopes_requiring_specialty"], ["technical"])
        self.assertEqual(p["research"]["review_scopes"], ["evidence"])
        self.assertEqual(p["macro"]["review_scopes"], ["structural"])
        # 大模型+算力专家是技术类专家：可写、可捕获/判决候选，具备 evidence 与 technical 复核资格
        self.assertTrue(p["llm_compute"]["writes"])
        self.assertEqual(p["llm_compute"]["actions"], ["capture", "decide_candidate"])
        self.assertEqual(p["llm_compute"]["review_scopes"], ["evidence", "technical"])
        self.assertEqual(p["llm_compute"]["review_scopes_requiring_specialty"], ["technical"])
        # 领域事实/归属不在全局 profile 里：不应出现具体表名或 ai-compute 词表
        for eid in ("technical", "llm_compute"):
            raw = (config.EXPERTS / eid / "profile.toml").read_text(encoding="utf-8")
            for leaked in ("capability_edges", "biopharma", "foundry", "memory",
                           "HBM", "CoWoS", "wafer_starts"):
                self.assertNotIn(leaked, raw)

    def test_llm_compute_profile_identity_and_competencies(self):
        p = experts.load()["profiles"]["llm_compute"]
        self.assertEqual(p["name"], "大模型+算力专家")
        self.assertEqual(p["owns"], "大模型算法演进及其训练、推理对芯片、数据中心能力的依赖")
        for phrase in ("大模型", "算法演进", "训练", "推理", "芯片", "数据中心"):
            self.assertIn(phrase, p["owns"])
        ids = {c["id"] for c in p["competencies"]}
        for cid in ("llm_compute.algorithm_evolution", "llm_compute.workload_mapping",
                    "llm_compute.chip_dependency", "llm_compute.datacenter_dependency",
                    "llm_compute.capability_definition", "llm_compute.dependency_relation",
                    "llm_compute.forecast_assumption", "llm_compute.public_annotation",
                    "llm_compute.verify_capability"):
            self.assertIn(cid, ids)

    def test_every_expert_has_generic_playbook_and_unique_competencies(self):
        reg = experts.load()
        seen: set[str] = set()
        for eid, p in reg["profiles"].items():
            playbook = config.EXPERTS / eid / "playbook.md"
            self.assertTrue(playbook.is_file(), f"{eid} 缺少通用 playbook")
            self.assertGreaterEqual(len(playbook.read_text(encoding="utf-8").strip()), 40)
            self.assertTrue(p["competencies"])
            for c in p["competencies"]:
                self.assertNotIn(c["id"], seen, f"competency id 重复：{c['id']}")
                seen.add(c["id"])

    def test_fingerprint_changes_when_profile_or_playbook_changes(self):
        with _ExpertsCopy() as root:
            before = experts.fingerprint()
            with (root / "technical" / "playbook.md").open("a", encoding="utf-8") as f:
                f.write("\n补充一条方法说明。\n")
            after_playbook = experts.fingerprint()
            prof = root / "research" / "profile.toml"
            prof.write_text(prof.read_text(encoding="utf-8").replace(
                'owns = "', 'owns = "更新 '), encoding="utf-8")
            after_profile = experts.fingerprint()
        self.assertNotEqual(before, after_playbook)
        self.assertNotEqual(after_playbook, after_profile)

    def test_unknown_action_is_rejected(self):
        with _ExpertsCopy() as root:
            prof = root / "technical" / "profile.toml"
            prof.write_text(prof.read_text(encoding="utf-8").replace(
                'actions = ["capture", "decide_candidate"]',
                'actions = ["capture", "launch"]',
            ), encoding="utf-8")
            with self.assertRaises(experts.RegistryError) as ctx:
                experts.load()
        self.assertIn("未知动作", str(ctx.exception))

    def test_missing_playbook_is_rejected(self):
        with _ExpertsCopy() as root:
            (root / "macro" / "playbook.md").unlink()
            with self.assertRaises(experts.RegistryError) as ctx:
                experts.load()
        self.assertIn("playbook", str(ctx.exception))

    def test_unregistered_expert_directory_is_rejected(self):
        with _ExpertsCopy() as root:
            (root / "finance").mkdir()
            with self.assertRaises(experts.RegistryError) as ctx:
                experts.load()
        self.assertIn("未登记", str(ctx.exception))

    def test_non_writing_expert_cannot_declare_write_actions(self):
        with _ExpertsCopy() as root:
            prof = root / "macro" / "profile.toml"
            prof.write_text(prof.read_text(encoding="utf-8").replace(
                "writes = false\nactions = []",
                'writes = false\nactions = ["capture"]',
            ), encoding="utf-8")
            with self.assertRaises(experts.RegistryError) as ctx:
                experts.load()
        self.assertIn("writes=false", str(ctx.exception))


class ResponsibilitiesContract(unittest.TestCase):
    def test_default_pack_contract_is_valid(self):
        self.assertEqual(seats.validation_errors(), [])
        R = domain.responsibilities()
        self.assertEqual(R["experts_registry_version"], experts.load()["version"])
        self.assertEqual(R["version"], 2)
        self.assertEqual(set(R["specialties"]), set(tables.enums()["layer"]))

    def _errors(self, mutate_resp=None, mutate_reg=None) -> list[str]:
        reg = copy.deepcopy(experts.load())
        resp = copy.deepcopy(domain.responsibilities())
        if mutate_reg:
            mutate_reg(reg)
        if mutate_resp:
            mutate_resp(resp)
        with mock.patch.object(experts, "load", return_value=reg), \
                mock.patch.object(domain, "responsibilities", return_value=resp):
            return seats.validation_errors()

    def test_unknown_expert_reference_is_rejected(self):
        errors = self._errors(lambda R: R["table_owners"].__setitem__(
            "nodes", {"ghost": "research.company_relation"}))
        self.assertTrue(any("未知专家类型 'ghost'" in e for e in errors), errors)

    def test_competency_must_belong_to_referenced_expert(self):
        errors = self._errors(lambda R: R["table_owners"].__setitem__(
            "capabilities", {"technical": "research.company_relation"}))
        self.assertTrue(any("competency 'research.company_relation'" in e and "technical" in e
                            for e in errors), errors)

    def test_non_writing_expert_cannot_own_fields(self):
        errors = self._errors(lambda R: R["table_owners"].__setitem__(
            "buffers", {"macro": "macro.structural_review"}))
        self.assertTrue(any("不写字段的专家 'macro'" in e for e in errors), errors)

    def test_writable_table_must_have_owner_rule(self):
        errors = self._errors(lambda R: R["table_owners"].pop("nodes"))
        self.assertTrue(any("可写表缺少归属规则" in e and "nodes" in e for e in errors), errors)

    def test_conditional_owners_must_cover_full_enum(self):
        def drop(R):
            R["conditional"]["state_vars"]["owners"].pop("capacity")
        errors = self._errors(drop)
        self.assertTrue(any("capacity" in e and "全部取值" in e for e in errors), errors)

    def test_capability_layer_condition_must_cover_full_enum(self):
        def drop(R):
            R["conditional"]["capabilities"]["owners"].pop("model")
        errors = self._errors(drop)
        self.assertTrue(any("capabilities" in e and "model" in e and "全部取值" in e
                            for e in errors), errors)

    def test_field_override_must_target_real_column(self):
        errors = self._errors(lambda R: R["field_overrides"].__setitem__(
            "edges.no_such_column", {"technical": "tech.capacity_metrics"}))
        self.assertTrue(any("不存在的列" in e for e in errors), errors)

    def test_specialties_must_match_layer_enum(self):
        errors = self._errors(lambda R: R["specialties"].remove("equipment"))
        self.assertTrue(any("specialties" in e and "equipment" in e for e in errors), errors)

    def test_experts_registry_version_pin_is_enforced(self):
        errors = self._errors(lambda R: R.__setitem__("experts_registry_version", 999))
        self.assertTrue(any("experts_registry_version" in e for e in errors), errors)

    def test_verify_tiers_must_be_fully_owned(self):
        errors = self._errors(lambda R: R["actions"]["verify"].pop("company"))
        self.assertTrue(any("actions.verify" in e and "company" in e for e in errors), errors)

    def test_verify_owner_must_be_competent_writer(self):
        errors = self._errors(lambda R: R["actions"]["verify"].__setitem__(
            "capability", {"macro": "macro.structural_review"}))
        self.assertTrue(any("actions.verify.capability" in e for e in errors), errors)
        errors = self._errors(lambda R: R["actions"]["verify"].__setitem__(
            "capability", {"research": "tech.substitution_cycle"}))
        self.assertTrue(any("competency 'tech.substitution_cycle'" in e for e in errors), errors)

    def test_unknown_domain_action_is_rejected(self):
        errors = self._errors(lambda R: R["actions"].__setitem__("delete_everything", True))
        self.assertTrue(any("delete_everything" in e for e in errors), errors)

    def test_unknown_review_scope_in_profile_is_rejected(self):
        def add_scope(reg):
            reg["profiles"]["research"]["review_scopes"].append("marketing")
        errors = self._errors(mutate_reg=add_scope)
        self.assertTrue(any("marketing" in e for e in errors), errors)


class EffectiveMatrix(unittest.TestCase):
    def test_matrix_is_compiled_from_registry_and_responsibilities(self):
        m = seats.matrix()
        self.assertEqual(m["expert_order"],
                         ["technical", "research", "macro", "llm_compute"])
        self.assertEqual(m["expert_registry_version"], 2)
        self.assertEqual(m["responsibility_version"], 2)
        self.assertEqual(m["actions"]["capture"],
                         ["technical", "research", "llm_compute"])
        self.assertEqual(m["actions"]["decide_candidate"], ["technical", "llm_compute"])
        self.assertEqual(m["actions"]["verify"], {
            "capability": ["technical", "llm_compute"],
            "holder": ["research"],
            "company": ["research"],
        })
        self.assertEqual(m["actions"]["review_scopes"], {
            "evidence": ["technical", "research", "llm_compute"],
            "technical": ["technical", "llm_compute"],
            "structural": ["macro"],
        })
        self.assertEqual(m["actions"]["review_domain_required"], {
            "evidence": False, "technical": True, "structural": False,
        })
        self.assertEqual(m["public_field_owners"], ["technical", "research", "llm_compute"])
        self.assertEqual(m["table_owners"]["capabilities"], ["technical"])
        self.assertEqual(m["table_owners"]["capability_edges"],
                         ["technical", "llm_compute"])
        self.assertEqual(m["table_owners"]["capability_holders"], ["research"])
        self.assertEqual(m["conditional"]["state_vars"]["owners"]["inventory"],
                         ["technical", "research"])
        self.assertEqual(m["field_overrides"]["edges.subst_level"], ["technical"])
        self.assertEqual(m["requires_specialty"], {
            "technical": True, "research": False, "macro": False, "llm_compute": True,
        })

    def test_matrix_does_not_read_legacy_seats_json(self):
        for name in ("seats.json", "owners.json"):
            self.assertFalse((config.DOMAIN_DIR / name).exists(), name)
        self.assertIn("responsibilities.json", domain.PACK_FILES)
        self.assertNotIn("seats.json", domain.PACK_FILES)

    def test_specialty_validation_and_review_qualification(self):
        self.assertEqual(seats.specialties(), tables.enums()["layer"])
        self.assertEqual(seats.specialty_expert_types(), ("technical", "llm_compute"))
        self.assertEqual(seats.ensure_review("technical", "technical", specialty="memory"), None)
        self.assertEqual(seats.ensure_review("technical", "llm_compute", specialty="model"), None)
        self.assertEqual(seats.ensure_review("evidence", "llm_compute"), None)
        with self.assertRaises(seats.SeatError) as ctx:
            seats.ensure_review("technical", "technical", specialty="")
        msg = str(ctx.exception)
        self.assertIn("--specialty", msg)
        self.assertIn("--domain", msg, "旧参数名作为兼容别名应在错误提示里说明")
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("technical", "research", specialty="memory")
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("structural", "research")
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("technical", "llm_compute", specialty="")
        with self.assertRaises(seats.SeatError):
            seats.ensure_review("structural", "llm_compute", specialty="model")
        self.assertEqual(seats.ensure_review("structural", "macro", specialty=""), None)

    def test_owner_resolution_precedence_unchanged(self):
        # 条件行优先于表默认；字段覆盖优先于条件行
        self.assertEqual(seats.row_owners("state_vars", {"var": "capacity"}), ("technical",))
        self.assertEqual(seats.row_owners("state_vars", {"var": "price"}), ("research",))
        self.assertEqual(seats.row_owners("state_vars", {"var": "inventory"}),
                         ("technical", "research"))
        self.assertEqual(seats.field_owners("edges", "subst_level", {"type": "supply"}),
                         ("technical",))
        self.assertEqual(seats.field_owners("edges", "strength", {"type": "supply"}),
                         ("research",))
        self.assertEqual(seats.field_owners("capability_edges", "verifiability", {}),
                         ("research",))
        self.assertEqual(seats.field_owners("nodes", "note", {}),
                         ("technical", "research", "llm_compute"))

    def test_llm_compute_owns_model_capabilities_and_shares_dependency_edges(self):
        # 能力定义按 layer 条件归属：model 归大模型+算力专家，硬件层仍归技术专家
        self.assertEqual(seats.row_owners("capabilities", {"layer": "model"}), ("llm_compute",))
        self.assertEqual(seats.row_owners("capabilities", {"layer": "memory"}), ("technical",))
        self.assertEqual(seats.row_owners("capabilities", {"layer": "cloud"}), ("technical",))
        # 能力依赖边两席共写：技术专家保持原有边权，新专家可写模型→芯片/数据中心依赖边
        self.assertEqual(seats.row_owners("capability_edges", {}),
                         ("technical", "llm_compute"))
        self.assertEqual(seats.ensure_row("capabilities", {"layer": "model"}, "llm_compute"), None)
        with self.assertRaises(seats.SeatError):
            seats.ensure_row("capabilities", {"layer": "model"}, "technical")
        with self.assertRaises(seats.SeatError):
            seats.ensure_row("capabilities", {"layer": "memory"}, "llm_compute")
        self.assertEqual(seats.ensure_row("capability_edges", {}, "llm_compute"), None)
        # 不越权：公司关系/份额、强度、缓冲参数、状态变量仍不归它
        for table, field, row in (
            ("edges", "strength", {}),
            ("capability_holders", "share", {}),
            ("buffers", "inventory_months", {}),
            ("state_vars", "value", {"var": "capacity"}),
        ):
            with self.assertRaises(seats.SeatError):
                seats.ensure_field(table, field, row, "llm_compute")
        # 预测/假设与能力层核验：capability / state 归技术类（含新专家），holder/company 不行
        for table, col in (("predictions", "tier_basis"), ("assumptions", "tier")):
            self.assertIn("llm_compute", seats.row_owners(table, {col: "capability"}))
            self.assertIn("llm_compute", seats.row_owners(table, {col: "state"}))
            self.assertNotIn("llm_compute", seats.row_owners(table, {col: "holder"}))
            self.assertNotIn("llm_compute", seats.row_owners(table, {col: "company"}))
        self.assertEqual(seats.verify_owners("capability"), ("technical", "llm_compute"))
        self.assertEqual(seats.verify_owners("holder"), ("research",))
        self.assertEqual(seats.verify_owners("company"), ("research",))
        self.assertIn("llm_compute", seats.capture_owners())
        self.assertIn("llm_compute", seats.decide_candidate_owners())

    def test_workboard_attributes_model_edges_to_llm_compute(self):
        from ic import workboard

        idx = workboard.SpecialtyIndex({
            "capabilities": [
                {"id": "llm-training", "layer": "model"},
                {"id": "hbm", "layer": "memory"},
            ],
            "capability_edges": [
                {"id": "CE01", "src": "llm-training", "dst": "hbm"},
            ],
        })
        self.assertEqual(idx.owner_type("capability", "CE01"), "llm_compute")
        self.assertEqual(idx.specialty_for("capability", "CE01", "llm_compute"), "model")
        self.assertEqual(idx.specialty_for("capability", "CE01", "technical"), "memory")

    def test_agent_manifest_exposes_global_profiles_and_specialties(self):
        from ic import desk
        manifest = desk.agent_manifest()
        self.assertEqual(manifest["specialties"], tables.enums()["layer"])
        reg = manifest["expert_registry"]
        self.assertEqual(reg["order"], ["technical", "research", "macro", "llm_compute"])
        self.assertEqual(reg["fingerprint"], experts.fingerprint())
        comp_ids = {c["id"] for c in reg["profiles"]["technical"]["competencies"]}
        self.assertIn("tech.substitution_cycle", comp_ids)
        self.assertEqual(reg["profiles"]["llm_compute"]["name"], "大模型+算力专家")
        self.assertIn("llm_compute.algorithm_evolution",
                      {c["id"] for c in reg["profiles"]["llm_compute"]["competencies"]})
        self.assertIn("macro.structural_review",
                      {c["id"] for c in reg["profiles"]["macro"]["competencies"]})

    def test_responsibilities_json_only_references_not_redefines(self):
        raw = json.loads((config.DOMAIN_DIR / "responsibilities.json").read_text(encoding="utf-8"))
        self.assertNotIn("seats", raw)
        self.assertNotIn("competencies", raw)
        self.assertNotIn("playbooks", raw)
        self.assertEqual(raw["experts_registry_version"], experts.load()["version"])


if __name__ == "__main__":
    unittest.main()
