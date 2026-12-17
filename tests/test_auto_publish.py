"""写回后自动发布的契约。

锁的不是「自动发布能跑通」（那是集成测试的事），而是三条**容易在重构中被
悄悄改掉**的性质：

1. 写回命令默认必须发布——发布是写回的一部分，不是写回之后的另一个动作。
2. 发布失败**不能**把写回报告成失败。判断已经落库，报失败会让人重跑
   `verify`，而重跑 promote 会往 note 里再追加一条摘录——用重复换不来正确。
3. `--no-publish` 必须真的不发布，且必须说清「页面仍是旧数据」。

为什么值得单独一组测试：策展数据在仓外、没有版本历史，而自动发布跑的是
`config.PUBLISH_CHAIN`。若哪天白名单被改动、或自动发布被误接进写回路径的
错误分支，失效是静默的——页面上看不到，git 也救不回来。
"""
from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from ic import config, desk, runner


def _args(**kw):
    """构造一个只带 no_publish 的最小 namespace。"""
    return mock.Mock(**{"no_publish": False, **kw})


class AutoPublishDefault(unittest.TestCase):
    """写回命令默认发布。"""

    def _run(self, command: str, no_publish: bool = False):
        """跑一次 _run_write，fn 与 _rebuild 都被替掉，只观察接线。"""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_rebuild",
                                  return_value=(["derived.build"], {}, "")), \
                mock.patch.object(desk, "_preview_url",
                                  return_value="http://127.0.0.1:8787"), \
                redirect_stdout(out), redirect_stderr(err):
            rc = desk._run_write(command, lambda: "写好了",
                                 publish=not no_publish)
        return rc, out.getvalue(), err.getvalue()

    def test_write_publishes_by_default(self):
        _, out, _ = self._run("verify")
        payload = json.loads(out)
        self.assertTrue(payload["data"]["published"],
                        "写回默认必须自动发布——否则页面看不到刚写的判断")

    def test_no_publish_skips_rebuild(self):
        """--no-publish 必须真的不跑重建，而不只是不打印「已发布」。"""
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_rebuild") as rb, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            desk._run_write("set", lambda: "写好了", publish=False)
        rb.assert_not_called()

    def test_no_publish_says_page_is_stale(self):
        """跳过发布必须说清后果，否则「页面没变」会被当成 bug 去查。"""
        _, out, _ = self._run("set", no_publish=True)
        payload = json.loads(out)
        self.assertFalse(payload["data"]["published"])
        self.assertIn("publish", payload["data"]["next"],
                      "跳过发布时必须给出后续的发布命令")


class PublishFailureIsNotWriteFailure(unittest.TestCase):
    """发布失败 ≠ 写回失败。"""

    def test_rebuild_failure_keeps_write_success(self):
        out = io.StringIO()
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_rebuild",
                                  return_value=([], {}, "web.export 失败")), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = desk._run_write("verify", lambda: "写好了", publish=True)

        # 返回码必须是 0：判断已落库，报失败会诱导人重跑 verify，
        # 而重跑 promote 会往 note 里再追加一条摘录。
        self.assertEqual(rc, 0, "发布失败不得把写回报告成失败")
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"], "写回本身成功，信封必须 ok")
        self.assertFalse(payload["data"]["published"])
        self.assertIn("web.export", payload["data"]["publish_error"])

    def test_rebuild_failure_tells_user_not_to_rewrite(self):
        """提示里必须写明「重跑发布，不要重跑写回」。"""
        lines: list[str] = []
        data: dict = {}
        with mock.patch.object(desk, "_rebuild",
                              return_value=([], {}, "boom")), \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            lines, data = desk._auto_publish("verify", lines, data)
        joined = "\n".join(lines)
        self.assertIn("publish", joined, "必须给出重跑发布的命令")
        self.assertIn("不要重跑写回", joined,
                      "不写这句，人会去重跑 verify——那会往 note 追加重复摘录")


