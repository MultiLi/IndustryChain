"""CI 变更分类：按改动路径决定需要跑哪些检查。

纯函数 classify(paths) 方便单测；CLI 供 GitHub Actions 使用。

分类（按需触发）：
  - backend：ic/ tools/ tests/ domains/ experts/ capabilities.toml pyproject.toml Makefile
             .githooks/ .github/workflows/
  - web：    web/ 以及会影响前端构建/契约的 domains/ Makefile .github/workflows/
  - full：   Makefile .github/workflows/ domains/（以及 pyproject.toml 对安装的影响）
             触发时 backend + web 都跑；workflow_dispatch 也全跑
  - 文档/技能（docs/ README.md AGENTS.md .workbuddy/skills/）只跑 hygiene（禁止数据路径入仓）

CLI：
    python3 tools/ci_changes.py --event pull_request --base <sha> --head <sha> --github-output
    python3 tools/ci_changes.py --event push --before <sha> --sha <sha> --github-output
    python3 tools/ci_changes.py --event workflow_dispatch --github-output
    python3 tools/ci_changes.py --event pull_request --base <sha> --head <sha> --forbidden-check
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ZERO_SHA = "0" * 40

FULL_PREFIXES = (".github/workflows/", "domains/")
FULL_FILES = {"Makefile", "pyproject.toml"}
BACKEND_PREFIXES = ("ic/", "tools/", "tests/", "domains/", "experts/",
                    ".githooks/", ".github/workflows/")
BACKEND_FILES = {"capabilities.toml", "pyproject.toml", "Makefile"}
WEB_PREFIXES = ("web/", "domains/")
WEB_FILES = {"Makefile", "pyproject.toml"}

FORBIDDEN_PREFIXES = (
    "data/", "fin/", "work/", "marts/", "reports/", "derived/", "raw/", "runs/",
    "envs/", "web/public/data/", "web/dist/", "web/node_modules/",
    ".workbuddy/memory/", ".workbuddy/review-",
)
FORBIDDEN_SUFFIXES = (".sqlite", ".sqlite3", ".db")


def _norm(paths: list[str]) -> list[str]:
    out = []
    for raw in paths:
        if not raw or not raw.strip():
            continue
        p = raw.strip().replace("\\", "/")
        while p.startswith("./"):
            p = p[2:]
        out.append(p)
    return out


def classify(paths: list[str] | None) -> dict[str, bool]:
    """paths=None 表示全量（workflow_dispatch）。"""
    if paths is None:
        return {"backend": True, "web": True}
    backend = web = False
    for p in _norm(paths):
        if p in FULL_FILES or p.startswith(FULL_PREFIXES):
            backend = web = True
            continue
        if p.startswith(BACKEND_PREFIXES) or p in BACKEND_FILES:
            backend = True
        if p.startswith(WEB_PREFIXES) or p in WEB_FILES:
            web = True
    return {"backend": backend, "web": web}


def is_forbidden_path(path: str) -> bool:
    p = _norm([path])[0] if _norm([path]) else ""
    return p.startswith(FORBIDDEN_PREFIXES) or p.endswith(FORBIDDEN_SUFFIXES)


def _git(*args: str) -> str:
    r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{r.stderr.strip()}")
    return r.stdout


def changed_files(event: str, base: str = "", head: str = "", before: str = "",
                  sha: str = "") -> list[str] | None:
    """返回变更路径列表；None 表示全量（无法/不按 diff 判断）。"""
    try:
        if event == "workflow_dispatch":
            return None
        if event == "pull_request":
            if not base or not head:
                return None
            out = _git("diff", "--name-only", f"{base}...{head}")
            return [x for x in out.splitlines() if x.strip()]
        if event == "push":
            target = sha or "HEAD"
            if before and before != ZERO_SHA:
                chk = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{before}^{{commit}}"],
                                     capture_output=True, text=True, check=False)
                if chk.returncode == 0:
                    out = _git("diff", "--name-only", before, target)
                    return [x for x in out.splitlines() if x.strip()]
            # 首次 push / 找不到 before：与父提交比较；没有父提交则全量
            parent = subprocess.run(
                ["git", "-C", str(ROOT), "rev-parse", "--verify", "--quiet", f"{target}^"],
                capture_output=True, text=True, check=False,
            )
            if parent.returncode != 0:
                return None
            out = _git("diff", "--name-only", f"{target}^", target)
            return [x for x in out.splitlines() if x.strip()]
    except RuntimeError as e:
        print(f"ci_changes: {e}", file=sys.stderr)
        return None
    return None


def _all_tracked() -> list[str]:
    out = _git("ls-files")
    return [x for x in out.splitlines() if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", default="workflow_dispatch")
    ap.add_argument("--base", default="")
    ap.add_argument("--head", default="")
    ap.add_argument("--before", default="")
    ap.add_argument("--sha", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--github-output", action="store_true")
    ap.add_argument("--forbidden-check", action="store_true")
    a = ap.parse_args(argv)

    paths = None if a.all else changed_files(a.event, a.base, a.head, a.before, a.sha)
    if a.forbidden_check:
        scan = _all_tracked() if paths is None else paths
        bad = [p for p in scan if is_forbidden_path(p)]
        if bad:
            print("✘ 检测到数据/产物路径不应进入代码仓：", file=sys.stderr)
            for p in bad:
                print(f"    {p}", file=sys.stderr)
            return 1
        print(f"✔ hygiene：扫描 {len(scan)} 个路径，无数据/产物路径入仓", file=sys.stderr)
        return 0

    flags = classify(paths)
    if a.github_output:
        print(f"backend={str(flags['backend']).lower()}")
        print(f"web={str(flags['web']).lower()}")
        count = "all" if paths is None else len(paths)
        print(f"summary=changed={count} backend={str(flags['backend']).lower()} "
              f"web={str(flags['web']).lower()}", file=sys.stderr)
    else:
        print(json.dumps({**flags, "files": paths}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
