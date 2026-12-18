"""生成 test 沙盒的合成种子。

    python3 tools/seed_env.py test

种子来自当前领域包的 `seed.json`（`config.DOMAIN_DIR/seed.json`），落在
`<IC_DATA_ROOT>/test/<sandbox-id>/`（sandbox id 由 `IC_TEST_SANDBOX` 指定，
未指定时跟随当前 git 分支推导）；每个 feature 有独立沙盒，彼此不共享，
也不读取/复制 prod 数据。

## 为什么种子属于领域包

种子是「该领域最小可自洽样本」：它必须用该领域的词表、覆盖该领域的关键分支
（例如 AI 链的 compat 非流边与影子边），才能让该包的校验与发布闭环在 CI 里可验证。
把种子写死在 tools 里，等于第二领域无法在不改 Python 的前提下证明自己可运行。

## 为什么 test 不直接用 prod 数据

test 要的是**快速且可复现**：跑全量门禁只要几秒，失败时能立刻定位。
prod 的数据规模大且随策展进度变化，在上面跑测试既慢又会被进度干扰——
今天过、明天挂，测试就失去了回归价值。更重要的是，测试实验绝不能触碰判断资产。

`seed.json` 的键是表名，值是按 `ic/tables.py` 列声明顺序排列的行数组。
只允许写 store 库里的表（知识层 + 工作台队列）；种子内容是刻意构造的，
**不是产业事实**。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def _tables():
    from ic import tables

    return tables


def _write_db(base: Path, db_rel: str, db_kind: str,
              seed: dict[str, list[list[str]]]) -> None:
    """按 tables 声明建 SQLite 结构并写入种子行。"""
    tables = _tables()
    db_path = base / db_rel
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = sqlite3.connect(db_path)
    try:
        tables.init_schema(con, db_kind)
        for name, rows in seed.items():
            t = tables.ALL_TABLES[name]
            if not rows:
                continue
            cols = ", ".join(f'"{c.name}"' for c in t.cols)
            ph = ", ".join("?" for _ in t.cols)
            for i, row in enumerate(rows, 1):
                if len(row) != len(t.cols):
                    raise SystemExit(
                        f"领域包种子表 {name} 第 {i} 行有 {len(row)} 列，"
                        f"表声明 {len(t.cols)} 列（顺序：{t.header}）"
                    )
            con.executemany(
                f'INSERT INTO "{name}" ({cols}) VALUES ({ph})',
                [[str(v) for v in row] for row in rows],
            )
        con.commit()
    finally:
        con.close()


def _empty_db(base: Path, db_rel: str, db_kind: str) -> None:
    _write_db(base, db_rel, db_kind, {})


def seed_test(base: Path, seed: dict | None = None) -> dict:
    tables = _tables()
    if seed is None:
        from ic import domain

        seed = domain.seed()
    if not isinstance(seed, dict) or not seed:
        raise SystemExit("领域包 seed.json 必须是非空对象（表名 -> 行数组）")
    for name in seed:
        if name not in tables.STORE_TABLES:
            raise SystemExit(
                f"种子引用了非 store 表 '{name}'；只允许：{', '.join(tables.STORE_TABLES)}"
            )
    _write_db(base, "data/store.sqlite", "store", seed)
    _empty_db(base, "marts/marts.sqlite", "marts")
    # 测试沙盒需要一组可写的合成 actor 指派（运行期控制面，不来自领域包）；
    # prod 永不 seed，由管理员用 `ic.desk actors set/bootstrap` 显式登记。
    from ic import actors

    actors.seed_test()
    # 文档库建空目录：docs.export 的输入必须存在；不预置假文档。
    (base / "docs").mkdir(parents=True, exist_ok=True)
    # 原始凭证目录：evidence.export 的输入 raw.vault 必须存在；test 不预置假原件。
    (base / "raw").mkdir(parents=True, exist_ok=True)
    counts = {
        "nodes": len(seed.get("nodes", [])),
        "edges": len(seed.get("edges", [])),
        "shadow": len(seed.get("shadow_edges", [])),
    }
    print(f"  test 种子：{counts['nodes']} 节点 / {counts['edges']} 边 / {counts['shadow']} 影子边")
    return counts


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] != "test":
        print("用法：python3 tools/seed_env.py test（seed 只支持 test 沙盒；prod 永不 seed）")
        return 2
    from ic import config, domain

    try:
        seed = domain.seed()
    except domain.PackError as e:
        print(f"✘ {e}", file=sys.stderr)
        return 1
    sid = config.resolve_test_sandbox_id()
    base = config.TEST_ROOT / sid
    test_root = config.TEST_ROOT.resolve()
    if not base.resolve().is_relative_to(test_root) or base.resolve() == test_root:
        raise SystemExit(f"拒绝 seed 非 test 沙盒路径：{base}")
    if base.exists():
        import shutil

        shutil.rmtree(base)
    base.mkdir(parents=True)
    print(f"生成 test 沙盒种子 [{sid}]（领域 {config.DOMAIN}）-> {base}")
    seed_test(base, seed)
    print(f"\n下一步：IC_ENV=test IC_TEST_SANDBOX={sid} python3 -m ic run-all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
