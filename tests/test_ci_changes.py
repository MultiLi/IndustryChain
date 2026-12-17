"""CI 按路径精准触发：分类纯函数与数据路径 hygiene 守卫。"""
from __future__ import annotations

import unittest

from tools import ci_changes


class ClassifyByChangedPaths(unittest.TestCase):
    def test_docs_only_runs_no_heavy_gate(self):
        f = ci_changes.classify(["docs/WORKFLOW.md", "README.md", "AGENTS.md",
                                 ".workbuddy/skills/industrychain-content/SKILL.md"])
        self.assertEqual(f, {"backend": False, "web": False})

    def test_other_non_code_files_also_skip_heavy_gates(self):
        f = ci_changes.classify(["./LICENSE", ".gitignore", "docs/DATA.md", "docs/ROADMAP.md"])
        self.assertEqual(f, {"backend": False, "web": False})

    def test_backend_files_trigger_backend_only(self):
        for p in ("ic/content.py", "tools/sandbox.py", "tests/test_raw.py",
                  "capabilities.toml", ".githooks/pre-commit"):
            self.assertEqual(ci_changes.classify([p]), {"backend": True, "web": False}, p)

    def test_expert_registry_changes_trigger_backend_only(self):
        for p in ("experts/registry.toml", "experts/technical/profile.toml",
                  "experts/research/playbook.md"):
            self.assertEqual(ci_changes.classify([p]), {"backend": True, "web": False}, p)

    def test_web_files_trigger_web_only(self):
        for p in ("web/src/App.tsx", "web/vite.config.ts", "web/package-lock.json"):
            self.assertEqual(ci_changes.classify([p]), {"backend": False, "web": True}, p)

    def test_orchestration_contract_changes_trigger_both(self):
        for p in ("Makefile", "pyproject.toml", "domains/ai-compute/framework.json",
                  ".github/workflows/ci.yml"):
            self.assertEqual(ci_changes.classify([p]), {"backend": True, "web": True}, p)

    def test_mixed_paths_union(self):
        f = ci_changes.classify(["docs/WORKFLOW.md", "web/src/data.ts", "ic/config.py"])
        self.assertEqual(f, {"backend": True, "web": True})

    def test_workflow_dispatch_runs_all(self):
        self.assertEqual(ci_changes.classify(None), {"backend": True, "web": True})


class ForbiddenDataPaths(unittest.TestCase):
    def test_data_and_artifacts_are_forbidden(self):
        for p in ("data/store.sqlite", "web/public/data/nodes.json", "web/dist/index.html",
                  "derived/graph.sqlite", "prod/data/store.sqlite", "raw/R-abc/original.pdf",
                  ".workbuddy/memory/2026.md", ".workbuddy/review-20261217/out/x.jsonl",
                  "runs/runs.jsonl", "tests/fixture.sqlite"):
            self.assertTrue(ci_changes.is_forbidden_path(p), p)

    def test_source_docs_and_tests_are_allowed(self):
        for p in ("ic/config.py", "tools/cd.py", "tests/test_raw.py", "docs/WORKFLOW.md",
                  "web/src/App.tsx", "domains/ai-compute/responsibilities.json", "capabilities.toml"):
            self.assertFalse(ci_changes.is_forbidden_path(p), p)


if __name__ == "__main__":
    unittest.main()