class ReviewPublishes(unittest.TestCase):
    """复核进入统一判断投影与页面后，review 必须和核验一样自动发布。"""

    def test_review_command_publishes_after_append(self):
        out = io.StringIO()
        args = mock.Mock(tier="company", ref_id="E001", verdict="uphold",
                         reviewer="macro-1", reason="结构自洽", note="",
                         scope="structural", specialty="", no_publish=False,
                         seat_sub="macro", seat_top=None, json_sub=True)
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_seat_from", return_value="macro"), \
                mock.patch.object(desk.content, "review", return_value="复核 RV001 已记录") as rv, \
                mock.patch.object(desk, "_rebuild",
                                  return_value=(["derived.build", "web.export"], {}, "")) as rb, \
                mock.patch.object(desk, "_preview_url", return_value=""), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = desk.cmd_review(args)
        self.assertEqual(rc, 0)
        rv.assert_called_once()
        rb.assert_called_once()
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["data"]["published"])
        self.assertEqual(payload["data"]["rebuilt"], ["derived.build", "web.export"])

    def test_review_no_publish_is_honored(self):
        out = io.StringIO()
        args = mock.Mock(tier="company", ref_id="E001", verdict="uphold",
                         reviewer="r", reason="核对原文一致", note="",
                         scope="evidence", specialty="", no_publish=True,
                         seat_sub="research", seat_top=None, json_sub=True)
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_seat_from", return_value="research"), \
                mock.patch.object(desk.content, "review", return_value="复核 RV001 已记录"), \
                mock.patch.object(desk, "_rebuild") as rb, \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = desk.cmd_review(args)
        self.assertEqual(rc, 0)
        rb.assert_not_called()
        self.assertFalse(json.loads(out.getvalue())["data"]["published"])


class ServeUsesSamePublishChain(unittest.TestCase):
    """网页写回不能再偷偷重建 work/verify_queue，否则与 CLI 发布链分叉。"""

    def test_refresh_runs_only_publish_chain(self):
        from ic import serve
        done = mock.Mock(returncode=0, stdout="", stderr="")
        with mock.patch.object(serve.subprocess, "run", return_value=done) as run:
            ok, err = serve._refresh()
        self.assertTrue(ok)
        self.assertEqual(err, "")
        cmd = run.call_args.args[0]
        tail = cmd[cmd.index("run") + 1:]
        self.assertEqual(tail, list(config.PUBLISH_CHAIN))
        self.assertNotIn("graph.verify_queue", tail)


class CapturePublishesEvidenceView(unittest.TestCase):
    """capture 改的是 raw/ 原件，而凭证库页面读 evidence.json：不发布就看不到新原件。"""

    def _run(self, no_publish: bool = False):
        out, err = io.StringIO(), io.StringIO()
        args = mock.Mock(target="/tmp/notice.html", no_publish=no_publish,
                         seat_sub="research", seat_top=None, json_sub=True)
        desc = {
            "id": "R-0123456789abcdef", "media_type": "text/html", "size": 42,
            "deduplicated": False, "path": "/data/raw/R-0123456789abcdef/original.html",
            "source": "/tmp/notice.html", "captured_at": "2026-12-17T12:00:00+08:00",
            "captured_by": "research", "sha256": "0" * 64, "final_url": "",
            "text_extractable": True,
        }
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_seat_from", return_value="research"), \
                mock.patch.object(desk.raw_evidence, "capture_file", return_value=desc), \
                mock.patch.object(desk.raw_evidence, "describe", return_value=desc), \
                mock.patch.object(desk, "_rebuild",
                                  return_value=(["derived.build", "evidence.export"], {}, "")) as rb, \
                mock.patch.object(desk, "_preview_url", return_value=""), \
                redirect_stdout(out), redirect_stderr(err):
            rc = desk.cmd_capture(args)
        return rc, json.loads(out.getvalue()), rb

    def test_capture_publishes_by_default(self):
        rc, payload, rb = self._run()
        self.assertEqual(rc, 0)
        rb.assert_called_once()
        self.assertTrue(payload["data"]["published"])
        self.assertEqual(payload["data"]["rebuilt"], ["derived.build", "evidence.export"])

    def test_capture_no_publish_says_page_is_stale(self):
        rc, payload, rb = self._run(no_publish=True)
        self.assertEqual(rc, 0)
        rb.assert_not_called()
        self.assertFalse(payload["data"]["published"])
        self.assertIn("publish", payload["data"]["next"])


