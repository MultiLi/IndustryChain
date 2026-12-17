"""导出人读文档库：<数据根>/docs/*.md -> <数据根>/web-public/data/docs.json。

## 为什么单独一个能力

文档是**人写的原文**，不是从图里推出来的结论。它与 `web.export` 的派生数据
是两回事：派生数据可以随时删掉重建，文档删了就没了。因此它进策展区
（prod 只读、进备份），而导出物仍落在派生的 web-public。

## frontmatter

每个 .md 顶部可选一段 `---` 包住的 `key: value`，导出时原样带出：

    ---
    title: EUV 光刻机为什么只有一家
    category: 技术
    summary: 一句话说明这篇讲什么
    updated: 2026-12-07
    order: 10
    ---

缺失字段不报错：title 回落首个 `# ` 标题、再回落文件名；category 回落「未分类」。
**不猜内容**——解析不出就留空，页面上显示为空，而不是编一个看起来合理的值。

## 幂等

产物里没有任何时间戳或构建信息，排序键是 (category, order, id)——
重跑必然逐字节一致，否则 `make idempotent` 会红，而"数据没变产物却变了"
会让 runs.jsonl 的输入指纹失去意义。
"""
from __future__ import annotations

from .. import config, registry, store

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


def run(ctx) -> dict:
    root = registry.artifact_path("docs.library")
    files = store.list_files(root, "*.md")
    docs = []
    for path in files:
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
    store.write_json(config.WEB_PUBLIC / config.DATA_DIR / "docs.json", docs)

    if not docs:
        ctx.note("文档库为空：「关键技术 → 深度文章」会显示为空态，不是一个 bug")
    no_summary = [d["id"] for d in docs if not d["summary"]]
    if no_summary:
        ctx.note(f"{len(no_summary)} 篇缺 summary，列表页只能显示标题：{', '.join(no_summary)}")
    return {"docs": len(docs),
            "categories": len({d["category"] for d in docs})}
