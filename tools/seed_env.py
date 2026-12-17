"""生成 dev / test 环境的种子数据。

    python3 tools/seed_env.py dev     # 复制 prod 全量（70 节点 / 110 边）
    python3 tools/seed_env.py test    # 固定小样本（8 节点 / 6 边）

种子落在仓外的 `~/WorkBuddy/IndustryChain-data/<env>/`，与 prod 同构但物理隔离。
dev 从 prod 复制时**只读** prod——用 shutil.copy2 而非 move，prod 是判断资产。

## 为什么 test 不直接用 prod 数据

test 要的是**快速且可复现**：跑全量门禁只要几秒，失败时能立刻定位。
prod 的 110 条边全未核验、60 项候选待决策，在上面跑测试既慢又会被
策展进度干扰——今天过、明天挂，测试就失去了回归价值。

## 为什么 test 样本必须自洽

test 环境的价值在于**能在小数据上验证全链路**。所以样本必须：
  - 通过 `graph.validate` 的全部结构与语义校验
  - 覆盖关键分支：compat 边（不参与传导）、影子边、status_log 覆盖状态
  - 故意保留 core=0 与能力依赖为空——这是真实状态，不该在 test 里被掩盖

样本内容是刻意构造的，**不是产业事实**，因此绝不能流回 prod。
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _data_root() -> Path:
    """与 ic/config.py 同一套解析规则。工具脚本不 import config，
    因为 config 会按当前 IC_ENV 建路径，而种子脚本要显式指定目标环境。"""
    override = os.environ.get("IC_DATA_ROOT", "").strip()
    if override:
        return Path(override).expanduser()
    return Path.home() / "WorkBuddy" / "IndustryChain-data"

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
    sys.path.insert(0, str(ROOT))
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


def seed_dev(base: Path) -> None:
    """复制 prod 全量策展库。dev 用于在真实规模上试验，不该被小样本掩盖问题。

    只复制策展数据（data/store.sqlite、docs/、raw/）：派生产物由 dev 自己跑出来，
    复制 prod 的产物会让"dev 的结论"和"prod 的结论"混淆。
    """
    prod = _data_root() / "prod"
    copied = 0
    src_db = prod / "data" / "store.sqlite"
    if src_db.is_file():
        dst = base / "data" / "store.sqlite"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_db, dst)
        copied += 1
    else:
        print(f"  !! prod 策展库不存在：{src_db}，dev 种子为空（先迁移旧 CSV）")

    docs = prod / "docs"
    (base / "docs").mkdir(parents=True, exist_ok=True)
    if docs.is_dir():
        for f in sorted(docs.glob("*.md")):
            shutil.copy2(f, base / "docs" / f.name)
            copied += 1

    raw_prod = prod / "raw"
    (base / "raw").mkdir(parents=True, exist_ok=True)
    if raw_prod.is_dir():
        for f in sorted(raw_prod.rglob("*")):
            if f.is_file():
                dst = base / "raw" / f.relative_to(raw_prod)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, dst)

    if not copied:
        print(f"  !! prod 策展数据不存在：{prod}，dev 种子为空")
    print(f"  dev 种子：从 prod 复制 {copied} 个策展文件（含 SQLite 策展库）")


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("dev", "test"):
        print("用法：python3 tools/seed_env.py {dev|test}")
        return 2
    env = sys.argv[1]
    base = _data_root() / env
    if base.exists():
        shutil.rmtree(base)
    base.mkdir(parents=True)
    print(f"生成 {env} 环境种子 -> {base}")
    (seed_dev if env == "dev" else seed_test)(base)
    print(f"\n下一步：IC_ENV={env} python3 -m ic run-all")
    return 0


if __name__ == "__main__":
    sys.exit(main())
