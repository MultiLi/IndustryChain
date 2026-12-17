"""内容侧发布通路的安全性。

锁的是一条**内容席位高频执行、却绝不能碰判断资产**的命令：`ic.desk publish`。

为什么值得单独一组测试：策展数据在代码仓之外，没有版本历史。`publish` 若混进
一个写 `work/` 的能力，内容席位一次发布就可能覆盖别人的核验结论——而且覆盖
是静默的，`git` 救不回来。这不是"以后小心点"能防的，必须机械锁死。

因此这里不断言"publish 能跑通"（那是集成测试的事），而是断言
**白名单的构成性质**：每个能力都 active、都已注册、outputs 都不在策展区。
"""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from ic import config, registry


class PublishChain(unittest.TestCase):
    def setUp(self):
        self.caps = registry.load()

    def test_chain_is_not_empty(self):
        """空白名单等于 publish 什么都不做——那比没有这条命令更坏：
        它会打印「已重建」，而页面一个字都没变。"""
        self.assertTrue(config.PUBLISH_CHAIN, "PUBLISH_CHAIN 不能为空")

    def test_every_chain_capability_is_registered_and_active(self):
        """未注册会让 publish 运行时中止；非 active 会被静默跳过。
        两种都是「发布成功但页面没变」的假成功。"""
        for cid in config.PUBLISH_CHAIN:
            self.assertIn(cid, self.caps, f"{cid} 未在 capabilities.toml 注册")
            self.assertEqual(self.caps[cid].status, "active",
                             f"{cid} 不是 active，publish 会静默跳过它")

    def test_no_chain_capability_writes_curated_data(self):
        """核心约束：发布不得写 data/ fin/ work/ docs/。

        判据看 outputs 的命名空间，不看能力名——能力可以改名，但"它写哪里"
        是唯一与数据安全相关的事实。
        """
        forbidden = set(config.PUBLISH_FORBIDDEN_OUTPUT_NS) | {"docs"}
        for cid in config.PUBLISH_CHAIN:
            for out in self.caps[cid].outputs:
                ns = out.split(".", 1)[0]
                self.assertNotIn(
                    ns, forbidden,
                    f"{cid} 输出 {out} 落在策展区 '{ns}'——"
                    f"内容席位的发布动作会写判断资产，覆盖即丢失",
                )

    def test_chain_rebuilds_what_the_page_reads(self):
        """发布必须真的重建页面读的那几份产物。

        页面读 web-public/data/*.json，而它们由 web.export 产出、输入是派生库。
        少了 derived.build，导出的是旧库；少了 web.export，页面读的还是旧 JSON。
        两者缺一，publish 都会报告成功而页面不变。
        """
        self.assertIn("derived.build", config.PUBLISH_CHAIN,
                      "不重建派生库，导出的是上一版数据")
        self.assertIn("web.export", config.PUBLISH_CHAIN,
                      "不导出前端 JSON，页面读的还是旧快照")

    def test_queue_capability_is_deliberately_excluded(self):
        """graph.verify_queue 写 work/（策展区），刻意排除。

        它确实保留人工字段，但那是实现里的 HUMAN_FIELDS 逻辑、不是契约。
        内容席位的高频动作不能建立在"但愿它没覆盖我的判断"上。
        队列刷新由架构侧 make data 负责。
        """
        self.assertNotIn("graph.verify_queue", config.PUBLISH_CHAIN)
        self.assertNotIn("capability.seed_candidates", config.PUBLISH_CHAIN)

    def test_forbidden_namespaces_cover_curated_roots(self):
        """PUBLISH_FORBIDDEN_OUTPUT_NS 必须覆盖 config.CURATED_ROOTS 的全部目录名。

        命名空间与目录名不一一对应：策展区 `data/` 在 registry 里叫 `curated`。
        因此白名单必须同时含两种写法——只写目录名会漏掉 `curated.*`，
        只写命名空间名会漏掉 `docs.library`。漏一个，守卫就有盲区，
        而盲区比没有守卫更危险。
        """
        curated_dir_names = {p.name for p in config.CURATED_ROOTS}
        self.assertTrue(
            curated_dir_names <= set(config.PUBLISH_FORBIDDEN_OUTPUT_NS),
            f"策展区目录 {curated_dir_names} 未被 "
            f"{set(config.PUBLISH_FORBIDDEN_OUTPUT_NS)} 完整覆盖",
        )
        # registry 侧的真实命名空间也必须在内，否则 arch_check 按 outputs 判不到。
        for ns in ("curated", "fin", "work"):
            self.assertIn(ns, config.PUBLISH_FORBIDDEN_OUTPUT_NS,
                          f"命名空间 '{ns}' 未列入，arch_check 会漏判")


class PublishJsonContract(unittest.TestCase):
    """`--json` 必须给出干净信封。

    失效模式：runner 会往 stdout 打进度（▶ / ✔ / ctx.note）。若不改道，
    agent 拿到的是一串中文前缀 + JSON，`json.loads` 必然失败——而 desk 的
    输出契约明确写着「agent 一律加 --json」。契约与实现不符就是 bug，
    而且是 agent 每次调用都会踩到的那种。
    """

    def _run_publish_json(self) -> tuple[str, str]:
        from ic import desk, runner

        out, err = io.StringIO(), io.StringIO()
        # runner 在 cmd_publish 内局部导入，因此 patch 的是 ic.runner.run_one 本身，
        # 而不是 desk.runner——模块级没有那个属性。
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(runner, "run_one", return_value=True), \
                mock.patch.object(desk, "store"), \
                redirect_stdout(out), redirect_stderr(err):
            desk.cmd_publish(None)
        return out.getvalue(), err.getvalue()

    def test_stdout_is_pure_json(self):
        out, _ = self._run_publish_json()
        payload = json.loads(out)  # 解析失败即测试失败
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["command"], "publish")
        self.assertEqual(payload["data"]["rebuilt"], list(config.PUBLISH_CHAIN))

    def test_progress_goes_to_stderr(self):
        """进度不能消失——人要看过程。它只是不能出现在 stdout。

        run_one 被 mock 成 no-op，因此这里断言的是「stdout 干净」这个反向性质：
        若实现忘了改道，被 mock 掉的 run_one 不会打任何东西，测试就发现不了。
        故另起一个不 mock 的用例验证改道真的发生。
        """
        _, err = self._run_publish_json()
        self.assertEqual(err, "", "run_one 被 mock 时 stderr 应为空")

    def test_real_runner_progress_is_redirected(self):
        """真跑一次：进度必须出现在 stderr，且 stdout 仍是纯 JSON。"""
        from ic import desk

        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(desk, "JSON_MODE", True), \
                redirect_stdout(out), redirect_stderr(err):
            desk.cmd_publish(None)
        json.loads(out.getvalue())  # stdout 必须可解析
        self.assertIn("▶", err.getvalue(),
                      "真跑时 runner 的进度必须改道到 stderr")
        self.assertNotIn("▶", out.getvalue(),
                         "进度泄漏到 stdout 会让 agent 解析失败")


if __name__ == "__main__":
    unittest.main()
