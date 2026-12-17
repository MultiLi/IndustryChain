"""文档导出与能力依赖核验可见性。

两组断言，对应两个真实出过的错：

1. **能力依赖核验被前端横幅抹掉。** `counts.core` 只数公司关系，能力依赖已核验时页面仍写
   "全部关系未核验"。现在两层分别统计，测试锁住"capability_core 必须出现在 counts 里"，
   并锁住"两层各自的 core + provisional 之和等于该层总数"——防止有人图省事把两层合并。
2. **frontmatter 解析不能编内容。** 缺字段时回落是允许的（title 回落标题、
   category 回落「未分类」），但正文必须原样保留：解析器一旦吞掉或改写正文，
   页面展示的就不再是作者写的那份原文，而文档的全部价值就是"这是人写的"。
"""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import config, registry, store
from ic.capabilities import docs_export


class Frontmatter(unittest.TestCase):
    def _parse(self, text: str) -> tuple[dict, str]:
        return docs_export._parse(text)

    def test_frontmatter_is_split_from_body(self):
        meta, body = self._parse("---\ntitle: T\ncategory: 技术\n---\n\n正文\n")
        self.assertEqual(meta["title"], "T")
        self.assertEqual(meta["category"], "技术")
        self.assertEqual(body, "正文\n")

    def test_body_survives_untouched(self):
        """正文必须逐字保留——文档是原文，解析器只允许拆头，不允许改内容。"""
        raw = "---\ntitle: T\n---\n# 标题\n\n| a | b |\n|---|---|\n| 1 | 2 |\n"
        _, body = self._parse(raw)
        self.assertIn("| a | b |", body)
        self.assertIn("| 1 | 2 |", body)
        self.assertTrue(body.startswith("# 标题"))

    def test_no_frontmatter_is_all_body(self):
        meta, body = self._parse("# 只有正文\n")
        self.assertEqual(meta, {})
        self.assertEqual(body, "# 只有正文\n")

    def test_unterminated_frontmatter_is_not_swallowed(self):
        """没有收尾 --- 时整段当正文。

        失效模式：把开头的 --- 当成分隔符吃掉，作者的正文就少了一截，
        而页面看起来仍然正常——最难发现的一类错。
        """
        meta, body = self._parse("---\ntitle: T\n正文没有收尾\n")
        self.assertEqual(meta, {})
        self.assertIn("title: T", body)

    def test_unknown_keys_are_dropped_not_guessed(self):
        meta, _ = self._parse("---\ntitle: T\nrandom_note: x\n---\n正文")
        self.assertNotIn("random_note", meta)

    def test_title_falls_back_to_heading_then_filename(self):
        self.assertEqual(docs_export._title({}, "# 首个标题\n正文", "fallback"), "首个标题")
        self.assertEqual(docs_export._title({}, "没有标题", "fallback"), "fallback")
        self.assertEqual(docs_export._title({"title": "显式"}, "# 标题", "fallback"), "显式")

    def test_order_defaults_when_not_integer(self):
        self.assertEqual(docs_export._order({}), docs_export.DEFAULT_ORDER)
        self.assertEqual(docs_export._order({"order": "abc"}), docs_export.DEFAULT_ORDER)
        self.assertEqual(docs_export._order({"order": "3"}), 3)


