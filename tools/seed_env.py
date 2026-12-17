"""生成 test 沙盒的合成种子数据。

    python3 tools/seed_env.py test

种子落在 `<IC_DATA_ROOT>/test/<sandbox-id>/`（默认 `~/WorkBuddy/IndustryChain-data/`），
sandbox id 由 `IC_TEST_SANDBOX` 指定，未指定时跟随当前 git 分支推导；
每个 feature 有独立沙盒，彼此不共享，也不读取/复制 prod 数据。

## 为什么 test 不直接用 prod 数据

test 要的是**快速且可复现**：跑全量门禁只要几秒，失败时能立刻定位。
prod 的数据规模大且随策展进度变化，在上面跑测试既慢又会被进度干扰——
今天过、明天挂，测试就失去了回归价值。更重要的是，测试实验绝不能触碰判断资产。

## 为什么 test 样本必须自洽

test 环境的价值在于**能在小数据上验证全链路**。所以样本必须：
  - 通过 `graph.validate` 的全部结构与语义校验
  - 覆盖关键分支：compat 边（不参与传导）、影子边、status_log 覆盖状态
  - 故意保留 core=0 与能力依赖为空——这是真实状态，不该在 test 里被掩盖

样本内容是刻意构造的，**不是产业事实**。
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# ---------- test 固定样本 ----------

TEST_NODES = [
    # id, name, name_zh, layer, segments, region, listed, ticker, role, last_verified, note
    ["asml", "ASML", "阿斯麦", "equipment", "光刻", "荷兰", "Y", "ASML", "光刻机唯一供应商", "", ""],
    ["zeiss", "Carl Zeiss SMT", "蔡司", "equipment", "光学", "德国", "N", "", "EUV 光学系统", "", "私有，无强制披露"],
    ["tsmc", "TSMC", "台积电", "foundry", "代工", "中国台湾", "Y", "2330.TW", "先进制程代工", "", ""],
    ["skhynix", "SK Hynix", "SK海力士", "memory", "存储", "韩国", "Y", "000660.KS", "HBM", "", ""],
    ["nvidia", "NVIDIA", "英伟达", "design", "GPU", "美国", "Y", "NVDA", "加速卡", "", ""],
    ["cowos", "CoWoS 产能", "先进封装产能", "osat", "封装", "中国台湾", "N", "", "封装产能节点", "", "能力型节点"],
    ["deepseek", "DeepSeek", "深度求索", "model", "模型", "中国", "N", "", "大模型", "", ""],
    ["huawei", "Huawei", "华为", "system", "整机", "中国", "N", "", "昇腾整机", "", "未上市"],
]

TEST_EDGES = [
    # id, src, dst, type, item, subst_level, alt_suppliers, evidence, strength, strength_basis,
    # status, source_expect, last_verified, note, verifiability, verify_by
    ["E001", "zeiss", "asml", "supply", "EUV 光学系统", "5", "", "B", "", "",
     "normal", "年报供应商集中度", "", "", "semi", ""],
    ["E002", "asml", "tsmc", "supply", "EUV/High-NA 光刻机", "5", "", "A", "", "",
     "normal", "年报客户集中度", "", "", "disclosed", ""],
    ["E003", "tsmc", "cowos", "tech", "CoWoS 封装", "4", "", "B", "", "",
     "tight", "产能公告", "", "", "disclosed", ""],
    ["E004", "cowos", "nvidia", "supply", "CoWoS 产能", "4", "", "B", "", "",
     "normal", "法说会", "", "", "semi", ""],
    ["E005", "skhynix", "nvidia", "supply", "HBM3E", "3", "", "A", "", "",
     "normal", "年报客户集中度", "", "", "disclosed", ""],
    ["E006", "huawei", "deepseek", "compat", "昇腾适配", "1", "", "B", "", "",
     "normal", "开源代码", "", "适配不等于采购", "semi", ""],
]

TEST_SHADOW = [
    # id, src, dst, type, item, evidence, claim_source, claim_date, status, promoted_to, note
    ["S001", "tsmc", "huawei", "supply", "N+2 代工", "D", "券商研报", "2026-01-15",
     "watch", "", "份额与良率口径分歧大"],
    ["S002", "skhynix", "huawei", "supply", "HBM3E", "D", "The Information", "2026-02-01",
     "refuted", "", "SK海力士公开声明自2020年起从未向华为供货"],
]

TEST_STATUS_LOG = [
    # date, edge_id, status, trigger, source_url, note
    ["2026-11-01", "E003", "tight", "CoWoS 产能紧张", "", "台积电法说会"],
]

TEST_PREDICTIONS = [
    # id, created, tier_basis, basis_refs, trigger, claim, mechanism, horizon_date,
    # falsifier, confidence, status, resolved_at, outcome, postmortem
    ["P001", "2026-12-01", "company", "E003;E004", "CoWoS 产能扩张", "CoWoS 不再是瓶颈",
     "产能翻倍后交期回落", "2027-06-30", "2027Q2 交期仍 >20 周", "medium", "open", "", "", ""],
]

TEST_ASSUMPTIONS = [
    # id, statement, tier, depends_on_refs, breaks_if, watch_signals, status, last_reviewed, note
    ["A001", "CoWoS 仍是 AI 加速卡的关键瓶颈", "company", "E003;E004",
     "玻璃基板或光互联替代 CoWoS", "封装交期、基板产能", "standing", "2026-12-01", ""],
]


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
            con.executemany(
                f'INSERT INTO "{name}" ({cols}) VALUES ({ph})',
                [[str(v) for v in row] for row in rows],
            )
        con.commit()
    finally:
        con.close()


def _empty_db(base: Path, db_rel: str, db_kind: str) -> None:
    _write_db(base, db_rel, db_kind, {})


def seed_test(base: Path) -> None:
    _write_db(base, "data/store.sqlite", "store", {
        "nodes": TEST_NODES,
        "edges": TEST_EDGES,
        "shadow_edges": TEST_SHADOW,
        "status_log": TEST_STATUS_LOG,
        "predictions": TEST_PREDICTIONS,
        "assumptions": TEST_ASSUMPTIONS,
        # 固定样本的待核队列（tier, ref_id, reason, priority, src, dst, item,
        # subst_level, evidence, verifiability, source_expect, verify_by,
        # evidence_excerpt, reviewer, decision, decided_at）
        "verify_queue": [
            ["company", e[0], "unverified", "0", e[1], e[2], e[4], e[5],
             e[7], e[14], e[11], e[15], "", "", "", ""]
            for e in TEST_EDGES
        ],
    })
    _empty_db(base, "marts/marts.sqlite", "marts")
    # 文档库建空目录：docs.export 的输入必须存在；不预置假文档。
    (base / "docs").mkdir(parents=True, exist_ok=True)
    # 原始凭证目录：evidence.export 的输入 raw.vault 必须存在；test 不预置假原件。
    (base / "raw").mkdir(parents=True, exist_ok=True)
    print(f"  test 种子：{len(TEST_NODES)} 节点 / {len(TEST_EDGES)} 边 / {len(TEST_SHADOW)} 影子边")


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] != "test":
        print("用法：python3 tools/seed_env.py test（seed 只支持 test 沙盒；prod 永不 seed）")
        return 2
    from ic import config

    sid = config.resolve_test_sandbox_id()
    base = config.TEST_ROOT / sid
    test_root = config.TEST_ROOT.resolve()
    if not base.resolve().is_relative_to(test_root) or base.resolve() == test_root:
        raise SystemExit(f"拒绝 seed 非 test 沙盒路径：{base}")
    if base.exists():
        import shutil

        shutil.rmtree(base)
    base.mkdir(parents=True)
    print(f"生成 test 沙盒种子 [{sid}] -> {base}")
    seed_test(base)
    print(f"\n下一步：IC_ENV=test IC_TEST_SANDBOX={sid} python3 -m ic run-all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
