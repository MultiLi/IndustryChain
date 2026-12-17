"""环境与数据边界：验证仓外数据根、prod 只读守卫、代码契约共享。

这些是**架构性**断言，不是业务逻辑测试。它们守的是三条线：
  1. 数据在代码仓之外——仓内操作（切分支、git clean）碰不到判断资产
  2. prod 策展数据只读——开发过程不能覆盖判断资产
  3. 代码与契约不分环境——否则 framework 校验抓不到漂移

一旦被改坏，dev 里的实验会静默流进 prod，而这类错误不会报任何异常——
只是某天发现结论基于一份没人记得的数据。

**本文件不写任何真实数据文件**：早先版本往沙箱写垃圾来"证明"隔离性，
恢复逻辑出 bug 后污染了沙箱，导致后续环境全线失败。测试不该修改被测环境的状态。
"""
from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _probe(env: str, extra: dict[str, str] | None = None) -> dict[str, str]:
    """在子进程里以指定 IC_ENV 导入 config，取路径映射。

    config 在导入期就固化环境，进程内无法切换，因此必须子进程。
    """
    code = (
        "from ic import config as c;"
        "print(c.ENV);"
        "print(c.BASE);"
        "print(c.CURATED);"
        "print(c.WEB_DIST);"
        "print(c.SCHEMA);"
        "print(c.CAPABILITIES);"
        "print(c.prod_write_allowed())"
    )
    r = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT, capture_output=True, text=True,
        env={**os.environ, "IC_ENV": env, **(extra or {})}, check=True,
    )
    lines = r.stdout.strip().splitlines()
    keys = ("env", "base", "curated", "dist", "schema", "capabilities", "writable")
    return dict(zip(keys, lines, strict=True))


