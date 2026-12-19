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

from .. import config, doclib, registry, store

# 兼容既有测试与外部引用：frontmatter 解析唯一实现在 ic.doclib，docs.export 与
# MCP studio_docs 共用同一份解析/排序；这里只重导出名字，不另留一份逻辑。
KNOWN_KEYS = doclib.KNOWN_KEYS
DEFAULT_CATEGORY = doclib.DEFAULT_CATEGORY
DEFAULT_ORDER = doclib.DEFAULT_ORDER
_parse = doclib._parse
_title = doclib._title
_order = doclib._order


def run(ctx) -> dict:
    root = registry.artifact_path("docs.library")
    docs = doclib.load_docs(root)
    store.write_json(config.WEB_PUBLIC / config.DATA_DIR / "docs.json", docs)

    if not docs:
        ctx.note("文档库为空：「关键技术 → 深度文章」会显示为空态，不是一个 bug")
    no_summary = [d["id"] for d in docs if not d["summary"]]
    if no_summary:
        ctx.note(f"{len(no_summary)} 篇缺 summary，列表页只能显示标题：{', '.join(no_summary)}")
    return {"docs": len(docs),
            "categories": len({d["category"] for d in docs})}
