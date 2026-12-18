"""CD 的前置检查与 CI run 选择：文档类改动不会让聚合 ci 消失，gh 不可用应尽早失败。"""
from __future__ import annotations

import os
import plistlib
import tempfile
import unittest
from pathlib import Path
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


class SandboxReexec(unittest.TestCase):
    def test_detects_sandbox_and_guards_recursion(self):
        with mock.patch.dict(os.environ, {"CODEBUDDY_SAFE_DELETE_SANDBOX": "1"}, clear=True):
            self.assertTrue(cd._in_sandbox())
        with mock.patch.dict(os.environ, {
            "CODEBUDDY_SAFE_DELETE_SANDBOX": "1", "IC_CD_REEXEC": "1",
        }, clear=True):
            self.assertFalse(cd._in_sandbox())
        with mock.patch.dict(os.environ, {
            "PYTHONPATH": "/x/sandbox-center-runtime-kit/shim",
        }, clear=True):
            self.assertTrue(cd._in_sandbox())
        with mock.patch.dict(os.environ, {"PATH": "/usr/bin:/bin"}, clear=True):
            self.assertFalse(cd._in_sandbox())

    def test_main_hands_off_when_sandboxed(self):
        with mock.patch.object(cd, "_in_sandbox", return_value=True), \
                mock.patch.object(cd, "_reexec_outside_sandbox", return_value=7) as handoff:
            self.assertEqual(cd.main(), 7)
            handoff.assert_called_once()

    def test_host_env_strips_sandbox_injection_and_keeps_toolchain(self):
        fake = {
            "HOME": "/tmp/home",
            "PATH": "/x/sandbox-center-runtime-kit/shim/safe-bin:/usr/local/bin:/usr/bin",
            "PYTHONPATH": "/x/sandbox-center-runtime-kit/shim",
            "CODEBUDDY_SAFE_DELETE_SANDBOX": "1",
            "CODEBUDDY_TOOL_CALL_ID": "call-1",
            "IC_CD_ALLOW_PROD_WRITE": "1",
            "GH_TOKEN": "secret",
        }
        with mock.patch.dict(os.environ, fake, clear=True):
            env = cd._host_env()
        self.assertEqual(env["IC_CD_REEXEC"], "1")
        self.assertEqual(env["IC_CD_ALLOW_PROD_WRITE"], "1")
        self.assertEqual(env["GH_TOKEN"], "secret")
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("CODEBUDDY_SAFE_DELETE_SANDBOX", env)
        self.assertNotIn("CODEBUDDY_TOOL_CALL_ID", env)
        self.assertNotIn("sandbox-center-runtime-kit", env["PATH"])
        self.assertIn("/usr/local/bin", env["PATH"])

    def test_launcher_app_runs_command_with_clean_env_and_records_rc(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            log, rc = tmp / "out.log", tmp / "rc.txt"
            app = cd._write_launcher(
                tmp, ["/bin/echo", "hi there"],
                {"PATH": "/usr/bin:/bin", "IC_CD_REEXEC": "1"}, log, rc,
            )
            exe = app / "Contents" / "MacOS" / "ICCDLauncher"
            self.assertTrue(exe.is_file())
            self.assertTrue(os.access(exe, os.X_OK))
            script = exe.read_text(encoding="utf-8")
            self.assertIn("env -i", script)
            self.assertIn("IC_CD_REEXEC=1", script)
            self.assertIn("'hi there'", script)
            info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
            self.assertEqual(info["CFBundleExecutable"], "ICCDLauncher")


class ServiceWriteMode(unittest.TestCase):
    def _plist(self, tmp: Path, value: str) -> Path:
        p = tmp / "unit.plist"
        p.write_bytes(plistlib.dumps({
            "EnvironmentVariables": {"IC_ALLOW_PROD_WRITE": value},
        }))
        return p

    def test_preserves_existing_service_mode_by_default(self):
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.dict(os.environ, {}, clear=True):
            tmp = Path(td)
            self.assertTrue(cd._service_write_mode(self._plist(tmp, "1")))
            self.assertFalse(cd._service_write_mode(self._plist(tmp, "0")))
            self.assertFalse(cd._service_write_mode(tmp / "missing.plist"))

    def test_explicit_override_controls_mode(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with mock.patch.dict(os.environ, {"IC_CD_ALLOW_PROD_WRITE": "0"}, clear=True):
                self.assertFalse(cd._service_write_mode(self._plist(tmp, "1")))
            with mock.patch.dict(os.environ, {"IC_CD_ALLOW_PROD_WRITE": "1"}, clear=True):
                self.assertTrue(cd._service_write_mode(self._plist(tmp, "0")))
            with mock.patch.dict(os.environ, {"IC_CD_ALLOW_PROD_WRITE": "maybe"}, clear=True), \
                    self.assertRaises(SystemExit):
                cd._service_write_mode(self._plist(tmp, "0"))

    def test_render_plist_carries_writable_flag(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            with mock.patch.object(cd.config, "BASE", tmp):
                read_only = plistlib.loads(cd._render_plist(tmp / "prod", False))
                writable = plistlib.loads(cd._render_plist(tmp / "prod", True))
        self.assertEqual(
            read_only["EnvironmentVariables"]["IC_ALLOW_PROD_WRITE"], "0")
        self.assertEqual(
            writable["EnvironmentVariables"]["IC_ALLOW_PROD_WRITE"], "1")


if __name__ == "__main__":
    unittest.main()
