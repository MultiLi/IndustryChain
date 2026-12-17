"""结构化数据迁移与建表：CSV -> SQLite（data/store.sqlite / marts/marts.sqlite）。

    python3 tools/migrate_schema.py                # 建表并导入尚未入库的旧 CSV
    python3 tools/migrate_schema.py --remove-csv   # 导入成功后删除旧 CSV（彻底切到 SQLite）
    IC_ENV=prod IC_ALLOW_PROD_WRITE=1 python3 tools/migrate_schema.py --remove-csv

## 为什么需要它

结构化信息已统一到 SQLite：
  - `data/store.sqlite`：curated 知识表 + 工作台队列表（verify_queue / capability_candidates）
  - `marts/marts.sqlite`：派生分析表（edge_buckets / bridges / single_point）
schema 声明在 `ic/tables.py`，随 git 走；数据在仓外，不会自己升级。

旧数据仍是 CSV 时，本工具按声明逐表导入并校验表头（严格一致，不静默错位），
库里已有数据的表不会被 CSV 覆盖。`--remove-csv` 只删除已经导入/确认在库的旧 CSV。
prod 写在默认守卫下被拒，需显式 `IC_ALLOW_PROD_WRITE=1`（先 make backup ENV=prod）。
"""
from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ic import config, store, tables  # noqa: E402


def _legacy_path(name: str) -> Path:
    t = tables.ALL_TABLES[name]
    if t.db == "marts":
        return config.MARTS / f"{name}.csv"
    if name in tables.WORK_TABLES:
        return config.WORK / f"{name}.csv"
    if name == "fin_quarterly":
        return config.FIN / "quarterly.csv"
    return config.CURATED / f"{name}.csv"


def _read_legacy_csv(path: Path, t: tables.Table) -> list[dict]:
    with path.open(newline="", encoding="utf-8-sig") as f:
        raw = list(csv.reader(f))
    if not raw:
        return []
    header = raw[0]
    if header != t.header:
        raise SystemExit(
            f"{path} 表头与声明不一致\n  声明: {t.header}\n  实际: {header}\n"
            f"  差异: 缺 {sorted(set(t.header) - set(header))} / 多 {sorted(set(header) - set(t.header))}"
        )
    out = []
    for i, r in enumerate(raw[1:], start=2):
        if len(r) != len(t.header):
            raise SystemExit(f"{path} 第 {i} 行列数 {len(r)} ≠ {len(t.header)}，拒绝静默错位")
        out.append(dict(zip(t.header, [c.strip() for c in r], strict=True)))
    return out


def _ensure_dbs() -> None:
    for path, kind in ((config.STORE_DB, "store"), (config.MARTS_DB, "marts")):
        con = store.open_db(path, write=True)
        try:
            with con:
                tables.init_schema(con, kind)
        finally:
            con.close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="CSV -> SQLite 结构化数据迁移与建表")
    ap.add_argument("--remove-csv", action="store_true",
                    help="导入/确认入库后删除旧 CSV 文件")
    a = ap.parse_args(argv)

    print(f"环境：{config.describe()}")
    print(f"数据根：{config.BASE}")
    _ensure_dbs()

    imported_rows = 0
    imported_tables = 0
    skipped = 0
    missing = 0
    removed = 0
    for name, t in tables.ALL_TABLES.items():
        legacy = _legacy_path(name)
        if not legacy.is_file():
            missing += 1
            continue
        rows = _read_legacy_csv(legacy, t)
        existing = tables.read_table(name)
        if existing:
            print(f"  · {name}: 库中已有 {len(existing)} 行，保留库内数据（CSV {len(rows)} 行未覆盖）")
            skipped += 1
        else:
            tables.write_table(name, rows)
            imported_tables += 1
            imported_rows += len(rows)
            print(f"  + {name}: 导入 {len(rows)} 行 -> {t.path}")
        if a.remove_csv:
            legacy.unlink(missing_ok=True)
            removed += 1

    print(
        f"\n迁移完成：导入 {imported_tables} 表 / {imported_rows} 行"
        f"；跳过 {skipped} 表；无旧 CSV 的声明表 {missing} 张（已建空表）"
        + (f"；删除旧 CSV {removed} 个" if a.remove_csv else "")
    )
    print(f"源库：{config.STORE_DB}")
    print(f"分析库：{config.MARTS_DB}")
    print("\n下一步：make check ENV=<env> 确认结构与语义校验通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
