"""原始凭证（raw）：不可变原文的落地、读取与摘录核验。

## 为什么 raw 必须是原件而不是摘录

此前 `verify --excerpt` 只收一段自报的字符串，没有任何环节读取或落盘 `raw/`：
贴一段摘录就能升级为 core，于是"把 raw 存下来"只是 README 里的一行期望，
三个环境的 `raw/` 都是 0 个文件。原件没有留下来，半年后复核人无法回到原文，
也无法判断摘录是否被改写。

现在 `promote` 必须引用一条已捕获的 raw，且摘录必须真的出现在原件的文本里
（只做空白归一化，不改写文字）。raw 是核验的锚点，摘录只是指向它的定位。

## 不可变

一条 raw 由其原文字节的内容哈希命名：`R-<sha256 前 16 位十六进制>`。
同一内容重复捕获是幂等的，不覆盖首次落地的原件与抓取时间；目录里有原件与
`meta.json`（来源、抓取时间、哈希、媒体类型、捕获席位）。读取时重算哈希，
原件被改动即报错，不会拿被改过的文件去校验摘录。

原文写 `config.RAW/<raw_id>/original.<ext>`，meta 写同目录 `meta.json`；
全部经 `store` 写入，prod 下 `raw/` 不属于策展只读区（原始凭证由程序落地）。

## 能力边界

文本可读且可机比对的类型：HTML / XHTML、纯文本、Markdown、JSON、CSV/TSV、XML，
以及 **PDF 的文本层**。PDF 通过系统已有工具抽取（优先 `pdftotext`，否则 macOS 原生
PDFKit/osascript），不引入 Python 第三方依赖；抽取结果归一化后与其它类型走同一套
摘录门禁，并缓存在 `derived/raw_text_v1/<raw_id>.txt`（派生缓存，可删重建；每次仍先校验原件哈希）。
扫描件/纯图片 PDF 没有文本层会明确报错（当前不做 OCR），加密且需密码的 PDF 同样报错。
其它二进制仍只能存档，不能作为 promote 凭证。
"""
from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from contextlib import suppress
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

from . import actors, config, seats, store, tables

__all__ = [
    "RawError",
    "capture_file",
    "capture_url",
    "describe",
    "extract_text",
    "list_ids",
    "load",
    "normalize_text",
    "read_original",
    "require_excerpt",
    "supports_text",
]


class RawError(Exception):
    """raw 捕获或校验失败。消息面向内容席位，必须说清原因与下一步。"""


_ID_RE = re.compile(r"^R-[0-9a-f]{16}$")
# 归一化只抹掉排版空白与不可见格式字符，不碰任何可见文字：
# 换行/缩进/全角空格在 HTML 与纯文本里排版不同，摘录不该因此匹配失败；
# 但改字、改数字、改标点必须仍然匹配不上。
_WS_RE = re.compile(r"[\s\u00ad\u200b-\u200f\u2060\ufeff]+")
_META_CHARSET_RE = re.compile(
    rb"""<meta[^>]+charset\s*=\s*["']?\s*([A-Za-z0-9._-]+)""", re.IGNORECASE
)

_EXT_MEDIA = {
    ".html": "text/html", ".htm": "text/html", ".xhtml": "application/xhtml+xml",
    ".txt": "text/plain", ".text": "text/plain", ".md": "text/markdown",
    ".markdown": "text/markdown", ".json": "application/json",
    ".csv": "text/csv", ".tsv": "text/tab-separated-values",
    ".xml": "application/xml", ".pdf": "application/pdf",
}
_MEDIA_EXT = {
    "text/html": "html", "application/xhtml+xml": "html", "text/plain": "txt",
    "text/markdown": "md", "application/json": "json", "text/csv": "csv",
    "text/tab-separated-values": "tsv", "application/xml": "xml", "text/xml": "xml",
    "application/pdf": "pdf",
}
_HTML_MEDIA = ("text/html", "application/xhtml+xml")
_PDF_MEDIA = "application/pdf"
# 归一化抽取文本的派生缓存目录名。抽取算法/归一化口径变化时提升版本，旧缓存自然失效。
TEXT_CACHE_DIR = "raw_text_v1"
PDF_TIMEOUT_SECONDS = 180
# 能按原文解码成可检索文本的类型；HTML 另走标签抽取。
_TEXT_MEDIA = (
    "text/html", "application/xhtml+xml", "text/plain", "text/markdown",
    "application/json", "text/csv", "text/tab-separated-values",
    "application/xml", "text/xml",
)


