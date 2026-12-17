"""feature test 沙盒：18788 起分配最小空闲端口；活跃沙盒不撞号；reset 保留、remove 释放后可复用。"""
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
        self.assertNotIn("next_port", self._registry(), "端口复用规则不再使用单调计数")
        self.assertEqual(self._registry()["sandboxes"]["unit-b"]["port"], 18789)

        # reset 同一沙盒保留原端口
        self.assertEqual(self._run("reset", sid="unit-a").returncode, 0)
        self.assertEqual(self._registry()["sandboxes"]["unit-a"]["port"], 18788)

        # remove 后释放端口：新沙盒复用最小空闲端口 18788
        self.assertEqual(self._run("remove", sid="unit-a").returncode, 0)
        self.assertNotIn("unit-a", self._registry()["sandboxes"])
        self.assertEqual(self._run("reset", sid="unit-c").returncode, 0)
        self.assertEqual(self._registry()["sandboxes"]["unit-c"]["port"], 18788)

        # 活跃的 unit-c 占着 18788；再建 unit-d 取下一个空闲 18789（刚删除 unit-b 释放）
        self.assertEqual(self._run("remove", sid="unit-b").returncode, 0)
        self.assertEqual(self._run("reset", sid="unit-d").returncode, 0)
        self.assertEqual(self._registry()["sandboxes"]["unit-d"]["port"], 18789)

        for sid in ("unit-b", "unit-c", "unit-d"):
            self.assertEqual(self._run("remove", sid=sid).returncode, 0)
            base = Path(os.environ["IC_DATA_ROOT"]) / "test" / sid
            self.assertFalse(base.exists())

    def test_invalid_sandbox_id_rejected(self):
        r = self._run("reset", sid="../prod")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("IC_TEST_SANDBOX", r.stderr)


if __name__ == "__main__":
    unittest.main()
