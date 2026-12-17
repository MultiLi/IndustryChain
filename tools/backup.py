"""策展资产备份与恢复校验。

## 为什么需要它

策展数据（`data/` `fin/` `work/`）是判断资产，**放在代码仓之外，因此没有版本历史**。
`git` 能回滚代码，回滚不了它；`prod` 只读守卫只防误写，防不了"写错了但没发现"——
覆盖即丢失，且没有任何地方留着上一版。

这是全项目最大的单点风险：核验写回、候选判决、状态迁移都在改这些文件，
而此前备份完全靠人记得手工 `cp -R`。

## 备份什么、不备份什么

备份判断资产（`data/` `fin/` `work/` `docs/`）与核验锚点 `raw/`：`raw/` 不是判断，
但 `promote` 绑定的原文原件不可再生，必须和判断一起留存。派生产物（`derived/`
`marts/` `reports/` `web-*`）可由 `make data` 重建，备份它们只是让归档体积翻几倍。

## 校验和的作用

每份备份写 `MANIFEST.sha256`。恢复前先 `verify`——一份损坏的备份比没有备份更危险，
因为它会让人放心地覆盖掉唯一的好数据。

    python3 -m tools.backup create [--label 原因]
    python3 -m tools.backup list
    python3 -m tools.backup verify <备份名>
    python3 -m tools.backup prune [--keep N]

## 备份是只读动作

`create` 不改任何策展数据，因此在 prod 下无需 `IC_ALLOW_PROD_WRITE=1`。
恢复（写回策展区）刻意**不提供**命令：自动恢复最容易在"我以为备份是好的"
时把坏数据写进 prod。恢复请人工核对 `verify` 结果后手工拷贝。
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ic import config  # noqa: E402

MANIFEST = "MANIFEST.sha256"
DEFAULT_KEEP = 10


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _files(base: Path) -> list[Path]:
    """备份范围内的全部文件，按路径排序以保证清单稳定。"""
    out: list[Path] = []
    for name in config.BACKUP_TARGETS:
        d = base / name
        if d.is_dir():
            out.extend(p for p in d.rglob("*") if p.is_file())
    return sorted(out, key=lambda p: p.relative_to(base).as_posix())


def create(label: str = "") -> Path:
    """把当前环境的策展区打包成一份带校验和的备份。"""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in label).strip("-")
    name = f"{stamp}-{config.ENV}" + (f"-{safe}" if safe else "")
    dest = config.BACKUP_ROOT / name
    if dest.exists():
        raise SystemExit(f"备份目标已存在：{dest}")

    files = _files(config.BASE)
    if not files:
        raise SystemExit(f"{config.BASE} 下没有可备份的策展数据——路径不对或环境为空")

    lines = []
    for src in files:
        rel = src.relative_to(config.BASE)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        lines.append(f"{_sha256(src)}  {rel.as_posix()}")

    (dest / MANIFEST).write_text("\n".join(lines) + "\n", encoding="utf-8")
    size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
    print(f"✔ 备份完成：{dest}")
    print(f"  环境 {config.ENV}｜文件 {len(files)} 个｜{size / 1024:.1f} KB｜清单 {MANIFEST}")
    return dest


def list_backups() -> list[Path]:
    root = config.BACKUP_ROOT
    if not root.is_dir():
        print(f"无备份目录：{root}")
        return []
    items = sorted((d for d in root.iterdir() if d.is_dir()), reverse=True)
    if not items:
        print(f"无备份：{root}")
        return []
    print(f"备份根：{root}\n")
    print(f"{'备份名':<44} {'文件':>5} {'大小':>10}  清单")
    print("-" * 78)
    for d in items:
        n = sum(1 for p in d.rglob("*") if p.is_file() and p.name != MANIFEST)
        size = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        ok = "有" if (d / MANIFEST).is_file() else "缺失"
        print(f"{d.name:<44} {n:>5} {size / 1024:>9.1f}K  {ok}")
    return items


def verify(name: str) -> bool:
    """校验一份备份的完整性。损坏的备份比没有备份更危险。"""
    d = config.BACKUP_ROOT / name
    manifest = d / MANIFEST
    if not manifest.is_file():
        print(f"✘ {name} 缺少 {MANIFEST}，无法校验")
        return False

    expected = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        digest, _, rel = line.partition("  ")
        expected[rel] = digest

    bad, missing = [], []
    for rel, digest in expected.items():
        p = d / rel
        if not p.is_file():
            missing.append(rel)
        elif _sha256(p) != digest:
            bad.append(rel)
    extra = [p.relative_to(d).as_posix() for p in _files(d)
             if p.relative_to(d).as_posix() not in expected]

    if bad or missing or extra:
        print(f"✘ {name} 校验失败")
        for label, items in (("内容不符", bad), ("文件缺失", missing), ("清单外多出", extra)):
            for x in items:
                print(f"  {label}: {x}")
        return False
    print(f"✔ {name} 校验通过（{len(expected)} 个文件）")
    return True


def prune(keep: int = DEFAULT_KEEP) -> int:
    """只保留最近 N 份。删的是备份不是策展数据，但仍不可逆，故要求显式确认。"""
    items = sorted((d for d in config.BACKUP_ROOT.iterdir() if d.is_dir()),
                   key=lambda d: d.name, reverse=True)
    old = items[keep:]
    if not old:
        print(f"当前 {len(items)} 份，未超过保留上限 {keep}，无需清理")
        return 0
    print(f"将删除 {len(old)} 份旧备份（保留最近 {keep} 份）：\n")
    for d in old:
        print(f"  {d.name}")
    ans = input("\n确认删除？输入 yes 继续：").strip().lower()
    if ans != "yes":
        print("已取消")
        return 0
    for d in old:
        shutil.rmtree(d)
    print(f"✔ 已删除 {len(old)} 份")
    return len(old)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tools.backup", description="策展资产备份")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create")
    p.add_argument("--label", default="", help="备份原因，写进目录名")
    sub.add_parser("list")
    p = sub.add_parser("verify")
    p.add_argument("name")
    p = sub.add_parser("prune")
    p.add_argument("--keep", type=int, default=DEFAULT_KEEP)
    a = ap.parse_args(argv)

    if a.cmd == "create":
        create(a.label)
    elif a.cmd == "list":
        list_backups()
    elif a.cmd == "verify":
        return 0 if verify(a.name) else 1
    elif a.cmd == "prune":
        prune(a.keep)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