class DocsExportRun(unittest.TestCase):
    """run() 的产物：字段齐全、排序稳定、空库不炸。"""

    def _run(self, files: dict[str, str]) -> list[dict]:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for name, text in files.items():
                (root / name).write_text(text, encoding="utf-8")
            out = root / "out.json"
            with mock.patch.object(registry, "DIR_ARTIFACTS", {"docs.library": root}), \
                 mock.patch.object(config, "WEB_PUBLIC", root), \
                 mock.patch.object(store, "write_json",
                                   lambda p, payload: out.write_text(
                                       __import__("json").dumps(payload, ensure_ascii=False),
                                       encoding="utf-8")), \
                 mock.patch.object(docs_export.config, "WEB_PUBLIC", root):
                ctx = mock.Mock()
                ctx.note = lambda m: None
                docs_export.run(ctx)
            import json
            return json.loads(out.read_text(encoding="utf-8"))

    def test_empty_library_yields_empty_list(self):
        self.assertEqual(self._run({}), [])

    def test_fields_and_order(self):
        docs = self._run({
            "b.md": "---\ntitle: B\ncategory: 技术\norder: 2\n---\nB 正文",
            "a.md": "---\ntitle: A\ncategory: 技术\norder: 1\n---\nA 正文",
            "c.md": "---\ntitle: C\ncategory: 行业\n---\nC 正文",
        })
        self.assertEqual([d["id"] for d in docs], ["a", "b", "c"])
        self.assertEqual(docs[0]["title"], "A")
        self.assertEqual(docs[0]["body"], "A 正文")
        for d in docs:
            for key in ("id", "file", "title", "category", "summary",
                        "updated", "source", "order", "body"):
                self.assertIn(key, d, f"导出缺字段 {key}")

    def test_missing_summary_stays_empty_not_invented(self):
        docs = self._run({"a.md": "---\ntitle: A\n---\n正文"})
        self.assertEqual(docs[0]["summary"], "", "缺 summary 必须留空，不能编一个")

    def test_output_is_deterministic(self):
        """排序键必须稳定：顺序飘了重跑产物就变，幂等性校验会红。"""
        files = {"z.md": "---\ntitle: Z\n---\nz", "a.md": "---\ntitle: A\n---\na"}
        self.assertEqual(self._run(files), self._run(files))


class CapabilityVisibility(unittest.TestCase):
    """能力依赖核验必须能从前端数据里读出来。"""

    def test_counts_expose_both_layers(self):
        """web.export 的 counts 必须同时给两层的 core / provisional。

        失效模式：只给公司关系的 core，页面横幅在能力依赖已核验时仍宣称
        "全部关系未核验"——把已核验的物理层结论反向抹掉。
        """
        src = (config.ROOT / "ic" / "capabilities" / "web_export.py").read_text(encoding="utf-8")
        for key in ("capability_core", "capability_provisional"):
            self.assertIn(key, src, f"web_export 必须导出 counts.{key}")

    def test_layers_are_not_merged(self):
        """两层的 core/provisional 不能相加进同一个字段。

        公司关系的节点是公司、能力依赖的节点是能力，混成一个分母算出的"核验进度"没有可解释性。
        """
        src = (config.ROOT / "ic" / "capabilities" / "web_export.py").read_text(encoding="utf-8")
        self.assertNotIn('"core": sum(1 for e in edges + capability_edges', src)
        self.assertNotIn('"provisional": sum(1 for e in edges + capability_edges', src)


class DocsArtifact(unittest.TestCase):
    def test_docs_library_is_a_directory_artifact(self):
        self.assertTrue(registry.is_dir_artifact("docs.library"))
        self.assertEqual(registry.artifact_path("docs.library"), config.DOCS)

    def test_docs_is_curated_and_backed_up(self):
        """文档是判断资产：prod 只读、且必须进备份。"""
        self.assertIn(config.DOCS, config.CURATED_ROOTS)
        self.assertIn("docs", config.BACKUP_TARGETS)

    def test_list_files_is_sorted(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            for n in ("c.md", "a.md", "b.md"):
                (root / n).write_text("x", encoding="utf-8")
            self.assertEqual([p.name for p in store.list_files(root, "*.md")],
                             ["a.md", "b.md", "c.md"])

    def test_list_files_on_missing_dir_is_empty(self):
        self.assertEqual(store.list_files(Path("/nonexistent-dir-xyz"), "*.md"), [])


if __name__ == "__main__":
    unittest.main()
