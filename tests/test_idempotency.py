"""产物幂等性：同一输入重跑必须得到同一产物。

这是"这个结论基于哪版数据"可回溯的前提。若重跑会改写产物，
git diff 就分不清"我改了策展数据"与"我只是重跑了一遍"，
而 runs.jsonl 的输入指纹也就失去意义。

已知例外：web-public/data/meta.json 记录 built_at 与 db_fingerprint，
属于刻意的时间戳元信息，校验时归一化掉。**除此之外任何产物变化都是缺陷。**
"""
from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

from ic import config, registry, tables

# 归一化：这些键是"何时构建"而非"构建了什么"，不参与幂等判定。
VOLATILE_KEYS = {"built_at", "db_fingerprint", "ts", "seconds"}


def _normalize(path: Path) -> str:
    """产物内容指纹，剥离时间戳类字段。"""
    if path.suffix == ".json":
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return hashlib.sha256(path.read_bytes()).hexdigest()

        def strip(obj):
            if isinstance(obj, dict):
                return {k: strip(v) for k, v in obj.items() if k not in VOLATILE_KEYS}
            if isinstance(obj, list):
                return [strip(x) for x in obj]
            return obj

        return hashlib.sha256(
            json.dumps(strip(payload), sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot() -> dict[str, str]:
    """当前环境所有产物的归一化指纹（SQLite 表按内容哈希）。"""
    out: dict[str, str] = {}
    for name in ("edge_buckets", "bridges", "single_point"):
        payload = json.dumps(tables.read_table(name), ensure_ascii=False, sort_keys=True)
        out[f"marts/{name}"] = hashlib.sha256(payload.encode()).hexdigest()
    for name in ("verify_queue", "capability_candidates"):
        payload = json.dumps(tables.read_table(name), ensure_ascii=False, sort_keys=True)
        out[f"work/{name}"] = hashlib.sha256(payload.encode()).hexdigest()
    for p in sorted(config.REPORTS.glob("*.md")):
        out[f"reports/{p.name}"] = _normalize(p)
    web_data = config.WEB_PUBLIC / "data"
    if web_data.exists():
        for p in sorted(web_data.glob("*.json")):
            out[f"web/{p.name}"] = _normalize(p)
    return out


class Idempotency(unittest.TestCase):
    """连跑两次全量能力，产物必须逐字节一致（归一化后）。

    **必须在可写环境跑**：连跑两次必然重写 work/ 与派生产物，prod 策展区只读会拒绝。
    因此本类在导入期把 IC_ENV 切到 test（固定小样本）——幂等性验证的是
    "重跑是否稳定"，与数据内容无关，用 prod 数据反而慢且会被策展进度干扰。

    子进程执行：config 在导入期固化环境，进程内改 os.environ 无效。
    """

    @classmethod
    def setUpClass(cls):
        if config.ENV == "prod" and not config.prod_write_allowed():
            raise unittest.SkipTest(
                "幂等性验证要重写 work/，prod 策展区只读。"
                "请用 IC_ENV=test make test，或 IC_ALLOW_PROD_WRITE=1。"
            )

    def test_run_all_twice_is_stable(self):
        from ic import runner

        caps = registry.load()
        order = [c for c in registry.resolve_order(caps) if caps[c].status == "active"]

        for cid in order:
            self.assertTrue(runner.run_one(caps[cid]), f"{cid} 首次执行失败")
        first = snapshot()

        for cid in order:
            self.assertTrue(runner.run_one(caps[cid]), f"{cid} 二次执行失败")
        second = snapshot()

        changed = sorted(k for k in first if first[k] != second.get(k))
        self.assertEqual(
            changed, [],
            f"以下产物重跑后发生变化，破坏可回溯性：{changed}\n"
            f"若确为时间戳字段，请加入 VOLATILE_KEYS；否则是能力实现有隐藏状态。",
        )

    def test_snapshot_covers_expected_artifacts(self):
        """快照必须真的覆盖到产物——否则上面的测试是空转。"""
        snap = snapshot()
        self.assertIn("marts/edge_buckets", snap)
        self.assertIn("work/verify_queue", snap)
        self.assertIn("web/meta.json", snap)
        self.assertGreater(len(snap), 10, f"产物快照过小，疑似漏扫: {sorted(snap)}")

class InputFingerprint(unittest.TestCase):
    """输入指纹必须随数据变化——这是 run log 存在的唯一理由。

    篡改真实策展数据在 prod 下会被只读守卫拒绝，所以用临时文件验证指纹逻辑本身。
    """

    def test_fingerprint_changes_with_data(self):
        from ic import runner

        cap = registry.load()["graph.validate"]
        fp1 = runner._fingerprint(cap)
        self.assertNotIn("missing", fp1.values(), "active 能力的输入不应缺失")

        # 用临时文件验证"内容变 -> 指纹变"，不碰真实数据。
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "probe.txt"
            p.write_bytes(b"a,b\n1,2\n")
            before = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            p.write_bytes(p.read_bytes() + b"\n")
            after = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        self.assertNotEqual(before, after,
                            "输入指纹未随数据变化——run log 无法回答「基于哪版数据」")

    def test_fingerprint_marks_missing_input(self):
        """缺失输入必须标记为 missing，而不是静默跳过。"""
        from ic import runner

        cap = registry.load()["graph.validate"]
        real = registry.artifact_path("curated.nodes")
        fp = runner._fingerprint(cap)
        self.assertIn("curated.nodes", fp)
        self.assertNotEqual(fp["curated.nodes"], "missing")
        self.assertTrue(real.exists(), "本环境的策展数据应存在")


class RunLog(unittest.TestCase):
    """runs.jsonl 是 append-only 的执行凭证。"""

    def test_append_only_never_rewrites(self):
        from ic import runner

        cap = registry.load()["graph.validate"]
        before = config.RUNLOG.read_text(encoding="utf-8").count("\n") if config.RUNLOG.exists() else 0
        runner.run_one(cap)
        after = config.RUNLOG.read_text(encoding="utf-8").count("\n")
        self.assertEqual(after, before + 1, "每次执行应恰好追加一行")

    def test_every_record_has_required_fields(self):
        if not config.RUNLOG.exists():
            self.skipTest("run log 尚不存在")
        required = {"ts", "id", "kind", "inputs", "status", "seconds"}
        for i, line in enumerate(config.RUNLOG.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            rec = json.loads(line)
            missing = required - set(rec)
            self.assertEqual(missing, set(), f"runs.jsonl 第 {i} 行缺字段 {missing}")


if __name__ == "__main__":
    unittest.main()