def normalize_text(text: str) -> str:
    """把排版差异（空白、换行、零宽字符）压成单个空格并去首尾。"""
    return _WS_RE.sub(" ", text or "").strip()


class _HtmlText(HTMLParser):
    """从 HTML 抽可见文本。只依赖标准库，宁可少抽也不拼错。

    - script / style / noscript / template / svg 的内容不是正文，跳过；
    - 块级标签边界补换行，避免 `<p>A</p><p>B</p>` 被拼成 `AB`；
    - 字符引用由 convert_charrefs=True 还原为真实文字（&amp; → &）。
    """

    SKIP = frozenset({"script", "style", "noscript", "template", "svg"})
    BLOCK = frozenset({
        "address", "article", "aside", "blockquote", "br", "caption", "dd", "div",
        "dl", "dt", "figcaption", "figure", "footer", "form", "h1", "h2", "h3", "h4",
        "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "option", "p", "pre",
        "section", "select", "table", "tbody", "td", "tfoot", "th", "thead", "title",
        "tr", "ul",
    })

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag in self.BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            if self._skip_depth:
                self._skip_depth -= 1
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip_depth:
            self.parts.append(data)


def _normalize_media_type(value: str) -> str:
    return (value or "").split(";", 1)[0].strip().lower()


def supports_text(media_type: str) -> bool:
    """该媒体类型是否能抽取可检索文本（PDF 取决于是否有文本层，尝试后才知道）。"""
    media = _normalize_media_type(media_type)
    return media in _TEXT_MEDIA or media == _PDF_MEDIA


def _infer_media_type(name: str, declared: str = "") -> str:
    """优先可信声明（HTTP Content-Type），其次扩展名；未知按二进制。"""
    media = _normalize_media_type(declared)
    if media and media not in ("application/octet-stream", "binary/octet-stream"):
        return media
    suffix = Path(name).suffix.lower()
    if suffix in _EXT_MEDIA:
        return _EXT_MEDIA[suffix]
    guessed = mimetypes.guess_type(name)[0] or ""
    return _normalize_media_type(guessed) or media or "application/octet-stream"


def _extension(media: str, source: str) -> str:
    if media in _MEDIA_EXT:
        return _MEDIA_EXT[media]
    suffix = Path(urllib.parse.urlparse(source).path).suffix.lower().lstrip(".")
    if re.fullmatch(r"[a-z0-9]{1,8}", suffix):
        return suffix
    return "bin"


def _try_decode(data: bytes, encoding: str) -> str | None:
    try:
        return data.decode(encoding)
    except (LookupError, UnicodeDecodeError):
        return None


def _decode(data: bytes, media: str, charset_hint: str = "") -> tuple[str, str]:
    """按 声明 charset → BOM → HTML meta charset → UTF-8 → GB18030 依次尝试。

    返回 (文本, 实际编码)。全部失败时用 UTF-8 替换解码并标注，原文字节仍完整保留。
    """
    candidates: list[str] = []
    if charset_hint:
        candidates.append(charset_hint.strip().strip("\"'"))
    if data.startswith(b"\xef\xbb\xbf"):
        candidates.append("utf-8-sig")
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        candidates.append("utf-16")
    if media in _HTML_MEDIA:
        m = _META_CHARSET_RE.search(data[:4096])
        if m:
            candidates.append(m.group(1).decode("ascii", "ignore"))
    candidates += ["utf-8", "gb18030"]
    seen: set[str] = set()
    for enc in candidates:
        key = enc.lower()
        if not key or key in seen:
            continue
        seen.add(key)
        text = _try_decode(data, enc)
        if text is not None:
            return text, enc
    return data.decode("utf-8", errors="replace"), "utf-8(replace)"


def _dir_of(raw_id: str) -> Path:
    rid = (raw_id or "").strip()
    if not _ID_RE.fullmatch(rid):
        raise RawError(
            f"raw id 格式应为 R-<16 位小写十六进制>，实际 {raw_id!r}。"
            f"先用 python3 -m ic.desk capture <URL|文件> 捕获原文拿到 id。"
        )
    d = config.RAW / rid
    if not (d / "meta.json").is_file():
        raise RawError(
            f"raw 凭证不存在：{rid}。先运行 python3 -m ic.desk capture <URL|文件> "
            f"把原文落进 raw/，再引用它。"
        )
    return d


