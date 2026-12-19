"""人读文档库读取：数据根 ``docs/*.md`` 的 frontmatter 解析与稳定排序。

同一份解析结果同时供 `docs.export`（写前端 docs.json）与 MCP `studio_docs`
读取，避免人读文档库与 agent 读到的内容各解析一遍而漂移。

frontmatter 约定（可选；缺失不报错，不猜测内容）：

    ---
    title: EUV 光刻机为什么只有一家
    category: 技术
    summary: 一句话说明这篇讲什么
    updated: 2026-12-07
    order: 10
    ---

title 缺失回落首个 `# ` 标题、再回落文件名；category 缺失回落「未分类」。
正文逐字保留（只拆头部 frontmatter，不改写内容）。
"""
from __future__ import annotations

from pathlib import Path

from . import config, store

# frontmatter 里认得的字段。未知字段不报错也不导出：
# 静默丢弃会让作者以为写进去了，页面却没有——但报错会拦住合法的自由备注。
KNOWN_KEYS = ("title", "category", "summary", "updated", "order", "source")
DEFAULT_CATEGORY = "未分类"
DEFAULT_ORDER = 999


def _parse(text: str) -> tuple[dict[str, str], str]:
    """拆出 frontmatter 与正文。格式不合法时整段当正文，不抛异常。

    用 `split("\\n")` 而非 `splitlines()`：后者会丢掉行尾换行，拼回去的正文
    就不是作者写的那份原文了。文档的全部价值是"这是人写的"，解析器只允许拆头。
    """
    lines = text.split("\n")
    if lines[0].strip() != "---":
        return {}, text
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        return {}, text
    meta: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip() or ":" not in line:
            continue
        k, _, v = line.partition(":")
        k = k.strip()
        if k in KNOWN_KEYS:
            meta[k] = v.strip()
    return meta, "\n".join(lines[end + 1:]).lstrip("\n")


def _title(meta: dict[str, str], body: str, fallback: str) -> str:
    if meta.get("title"):
        return meta["title"]
    for line in body.splitlines():
        if line.startswith("# "):
            return line[2:].strip()
    return fallback


def _order(meta: dict[str, str]) -> int:
    try:
        return int(meta.get("order", ""))
    except ValueError:
        return DEFAULT_ORDER


def load_docs(root: Path | None = None) -> list[dict]:
    """读取文档库并按 (category, order, id) 稳定排序；纯读，无副作用。

    目录缺省用 ``config.DOCS``（当前环境数据根 docs/）；调用方也可显式传入
    逻辑产物路径。文件读取经 store（只读），不在代码仓内找文档。
    """
    base = root if root is not None else config.DOCS
    docs = []
    for path in store.list_files(base, "*.md"):
        meta, body = _parse(store.read_text(path))
        doc_id = path.stem
        docs.append({
            "id": doc_id,
            "file": path.name,
            "title": _title(meta, body, doc_id),
            "category": meta.get("category") or DEFAULT_CATEGORY,
            "summary": meta.get("summary", ""),
            "updated": meta.get("updated", ""),
            "source": meta.get("source", ""),
            "order": _order(meta),
            "body": body,
        })
    docs.sort(key=lambda d: (d["category"], d["order"], d["id"]))
    return docs