class EnvSelection(unittest.TestCase):
    def test_default_is_prod(self):
        r = subprocess.run(
            [sys.executable, "-c", "from ic import config; print(config.ENV)"],
            cwd=ROOT, capture_output=True, text=True,
            env={k: v for k, v in os.environ.items() if k != "IC_ENV"}, check=True,
        )
        self.assertEqual(r.stdout.strip(), "prod", "不设 IC_ENV 时必须是 prod")

    def test_invalid_env_is_rejected(self):
        """非法环境必须硬失败。

        失效模式：IC_ENV=staging 被静默当成 prod，于是有人以为在 staging 试验，
        实际改的是 prod 数据。
        """
        r = subprocess.run(
            [sys.executable, "-c", "from ic import config"],
            cwd=ROOT, capture_output=True, text=True,
            env={**os.environ, "IC_ENV": "staging"},
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("IC_ENV", r.stderr)


class DataIsOutsideRepo(unittest.TestCase):
    """数据根必须在代码仓之外——这是本轮改造的核心约束。

    失效模式：数据留在仓内，`git clean -fdx` 或切分支会连带影响判断资产；
    更隐蔽的是 dev 沙箱与 prod 在同一棵目录树里，一次 `rm -rf` 路径写错就全丢。
    """

    def test_every_env_data_root_is_outside_repo(self):
        for env in ("prod", "dev", "test"):
            p = _probe(env)
            for key in ("base", "curated", "dist"):
                path = Path(p[key]).resolve()
                self.assertFalse(
                    path.is_relative_to(ROOT.resolve()),
                    f"{env} 的 {key} 落在代码仓内：{path}",
                )

    def test_envs_do_not_share_data_root(self):
        seen = {env: Path(_probe(env)["base"]).resolve() for env in ("prod", "dev", "test")}
        self.assertEqual(len(set(seen.values())), 3,
                         f"三环境必须指向不同数据根，实际：{seen}")

    def test_dist_is_under_its_own_env_base(self):
        """产物必须与数据同环境，否则一次构建会覆盖别的环境。"""
        for env in ("prod", "dev", "test"):
            p = _probe(env)
            base = Path(p["base"]).resolve()
            dist = Path(p["dist"]).resolve()
            self.assertTrue(dist.is_relative_to(base),
                            f"{env} 的前端产物跑出了自己的数据根：{dist} 不在 {base} 下")


class ProdCuratedIsReadOnly(unittest.TestCase):
    """prod 策展数据默认只读——开发过程不得覆盖判断资产。"""

    def _write_attempt(self, env: str, target: str, extra: dict[str, str] | None = None):
        """在子进程里尝试写指定目标，返回 (returncode, stderr)。"""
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
        """派生产物是缓存，prod 必须能重建——否则连 run-all 都跑不了。

        写的是临时探针文件，用完即删。
        """
        r = self._write_attempt("prod", "config.MARTS / '_probe.md'")
        self.assertEqual(r.returncode, 0, f"prod 派生产物应可写：{r.stderr}")
        probe = Path(_probe("prod")["base"]) / "marts" / "_probe.md"
        probe.unlink(missing_ok=True)

    def test_dev_curated_write_is_allowed(self):
        r = self._write_attempt("dev", "config.WORK / '_probe.csv'")
        self.assertEqual(r.returncode, 0, f"dev 策展区应可写：{r.stderr}")
        probe = Path(_probe("dev")["base"]) / "work" / "_probe.csv"
        probe.unlink(missing_ok=True)

    def test_explicit_override_unlocks_prod(self):
        """IC_ALLOW_PROD_WRITE=1 是明确的「我要改判断资产」声明。"""
        r = self._write_attempt(
            "prod", "config.WORK / '_probe.csv'",
            extra={"IC_ALLOW_PROD_WRITE": "1"},
        )
        self.assertEqual(r.returncode, 0, f"显式放行后应可写：{r.stderr}")
        probe = Path(_probe("prod")["base"]) / "work" / "_probe.csv"
        probe.unlink(missing_ok=True)

    def test_guard_only_locks_prod(self):
        """守卫只锁 prod：dev/test 写入不受开关影响。

        `prod_write_allowed()` 只读环境变量，不代表守卫是否生效——
        守卫是否生效由 `assert_writable` 里的 ENV 判断决定，已由上面
        「dev 可写 / prod 拒绝」两组行为测试覆盖。这里只确认开关语义。
        """
        self.assertEqual(_probe("prod")["writable"], "False")
        self.assertEqual(_probe("prod", {"IC_ALLOW_PROD_WRITE": "1"})["writable"], "True")


class ContractsAreShared(unittest.TestCase):
    """代码与契约不分环境——这是环境设计的核心约束。

    失效模式：若 schema 或 capabilities.toml 也分环境，dev 用一套口径、
    prod 用另一套，`validate_framework()` 就再也抓不到漂移，
    而"同一份代码跑所有环境"这个前提也没了。
    """

    def test_schema_and_manifest_identical_across_envs(self):
        ref = _probe("prod")
        for env in ("dev", "test"):
            p = _probe(env)
            self.assertEqual(p["schema"], ref["schema"], f"{env} 的 schema 与 prod 不同")
            self.assertEqual(p["capabilities"], ref["capabilities"],
                             f"{env} 的 capabilities.toml 与 prod 不同")

    def test_schema_and_manifest_stay_in_repo(self):
        """契约必须在仓内——它是代码的一部分，随 git 版本化。"""
        p = _probe("prod")
        for key in ("schema", "capabilities"):
            self.assertTrue(Path(p[key]).resolve().is_relative_to(ROOT.resolve()),
                            f"{key} 必须留在代码仓内：{p[key]}")

    def test_manifest_loads_in_every_env(self):
        """三环境都必须能加载同一份能力清单。"""
        for env in ("prod", "dev", "test"):
            r = subprocess.run(
                [sys.executable, "-c", "from ic import registry; print(len(registry.load()))"],
                cwd=ROOT, capture_output=True, text=True,
                env={**os.environ, "IC_ENV": env},
            )
            self.assertEqual(r.returncode, 0, f"{env} 加载清单失败: {r.stderr}")


if __name__ == "__main__":
    unittest.main()