def _load_from_dir(d: Path, rid: str) -> dict:
    try:
        meta = store.read_json(d / "meta.json")
    except (OSError, ValueError) as e:
        raise RawError(f"raw {rid} 的 meta.json 损坏：{e}") from e
    if not isinstance(meta, dict) or meta.get("id") != rid or not meta.get("sha256"):
        raise RawError(f"raw {rid} 的 meta.json 不完整（id/sha256 不符），该凭证不可用。")
    return meta


def load(raw_id: str) -> dict:
    """读一条 raw 的元信息。不存在或格式不对抛 RawError。"""
    d = _dir_of(raw_id)
    return _load_from_dir(d, raw_id.strip())


def _read_original(meta: dict) -> bytes:
    """读原件并重算哈希：原件被改动过就不是原凭证了。"""
    rid = meta["id"]
    d = _dir_of(rid)
    name = str(meta.get("original_file") or "")
    if not name or Path(name).name != name:
        raise RawError(f"raw {rid} 的 original_file 字段非法：{name!r}")
    original = d / name
    if not original.is_file():
        raise RawError(
            f"raw {rid} 缺少原件文件 {name}——凭证不完整，不能作为核验依据。"
            f"请重新捕获原文（会得到新的 raw id）。"
        )
    try:
        data = store.read_bytes(original)
    except OSError as e:
        raise RawError(f"raw {rid} 的原件无法读取：{e}") from e
    if hashlib.sha256(data).hexdigest() != meta["sha256"]:
        raise RawError(
            f"raw {rid} 的原件与 meta 哈希不一致——原件已被改动，不能再作为凭证。"
            f"请重新捕获原文（会得到新的 raw id）。"
        )
    return data


def list_ids() -> list[str]:
    """列出已落地 raw 的 id（按 id 排序，幂等导出用）。坏 meta 也列出，交给读取方报损坏。"""
    if not config.RAW.is_dir():
        return []
    ids = []
    for p in store.list_files(config.RAW, "*/meta.json"):
        rid = p.parent.name
        if _ID_RE.fullmatch(rid):
            ids.append(rid)
    return sorted(ids)


def read_original(raw_id: str) -> bytes:
    """读原件并校验哈希。原件缺失或被改动抛 RawError。"""
    meta = load(raw_id)
    return _read_original(meta)


