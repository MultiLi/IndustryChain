"""导出原始凭证与证据链：raw/ + evidence_links -> web-public/data/evidence.json。

## 为什么单独一个导出

`raw.export` 不是把原件复制到前端：原件可能大且不可变，留在 `raw/`。
这里只导出工作台**展示与检索**所需的派生快照：

- `raws[]`：每条捕获的元信息（来源、时间、捕获席位、哈希、媒体类型、大小），
  可机读类型的归一化纯文本**有界预览** `text_preview`（前 TEXT_PREVIEW_CHARS 字符）与全文
  字符数 `text_length`，以及读取时的完整性校验结果。原件缺失/哈希不符/元信息损坏不隐藏——
  如实标 `integrity: "broken"`，页面显示告警。
- `links[]`：`data/store.sqlite#evidence_links` 读出的 raw → 判断证据链（append-only 原样带出）。

## 为什么不导出全文

真实原始凭证里有 10–30MB 的 SEC 年报，抽取文本每条可达百万字符。把全文塞进一个
evidence.json 会让快照膨胀到十几 MB、每次发布都重解析几十 MB HTML。页面默认只需要
元信息、预览与证据链；完整文本在本地模式由 `/api/raw/<id>/text` 按需从 raw 原件抽取。

## 抽取缓存

从不可变原件抽取的归一化文本（HTML/TXT/PDF 文本层…）统一由 `ic/raw.py` 缓存在
`derived/raw_text_v1/<raw_id>.txt`（派生缓存，可删重建）。原件本身每次仍重算 sha256
校验；缓存只避免重复解析 HTML 与重复调用 PDF 抽取后端。

## 安全

页面只用 React 文本节点渲染文本，不把原始 HTML 注入 DOM。预览与全文都是原件抽出的
纯文本，不是原件本身；原件仍以 `raw/<id>/original.<ext>` 为准。

## 幂等

产物不含生成时间；raws 按 id 排序，links 按证据链表内追加顺序。同一输入逐字节一致。
"""
from __future__ import annotations

from .. import config, raw, store, tables

OUTPUT_NAME = "evidence.json"
TEXT_PREVIEW_CHARS = 4000


def _blank(rid: str, error: str) -> dict:
    return {
        "id": rid, "captured_at": "", "captured_by": "", "source_kind": "", "source": "",
        "final_url": "", "media_type": "", "charset": "", "size": 0, "sha256": "",
        "original_file": "", "text_extractable": False, "text_preview": "", "text_length": 0,
        "text_truncated": False, "integrity": "broken", "error": error,
    }


def _raw_entry(rid: str) -> dict:
    try:
        meta = raw.load(rid)
    except raw.RawError as e:
        return _blank(rid, str(e))
    media = str(meta.get("media_type") or "")
    entry = {
        "id": rid,
        "captured_at": str(meta.get("captured_at") or ""),
        "captured_by": str(meta.get("captured_by") or ""),
        "source_kind": str(meta.get("source_kind") or ""),
        "source": str(meta.get("source") or ""),
        "final_url": str(meta.get("final_url") or ""),
        "media_type": media,
        "charset": str(meta.get("charset") or ""),
        "size": int(meta.get("size") or 0),
        "sha256": str(meta.get("sha256") or ""),
        "original_file": str(meta.get("original_file") or ""),
        "text_extractable": False,
        "text_preview": "",
        "text_length": 0,
        "text_truncated": False,
        "integrity": "ok",
        "error": "",
    }
    try:
        raw.read_original(rid)
    except raw.RawError as e:
        entry["integrity"] = "broken"
        entry["error"] = str(e)
        return entry
    if raw.supports_text(media):
        try:
            text = raw.extract_text(rid)
        except raw.RawError as e:
            # 例如扫描件 PDF 无文本层：原件完整性 ok，但不能抽取文本。告警交给页面。
            entry["error"] = str(e)
        else:
            entry["text_extractable"] = True
            entry["text_length"] = len(text)
            entry["text_preview"] = text[:TEXT_PREVIEW_CHARS]
            entry["text_truncated"] = len(text) > TEXT_PREVIEW_CHARS
    return entry


def _links() -> list[dict]:
    """从源库读证据链，保持 append 顺序（rowid）。"""
    return [
        {k: r.get(k, "") for k in
         ("verified_at", "raw_id", "tier", "ref_id", "reviewer", "seat", "excerpt")}
        for r in tables.read_table("evidence_links")
    ]


def run(ctx) -> dict:
    raws = [_raw_entry(rid) for rid in raw.list_ids()]
    links = _links()
    payload = {"raws": raws, "links": links}
    store.write_json(config.WEB_PUBLIC / config.DATA_DIR / OUTPUT_NAME, payload)

    known = {r["id"] for r in raws}
    linked = {link["raw_id"] for link in links if link.get("raw_id") in known}
    broken = sum(1 for r in raws if r["integrity"] != "ok")
    orphan_links = sum(1 for link in links if link.get("raw_id") not in known)
    if broken:
        ctx.note(f"⚠ {broken} 条 raw 原件完整性校验失败——页面会标红告警，不能作为核验凭证")
    if orphan_links:
        ctx.note(f"⚠ {orphan_links} 条 evidence_links 指向的 raw 不在当前环境的 raw/ 中")
    if not raws:
        ctx.note("原始凭证为空：工作台「原始凭证」页会显示空态；先用 ic.desk capture 落原文")
    return {
        "raws": len(raws), "links": len(links), "linked_raws": len(linked),
        "unlinked_raws": len(known - linked), "broken_raws": broken,
        "orphan_links": orphan_links,
    }
