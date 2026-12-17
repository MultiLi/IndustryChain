"""CD 的前置检查与 CI run 选择：文档类改动不会让聚合 ci 消失，gh 不可用应尽早失败。"""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from tools import cd


class PickCiRun(unittest.TestCase):
    def test_picks_latest_push_main_run_for_exact_sha(self):
        runs = [
            {"head_sha": "abc", "event": "push", "head_branch": "main",
             "created_at": "2026-12-18T01:00:00Z", "status": "completed", "conclusion": "success"},
            {"head_sha": "abc", "event": "pull_request", "head_branch": "main",
             "created_at": "2026-12-18T01:05:00Z", "status": "completed", "conclusion": "success"},
            {"head_sha": "abc", "event": "push", "head_branch": "main",
             "created_at": "2026-12-18T01:10:00Z", "status": "completed", "conclusion": "success"},
            {"head_sha": "other", "event": "push", "head_branch": "main",
             "created_at": "2026-12-18T01:20:00Z"},
        ]
        picked = cd._pick_ci_run(runs, "abc")
        self.assertIsNotNone(picked)
        self.assertEqual(picked["created_at"], "2026-12-18T01:10:00Z")

    def test_returns_none_when_only_pr_runs_exist(self):
        runs = [{"head_sha": "abc", "event": "pull_request", "head_branch": "main"}]
        self.assertIsNone(cd._pick_ci_run(runs, "abc"))


class RequireGh(unittest.TestCase):
    def test_missing_gh_fails_with_install_hint(self):
        with mock.patch.object(cd.shutil, "which", return_value=None), \
                self.assertRaises(SystemExit) as ctx:
            cd._require_gh()
        self.assertIn("gh", str(ctx.exception))
        self.assertIn("gh auth login", str(ctx.exception))

    def test_unauthenticated_gh_fails_fast_with_login_hint(self):
        failed = SimpleNamespace(returncode=1, stdout="", stderr="not logged in")
        with mock.patch.object(cd.shutil, "which", return_value="/usr/bin/gh"), \
                mock.patch.object(cd.subprocess, "run", return_value=failed), \
                self.assertRaises(SystemExit) as ctx:
            cd._require_gh()
        self.assertIn("gh auth login", str(ctx.exception))
        self.assertIn("not logged in", str(ctx.exception))

    def test_authenticated_gh_passes(self):
        ok = SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(cd.shutil, "which", return_value="/usr/bin/gh"), \
             mock.patch.object(cd.subprocess, "run", return_value=ok):
            cd._require_gh()


if __name__ == "__main__":
    unittest.main()