def _pdf_text_pdftotext(exe: str, pdf_path: Path) -> str:
    """poppler pdftotext（若安装）：跨平台首选。"""
    try:
        r = subprocess.run(
            [exe, "-enc", "UTF-8", "-nopgbrk", str(pdf_path), "-"],
            capture_output=True, timeout=PDF_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RawError(f"pdftotext 抽取失败：{e}") from e
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip()[-240:]
        raise RawError(f"pdftotext 抽取失败（退出码 {r.returncode}）：{err}")
    return r.stdout.decode("utf-8", "replace")


def _pdf_text_pdfkit(exe: str, pdf_path: Path) -> str:
    """macOS 原生 PDFKit：经 osascript(JXA) 调用，系统自带，无 Python 依赖。"""
    script = Path(__file__).with_name("pdfkit_extract.js")
    try:
        r = subprocess.run(
            [exe, "-l", "JavaScript", str(script), str(pdf_path)],
            capture_output=True, timeout=PDF_TIMEOUT_SECONDS, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RawError(f"PDFKit 抽取失败：{e}") from e
    if r.returncode != 0:
        err = r.stderr.decode("utf-8", "replace").strip()[-240:]
        raise RawError(f"PDFKit 抽取失败（退出码 {r.returncode}）：{err}")
    try:
        payload = json.loads(r.stdout.decode("utf-8", "replace"))
    except (ValueError, TypeError) as e:
        raise RawError(f"PDFKit 返回无法解析的结果：{e}") from e
    if not isinstance(payload, dict) or not payload.get("ok"):
        msg = payload.get("error") if isinstance(payload, dict) else ""
        raise RawError(str(msg or "PDFKit 无法抽取该 PDF 的文本"))
    pages = payload.get("pages") or []
    return "\n\n".join(str(p) for p in pages)


def _pdf_raw_text(pdf_path: Path) -> str:
    """选用本机可用后端抽取 PDF 文本层。工具不可用时明确报错，不静默降级成空文本。"""
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        return _pdf_text_pdftotext(pdftotext, pdf_path)
    osascript = shutil.which("osascript")
    if osascript:
        return _pdf_text_pdfkit(osascript, pdf_path)
    raise RawError(
        "当前环境没有可用的 PDF 文本抽取后端：需要 poppler 的 pdftotext，或 macOS 自带的 "
        "PDFKit（osascript）。原件已完整存档，但不能抽取文本用于预览或摘录比对；"
        "安装工具后重试，或另行捕获同一披露的文字版原件（HTML/TXT/MD）。"
    )


def extract_text(raw_id: str) -> str:
    """取原件的可比对文本（已做空白归一化）。PDF 抽文本层；不可机读的类型明确报错。

    每次先重算原件哈希；抽取结果缓存在派生区，避免对同一不可变 PDF 反复调用外部工具。
    """
    meta = load(raw_id)
    rid = str(meta.get("id") or raw_id).strip()
    media = _normalize_media_type(str(meta.get("media_type") or ""))
    if not supports_text(media):
        raise RawError(
            f"原件 {rid} 是 {media or '未知类型'}，当前不能抽取可比对文本，"
            f"无法作为 promote 的摘录凭证。请另行捕获同一披露的文字版（HTML/TXT/MD）"
            f"作为 raw，原件本身已完整存档可人工查阅。"
        )
    data = _read_original(meta)
    cache = config.DERIVED / TEXT_CACHE_DIR / f"{rid}.txt"
    if cache.is_file():
        try:
            cached = store.read_text(cache)
        except OSError:
            cached = ""
        if cached:
            return cached
    if media == _PDF_MEDIA:
        pdf_path = _dir_of(rid) / str(meta.get("original_file") or "original.pdf")
        raw_text = _pdf_raw_text(pdf_path)
        text = normalize_text(raw_text)
        if not text:
            raise RawError(
                f"PDF {rid} 没有可抽取的文本层（可能是扫描件或纯图片）。当前不做 OCR，"
                f"不能预览全文或用它比对摘录；请提供带文本层的 PDF，或另行捕获同一披露的"
                f"文字版原件（HTML/TXT/MD）作为凭证。原件已存档可人工查阅。"
            )
    else:
        text, _enc = _decode(data, media, str(meta.get("charset") or ""))
        if media in _HTML_MEDIA:
            parser = _HtmlText()
            parser.feed(text)
            parser.close()
            text = "".join(parser.parts)
        text = normalize_text(text)
    # 缓存写不进去不影响本次结果；下次重抽即可（派生缓存不是资产）。
    with suppress(OSError):
        store.write_text(cache, text)
    return text


def require_excerpt(raw_id: str, excerpt: str) -> tuple[str, str]:
    """核验摘录真的出自 raw 原件。返回 (raw_id, 归一化后的摘录)。

    promote 的硬门禁：没有 raw、raw 不存在、摘录找不到或原件无法抽取文本，全部拒绝。
    """
    rid = (raw_id or "").strip()
    if not rid:
        raise RawError(
            "promote 必须引用一条 raw 原件：先用 `python3 -m ic.desk capture <URL|文件>` "
            "把原文落进 raw/，再带 `--raw <raw_id>` 与原文摘录重试。"
            "摘录只是指向原件的摘录，不再单独作为升级凭证。"
        )
    needle = normalize_text(excerpt)
    if not needle:
        raise RawError("摘录去掉空白后为空，无法与 raw 原件比对。")
    haystack = extract_text(rid)
    if needle not in haystack:
        raise RawError(
            f"摘录在 raw 原件 {rid} 中找不到（只做空白与不可见字符归一化，不改写文字）。"
            f"请确认摘录逐字来自该原件，或换用正确的 --raw；不要改写摘录去凑。"
        )
    return rid, needle


def _persist(data: bytes, *, source_kind: str, source: str, media_type: str,
             charset_hint: str, seat: str, auth: dict, final_url: str = "") -> dict:
    sha = hashlib.sha256(data).hexdigest()
    rid = f"R-{sha[:16]}"
    media = _normalize_media_type(media_type) or "application/octet-stream"
    charset = ""
    if media in _TEXT_MEDIA:
        _text, charset = _decode(data, media, charset_hint)
    ext = _extension(media, source)
    d = config.RAW / rid
    meta_path = d / "meta.json"
    if meta_path.exists():
        existing = _load_from_dir(d, rid)
        if existing.get("sha256") != sha:
            raise RawError(
                f"raw id 冲突：{rid} 已存在但内容哈希不同（已有 {existing.get('sha256')}）。"
                f"这不应发生；请交回架构侧检查 raw/。"
            )
        out = dict(existing)
        out["deduplicated"] = True
        return out
    if d.exists():
        raise RawError(
            f"raw 目录 {d} 存在但没有 meta.json（上次捕获可能中断）。"
            f"请人工检查后移除该不完整目录，再重新捕获。"
        )
    meta = {
        "id": rid,
        "sha256": sha,
        "size": len(data),
        "media_type": media,
        "charset": charset,
        "extension": ext,
        "original_file": f"original.{ext}",
        "source_kind": source_kind,
        "source": source,
        "final_url": final_url,
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "captured_by": seat,
        "captured_by_actor": auth["actor_id"],
        "captured_profile_version": auth["profile_version"],
        "captured_domain": auth["domain"],
    }
    store.write_bytes(d / meta["original_file"], data)
    store.write_json(meta_path, meta)
    out = dict(meta)
    out["deduplicated"] = False
    return out


def _authorize_capture(seat: str, actor: str, specialty: str) -> dict:
    seats.ensure_capture(seat)
    try:
        return actors.authorize(actor, seat, specialty=specialty)
    except actors.ActorError as e:
        raise actors.ActorError(str(e)) from e


def _record_capture(auth: dict, raw_id: str) -> None:
    rows = list(tables.read_table("actor_actions"))
    rows.append(actors.action_row(auth, "capture", tier="raw", ref_id=raw_id))
    tables.write_table("actor_actions", rows)


def capture_file(path: str, seat: str, actor: str = "", specialty: str = "") -> dict:
    """把本地文件原样捕获为 raw。文件须存在且可读；同一内容幂等返回已有 id。"""
    auth = _authorize_capture(seat, actor, specialty)
    p = Path(path).expanduser()
    if not p.is_file():
        raise RawError(f"要捕获的文件不存在或不是普通文件：{path}")
    try:
        data = store.read_bytes(p)
    except OSError as e:
        raise RawError(f"文件无法读取：{path}：{e}") from e
    if not data:
        raise RawError(f"文件为空，没有可捕获的原文：{path}")
    media = _infer_media_type(p.name)
    out = _persist(data, source_kind="file", source=str(p.resolve()),
                   media_type=media, charset_hint="", seat=seat, auth=auth)
    _record_capture(auth, out["id"])
    return out


def capture_url(url: str, seat: str, timeout: float = 30.0,
                actor: str = "", specialty: str = "") -> dict:
    """抓取 URL 的原始响应字节并落为 raw（不转写、不摘要）。"""
    auth = _authorize_capture(seat, actor, specialty)
    u = (url or "").strip()
    parsed = urllib.parse.urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise RawError(f"只支持 http/https URL，实际：{url!r}")
    req = urllib.request.Request(u, headers={"User-Agent": "IndustryChain-raw-capture/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = resp.read()
            final_url = resp.geturl()
            ctype = resp.headers.get_content_type()
            charset_hint = resp.headers.get_content_charset() or ""
    except urllib.error.HTTPError as e:
        raise RawError(f"抓取失败（HTTP {e.code}）：{url}") from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise RawError(f"抓取失败：{url}：{e}") from e
    if not data:
        raise RawError(f"抓取到 0 字节，没有可捕获的原文：{url}")
    media = _infer_media_type(urllib.parse.urlparse(final_url).path, ctype)
    out = _persist(data, source_kind="url", source=u, final_url=final_url,
                   media_type=media, charset_hint=charset_hint, seat=seat, auth=auth)
    _record_capture(auth, out["id"])
    return out


def describe(record: dict) -> dict:
    """给 CLI 的展示形态：补上磁盘路径与可机读性，不改写 record。"""
    rid = record["id"]
    d = config.RAW / rid
    out = dict(record)
    out["path"] = str(d / record["original_file"])
    out["text_extractable"] = supports_text(str(record.get("media_type", "")))
    return out
