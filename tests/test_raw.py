"""raw 原件层：不可变捕获、内容寻址、文本抽取与摘录门禁。

这些测试守的是「promote 的锚点是真实原件」这条新契约：
  - capture 原样保留原始字节，重复捕获幂等且不覆盖首次凭证；
  - 捕获要显式席位，宏观研究者与无席位被拒；
  - 摘录只允许空白/不可见字符归一化，不改写可见文字；找不到就必须拒绝；
  - 原件被篡改能被哈希发现；不可机读的 PDF 可存档但不能冒充已核对。
"""
from __future__ import annotations

import email.message
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from ic import config, raw, seats, serve
from tests.pdf_fixture import make_pdf


class _RawEnv(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.raw_root = self.dir / "raw"
        self.derived = self.dir / "derived"
        for name, value in (("RAW", self.raw_root), ("DERIVED", self.derived)):
            patcher = mock.patch.object(config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def write(self, name: str, content: bytes | str) -> Path:
        p = self.dir / name
        data = content.encode("utf-8") if isinstance(content, str) else content
        p.write_bytes(data)
        return p


class Capture(_RawEnv):
    def test_raw_is_included_in_backup_targets(self):
        """原件不可再生：备份只留判断不留原件，复核就回不到原文。"""
        self.assertIn("raw", config.BACKUP_TARGETS)

    def test_capture_file_is_content_addressed_and_idempotent(self):
        body = b"<html><body><h1>HBM \xe4\xbe\x9b\xe7\xbb\x99</h1></body></html>"
        src = self.write("notice.html", body)
        rec = raw.capture_file(str(src), "technical", actor="ci-technical")
        rid = rec["id"]
        self.assertRegex(rid, r"^R-[0-9a-f]{16}$")
        self.assertFalse(rec["deduplicated"])
        self.assertEqual(rec["media_type"], "text/html")
        self.assertEqual(rec["captured_by"], "technical")
        self.assertEqual(rec["size"], len(body))
        self.assertEqual(rec["sha256"], __import__("hashlib").sha256(body).hexdigest())
        original = self.raw_root / rid / "original.html"
        self.assertEqual(original.read_bytes(), body, "原件必须逐字节原样保存")
        self.assertTrue((self.raw_root / rid / "meta.json").is_file())

        again = raw.capture_file(str(src), "research", actor="research-1")
        self.assertEqual(again["id"], rid)
        self.assertTrue(again["deduplicated"])
        self.assertEqual(again["captured_by"], "technical", "重复捕获不覆盖首次落地的凭证")
        self.assertEqual(original.read_bytes(), body)

    def test_capture_requires_explicit_content_seat(self):
        src = self.write("a.txt", "原文")
        with self.assertRaises(seats.SeatError):
            raw.capture_file(str(src), "")
        with self.assertRaises(seats.SeatError) as ctx:
            raw.capture_file(str(src), "macro")
        self.assertIn("不可捕获", str(ctx.exception))
        with self.assertRaises(seats.SeatError):
            raw.capture_file(str(src), "unknown")

    def test_missing_or_empty_file_is_rejected(self):
        with self.assertRaises(raw.RawError) as ctx:
            raw.capture_file(str(self.dir / "no-such.txt"), "research", actor="research-1")
        self.assertIn("不存在", str(ctx.exception))
        empty = self.write("empty.txt", b"")
        with self.assertRaises(raw.RawError) as ctx:
            raw.capture_file(str(empty), "research", actor="research-1")
        self.assertIn("为空", str(ctx.exception))

    def test_non_pdf_binary_is_stored_but_not_text_extractable(self):
        blob = self.write("image.bin", b"\x89PNG\r\n\x1a\n\x00\x01binary")
        rec = raw.capture_file(str(blob), "research", actor="research-1")
        self.assertEqual(rec["media_type"], "application/octet-stream")
        self.assertEqual((self.raw_root / rec["id"] / "original.bin").read_bytes(),
                         b"\x89PNG\r\n\x1a\n\x00\x01binary")
        self.assertFalse(raw.describe(rec)["text_extractable"])
        with self.assertRaises(raw.RawError) as ctx:
            raw.extract_text(rec["id"])
        self.assertIn("application/octet-stream", str(ctx.exception))
        self.assertIn("无法作为 promote", str(ctx.exception))

    def test_capture_url_keeps_response_bytes_and_redirect_metadata(self):
        payload = b"<html><body>NVIDIA &amp; TSMC</body></html>"
        headers = email.message.Message()
        headers["Content-Type"] = "text/html; charset=utf-8"

        class _Resp:
            def __init__(self):
                self.headers = headers

            def read(self):
                return payload

            def geturl(self):
                return "https://example.com/final.html"

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with mock.patch.object(raw.urllib.request, "urlopen", return_value=_Resp()):
            rec = raw.capture_url("https://example.com/start", "research", actor="research-1")
        self.assertEqual(rec["source_kind"], "url")
        self.assertEqual(rec["source"], "https://example.com/start")
        self.assertEqual(rec["final_url"], "https://example.com/final.html")
        self.assertEqual(rec["charset"], "utf-8")
        self.assertEqual(rec["media_type"], "text/html")
        self.assertEqual((self.raw_root / rec["id"] / "original.html").read_bytes(), payload)

    def test_capture_url_rejects_non_http_scheme(self):
        with self.assertRaises(raw.RawError) as ctx:
            raw.capture_url("file:///etc/passwd", "research", actor="research-1")
        self.assertIn("http/https", str(ctx.exception))


class ExcerptMatching(_RawEnv):
    def capture(self, text: str, name: str = "source.txt") -> str:
        return raw.capture_file(str(self.write(name, text)), "research",
                                actor="research-1")["id"]

    def test_html_extraction_skips_script_style_and_normalizes_space(self):
        html = (
            "<html><head><style>.x{color:red}</style>"
            "<script>var secret = 'SCRIPT_SHOULD_NOT_APPEAR';</script></head>"
            "<body><h1>HBM&nbsp;供给</h1><p>NVIDIA &amp; TSMC</p>"
            "<p>HBM3E<br>量产</p></body></html>"
        )
        rid = self.capture(html, "page.html")
        text = raw.extract_text(rid)
        self.assertIn("HBM 供给", text)
        self.assertIn("NVIDIA & TSMC", text)
        self.assertIn("HBM3E", text)
        self.assertIn("量产", text)
        self.assertNotIn("SCRIPT_SHOULD_NOT_APPEAR", text)
        self.assertNotIn("color:red", text)
        # 摘录可以跨 HTML 标签造成的换行/多空白，归一化后必须命中
        self.assertEqual(raw.require_excerpt(rid, "NVIDIA &  TSMC\n HBM3E"), (rid, "NVIDIA & TSMC HBM3E"))

    def test_excerpt_matches_across_line_wraps_but_not_changed_words(self):
        rid = self.capture("TSMC manufactures\n   substantially all of our wafers.\n收入 100 亿美元")
        ok, norm = raw.require_excerpt(rid, "TSMC manufactures substantially all of our wafers.")
        self.assertEqual(ok, rid)
        self.assertEqual(norm, "TSMC manufactures substantially all of our wafers.")
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt(rid, "TSMC manufactures all of our wafers.")
        self.assertIn("找不到", str(ctx.exception))
        with self.assertRaises(raw.RawError):
            raw.require_excerpt(rid, "收入 101 亿美元")
        with self.assertRaises(raw.RawError):
            raw.require_excerpt(rid, "收入100亿美元")

    def test_blank_excerpt_is_rejected(self):
        rid = self.capture("原文")
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt(rid, " \n\t ")
        self.assertIn("为空", str(ctx.exception))

    def test_missing_or_malformed_raw_id_is_rejected_with_next_step(self):
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt("", "原文")
        self.assertIn("capture", str(ctx.exception))
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt("R-not-an-id", "原文")
        self.assertIn("格式", str(ctx.exception))
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt("R-0000000000000000", "原文")
        self.assertIn("不存在", str(ctx.exception))

    def test_tampered_original_is_detected(self):
        rid = self.capture("原始披露原文：良率 90%")
        original = next((self.raw_root / rid).glob("original.*"))
        original.write_bytes("篡改后的原文：良率 99%".encode())
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt(rid, "良率 99%")
        self.assertIn("哈希不一致", str(ctx.exception))
        self.assertIn("已被改动", str(ctx.exception))

    def test_missing_original_file_is_reported_as_raw_error(self):
        rid = self.capture("原文")
        original = next((self.raw_root / rid).glob("original.*"))
        original.unlink()
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt(rid, "原文")
        self.assertIn("缺少原件文件", str(ctx.exception))

    def test_load_shape(self):
        rid = self.capture("原文")
        meta = raw.load(rid)
        self.assertEqual(meta["id"], rid)
        self.assertEqual(meta["captured_by"], "research")
        self.assertIn("captured_at", meta)
        self.assertTrue(meta["captured_at"])


@unittest.skipUnless(shutil.which("pdftotext") or shutil.which("osascript"),
                     "本机没有 PDF 文本抽取后端（pdftotext / macOS PDFKit）")
class PdfText(_RawEnv):
    """PDF 是一等凭证：有文本层的可预览、可检索、可做 promote 摘录门禁。"""

    def capture_pdf(self, text: str = "", *, empty: bool = False) -> dict:
        pdf = self.write("annual-report.pdf", make_pdf(text, empty=empty))
        return raw.capture_file(str(pdf), "research", actor="research-1")

    def test_pdf_text_layer_is_extracted_cached_and_promotable(self):
        body = "NVIDIA 10-K FY2025: TSMC manufactures substantially all of our wafers."
        rec = self.capture_pdf(body)
        self.assertEqual(rec["media_type"], "application/pdf")
        self.assertTrue(raw.describe(rec)["text_extractable"])
        text = raw.extract_text(rec["id"])
        self.assertIn("TSMC manufactures substantially all of our wafers.", text)
        self.assertNotIn("\n", text)
        rid, norm = raw.require_excerpt(rec["id"], "TSMC manufactures substantially\n all of our wafers.")
        self.assertEqual(rid, rec["id"])
        self.assertEqual(norm, "TSMC manufactures substantially all of our wafers.")
        cache = self.derived / raw.TEXT_CACHE_DIR / f"{rec['id']}.txt"
        self.assertEqual(cache.read_text(encoding="utf-8"), text, "PDF 抽取文本进派生缓存")
        with mock.patch.object(raw, "_pdf_raw_text", side_effect=AssertionError("不应重抽")):
            self.assertEqual(raw.extract_text(rec["id"]), text)
        with self.assertRaises(raw.RawError):
            raw.require_excerpt(rec["id"], "TSMC manufactures some of our wafers.")

    def test_scanned_pdf_without_text_layer_is_rejected_with_clear_reason(self):
        rec = self.capture_pdf(empty=True)
        self.assertEqual(rec["media_type"], "application/pdf")
        with self.assertRaises(raw.RawError) as ctx:
            raw.extract_text(rec["id"])
        msg = str(ctx.exception)
        self.assertIn("没有可抽取的文本层", msg)
        self.assertIn("OCR", msg)
        with self.assertRaises(raw.RawError):
            raw.require_excerpt(rec["id"], "anything")

    def test_missing_pdf_backend_is_explicit_error_not_silent_empty(self):
        rec = self.capture_pdf("Some real text in PDF.")
        with mock.patch.object(raw.shutil, "which", return_value=None), \
                self.assertRaises(raw.RawError) as ctx:
            raw.extract_text(rec["id"])
        self.assertIn("没有可用的 PDF 文本抽取后端", str(ctx.exception))

    def test_tampered_pdf_is_caught_even_when_text_cache_exists(self):
        rec = self.capture_pdf("Original disclosure text.")
        self.assertTrue(raw.extract_text(rec["id"]))
        original = self.raw_root / rec["id"] / "original.pdf"
        original.write_bytes(make_pdf("Tampered disclosure text."))
        with self.assertRaises(raw.RawError) as ctx:
            raw.require_excerpt(rec["id"], "Original disclosure text.")
        self.assertIn("哈希不一致", str(ctx.exception))


class RawTextApi(_RawEnv):
    """本地工作台按需读全文：/api/raw/<id>/text 走同一套哈希校验与文本抽取。"""

    def setUp(self):
        super().setUp()
        self.rid = raw.capture_file(str(self.write("page.html", "<p>HBM&nbsp;供给</p>")),
                                    "research", actor="research-1")["id"]

        class _Quiet(serve.Handler):
            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Quiet)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        # 显式绕过环境变量里的代理：本地回环请求不该经过 Privoxy/HTTP_PROXY。
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_returns_full_extracted_text_for_valid_raw(self):
        with self.opener.open(f"{self.base}/api/raw/{self.rid}/text", timeout=5) as r:
            self.assertEqual(r.status, 200)
            body = json.loads(r.read().decode("utf-8"))
        self.assertTrue(body["ok"])
        self.assertEqual(body["id"], self.rid)
        self.assertEqual(body["text"], "HBM 供给")
        self.assertEqual(body["length"], len("HBM 供给"))

    def test_rejects_malformed_or_unknown_raw_id(self):
        for bad in ("not-an-id", "R-0000000000000000"):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                self.opener.open(f"{self.base}/api/raw/{bad}/text", timeout=5)
            self.assertEqual(ctx.exception.code, 400)
            body = json.loads(ctx.exception.read().decode("utf-8"))
            self.assertFalse(body["ok"])
            self.assertIn("raw", body["error"])


if __name__ == "__main__":
    unittest.main()
