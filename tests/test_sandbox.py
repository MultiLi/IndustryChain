"""feature test 沙盒：端口从 18788 起递增、reset 保留端口、remove 释放后不复用。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def setUpModule():
    if not os.environ.get("IC_DATA_ROOT", "").strip():
        raise unittest.SkipTest("需通过 make test / make ci 在一次性 IC_DATA_ROOT 中运行")


class SandboxPorts(unittest.TestCase):
    def _run(self, *args: str, sid: str | None = None):
        env = {**os.environ, "IC_ENV": "test"}
        if sid is not None:
            env["IC_TEST_SANDBOX"] = sid
        return subprocess.run(
            [sys.executable, str(ROOT / "tools" / "sandbox.py"), *args],
            cwd=ROOT, env=env, capture_output=True, text=True, check=False,
        )

    def _registry(self) -> dict:
        p = Path(os.environ["IC_DATA_ROOT"]) / "test" / ".registry.json"
        return json.loads(p.read_text(encoding="utf-8"))

    def test_port_increments_and_reset_keeps_port(self):
        a = self._run("reset", sid="unit-a")
        self.assertEqual(a.returncode, 0, a.stderr)
        self.assertEqual(self._registry()["sandboxes"]["unit-a"]["port"], 18788)

        b = self._run("reset", sid="unit-b")
        self.assertEqual(b.returncode, 0, b.stderr)
        self.assertEqual(self._registry()["sandboxes"]["unit-b"]["port"], 18789)

        # reset 同一沙盒保留原端口
        self.assertEqual(self._run("reset", sid="unit-a").returncode, 0)
        self.assertEqual(self._registry()["sandboxes"]["unit-a"]["port"], 18788)

        # remove 后不回收端口：下一个新沙盒继续 18790
        self.assertEqual(self._run("remove", sid="unit-a").returncode, 0)
        self.assertNotIn("unit-a", self._registry()["sandboxes"])
        self.assertEqual(self._run("reset", sid="unit-c").returncode, 0)
        self.assertEqual(self._registry()["sandboxes"]["unit-c"]["port"], 18790)

        for sid in ("unit-b", "unit-c"):
            self.assertEqual(self._run("remove", sid=sid).returncode, 0)
            base = Path(os.environ["IC_DATA_ROOT"]) / "test" / sid
            self.assertFalse(base.exists())

    def test_invalid_sandbox_id_rejected(self):
        r = self._run("reset", sid="../prod")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("IC_TEST_SANDBOX", r.stderr)


if __name__ == "__main__":
    unittest.main()
