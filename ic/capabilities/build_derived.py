"""构建派生库：store.sqlite -> derived/graph.sqlite。

派生库是缓存不是资产，可随时删除重建，因此不入 git。
所有分析能力从派生库读，避免各能力各自查询源库导致口径漂移。
"""
from __future__ import annotations

from .. import config, store, tables


def run(ctx) -> dict:
    data = {n: ctx.table(n) for n in tables.TABLES}
    if config.DB.exists():
        store.remove(config.DB)
    con = store.open_db(config.DB, write=True)
    n_rows = 0
    for name, rows in data.items():
        cols = tables.TABLES[name].cols
        ddl = ", ".join(f'"{c.name}" TEXT' for c in cols)
        con.execute(f'CREATE TABLE "{name}" ({ddl})')
        if rows:
            ph = ", ".join("?" for _ in cols)
            con.executemany(
                f'INSERT INTO "{name}" VALUES ({ph})',
                [[r[c.name] for c in cols] for r in rows],
            )
            n_rows += len(rows)

    # 当前状态 = 最新一条日志，否则取 edges.status
    con.execute("""
        CREATE VIEW edge_current AS
        SELECT e.id, e.src, e.dst, e.type, e.item,
               CAST(e.subst_level AS INTEGER) AS subst_level,
               e.alt_suppliers, e.evidence, e.strength, e.strength_basis,
               COALESCE(
                   (SELECT l.status FROM status_log l
                    WHERE l.edge_id = e.id ORDER BY l.date DESC, l.rowid DESC LIMIT 1),
                   e.status) AS status,
               e.source_expect, e.last_verified, e.verify_by, e.verifiability, e.note,
               CASE WHEN e.last_verified <> '' THEN 'core' ELSE 'provisional' END AS bucket
        FROM edges e
    """)

    # 能力依赖边：lead_time_months 是时间常数，缺它就只能推方向、推不出时间窗，
    # 因此在视图里显式转成整数，让下游分析能直接比较。
    con.execute("""
        CREATE VIEW capability_edge_current AS
        SELECT e.id, e.src, e.dst, e.relation, e.item,
               CAST(e.subst_level AS INTEGER) AS subst_level,
               e.alt_capabilities, e.evidence,
               CAST(NULLIF(e.lead_time_months, '') AS INTEGER) AS lead_time_months,
               e.verifiability, e.source_expect, e.last_verified, e.verify_by, e.note,
               CASE WHEN e.last_verified <> '' THEN 'core' ELSE 'provisional' END AS bucket
        FROM capability_edges e
    """)
    con.commit()
    con.close()
    # 相对环境数据根而非代码仓根：数据在仓外，relative_to(ROOT) 会直接抛 ValueError。
    return {"tables": len(data), "rows": n_rows, "db": str(config.DB.relative_to(config.BASE))}
