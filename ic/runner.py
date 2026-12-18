"""统一执行入口。

    python3 -m ic list                列出全部能力
    python3 -m ic show <id>           查看能力契约
    python3 -m ic deps                依赖顺序
    python3 -m ic run <id> [...]      执行指定能力
    python3 -m ic run-all             按依赖顺序执行全部 active 能力
    python3 -m ic check               只跑校验（graph.validate）

每次执行写 runs/runs.jsonl：时间、能力、输入指纹、耗时、状态、产出统计。
输入指纹让"这个结论基于哪版数据"可回溯。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from . import actors, config, domain, experts, registry, store, tables


@dataclass
class Ctx:
    cap: registry.Capability
    data: dict = field(default_factory=dict)
    stats: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def table(self, name: str, refresh: bool = False) -> list[dict]:
        if refresh or name not in self.data:
            self.data[name] = tables.read_table(name)
        return self.data[name]

    def note(self, msg: str) -> None:
        self.notes.append(msg)
        print(f"    · {msg}")


def _fingerprint(cap: registry.Capability) -> dict[str, str]:
    out = {}
    for a in cap.inputs:
        table = registry.artifact_table(a)
        if table is not None:
            out[a] = _table_fingerprint(a, table)
            continue
        p = registry.artifact_path(a)
        if registry.is_dir_artifact(a):
            out[a] = _dir_fingerprint(p)
        elif p.exists():
            out[a] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        else:
            out[a] = "missing"
    return out


def _table_fingerprint(artifact: str, table: str) -> str:
    """数据库表指纹：按声明列序取全部行，内容决定指纹。"""
    try:
        if not tables.table_exists(table):
            return "missing"
        rows = tables.read_table(table)
    except (KeyError, FileNotFoundError):
        return "missing"
    h = hashlib.sha256()
    h.update(b"\0".join(c.encode("utf-8") for c in tables.ALL_TABLES[table].header))
    for row in rows:
        h.update(b"\n")
        h.update(
            b"\0".join(str(row.get(c, "")).encode("utf-8")
                       for c in tables.ALL_TABLES[table].header)
        )
    return h.hexdigest()[:16]


def _dir_fingerprint(root: Path) -> str:
    """目录指纹：按相对路径排序后逐个哈希，再哈希这一串。

    必须排序：目录遍历顺序不保证稳定，顺序飘了指纹就会在数据没变时变化，
    run log 也就再也回答不了「这个结论基于哪版数据」。
    """
    if not root.is_dir():
        return "missing"
    h = hashlib.sha256()
    for p in sorted((x for x in root.rglob("*") if x.is_file()),
                    key=lambda x: x.relative_to(root).as_posix()):
        h.update(p.relative_to(root).as_posix().encode())
        h.update(hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()[:16]


def _log(record: dict) -> None:
    store.append_jsonl(config.RUNLOG, record)


def run_one(cap: registry.Capability) -> bool:
    mod, func = cap.entry.split(":")
    print(f"▶ {cap.id}  ({cap.kind}) {cap.title}")
    fp = _fingerprint(cap)
    started = time.time()
    rec = {
        "ts": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        "id": cap.id,
        "kind": cap.kind,
        # 结论归因必须同时钉住领域包：同一份代码换 pack 就是另一套口径。
        "domain": config.DOMAIN,
        "pack": domain.fingerprint(),
        "experts": experts.fingerprint(),
        "actors": actors.fingerprint(),
        "inputs": fp,
    }
    try:
        fn = getattr(importlib.import_module(mod), func)
        ctx = Ctx(cap=cap)
        ctx.stats = fn(ctx) or {}
        rec.update(status="ok", seconds=round(time.time() - started, 2),
                   stats=ctx.stats, notes=ctx.notes)
        print(f"  ✔ {cap.id}  {rec['seconds']}s  {json.dumps(ctx.stats, ensure_ascii=False)}")
        _log(rec)
        return True
    except SystemExit as e:
        rec.update(status="fail", seconds=round(time.time() - started, 2), error=str(e))
        _log(rec)
        print(f"  ✘ {cap.id}  {e}")
        return False
    except Exception as e:
        rec.update(status="error", seconds=round(time.time() - started, 2),
                   error=f"{type(e).__name__}: {e}")
        _log(rec)
        print(f"  ✘ {cap.id}  {type(e).__name__}: {e}")
        return False


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ic", description="IndustryChain 能力调度")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("show")
    p.add_argument("id")
    sub.add_parser("deps")
    p = sub.add_parser("run")
    p.add_argument("ids", nargs="+")
    sub.add_parser("run-all")
    sub.add_parser("check")
    a = ap.parse_args(argv)

    caps = registry.load()

    if a.cmd == "list":
        print(f"{'ID':<20} {'KIND':<10} {'状态':<9} {'调度':<12} 标题")
        for c in caps.values():
            print(f"{c.id:<20} {c.kind:<10} {c.status:<9} {c.schedule or '-':<12} {c.title}")
        return 0

    if a.cmd == "show":
        c = caps[a.id]
        print(f"id        : {c.id}\nkind      : {c.kind}\ntitle     : {c.title}")
        print(f"entry     : {c.entry}\nidempotent: {c.idempotent}\nschedule  : {c.schedule or '手动'}")
        for label, items in (("inputs", c.inputs), ("outputs", c.outputs), ("depends_on", c.depends_on)):
            print(f"{label:<10}:")
            for it in items:
                pth = registry.artifact_path(it) if label != "depends_on" else None
                mark = "" if pth is None or pth.exists() else "  [缺失]"
                print(f"  - {it}{mark}")
        return 0

    if a.cmd == "deps":
        for i, cid in enumerate(registry.resolve_order(caps), 1):
            c = caps[cid]
            dep = f"  ← {', '.join(c.depends_on)}" if c.depends_on else ""
            print(f"{i:>2}. {cid}{dep}")
        return 0

    # 以下命令会读写真实数据，先把数据目录骨架建出来。
    # 只读命令（list/show/deps）不建目录：无副作用，也不在只读环境留痕。
    store.ensure_layout()
    print(f"环境: {config.describe()}\n")

    if a.cmd == "check":
        return 0 if run_one(caps["graph.validate"]) else 1

    if a.cmd == "run":
        ok = True
        for cid in a.ids:
            if cid not in caps:
                print(f"未知能力: {cid}")
                return 2
            ok = run_one(caps[cid]) and ok
        return 0 if ok else 1

    if a.cmd == "run-all":
        order = [c for c in registry.resolve_order(caps) if caps[c].status == "active"]
        print(f"执行顺序: {' → '.join(order)}\n")
        ok = True
        for cid in order:
            if not run_one(caps[cid]):
                ok = False
                print(f"\n中止：{cid} 失败，其下游不再执行。")
                break
        return 0 if ok else 1

    return 2


if __name__ == "__main__":
    sys.exit(main())
