"""能力清单契约：capabilities.toml 是"这个系统会什么"的唯一真源。

它必须硬失败于：未知字段、缺必填、id 重复、依赖成环、产物命名空间非法。
任何一条放松，声明就会与实现脱钩——而 run-all 会照着一份假声明执行。
"""
from __future__ import annotations

import unittest
from unittest import mock

from ic import registry


class ArtifactPath(unittest.TestCase):
    """逻辑产物名 -> 物理路径。命名空间非法必须当场拒绝。"""

    def test_known_namespaces(self):
        self.assertEqual(registry.artifact_path("curated.edges").name, "store.sqlite")
        self.assertEqual(registry.artifact_path("fin.quarterly").name, "store.sqlite")
        self.assertEqual(registry.artifact_path("work.verify_queue").name, "store.sqlite")
        self.assertEqual(registry.artifact_path("marts.bridges").name, "marts.sqlite")
        self.assertEqual(registry.artifact_path("derived.graph").name, "graph.sqlite")
        self.assertEqual(registry.artifact_table("curated.edges"), "edges")
        self.assertEqual(registry.artifact_table("fin.quarterly"), "fin_quarterly")
        self.assertEqual(registry.artifact_table("work.verify_queue"), "verify_queue")
        self.assertEqual(registry.artifact_table("marts.bridges"), "bridges")
        self.assertIsNone(registry.artifact_table("reports.topology"))

    def test_database_namespaces_are_sqlite(self):
        for ns in ("curated", "fin", "work", "marts"):
            self.assertEqual(registry.artifact_path(f"{ns}.x").suffix, ".sqlite")

    def test_missing_namespace_is_rejected(self):
        """产物名不带命名空间必须报错。

        失效模式：'edges' 被当成 'curated.edges' 静默接受，
        产物路径映射就多了一条无人知晓的规则。
        """
        with self.assertRaises(ValueError) as cm:
            registry.artifact_path("edges")
        self.assertIn("命名空间", str(cm.exception))

    def test_unknown_namespace_is_rejected(self):
        with self.assertRaises(ValueError) as cm:
            registry.artifact_path("staging.edges")
        self.assertIn("未知命名空间", str(cm.exception))

    def test_all_declared_artifacts_are_resolvable(self):
        """真实清单里每个产物名都必须能解析——这是清单自身的一致性。"""
        for cap in registry.load().values():
            for a in (*cap.inputs, *cap.outputs):
                registry.artifact_path(a)  # 不抛即通过


class LoadGuards(unittest.TestCase):
    """load() 的四条硬失败。用临时清单隔离，不碰真实文件。"""

    def _load(self, toml_text: str) -> dict:
        with mock.patch.object(registry.config, "CAPABILITIES") as p:
            p.read_text.return_value = toml_text
            return registry.load()

    def _cap(self, **over) -> str:
        body = {
            "id": "a.b", "kind": "builder", "title": "t",
            "entry": "ic.capabilities.build_derived:run",
            "inputs": ["curated.nodes"], "outputs": ["marts.x"],
        }
        body.update(over)
        lines = ["[[capability]]"]
        for k, v in body.items():
            if isinstance(v, list):
                lines.append(f"{k} = [{', '.join(repr(x) for x in v)}]")
            else:
                lines.append(f"{k} = {v!r}")
        return "\n".join(lines)

    def test_unknown_field_is_hard_failure(self):
        """未知字段必须报错。

        失效模式：把 depends_on 拼成 depend_on，能力变成无依赖，
        run-all 的执行顺序悄悄错了，而清单看起来"加载成功"。
        """
        text = self._cap().replace("inputs =", "depend_on = []\ninputs =")
        with self.assertRaises(SystemExit) as cm:
            self._load(text)
        self.assertIn("未知字段", str(cm.exception))

    def test_missing_required_field_is_hard_failure(self):
        text = self._cap().replace("entry = 'ic.capabilities.build_derived:run'\n", "")
        with self.assertRaises(SystemExit) as cm:
            self._load(text)
        self.assertIn("必填字段", str(cm.exception))

    def test_duplicate_id_is_hard_failure(self):
        """id 重复必须报错。

        失效模式：后者覆盖前者，同名能力的输入输出被悄悄替换。
        """
        text = self._cap() + "\n" + self._cap()
        with self.assertRaises(SystemExit) as cm:
            self._load(text)
        self.assertIn("重复", str(cm.exception))

    def test_illegal_artifact_namespace_is_hard_failure(self):
        with self.assertRaises(ValueError):
            self._load(self._cap(outputs=["bogus.x"]))


class TopologicalOrder(unittest.TestCase):
    """resolve_order 必须产出依赖在前、且无环的顺序。"""

    def _order(self, spec: dict[str, list[str]]) -> list[str]:
        caps = {
            cid: registry.Capability(
                id=cid, kind="builder", title=cid,
                entry="ic.capabilities.build_derived:run", depends_on=deps,
            )
            for cid, deps in spec.items()
        }
        return registry.resolve_order(caps)

    def test_dependency_comes_first(self):
        order = self._order({"a": [], "b": ["a"], "c": ["b"]})
        self.assertLess(order.index("a"), order.index("b"))
        self.assertLess(order.index("b"), order.index("c"))

    def test_diamond_dependency(self):
        order = self._order({"a": [], "b": ["a"], "c": ["a"], "d": ["b", "c"]})
        self.assertEqual(order[0], "a")
        self.assertEqual(order[-1], "d")

    def test_cycle_is_hard_failure(self):
        """依赖成环必须报错，而不是死循环或随机挑一个顺序。

        失效模式：成环时若随便返回一个顺序，run-all 会基于"上一轮产物"
        执行本该先执行的能力——口径漂移且不可复现。
        """
        with self.assertRaises(SystemExit) as cm:
            self._order({"a": ["b"], "b": ["a"]})
        self.assertIn("成环", str(cm.exception))

    def test_dependency_on_unregistered_is_hard_failure(self):
        """依赖未注册的能力必须报错。

        失效模式：depends_on 写错 id，该能力被当成"无依赖"提前执行，
        读到的是过期产物。
        """
        with self.assertRaises(SystemExit) as cm:
            self._order({"a": ["nope"]})
        self.assertIn("未注册", str(cm.exception))

    def test_real_manifest_order_is_valid(self):
        """真实清单：每个能力的依赖都排在它前面。"""
        caps = registry.load()
        order = registry.resolve_order(caps)
        pos = {cid: i for i, cid in enumerate(order)}
        for cid, cap in caps.items():
            for dep in cap.depends_on:
                self.assertLess(pos[dep], pos[cid], f"{cid} 依赖 {dep} 但顺序反了")

    def test_active_capabilities_all_have_entry_module(self):
        """active 能力的 entry 必须可导入（planned 不要求）。"""
        import importlib

        for cid, cap in registry.load().items():
            if cap.status != "active":
                continue
            mod, fn = cap.entry.split(":")
            self.assertTrue(callable(getattr(importlib.import_module(mod), fn, None)),
                            f"{cid} 的 entry {cap.entry} 不可调用")


class ArtifactExistence(unittest.TestCase):
    """active 能力的输入产物必须真实存在。

    失效模式：声明的输入文件不存在，能力读到空表并继续，
    产出一份"看起来正常"的空结论。
    """

    def test_active_inputs_exist(self):
        for cid, cap in registry.load().items():
            if cap.status != "active":
                continue
            for a in cap.inputs:
                p = registry.artifact_path(a)
                self.assertTrue(p.exists(), f"能力 {cid} 的输入 {a} 不存在: {p}")


if __name__ == "__main__":
    unittest.main()
