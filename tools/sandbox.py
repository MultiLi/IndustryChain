"""feature 级 test 沙盒生命周期与端口注册表。

每个 git 分支/worktree 对应 `<IC_DATA_ROOT>/test/<sandbox-id>/` 一个独立数据根；
沙盒只用 `tools/seed_env.py` 的合成样本，与 prod 完全隔离。

端口从 18788 起按“当前活跃沙盒最小空闲端口”分配：同一时刻活跃沙盒
端口不重复；reset 保留本沙盒端口；remove 删除后释放端口，可供后续新沙盒复用。
注册表在 `<IC_DATA_ROOT>/test/.registry.json`，带文件锁避免并行分配撞号。

子命令：
    show      显示当前 feature 沙盒（id、路径、端口、分支）
    reset     重建当前沙盒并重新种子（保留端口）
    remove    删除当前沙盒与注册记录
    list      列出所有沙盒
    preview   在当前沙盒端口启动本地服务（不存在则自动 seed）
    prune     清理已合入 main 的 feature 沙盒（PR merged 或分支 tip 已合入）

清理时机：`make cd` 成功校验远端新 main 后会调用 `prune`；本地 `.githooks/post-merge`
也会调用，保证代码合入后对应 feature 沙盒被删除。PR 判定依赖已登录的 `gh`；
不可用时只按分支 tip 是否已包含于 `origin/main` 判定，squash 合入需 `make sandbox-rm`
手工清理或恢复 `gh` 登录后重跑。未在注册表中的目录不会被本工具删除。
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ic import config  # noqa: E402

REGISTRY_NAME = ".registry.json"
LOCK_NAME = ".registry.lock"
FIRST_PORT = 18788


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _registry_path() -> Path:
    return config.TEST_ROOT / REGISTRY_NAME


def _lock_path() -> Path:
    return config.TEST_ROOT / LOCK_NAME


def _load() -> dict:
    p = _registry_path()
    if not p.exists():
        return {"sandboxes": {}}
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise SystemExit(f"沙盒注册表损坏：{p}：{e}") from e
    if not isinstance(data.get("sandboxes"), dict):
        raise SystemExit(f"沙盒注册表损坏：{p}：缺少 sandboxes 对象")
    data.pop("next_port", None)  # 兼容旧版单调计数格式：新规则只看当前活跃沙盒占用的端口
    return data


def _allocate_port(reg: dict) -> int:
    """当前活跃沙盒中最小的未占用端口（从 FIRST_PORT 起）。"""
    used = {
        e.get("port") for e in reg["sandboxes"].values()
        if isinstance(e, dict) and isinstance(e.get("port"), int)
    }
    port = FIRST_PORT
    while port in used:
        port += 1
    if port > 65535:
        raise SystemExit("沙盒端口池耗尽（>65535）")
    return port


def _save(data: dict) -> None:
    config.TEST_ROOT.mkdir(parents=True, exist_ok=True)
    p = _registry_path()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                   encoding="utf-8")
    os.replace(tmp, p)


@contextlib.contextmanager
def _locked():
    config.TEST_ROOT.mkdir(parents=True, exist_ok=True)
    with _lock_path().open("a+", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _current_sid() -> str:
    return config.resolve_test_sandbox_id()


def _base_for(sid: str) -> Path:
    config.validate_sandbox_id(sid)
    test_root = config.TEST_ROOT.resolve()
    base = (config.TEST_ROOT / sid)
    # 防路径逃逸：父目录解析后必须正好是 test 根。
    parent = base.parent.resolve()
    if parent != test_root or base.name in ("", ".", ".."):
        raise SystemExit(f"拒绝操作不安全的沙盒路径：{base}")
    return base


def _git(*args: str) -> str:
    r = subprocess.run(["git", "-C", str(config.ROOT), *args],
                       capture_output=True, text=True, check=False)
    return r.stdout.strip() if r.returncode == 0 else ""


def _head_sha() -> str:
    return _git("rev-parse", "HEAD")


def _branch_name() -> str:
    return config.git_branch()


def _entry_info(sid: str) -> dict:
    return {
        "id": sid,
        "branch": _branch_name(),
        "head": _head_sha(),
        "base_sha": _git("merge-base", "HEAD", "origin/main") or _git("rev-parse", "HEAD"),
        "worktree": str(config.ROOT),
        "updated_at": _now(),
    }


def _seed(sid: str) -> None:
    base = _base_for(sid)
    env = os.environ.copy()
    env.update({
        "IC_ENV": "test",
        "IC_TEST_SANDBOX": sid,
        "IC_DATA_ROOT": str(config.DATA_ROOT),
        "IC_ALLOW_PROD_WRITE": "0",
    })
    r = subprocess.run(
        [sys.executable, str(config.ROOT / "tools" / "seed_env.py"), "test"],
        cwd=str(config.ROOT), env=env, check=False,
    )
    if r.returncode != 0:
        raise SystemExit(f"seed test 沙盒失败 [{sid}]：{base}")


def cmd_reset(sid: str | None = None) -> int:
    sid = sid or _current_sid()
    with _locked():
        reg = _load()
        entry = reg["sandboxes"].get(sid, {})
        port = entry.get("port")
        if not isinstance(port, int):
            port = _allocate_port(reg)
        info = _entry_info(sid)
        info.update({"port": port, "created_at": entry.get("created_at", _now()),
                     "updated_at": _now()})
        reg["sandboxes"][sid] = info
        _save(reg)
    _seed(sid)
    base = _base_for(sid)
    print(f"✔ test 沙盒 [{sid}] 就绪：{base}")
    print(f"  端口 {port}；预览：make preview ENV=test")
    return 0


def cmd_show() -> int:
    sid = _current_sid()
    base = _base_for(sid)
    reg = _load()
    entry = reg["sandboxes"].get(sid, {})
    print(f"sandbox : {sid}")
    print(f"branch  : {_branch_name()}")
    print(f"data    : {base}")
    print(f"port    : {entry.get('port', '未分配（运行 make sandbox-reset）')}")
    print(f"seeded  : {'yes' if (base / 'data' / 'store.sqlite').is_file() else 'no'}")
    return 0


def cmd_list() -> int:
    reg = _load()
    sandboxes = reg["sandboxes"]
    if not sandboxes:
        print("(尚无 feature test 沙盒)")
        return 0
    print(f"{'SANDBOX':<32} {'PORT':<6} {'BRANCH':<32} {'SEEDED':<7} PATH")
    for sid in sorted(sandboxes):
        e = sandboxes[sid]
        base = _base_for(sid)
        seeded = "yes" if (base / "data" / "store.sqlite").is_file() else "no"
        print(f"{sid:<32} {e.get('port', '-'):<6} {e.get('branch', '-'):<32} {seeded:<7} {base}")
    return 0


def cmd_remove(sid: str | None = None, quiet: bool = False) -> int:
    sid = sid or _current_sid()
    base = _base_for(sid)
    with _locked():
        reg = _load()
        entry = reg["sandboxes"].pop(sid, None)
        _save(reg)
    if base.exists():
        shutil.rmtree(base)
    if not quiet:
        port = entry.get("port") if entry else None
        hint = f"（释放端口 {port}，可供后续新沙盒复用）" if port else ""
        print(f"✔ 已删除 test 沙盒 [{sid}]：{base}{hint}")
    return 0


def cmd_preview() -> int:
    sid = _current_sid()
    base = _base_for(sid)
    with _locked():
        reg = _load()
        entry = reg["sandboxes"].get(sid)
        need_seed = entry is None or not (base / "data" / "store.sqlite").is_file()
    if need_seed:
        cmd_reset(sid)
    reg = _load()
    port = int(reg["sandboxes"][sid]["port"])
    env = os.environ.copy()
    env.update({
        "IC_ENV": "test",
        "IC_TEST_SANDBOX": sid,
        "IC_DATA_ROOT": str(config.DATA_ROOT),
        "IC_ALLOW_PROD_WRITE": "0",
    })
    if not (base / "web-dist" / "index.html").is_file():
        print(f"test 沙盒 [{sid}] 尚未构建，先跑只读发布链 + 前端构建 ...", flush=True)
        for cmd, cwd in (
            ([sys.executable, "-m", "ic.desk", "publish", "--json"], config.ROOT),
            (["npm", "run", "--silent", "build"], config.ROOT / "web"),
        ):
            r = subprocess.run(cmd, cwd=str(cwd), env=env, check=False)
            if r.returncode != 0:
                raise SystemExit(f"test 沙盒构建失败：{' '.join(cmd)}")
    print(f"test 沙盒预览 [{sid}]：http://127.0.0.1:{port}（数据 {base}）", flush=True)
    return subprocess.call([sys.executable, "-m", "ic.serve", str(port)],
                           cwd=str(config.ROOT), env=env)


def _repo_slug() -> str | None:
    remote = _git("remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", remote)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def _merged_branches_via_gh() -> dict[str, str] | None:
    """GitHub 已合并 PR 的 headRefName -> 最近 mergedAt；gh 不可用返回 None。"""
    slug = _repo_slug()
    if not slug:
        return None
    try:
        r = subprocess.run(
            ["gh", "pr", "list", "--repo", slug, "--state", "merged", "--limit", "200",
             "--json", "headRefName,mergedAt,number,url"],
            cwd=str(config.ROOT), capture_output=True, text=True, timeout=40, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    try:
        rows = json.loads(r.stdout or "[]")
    except json.JSONDecodeError:
        return None
    out: dict[str, str] = {}
    for row in rows:
        branch = str(row.get("headRefName") or "")
        merged = str(row.get("mergedAt") or "")
        if branch and merged and (branch not in out or merged > out[branch]):
            out[branch] = merged
    return out


def _parse_ts(s: str) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def _ancestor(sha: str, ref: str) -> bool:
    if not sha:
        return False
    r = subprocess.run(["git", "-C", str(config.ROOT), "merge-base", "--is-ancestor", sha, ref],
                       capture_output=True, text=True, check=False)
    return r.returncode == 0


def _is_merged(entry: dict, merged_prs: dict[str, str] | None) -> bool:
    branch = str(entry.get("branch") or "")
    if not branch or branch in ("main", "master"):
        return False
    created = _parse_ts(str(entry.get("updated_at") or entry.get("created_at") or ""))
    # 1) GitHub PR merged：覆盖 squash / rebase / 删除分支的场景。
    if merged_prs is not None and branch in merged_prs:
        merged_at = _parse_ts(merged_prs[branch])
        if merged_at is not None and (created is None or merged_at >= created):
            return True
    # 2) 本地/远端分支 tip 已包含在 origin/main（快进/merge commit）。
    main_ref = "origin/main"
    for ref in (f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"):
        tip = _git("rev-parse", "--verify", "--quiet", ref)
        if not tip:
            continue
        base_sha = str(entry.get("base_sha") or "")
        if tip != base_sha and _ancestor(tip, main_ref):
            return True
    return False


def cmd_prune(quiet: bool = False) -> int:
    merged_prs = _merged_branches_via_gh()
    if merged_prs is None and not quiet:
        print(
            "! 无法查询 GitHub merged PR（gh 未安装、未登录或网络失败）："
            "当前只按分支 tip 是否包含于 origin/main 判定；"
            "squash merge 的沙盒请恢复 gh 登录后重跑 `make sandbox-prune`，"
            "或确认合入后用 `make sandbox-rm` 手工清理。",
            file=sys.stderr,
        )
    with _locked():
        reg = _load()
        targets = []
        for sid, entry in list(reg["sandboxes"].items()):
            if _is_merged(entry, merged_prs):
                targets.append((sid, entry))
        for sid, _entry in targets:
            reg["sandboxes"].pop(sid, None)
        if targets:
            _save(reg)
    for sid, entry in targets:
        base = _base_for(sid)
        if base.exists():
            shutil.rmtree(base)
        if not quiet:
            print(f"✔ 已清理合入后的 test 沙盒 [{sid}]（branch={entry.get('branch')} "
                  f"port={entry.get('port')}）：{base}")
    if not quiet and not targets:
        print("没有需要清理的已合入沙盒")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    quiet = False
    if "--quiet" in args:
        quiet = True
        args.remove("--quiet")
    if not args or args[0] in ("-h", "--help"):
        print("用法：python3 tools/sandbox.py {show|reset|remove|list|preview|prune} [--quiet]")
        return 0
    cmd = args[0]
    if cmd == "show":
        return cmd_show()
    if cmd == "reset":
        return cmd_reset()
    if cmd == "remove":
        return cmd_remove(quiet=quiet)
    if cmd == "list":
        return cmd_list()
    if cmd == "preview":
        return cmd_preview()
    if cmd == "prune":
        return cmd_prune(quiet=quiet)
    print(f"未知子命令：{cmd}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
