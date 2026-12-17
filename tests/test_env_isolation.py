"""环境与数据边界：prod / test feature 沙盒隔离、prod 只读守卫、代码契约共享。

本文件是**架构性断言**，不是业务逻辑测试。它守的是：
  1. 数据在代码仓之外——仓内操作（切分支、git clean）碰不到判断资产
  2. prod 与每个 feature test 沙盒绝不共享数据根；非法 sandbox id 被拒
  3. prod 策展数据只读——开发过程不能覆盖判断资产
  4. 代码与契约不分环境——否则 framework 校验抓不到漂移

**本文件只在 hermetic 临时 IC_DATA_ROOT 中运行**（make test / make ci 自动设置），
绝不写真实 `~/WorkBuddy/IndustryChain-data`。若有人直接跑 unittest 且未设置
IC_DATA_ROOT，整组跳过。
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def setUpModule():
    if not os.environ.get("IC_DATA_ROOT", "").strip():
        raise unittest.SkipTest("需通过 make test / make ci 在一次性 IC_DATA_ROOT 中运行")


def _probe(env: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """在子进程里以指定 IC_ENV 导入 config，取路径映射。"""
    code = (
        "from ic import config as c;"
        "print(c.ENV);"
        "print(c.BASE);"
        "print(c.CURATED);"
        "print(c.WEB_DIST);"
        "print(c.SCHEMA);"
        "print(c.CAPABILITIES);"
        "print(c.prod_write_allowed());"
        "print(c.SANDBOX or '<none>');"
    )
    env = {**os.environ, "IC_ENV": env}
    if extra:
        env.update(extra)
    r = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT, capture_output=True, text=True, env=env, check=True,
    )
    lines = r.stdout.strip().splitlines()
    keys = ("env", "base", "curated", "dist", "schema", "capabilities", "writable", "sandbox")
    return dict(zip(keys, lines, strict=True))


class EnvSelection(unittest.TestCase):
    def test_default_is_prod(self):
        env = {k: v for k, v in os.environ.items() if k != "IC_ENV"}
        r = subprocess.run(
            [sys.executable, "-c", "from ic import config; print(config.ENV)"],
            cwd=ROOT, capture_output=True, text=True, env=env, check=True,
        )
        self.assertEqual(r.stdout.strip(), "prod", "不设 IC_ENV 时必须是 prod")

    def test_invalid_env_is_rejected(self):
        """非法环境（包括已退役的 dev）必须硬失败，不能静默落到 prod。"""
        for bad in ("staging", "dev"):
            env = {**os.environ, "IC_ENV": bad}
            r = subprocess.run(
                [sys.executable, "-c", "from ic import config"],
                cwd=ROOT, capture_output=True, text=True, env=env,
            )
            self.assertNotEqual(r.returncode, 0, f"IC_ENV={bad} 应被拒绝")
            self.assertIn("IC_ENV", r.stderr)


class SandboxIsolation(unittest.TestCase):
    """prod 固定根与 test/<sandbox> 隔离，沙盒 id 不可逃逸。"""

    def test_prod_and_test_sandboxes_have_distinct_roots(self):
        prod = _probe("prod")
        a = _probe("test", {"IC_TEST_SANDBOX": "feat-alpha"})
        b = _probe("test", {"IC_TEST_SANDBOX": "feat-beta"})
        prod_base = Path(prod["base"]).resolve()
        self.assertEqual(prod["sandbox"], "<none>")
        self.assertEqual(a["sandbox"], "feat-alpha")
        self.assertEqual(b["sandbox"], "feat-beta")
        self.assertNotEqual(Path(a["base"]).resolve(), prod_base)
        self.assertNotEqual(Path(b["base"]).resolve(), prod_base)
        self.assertNotEqual(Path(a["base"]).resolve(), Path(b["base"]).resolve())
        for p in (a, b):
            self.assertFalse(Path(p["base"]).resolve().is_relative_to(prod_base))

    def test_every_env_data_roots_are_outside_repo(self):
        cases = [("prod", None),
                 ("test", {"IC_TEST_SANDBOX": "feat-alpha"}),
                 ("test", {"IC_TEST_SANDBOX": "feat-beta"})]
        for env, extra in cases:
            p = _probe(env, extra)
            for key in ("base", "curated", "dist"):
                path = Path(p[key]).resolve()
                self.assertFalse(path.is_relative_to(ROOT.resolve()),
                                 f"{p['sandbox'] or env} 的 {key} 落在代码仓内：{path}")

    def test_dist_is_under_its_own_sandbox(self):
        for sid in ("feat-alpha", "feat-beta"):
            p = _probe("test", {"IC_TEST_SANDBOX": sid})
            base = Path(p["base"]).resolve()
            dist = Path(p["dist"]).resolve()
            self.assertTrue(dist.is_relative_to(base), f"{sid} 产物跑出了自己的沙盒：{dist}")
            self.assertEqual(dist.parent, base)

    def test_unsafe_or_legacy_sandbox_ids_are_rejected(self):
        for bad in ("../prod", "a/b", "..", "Feat-Upper", "-leading", "data", "web-public", ""):
            if bad == "":
                continue  # 空值表示自动推导，不是显式 id
            env = {**os.environ, "IC_ENV": "test", "IC_TEST_SANDBOX": bad}
            r = subprocess.run(
                [sys.executable, "-c", "from ic import config; print(config.BASE)"],
                cwd=ROOT, capture_output=True, text=True, env=env,
            )
            self.assertNotEqual(r.returncode, 0, f"非法 sandbox id {bad!r} 应被拒绝")


class ProdCuratedIsReadOnly(unittest.TestCase):
    """prod 策展数据默认只读；探测写入只发生在临时 IC_DATA_ROOT 内。"""

    def _write_attempt(self, env: str, target: str, extra: dict[str, str] | None = None):
        code = (
            "from ic import config, store, registry\n"
            f"target = {target}\n"
            "store.write_text(target, 'PROBE')\n"
        )
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=ROOT, capture_output=True, text=True,
            env={**os.environ, "IC_ENV": env, **(extra or {})},
        )

    def test_prod_curated_write_is_rejected(self):
        r = self._write_attempt("prod", "registry.artifact_path('curated.nodes')")
        self.assertNotEqual(r.returncode, 0, "prod 策展数据写入必须被拒绝")
        self.assertIn("只读", r.stderr, f"拒绝理由应说明只读，实际：{r.stderr}")

    def test_prod_fin_and_work_are_also_protected(self):
        for artifact in ("fin.quarterly", "work.verify_queue"):
            r = self._write_attempt("prod", f"registry.artifact_path({artifact!r})")
            self.assertNotEqual(r.returncode, 0, f"prod 的 {artifact} 必须只读")

    def test_prod_derived_write_is_allowed(self):
        """派生产物是缓存，prod 必须能重建；写临时探针后删除（在临时根内）。"""
        r = self._write_attempt("prod", "config.MARTS / '_probe.md'")
        self.assertEqual(r.returncode, 0, f"prod 派生产物应可写：{r.stderr}")
        probe = Path(_probe("prod")["base"]) / "marts" / "_probe.md"
        probe.unlink(missing_ok=True)

    def test_test_sandbox_is_writable(self):
        r = self._write_attempt(
            "test", "config.WORK / '_probe.csv'",
            extra={"IC_TEST_SANDBOX": "feat-probe"},
        )
        self.assertEqual(r.returncode, 0, f"test 沙盒策展区应可写：{r.stderr}")
        probe = Path(_probe("test", {"IC_TEST_SANDBOX": "feat-probe"})["base"]) / "work" / "_probe.csv"
        probe.unlink(missing_ok=True)

    def test_explicit_override_unlocks_prod(self):
        r = self._write_attempt(
            "prod", "config.WORK / '_probe.csv'",
            extra={"IC_ALLOW_PROD_WRITE": "1"},
        )
        self.assertEqual(r.returncode, 0, f"显式放行后应可写：{r.stderr}")
        probe = Path(_probe("prod")["base"]) / "work" / "_probe.csv"
        probe.unlink(missing_ok=True)

    def test_guard_only_locks_prod(self):
        self.assertEqual(_probe("prod")["writable"], "False")
        self.assertEqual(_probe("prod", {"IC_ALLOW_PROD_WRITE": "1"})["writable"], "True")
        self.assertEqual(_probe("test", {"IC_TEST_SANDBOX": "feat-alpha"})["writable"], "False")


class ContractsAreShared(unittest.TestCase):
    """代码与契约不分环境；同一份 schema / capabilities.toml 留在仓内。"""

    def test_schema_and_manifest_identical_across_envs(self):
        ref = _probe("prod")
        for env, extra in (("test", {"IC_TEST_SANDBOX": "feat-alpha"}),
                           ("test", {"IC_TEST_SANDBOX": "feat-beta"})):
            p = _probe(env, extra)
            self.assertEqual(p["schema"], ref["schema"], "schema 必须共享")
            self.assertEqual(p["capabilities"], ref["capabilities"], "capabilities.toml 必须共享")

    def test_schema_and_manifest_stay_in_repo(self):
        p = _probe("prod")
        for key in ("schema", "capabilities"):
            self.assertTrue(Path(p[key]).resolve().is_relative_to(ROOT.resolve()),
                            f"{key} 必须留在代码仓内：{p[key]}")

    def test_manifest_loads_in_every_env(self):
        for env, extra in (("prod", None),
                           ("test", {"IC_TEST_SANDBOX": "feat-alpha"}),
                           ("test", {"IC_TEST_SANDBOX": "feat-beta"})):
            r = subprocess.run(
                [sys.executable, "-c", "from ic import registry; print(len(registry.load()))"],
                cwd=ROOT, capture_output=True, text=True,
                env={**os.environ, "IC_ENV": env, **(extra or {})},
            )
            self.assertEqual(r.returncode, 0, f"{env} {extra or ''} 加载清单失败: {r.stderr}")


if __name__ == "__main__":
    unittest.main()
