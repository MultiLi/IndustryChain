"""hermetic 本地/GitHub 共用门禁。

`make ci` 调用本脚本；它创建一个仓外一次性数据根（$TMPDIR/ic-gate-*），
设 `IC_ENV=test`、`IC_TEST_SANDBOX=gate`，用合成小样本 seed 后执行全部门禁，
最后无论成败都删除临时根。

为什么必须一次性数据根：
  - 测试里会探测 prod 只读守卫、test 沙盒写入权限，不能动真实 prod 或 feature 沙盒；
  - 每次从固定合成种子开始，结果不依赖昨天留下的脏数据，可复现；
  - GitHub runner 与本地跑的是同一套入口，CI 不另写一份检查逻辑。

用法：
    python3 tools/gate.py all          # 全套（make ci）
    python3 tools/gate.py test         # 只跑单测（make test）
    python3 tools/gate.py idempotent   # 只跑幂等性（make idempotent）
    python3 tools/gate.py backend      # CI 按需：Python/契约/内容闭环
    python3 tools/gate.py web          # CI 按需：前端类型检查 + 发布构建冒烟
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(cmd: list[str], env: dict[str, str], cwd: Path | None = None,
         capture: bool = False) -> subprocess.CompletedProcess:
    if not capture:
        print(f"▶ {' '.join(cmd)}", flush=True)
    return subprocess.run(cmd, cwd=str(cwd or ROOT), env=env, text=True,
                          capture_output=capture, check=False)


def _must(cmd: list[str], env: dict[str, str], cwd: Path | None = None,
          capture: bool = False) -> subprocess.CompletedProcess:
    r = _run(cmd, env, cwd, capture=capture)
    if r.returncode != 0:
        raise SystemExit(f"门禁失败：{shown(cmd)}（exit {r.returncode}）")
    return r


def shown(cmd: list[str]) -> str:
    return " ".join(cmd)


def _ruff_cmd() -> list[str]:
    exe = shutil.which("ruff")
    if exe:
        return [exe]
    return [sys.executable, "-m", "ruff"]


def _read_note(data_dir: Path) -> str:
    rows = json.loads((data_dir / "web-public" / "data" / "nodes.json").read_text(encoding="utf-8"))
    return next(r["note"] for r in rows if r["id"] == "asml")


def _publish_loop(env: dict[str, str], data_dir: Path) -> None:
    """内容侧闭环：写回默认自动发布、产物真的变化；--no-publish 真的不刷新。"""
    py = sys.executable
    before = _read_note(data_dir)
    print(f"▶ publish loop: before asml.note = {before!r}", flush=True)

    r = _must([py, "-m", "ic.desk", "set", "nodes", "asml",
               "note=CI 闭环验证（test 沙盒）", "--seat", "research",
               "--actor", "research-1", "--json"],
              env, capture=True)
    try:
        payload = json.loads(r.stdout)
    except json.JSONDecodeError as e:
        raise SystemExit(
            f"set 返回不是纯 JSON：{e}\nstdout={r.stdout!r}\nstderr={r.stderr!r}"
        ) from None
    if not payload.get("data", {}).get("published"):
        raise SystemExit("✘ 写回未自动发布：内容席位写完看不到产出")
    after = _read_note(data_dir)
    print(f"  after asml.note = {after!r}", flush=True)
    if after == before:
        raise SystemExit("✘ 写回后产物未变化：自动发布是假成功")

    r = _must([py, "-m", "ic.desk", "amend", "nodes", "asml",
               "note=CI no-publish 验证", "--reason", "验证 --no-publish 不刷新产物",
               "--by", "ci", "--seat", "research", "--actor", "research-1",
               "--no-publish", "--json"],
              env, capture=True)
    try:
        payload = json.loads(r.stdout)
    except json.JSONDecodeError as e:
        raise SystemExit(
            f"amend 返回不是纯 JSON：{e}\nstdout={r.stdout!r}\nstderr={r.stderr!r}"
        ) from None
    if not payload.get("ok"):
        raise SystemExit(f"amend --no-publish 失败：{payload}")
    held = _read_note(data_dir)
    if held != after:
        raise SystemExit(f"✘ --no-publish 仍改了产物（{after!r} → {held!r}）")
    print(f"  ✔ 自动发布成立，--no-publish 不刷新：{before!r} → {after!r}", flush=True)


def _python_gate(py: str, env: dict[str, str]) -> None:
    """静态检查 + 架构约束 + 单测 + 数据校验 + 幂等性。"""
    _must([*_ruff_cmd(), "check", "ic/", "tools/", "tests/"], env)
    _must([py, "tools/arch_check.py"], env)
    _must([py, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-q"], env)
    _must([py, "-m", "ic", "check"], env)
    _must([py, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-k", "Idempotency", "-q"], env)


def _web_gate(py: str, env: dict[str, str]) -> None:
    """前端类型检查 + 发布导出 + 构建 + 产物冒烟。"""
    _must(["npm", "run", "--silent", "typecheck"], env, cwd=ROOT / "web")
    _must([py, "-m", "ic.desk", "publish", "--json"], env)
    _must(["npm", "run", "--silent", "build"], env, cwd=ROOT / "web")
    _must([py, "tools/smoke_dist.py"], env)


def _steps(profile: str, env: dict[str, str], data_dir: Path) -> None:
    py = sys.executable
    if profile == "all":
        _must([py, "tools/seed_env.py", "test"], env)
        _python_gate(py, env)
        _web_gate(py, env)
        _publish_loop(env, data_dir)
        print("\n✔ gate 全绿（hermetic test 沙盒，临时数据根将清理）")
        return
    if profile == "backend":
        _must([py, "tools/seed_env.py", "test"], env)
        _python_gate(py, env)
        _must([py, "-m", "ic.desk", "publish", "--json"], env)
        _publish_loop(env, data_dir)
        print("\n✔ backend gate 全绿（hermetic test 沙盒，临时数据根将清理）")
        return
    if profile == "web":
        _must([py, "tools/seed_env.py", "test"], env)
        _web_gate(py, env)
        print("\n✔ web gate 全绿（hermetic test 沙盒，临时数据根将清理）")
        return
    if profile == "test":
        _must([py, "tools/seed_env.py", "test"], env)
        _must([py, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-q"], env)
        return
    if profile == "idempotent":
        _must([py, "tools/seed_env.py", "test"], env)
        _must([py, "-m", "unittest", "discover", "-s", "tests", "-t", ".",
               "-k", "Idempotency", "-q"], env)
        return
    raise SystemExit(f"未知 profile：{profile}")

def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    profile = args[0] if args else "all"
    keep = os.environ.get("IC_GATE_KEEP", "").strip() in ("1", "true", "yes")
    temp = Path(tempfile.mkdtemp(prefix="ic-gate-"))
    data_dir = temp / "test" / "gate"
    env = os.environ.copy()
    for key in ("IC_ALLOW_PROD_WRITE", "IC_SEAT"):
        env.pop(key, None)
    env.update({
        "IC_ENV": "test",
        "IC_DATA_ROOT": str(temp),
        "IC_TEST_SANDBOX": "gate",
        "IC_ALLOW_PROD_WRITE": "0",
    })
    print(f"hermetic gate：profile={profile} 数据根={temp}", flush=True)
    try:
        _steps(profile, env, data_dir)
        return 0
    except SystemExit as e:
        print(f"\n✘ {e}", file=sys.stderr)
        return 1
    finally:
        if keep:
            print(f"保留临时数据根：{temp}")
        else:
            shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