class VerifyBatchPublishesOnce(unittest.TestCase):
    """整批只发布一次：逐条发布会让 100 条的批次跑 100 次全链路。"""

    def _run_batch(self, results, no_publish=False):
        # 输入必须是合法 JSONL：cmd_verify_batch 会先解析输入再调 verify_batch，
        # 空输入会在解析阶段就退出，根本到不了发布分支。
        jsonl = "\n".join(json.dumps({"ref_id": r["ref_id"]}) for r in results)
        out = io.StringIO()
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(desk, "_read_input", return_value=jsonl), \
                mock.patch.object(desk.content, "verify_batch",
                                  return_value=results), \
                mock.patch.object(desk, "_rebuild",
                                  return_value=(["derived.build"], {}, "")) as rb, \
                mock.patch.object(desk, "_preview_url", return_value=""), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = desk.cmd_verify_batch(_args(no_publish=no_publish,
                                             file="-"))
        return rc, out.getvalue(), rb

    def test_all_ok_publishes_once(self):
        results = [{"ok": True, "ref_id": f"E{i}", "message": "好"}
                   for i in range(5)]
        _, out, rb = self._run_batch(results)
        self.assertEqual(rb.call_count, 1, "整批必须只发布一次")
        self.assertTrue(json.loads(out)["data"]["published"])

    def test_all_failed_does_not_publish(self):
        """全部失败时没有任何可发布的内容，跑重建只是白等。"""
        results = [{"ok": False, "ref_id": f"E{i}", "error": "不在队列"}
                   for i in range(3)]
        _, out, rb = self._run_batch(results)
        rb.assert_not_called()
        self.assertFalse(json.loads(out)["data"]["published"])

    def test_partial_success_publishes(self):
        """部分成功也要发布——成功的那些必须可见。"""
        results = [{"ok": True, "ref_id": "E1", "message": "好"},
                   {"ok": False, "ref_id": "E2", "error": "不在队列"}]
        _, out, rb = self._run_batch(results)
        self.assertEqual(rb.call_count, 1)
        self.assertTrue(json.loads(out)["data"]["published"])

    def test_exit_code_reflects_write_not_publish(self):
        """退出码只看写回成败：发布失败不该让整批变红。"""
        results = [{"ok": False, "ref_id": "E1", "error": "不在队列"}]
        rc, _, _ = self._run_batch(results)
        self.assertEqual(rc, 1, "有写回失败时退出码必须是 1")


class PublishCommandStillWorks(unittest.TestCase):
    """显式 publish 命令不能因为自动发布而退化。"""

    def test_explicit_publish_rebuilds(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(runner, "run_one", return_value=True), \
                mock.patch.object(desk, "store"), \
                redirect_stdout(out), redirect_stderr(err):
            desk.cmd_publish(None)
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["data"]["rebuilt"], list(config.PUBLISH_CHAIN))

    def test_explicit_publish_reports_failure(self):
        out = io.StringIO()
        with mock.patch.object(desk, "JSON_MODE", True), \
                mock.patch.object(runner, "run_one", return_value=False), \
                mock.patch.object(desk, "store"), \
                redirect_stdout(out), redirect_stderr(io.StringIO()):
            rc = desk.cmd_publish(None)
        self.assertEqual(rc, 1)
        self.assertFalse(json.loads(out.getvalue())["ok"])


class PreviewUrlProbe(unittest.TestCase):
    """探测服务是否在跑：死 URL 会让人以为发布没生效而重复提交。"""

    def test_returns_empty_when_nothing_listening(self):
        # 用一个几乎不可能被占用的端口。
        with mock.patch.object(desk, "PREVIEW_PORT", 9):
            self.assertEqual(desk._preview_url(), "")

    def test_returns_url_when_listening(self):
        import socket

        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            with mock.patch.object(desk, "PREVIEW_PORT", port):
                self.assertEqual(desk._preview_url(), f"http://127.0.0.1:{port}")
        finally:
            srv.close()


if __name__ == "__main__":
    unittest.main()
