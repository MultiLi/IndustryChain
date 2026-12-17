"""能力注册表：声明式清单 -> 可执行对象。

用 TOML 而非 YAML：tomllib 是 Python 3.11+ 标准库，零依赖。
能力清单是"这个系统会什么"的唯一真源，不允许在代码里藏隐式能力。
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import config

# 数据库命名空间：逻辑产物名 -> SQLite 表。curated / fin / work 在 STORE_DB，
# marts 在 MARTS_DB（结果表，可重建）。
DB_NAMESPACES = {
    "curated": config.STORE_DB,
    "fin": config.STORE_DB,
    "work": config.STORE_DB,
    "marts": config.MARTS_DB,
}

# 文件型产物的命名空间 -> (目录, 扩展名)。
ARTIFACT_ROOTS = {
    "derived": (config.DERIVED, ".sqlite"),
    "reports": (config.REPORTS, ".md"),
    "raw": (config.RAW, ""),
}

# 目录型产物：逻辑名 -> 物理目录。
# 文档库是一组 .md 文件，不是一个文件，因此不能用「命名空间.名称 + 扩展名」表达。
# 单列一张表而不是给 ARTIFACT_ROOTS 加特例：目录与文件的指纹算法不同
# （目录要按相对路径排序后逐个哈希），混在一张表里会让 artifact_path 的语义分叉。
DIR_ARTIFACTS = {
    "docs.library": config.DOCS,
    # 原始凭证目录：capture 落地的原件与 meta 都是输入，整目录参与输入指纹。
    "raw.vault": config.RAW,
}


@dataclass
class Capability:
    id: str
    kind: str               # collector | validator | builder | analyzer | workflow
    title: str
    entry: str              # "module:function"
    inputs: list[str] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    idempotent: bool = True
    schedule: str = ""      # 空 = 手动；如 "daily 07:00"
    status: str = "active"  # active | planned | deprecated


def artifact_path(name: str) -> Path:
    """逻辑产物名 -> 物理路径。

    数据库表型产物（curated.* / fin.* / work.* / marts.*）返回其 SQLite 文件；
    文件型产物返回具体文件；目录型产物返回目录。

    锚定 config 的环境路径常量，不拼字符串：产物必须与策展数据同环境，
    否则 test 沙盒的实验产物会与 prod 数据混在一起，结论无法归因。

    目录型产物（docs.library）直接返回目录本身，命名空间校验同样适用。
    """
    if name in DIR_ARTIFACTS:
        return DIR_ARTIFACTS[name]
    if "." not in name:
        raise ValueError(f"产物名必须带命名空间: {name}")
    ns, leaf = name.split(".", 1)
    if ns in DB_NAMESPACES:
        return DB_NAMESPACES[ns]
    if ns not in ARTIFACT_ROOTS:
        raise ValueError(
            f"未知命名空间 '{ns}'，可选: {sorted((*DB_NAMESPACES, *ARTIFACT_ROOTS))}"
        )
    root, ext = ARTIFACT_ROOTS[ns]
    return root / f"{leaf}{ext}"


def artifact_table(name: str) -> str | None:
    """数据库表型产物 -> SQLite 表名；文件/目录型产物返回 None。"""
    if name in DIR_ARTIFACTS or "." not in name:
        return None
    ns, leaf = name.split(".", 1)
    if ns == "fin":
        return "fin_quarterly" if leaf == "quarterly" else leaf
    if ns in ("curated", "work", "marts"):
        return leaf
    return None


def is_dir_artifact(name: str) -> bool:
    """该逻辑产物是否指向目录（指纹算法与文件不同）。"""
    return name in DIR_ARTIFACTS


def load() -> dict[str, Capability]:
    raw = tomllib.loads(config.CAPABILITIES.read_text(encoding="utf-8"))
    fields = Capability.__dataclass_fields__
    caps: dict[str, Capability] = {}
    for c in raw.get("capability", []):
        unknown = sorted(set(c) - set(fields))
        if unknown:
            raise SystemExit(f"能力清单存在未知字段 {unknown}（id={c.get('id')}），疑似拼写错误")
        missing = [k for k in ("id", "kind", "title", "entry") if not c.get(k)]
        if missing:
            raise SystemExit(f"能力缺少必填字段 {missing}: {c}")
        cap = Capability(**c)
        if cap.id in caps:
            raise SystemExit(f"能力 id 重复: {cap.id}")
        for a in (*cap.inputs, *cap.outputs):
            artifact_path(a)  # 提前校验命名空间
        caps[cap.id] = cap
    return caps


def resolve_order(caps: dict[str, Capability]) -> list[str]:
    """按 depends_on 拓扑排序，用于 run-all。"""
    order, state = [], {}

    def visit(cid: str, stack: tuple[str, ...]):
        if state.get(cid) == "done":
            return
        if state.get(cid) == "visiting":
            raise SystemExit(f"能力依赖成环: {' -> '.join((*stack, cid))}")
        state[cid] = "visiting"
        for dep in caps[cid].depends_on:
            if dep not in caps:
                raise SystemExit(f"能力 {cid} 依赖未注册的能力 {dep}")
            visit(dep, (*stack, cid))
        state[cid] = "done"
        order.append(cid)

    for cid in caps:
        visit(cid, ())
    return order
