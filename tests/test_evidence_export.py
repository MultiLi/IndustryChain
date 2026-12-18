"""工作台原始凭证导出：raw/ + evidence_links -> web-public/data/evidence.json。

锁的性质：
  - 导出的是「展示快照」：元信息 + 归一化纯文本 + 证据链，不是把原件复制进前端；
  - 原件被篡改/丢失时必须标 integrity=broken，不能假装可读；
  - PDF 等不可抽取类型保留元信息，text 为空，由页面提示不能作为 promote 凭证；
  - 输出无时间戳、按 id 排序，重跑逐字节一致。
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from ic import config, raw, tables
from ic.capabilities import evidence_export
from tests.pdf_fixture import make_pdf


class _Env(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.dir, ignore_errors=True))
        self.raw_root = self.dir / "raw"
        self.web_root = self.dir / "web-public"
        self.derived = self.dir / "derived"
        self.store_db = self.dir / "data" / "store.sqlite"
        for name, value in (("RAW", self.raw_root), ("WEB_PUBLIC", self.web_root),
                            ("DERIVED", self.derived)):
            patcher = mock.patch.object(config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(tables, "table_path", return_value=self.store_db)
        patcher.start()
        self.addCleanup(patcher.stop)
        tables.write_table("evidence_links", [])

    def add_link(self, **row):
        data = {"verified_at": "2026-12-17", "raw_id": "", "tier": "company",
                "ref_id": "E001", "reviewer": "Moss", "seat": "research", "excerpt": "摘录"}
        data.update(row)
        rows = tables.read_table("evidence_links")
        rows.append(data)
        tables.write_table("evidence_links", rows)

    def capture(self, name: str, content: bytes | str, seat: str = "research") -> str:
        p = self.dir / name
        p.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        actor = "ci-technical" if seat == "technical" else "research-1"
        return raw.capture_file(str(p), seat, actor=actor)["id"]

    def payload(self) -> dict:
        return json.loads((self.web_root / config.DATA_DIR / "evidence.json").read_text("utf-8"))

    def run_export(self):
        ctx = mock.Mock()
        stats = evidence_export.run(ctx)
        return stats, ctx


class Export(_Env):
    def test_empty_vault_produces_valid_empty_snapshot(self):
        stats, ctx = self.run_export()
        self.assertEqual(stats["raws"], 0)
        self.assertEqual(self.payload(), {"raws": [], "links": []})
        joined = "\n".join(c.args[0] for c in ctx.note.call_args_list)
        self.assertIn("原始凭证为空", joined)

    def test_metadata_text_and_links_are_exported(self):
        html_id = self.capture(
            "notice.html",
            "<html><head><style>.x{}</style><script>var secret='SCRIPT_ONLY'</script></head>"
            "<body><h1>HBM&nbsp;供给</h1><p>NVIDIA &amp; TSMC</p></body></html>",
        )
        txt_id = self.capture("notes.txt", "良率 90%\n量产爬坡", seat="technical")
        pdf_id = self.capture(
            "deck.pdf", make_pdf("Annual report: HBM revenue doubled on AI demand.")
        )
        self.add_link(raw_id=html_id, excerpt="NVIDIA & TSMC")
        self.add_link(raw_id=txt_id, tier="capability", ref_id="CE01", seat="technical")
        self.add_link(raw_id="R-0000000000000000", excerpt="孤儿引用")

        stats, _ = self.run_export()
        self.assertEqual(stats["raws"], 3)
        self.assertEqual(stats["links"], 3)
        self.assertEqual(stats["linked_raws"], 2)
        self.assertEqual(stats["unlinked_raws"], 1)
        self.assertEqual(stats["orphan_links"], 1)
        self.assertEqual(stats["broken_raws"], 0)

        data = self.payload()
        self.assertEqual([r["id"] for r in data["raws"]], sorted([html_id, txt_id, pdf_id]))
        by_id = {r["id"]: r for r in data["raws"]}
        h = by_id[html_id]
        self.assertEqual(h["integrity"], "ok")
        self.assertEqual(h["media_type"], "text/html")
        self.assertEqual(h["source_kind"], "file")
        self.assertEqual(h["captured_by"], "research")
        self.assertTrue(h["captured_at"])
        self.assertEqual(len(h["sha256"]), 64)
        self.assertIn("HBM 供给", h["text_preview"])
        self.assertIn("NVIDIA & TSMC", h["text_preview"])
        self.assertNotIn("SCRIPT_ONLY", h["text_preview"])
        self.assertNotIn("<h1>", h["text_preview"])
        self.assertFalse(h["text_truncated"])
        t = by_id[txt_id]
        self.assertEqual(t["captured_by"], "technical")
        self.assertEqual(t["text_preview"], "良率 90% 量产爬坡")
        self.assertEqual(t["text_length"], len("良率 90% 量产爬坡"))
        self.assertNotIn("text", t, "不得把全文塞进页面快照")
        p = by_id[pdf_id]
        self.assertEqual(p["media_type"], "application/pdf")
        self.assertTrue(p["text_extractable"], "有文本层的 PDF 应可预览/检索")
        self.assertIn("HBM revenue doubled", p["text_preview"])
        self.assertEqual(p["text_length"], len(p["text_preview"]))
        self.assertEqual(p["integrity"], "ok")
        # HTML 与 PDF 的抽取文本都进统一的派生缓存，重复发布不必重解析原件
        self.assertTrue((self.derived / raw.TEXT_CACHE_DIR / f"{html_id}.txt").is_file())
        self.assertTrue((self.derived / raw.TEXT_CACHE_DIR / f"{pdf_id}.txt").is_file())
        self.assertNotIn("text", p, "不得把全文塞进页面快照")
        self.assertEqual([link["raw_id"] for link in data["links"]],
                         [html_id, txt_id, "R-0000000000000000"])
        self.assertEqual(data["links"][0]["excerpt"], "NVIDIA & TSMC")

    def test_tampered_or_missing_original_is_reported_not_hidden(self):
        rid = self.capture("a.txt", "原始内容")
        original = next((self.raw_root / rid).glob("original.*"))
        original.write_bytes("被改了".encode())
        stats, ctx = self.run_export()
        self.assertEqual(stats["broken_raws"], 1)
        entry = self.payload()["raws"][0]
        self.assertEqual(entry["integrity"], "broken")
        self.assertIn("哈希不一致", entry["error"])
        self.assertEqual(entry["text_preview"], "")
        self.assertEqual(entry["text_length"], 0)
        joined = "\n".join(c.args[0] for c in ctx.note.call_args_list)
        self.assertIn("完整性校验失败", joined)

        original.unlink()
        stats2, _ = self.run_export()
        self.assertEqual(stats2["broken_raws"], 1)
        self.assertIn("缺少原件文件", self.payload()["raws"][0]["error"])

    def test_long_text_is_truncated_to_bounded_preview(self):
        long_text = "A" * (evidence_export.TEXT_PREVIEW_CHARS + 250)
        rid = self.capture("long.txt", long_text)
        self.run_export()
        raw_bytes = (self.web_root / config.DATA_DIR / "evidence.json").read_bytes()
        entry = json.loads(raw_bytes)["raws"][0]
        self.assertEqual(entry["id"], rid)
        self.assertEqual(entry["text_length"], len(long_text))
        self.assertEqual(len(entry["text_preview"]), evidence_export.TEXT_PREVIEW_CHARS)
        self.assertTrue(entry["text_truncated"])
        self.assertNotIn(long_text.encode(), raw_bytes, "快照里不得出现超长全文")

    @unittest.skipUnless(__import__("shutil").which("pdftotext") or __import__("shutil").which("osascript"),
                         "本机没有 PDF 文本抽取后端")
    def test_scanned_pdf_exports_metadata_with_clear_no_text_reason(self):
        rid = self.capture("scan.pdf", make_pdf(empty=True))
        stats, _ = self.run_export()
        self.assertEqual(stats["raws"], 1)
        entry = self.payload()["raws"][0]
        self.assertEqual(entry["id"], rid)
        self.assertEqual(entry["integrity"], "ok")
        self.assertFalse(entry["text_extractable"])
        self.assertEqual(entry["text_preview"], "")
        self.assertEqual(entry["text_length"], 0)
        self.assertIn("没有可抽取的文本层", entry["error"])

    def test_cached_text_is_reused_without_reparsing(self):
        rid = self.capture("a.txt", "缓存命中")
        self.run_export()
        with mock.patch.object(raw, "_decode", side_effect=AssertionError("不应重解析")):
            stats, _ = self.run_export()
        self.assertEqual(stats["raws"], 1)
        self.assertEqual(self.payload()["raws"][0]["id"], rid)
        self.assertEqual(self.payload()["raws"][0]["text_preview"], "缓存命中")

    def test_export_is_byte_stable_across_runs(self):
        self.capture("a.txt", "稳定输出")
        self.run_export()
        out = self.web_root / config.DATA_DIR / "evidence.json"
        first = out.read_bytes()
        self.run_export()
        self.assertEqual(out.read_bytes(), first)
        self.assertNotIn(b"generated_at", first)


if __name__ == "__main__":
    unittest.main()
