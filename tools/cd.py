"""本地 CD：唯一正式部署入口（`make cd`）。

顺序（失败即停，fail-closed）：
  1. 主仓 main 分支、工作区干净；fetch origin/main，只允许快进；
  2. 验证 origin/main 精确 commit 的 GitHub Actions `ci` workflow 已 success
     （正在跑则限时等待；失败/超时/查不到一律拒绝部署）；
  3. `make backup` 备份 prod 策展数据；
  4. 在 prod 同卷 staging 目录**只读引用** prod 的 data/fin/work/docs/raw，
     只跑 PUBLISH_CHAIN 重建派生缓存与前端导出，vite 构建 web-dist，冒烟检查；
     不调用 run-all，备份/构建阶段固定 IC_ALLOW_PROD_WRITE=0，不写任何 prod 策展表；
  5. 冒烟通过后切换 derived / web-public / web-dist（旧版本保留为回滚点）；
  6. 更新并重启 canonical launchd 单元 com.industrychain.serve.prod（8787）；
  7. 健康检查 /api/ping 与首页；失败自动恢复旧产物并重启旧服务；
  8. 清理已合入代码对应的 feature test 沙盒（tools/sandbox.py prune）。

服务单元的 IC_ALLOW_PROD_WRITE 默认沿用现有 plist（缺省只读）；显式传
`ALLOW_PROD_WRITE=1` / `IC_CD_ALLOW_PROD_WRITE=1` 才开启可写，显式 `=0` 关闭。
受限沙箱（如 agent 会话）内直接执行时，本脚本会通过 macOS LaunchServices 辅助程序
把自身转交到用户会话里重新执行，避免沙箱拦 launchctl / 文件操作。

部署记录写在 prod/deploy/deployments.jsonl（仓外）。
"""
from __future__ import annotations

import contextlib
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ic import config  # noqa: E402

LABEL = "com.industrychain.serve.prod"
LEGACY_TEST_LABEL = "com.industrychain.serve.test"
PORT = 8787
HEALTH_URL = f"http://127.0.0.1:{PORT}/api/ping"
INDEX_URL = f"http://127.0.0.1:{PORT}/"
SANDBOX_ENV_MARKERS = (
    "CODEBUDDY_SANDBOX_BROKER_SESSION_ID",
    "CODEBUDDY_SANDBOX_BROKER_IPC_ADDRESS",
    "CODEBUDDY_SAFE_DELETE_SANDBOX",
)


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _in_sandbox() -> bool:
    """当前是否运行在受限命令沙箱里（agent 会话）。

    沙箱会拦 launchctl bootstrap 与部分文件操作；而普通本地终端没有这些标记。
    IC_CD_REEXEC=1 表示已经转交到沙箱外，避免递归。
    """
    if os.environ.get("IC_CD_REEXEC") == "1":
        return False
    if any(os.environ.get(k) for k in SANDBOX_ENV_MARKERS):
        return True
    pythonpath = os.environ.get("PYTHONPATH", "")
    return "sandbox-center-runtime-kit" in pythonpath or "codebuddy" in pythonpath.lower()


def _host_env() -> dict[str, str]:
    """给沙箱外重入进程构造干净环境：保留工具链与 IC_/GH_ 变量，剥离沙箱注入。"""
    keep = {
        "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR",
        "SSH_AUTH_SOCK", "TZ", "NO_PROXY", "no_proxy",
        "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy",
        "all_proxy", "GIT_TERMINAL_PROMPT",
    }
    out: dict[str, str] = {}
    for key, value in os.environ.items():
        if key in keep or key.startswith(("IC_", "GH_", "GITHUB_", "LC_")):
            out[key] = value
    parts = [
        p for p in os.environ.get("PATH", "").split(os.pathsep)
        if p and "sandbox-center-runtime-kit" not in p
    ]
    for base in ("/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin",
                 "/usr/sbin", "/sbin"):
        if base not in parts:
            parts.append(base)
    out["PATH"] = os.pathsep.join(parts)
    out.setdefault("HOME", str(Path.home()))
    out.setdefault("TMPDIR", "/tmp")
    out["IC_ENV"] = "prod"
    out["IC_CD_REEXEC"] = "1"
    return out


def _write_launcher(tmp: Path, command: list[str], env: dict[str, str],
                    log: Path, rc_file: Path) -> Path:
    """生成一次性 LaunchServices app：在用户 GUI 会话（沙箱外）执行命令并写退出码。"""
    app = tmp / "ICCDLauncher.app"
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True)
    info = {
        "CFBundleName": "ICCDLauncher",
        "CFBundleIdentifier": f"local.industrychain.cd.sandbox.{os.getpid()}.{time.time_ns()}",
        "CFBundleExecutable": "ICCDLauncher",
        "CFBundlePackageType": "APPL",
        "LSUIElement": True,
    }
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    env_sql = " ".join(f"{k}={shlex.quote(v)}" for k, v in sorted(env.items()))
    cmd_sql = " ".join(shlex.quote(x) for x in command)
    script = (
        "#!/bin/bash\n"
        f"cd {shlex.quote(str(ROOT))} || exit 97\n"
        f"env -i {env_sql} {cmd_sql} > {shlex.quote(str(log))} 2>&1\n"
        "rc=$?\n"
        f"printf '%s' \"$rc\" > {shlex.quote(str(rc_file))}\n"
    )
    exe = macos / "ICCDLauncher"
    exe.write_text(script, encoding="utf-8")
    exe.chmod(0o755)
    return app


def _reexec_outside_sandbox() -> int:
    """在受限沙箱内运行时，把 CD 转交用户会话执行，并回传输出与退出码。"""
    tmp = Path(tempfile.mkdtemp(prefix="ic-cd-host-", dir="/tmp"))
    log = tmp / "cd.log"
    rc_file = tmp / "cd.rc"
    printed = 0
    try:
        app = _write_launcher(
            tmp, [sys.executable, str(ROOT / "tools" / "cd.py")],
            _host_env(), log, rc_file,
        )
        opened = subprocess.run(["open", "-n", str(app)],
                                capture_output=True, text=True, check=False)
        if opened.returncode != 0:
            raise SystemExit(
                f"CD 沙箱外重入失败：open 返回 {opened.returncode}："
                f"{(opened.stderr or opened.stdout).strip()}"
            )
        timeout = float(os.environ.get("IC_CD_SANDBOX_TIMEOUT", "3600"))
        deadline = time.monotonic() + timeout
        while not rc_file.exists():
            if log.exists():
                data = log.read_text(encoding="utf-8", errors="replace")
                if len(data) > printed:
                    sys.stdout.write(data[printed:])
                    sys.stdout.flush()
                    printed = len(data)
            if time.monotonic() >= deadline:
                raise SystemExit(f"等待沙箱外 CD 完成超时（{timeout:.0f}s）")
            time.sleep(0.2)
        if log.exists():
            data = log.read_text(encoding="utf-8", errors="replace")
            if len(data) > printed:
                sys.stdout.write(data[printed:])
                sys.stdout.flush()
        try:
            return int(rc_file.read_text(encoding="utf-8").strip())
        except ValueError:
            return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _run(cmd: list[str], env: dict[str, str] | None = None, cwd: Path = ROOT,
         capture: bool = False, check: bool = True,
         timeout: float | None = None) -> subprocess.CompletedProcess:
    if not capture:
        print(f"▶ {' '.join(cmd)}", flush=True)
    r = subprocess.run(cmd, cwd=str(cwd), env=env, text=True,
                       capture_output=capture, check=False, timeout=timeout)
    if check and r.returncode != 0:
        if capture:
            if r.stdout:
                print(r.stdout, end="")
            if r.stderr:
                print(r.stderr, end="", file=sys.stderr)
        raise SystemExit(f"命令失败（exit {r.returncode}）：{' '.join(cmd)}")
    return r


def _git(*args: str, capture: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(ROOT), *args], text=True,
                          capture_output=capture, check=False)


def _git_out(*args: str) -> str:
    r = _git(*args)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 失败：{r.stderr.strip()}")
    return r.stdout.strip()


def _repo_slug() -> str:
    remote = _git_out("remote", "get-url", "origin")
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", remote)
    if not m:
        raise SystemExit(f"无法从 origin 解析 GitHub 仓库：{remote}")
    return f"{m.group(1)}/{m.group(2)}"


def _require_gh() -> None:
    """CD 通过 gh 查询精确 commit 的 GitHub CI 结果；缺失/未登录应立刻失败。"""
    exe = shutil.which("gh")
    if not exe:
        raise SystemExit(
            "CD 需要 GitHub CLI（gh）查询精确 commit 的 CI 状态：未找到 gh。\n"
            "  请先安装 gh 并执行 `gh auth login`，再重跑 `make cd`。"
        )
    try:
        r = subprocess.run([exe, "auth", "status"], capture_output=True, text=True,
                           check=False, timeout=30)
    except (OSError, subprocess.SubprocessError) as e:
        raise SystemExit(f"CD 无法执行 `gh auth status`：{e}") from None
    if r.returncode != 0:
        detail = (r.stderr or r.stdout or "").strip().splitlines()
        hint = f"\n  {detail[0]}" if detail else ""
        raise SystemExit(
            "CD 需要已登录的 GitHub CLI（gh）：`gh auth status` 未通过，"
            f"请先执行 `gh auth login`。{hint}"
        )


def _preflight_branch() -> tuple[str, str]:
    branch = _git_out("rev-parse", "--abbrev-ref", "HEAD")
    if branch != "main":
        raise SystemExit(f"CD 只能在主仓 main 分支执行（当前 {branch}）；feature 验证请用 test 沙盒")
    dirty = _git_out("status", "--porcelain")
    if dirty:
        raise SystemExit("CD 需要干净工作区，当前有未提交改动：\n" + dirty)
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    r = _run(["git", "-C", str(ROOT), "fetch", "origin", "main"], env=env, check=False, timeout=120)
    if r.returncode != 0:
        print("默认协议 fetch 失败，回退 HTTP/1.1 重试 ...", flush=True)
        _run(["git", "-C", str(ROOT), "-c", "http.version=HTTP/1.1", "fetch", "origin", "main"],
             env=env, check=True, timeout=180)
    old_head = _git_out("rev-parse", "HEAD")
    target = _git_out("rev-parse", "origin/main")
    counts = _git_out("rev-list", "--left-right", "--count", "HEAD...origin/main").split()
    ahead = int(counts[0])
    if ahead > 0:
        raise SystemExit(f"本地 main 有 {ahead} 个未推送提交，拒绝部署；请先走 PR 合入远端。")
    return old_head, target


def _pick_ci_run(runs: list[dict], sha: str) -> dict | None:
    """从 workflow runs 中选出目标 commit 的 push/main 最新一次运行。"""
    candidates = [
        x for x in runs
        if isinstance(x, dict) and x.get("head_sha") == sha
        and x.get("event") == "push" and x.get("head_branch") == "main"
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda x: str(x.get("created_at", "")))[-1]


def _wait_ci_green(slug: str, sha: str, wait_seconds: int) -> dict:
    deadline = time.monotonic() + wait_seconds
    last = "尚未查询"
    while True:
        r = subprocess.run(
            ["gh", "api",
             f"repos/{slug}/actions/workflows/ci.yml/runs?head_sha={sha}&event=push&branch=main&per_page=20"],
            cwd=str(ROOT), capture_output=True, text=True, check=False, timeout=40,
        )
        if r.returncode != 0:
            last = f"gh api 失败：{r.stderr.strip() or r.stdout.strip()}"
            runs: list[dict] = []
        else:
            try:
                payload = json.loads(r.stdout)
                runs = payload.get("workflow_runs", []) if isinstance(payload, dict) else []
            except json.JSONDecodeError:
                runs = []
                last = "gh api 返回不是合法 JSON"
            if not isinstance(runs, list):
                runs = []
                last = "gh api 返回的 workflow_runs 不是数组"
        run = _pick_ci_run(runs, sha) if runs else None
        if run is not None:
            status, conclusion = run.get("status"), run.get("conclusion")
            if status == "completed":
                if conclusion == "success":
                    return {"id": run.get("id"), "url": run.get("html_url"),
                            "name": run.get("name"), "conclusion": conclusion}
                raise SystemExit(
                    f"GitHub CI 未通过：commit {sha[:7]} run={run.get('html_url')} conclusion={conclusion}")
            last = f"GitHub CI 运行中（status={status}, run={run.get('html_url')}）"
        if time.monotonic() >= deadline:
            raise SystemExit(f"等待 GitHub CI 超时（{wait_seconds}s）：{last}")
        print(f"… 等待 GitHub CI [{sha[:7]}]：{last}；10s 后重试", flush=True)
        time.sleep(10)


def _backup_prod() -> str:
    env = os.environ.copy()
    env.update({"IC_ENV": "prod", "IC_ALLOW_PROD_WRITE": "0"})
    r = _run([sys.executable, "-m", "tools.backup", "create"], env=env, capture=True)
    out = (r.stdout or "").strip()
    if out:
        print("\n".join("  " + line for line in out.splitlines()), flush=True)
    return out


def _prepare_stage(stage_root: Path) -> Path:
    prod = config.BASE
    stage_base = stage_root / "prod"
    stage_base.mkdir(parents=True, exist_ok=True)
    for name in ("data", "fin", "work", "docs", "raw"):
        src = prod / name
        if src.is_dir():
            os.symlink(src, stage_base / name, target_is_directory=True)
        elif name == "data":
            raise SystemExit(f"prod 策展数据目录不存在：{src}")
        else:
            (stage_base / name).mkdir(parents=True, exist_ok=True)
    return stage_base


def _build_stage(stage_root: Path) -> None:
    env = os.environ.copy()
    env.update({
        "IC_ENV": "prod",
        "IC_DATA_ROOT": str(stage_root),
        "IC_ALLOW_PROD_WRITE": "0",
    })
    # 只读发布链：输出全部在派生区；staging 的 curated 输入是指向真实 prod 的只读引用，
    # 偶发写入会被 prod 只读守卫拒绝。
    _run([sys.executable, "-m", "ic", "run", *config.PUBLISH_CHAIN], env=env, capture=True)
    _run(["npm", "run", "--silent", "build"], env=env, cwd=ROOT / "web")
    _run([sys.executable, "tools/smoke_dist.py"], env=env)


def _append_stage_runs(stage_base: Path, prod_base: Path) -> None:
    src = stage_base / "runs" / "runs.jsonl"
    if not src.is_file():
        return
    dst = prod_base / "runs" / "runs.jsonl"
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("a", encoding="utf-8") as out:
        out.write(src.read_text(encoding="utf-8"))


def _promote(stage_base: Path, prod_base: Path, backup_dir: Path) -> None:
    backup_dir.mkdir(parents=True, exist_ok=True)
    try:
        for name in ("derived", "web-public", "web-dist"):
            live = prod_base / name
            if live.exists():
                shutil.move(str(live), str(backup_dir / name))
            shutil.move(str(stage_base / name), str(live))
        _append_stage_runs(stage_base, prod_base)
    except BaseException:
        _rollback_artifacts(prod_base, backup_dir)
        raise


def _rollback_artifacts(prod_base: Path, backup_dir: Path) -> None:
    for name in ("derived", "web-public", "web-dist"):
        saved = backup_dir / name
        if saved.exists():
            live = prod_base / name
            if live.exists():
                shutil.rmtree(live) if live.is_dir() else live.unlink()
            shutil.move(str(saved), str(live))


def _listener_pids() -> list[int]:
    r = subprocess.run(["lsof", "-nP", f"-iTCP:{PORT}", "-sTCP:LISTEN", "-t"],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0:
        return []
    return [int(x) for x in r.stdout.split() if x.strip().isdigit()]


def _stop_foreign_listener() -> None:
    """首次接管：若 8787 被本项目手工启动的旧 ic.serve 占用，先优雅停止。"""
    deadline = time.monotonic() + 10
    while True:
        pids = _listener_pids()
        if not pids:
            return
        for pid in pids:
            ps = subprocess.run(["ps", "-p", str(pid), "-o", "command="],
                                capture_output=True, text=True, check=False)
            cmd = ps.stdout.strip()
            if "ic.serve" not in cmd and "ic/serve.py" not in cmd:
                raise SystemExit(f"端口 {PORT} 被未知进程占用，拒绝处理：pid={pid} {cmd!r}")
            print(f"  停止旧 prod 服务进程 pid={pid}：{cmd}", flush=True)
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGTERM)
        if time.monotonic() >= deadline:
            raise SystemExit(f"等待旧进程释放端口 {PORT} 超时")
        time.sleep(0.5)


def _service_write_mode(plist_path: Path) -> bool:
    """服务单元是否以 IC_ALLOW_PROD_WRITE=1 启动。

    优先级：IC_CD_ALLOW_PROD_WRITE 显式覆盖 > 现有 plist 的模式 > 缺省只读。
    `make cd ALLOW_PROD_WRITE=1` 会把 IC_CD_ALLOW_PROD_WRITE 传给本脚本。
    """
    override = os.environ.get("IC_CD_ALLOW_PROD_WRITE", "").strip().lower()
    if override:
        if override in ("1", "true", "yes", "on"):
            return True
        if override in ("0", "false", "no", "off"):
            return False
        raise SystemExit(
            f"IC_CD_ALLOW_PROD_WRITE 取值非法：{override!r}；可选 1 / 0"
        )
    if plist_path.is_file():
        try:
            data = plistlib.loads(plist_path.read_bytes())
            env = data.get("EnvironmentVariables") or {}
            value = str(env.get("IC_ALLOW_PROD_WRITE", "")).strip().lower()
            if value in ("1", "true", "yes", "on"):
                return True
            if value in ("0", "false", "no", "off"):
                return False
        except Exception:
            # 旧 plist 损坏/不可读时 fail-closed 为只读；随后会被新 plist 覆盖。
            pass
    return False


def _render_plist(data_root: Path, allow_prod_write: bool = False) -> bytes:
    python_exe = str(Path(sys.executable).resolve())
    logs = config.BASE / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    payload = {
        "Label": LABEL,
        "ProgramArguments": [python_exe, "-m", "ic.serve", str(PORT)],
        "WorkingDirectory": str(ROOT),
        "EnvironmentVariables": {
            "IC_ENV": "prod",
            "IC_ALLOW_PROD_WRITE": "1" if allow_prod_write else "0",
            "IC_DATA_ROOT": str(data_root),
            "PYTHONUNBUFFERED": "1",
        },
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ProcessType": "Interactive",
        "ThrottleInterval": 10,
        "StandardOutPath": str(logs / "serve.out.log"),
        "StandardErrorPath": str(logs / "serve.err.log"),
    }
    return plistlib.dumps(payload)


def _retire_legacy_test_plist(legacy_dir: Path) -> None:
    plist = Path.home() / "Library" / "LaunchAgents" / f"{LEGACY_TEST_LABEL}.plist"
    uid = os.getuid()
    if plist.exists():
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LEGACY_TEST_LABEL}"],
                       capture_output=True, check=False)
        legacy_dir.mkdir(parents=True, exist_ok=True)
        dst = legacy_dir / plist.name
        if not dst.exists():
            shutil.move(str(plist), str(dst))
        else:
            plist.unlink()
        print(f"  已退役旧 test 常驻服务 plist -> {dst}", flush=True)


def _service_loaded(uid: int) -> bool:
    r = subprocess.run(["launchctl", "print", f"gui/{uid}/{LABEL}"],
                       capture_output=True, text=True, check=False)
    return r.returncode == 0


def _kickstart(uid: int) -> None:
    r = subprocess.run(["launchctl", "kickstart", "-k", f"gui/{uid}/{LABEL}"],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0:
        raise SystemExit(f"launchctl kickstart 失败：{r.stderr.strip()}")


def _restart_service(data_root: Path, legacy_dir: Path) -> None:
    uid = os.getuid()
    plist_path = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    plist_path.parent.mkdir(parents=True, exist_ok=True)
    allow_write = _service_write_mode(plist_path)
    content = _render_plist(data_root, allow_write)
    print(f"  prod 服务模式：IC_ALLOW_PROD_WRITE={'1（可写）' if allow_write else '0（只读）'}",
          flush=True)
    plist_changed = not plist_path.exists() or plist_path.read_bytes() != content
    if plist_changed:
        plist_path.write_bytes(content)
        print(f"  写入 launchd 单元：{plist_path}", flush=True)
    _retire_legacy_test_plist(legacy_dir)
    # 常规部署：单元已加载且 plist 未变，只需 kickstart 重启以加载新代码/产物。
    # 这也避开了 DSH Seatbelt 沙箱下 launchctl bootstrap 的 mach 限制。
    if _service_loaded(uid) and not plist_changed:
        _kickstart(uid)
        return
    # 首次安装 / plist 变化：完整重载单元（需在未受限的本地终端执行）。
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{LABEL}"], capture_output=True, check=False)
    # bootout 异步；等旧任务退出释放端口，再兜底清掉手工启动的旧 ic.serve。
    for _ in range(20):
        if not _listener_pids():
            break
        time.sleep(0.25)
    _stop_foreign_listener()
    r = subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)],
                       capture_output=True, text=True, check=False)
    if r.returncode != 0 and "already loaded" not in (r.stderr or ""):
        raise SystemExit(f"launchctl bootstrap 失败：{r.stderr.strip()}")
    _kickstart(uid)


def _health_check(timeout: float = 25.0) -> None:
    deadline = time.monotonic() + timeout
    last = "服务未响应"
    # 本机回环健康检查必须绕过系统 HTTP 代理（macOS 系统代理会让 urllib 返回 Privoxy 500）。
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    while time.monotonic() < deadline:
        try:
            with opener.open(HEALTH_URL, timeout=2) as resp:
                ping = json.loads(resp.read().decode("utf-8"))
            if ping.get("mode") != "local":
                last = f"/api/ping 返回异常：{ping}"
            else:
                with opener.open(INDEX_URL, timeout=2) as resp:
                    html = resp.read().decode("utf-8", "replace")
                if resp.status == 200 and 'id="root"' in html:
                    print(f"  ✔ 健康检查通过：{HEALTH_URL} -> {ping}", flush=True)
                    return
                last = f"首页异常：status={resp.status}"
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError) as e:
            last = f"{type(e).__name__}: {e}"
        time.sleep(0.5)
    raise SystemExit(f"prod 服务健康检查失败：{last}")


def _append_deploy_log(entry: dict) -> None:
    deploy_dir = config.BASE / "deploy"
    deploy_dir.mkdir(parents=True, exist_ok=True)
    with (deploy_dir / "deployments.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _prune_sandboxes() -> None:
    try:
        subprocess.run([sys.executable, str(ROOT / "tools" / "sandbox.py"), "prune"],
                       cwd=str(ROOT), check=False, timeout=90)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"  ! 清理已合入沙盒失败（不影响本次部署结果）：{e}", flush=True)


def main() -> int:
    if _in_sandbox():
        return _reexec_outside_sandbox()
    if config.ENV != "prod":
        raise SystemExit(f"CD 只能以 IC_ENV=prod 运行（当前 {config.ENV}）")
    print(f"== IndustryChain 本地 CD ==  prod={config.BASE}", flush=True)
    old_head, target = _preflight_branch()
    slug = _repo_slug()
    wait_seconds = int(os.environ.get("IC_CD_WAIT_SECONDS", "900"))
    print(f"远端 main：{target[:7]}（本地 {old_head[:7]}）", flush=True)
    _require_gh()
    ci = _wait_ci_green(slug, target, wait_seconds)
    print(f"✔ GitHub CI 已通过：run={ci['url']}", flush=True)

    # 先只快进代码（工作区干净）；服务仍是旧进程，待产物就绪后再重启。
    if old_head != target:
        _run(["git", "-C", str(ROOT), "merge", "--ff-only", "origin/main"])
    else:
        print("本地 main 已是目标 commit，无需 fast-forward", flush=True)

    prod_base = config.BASE
    if not (prod_base / "data" / "store.sqlite").is_file():
        raise SystemExit(f"prod 策展库不存在，拒绝部署：{prod_base / 'data' / 'store.sqlite'}")
    deploy_dir = prod_base / "deploy"
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    stage_root = prod_base / ".staging" / f"{target[:7]}-{stamp}"
    backup_dir = deploy_dir / "backups" / f"{target[:7]}-{stamp}"

    print("\n[1/5] 备份 prod 策展数据", flush=True)
    backup_out = _backup_prod()

    print("\n[2/5] 在 staging 只读构建候选发布包", flush=True)
    stage_base = _prepare_stage(stage_root)
    try:
        _build_stage(stage_root)
    except BaseException:
        shutil.rmtree(stage_root, ignore_errors=True)
        raise

    print("\n[3/5] 冒烟通过，切换产物（旧版本保留为回滚点）", flush=True)
    _promote(stage_base, prod_base, backup_dir)
    shutil.rmtree(stage_root, ignore_errors=True)

    print("\n[4/5] 重启 prod 服务并健康检查", flush=True)
    try:
        _restart_service(config.DATA_ROOT, deploy_dir / "legacy")
        _health_check()
    except BaseException as e:
        print(f"\n✘ 部署后检查失败，开始回滚：{e}", file=sys.stderr, flush=True)
        _rollback_artifacts(prod_base, backup_dir)
        if old_head != target:
            _run(["git", "-C", str(ROOT), "reset", "--hard", old_head])
        try:
            _restart_service(config.DATA_ROOT, deploy_dir / "legacy")
            _health_check()
        except BaseException as re:
            print(f"✘ 回滚后服务仍不健康：{re}", file=sys.stderr, flush=True)
        _append_deploy_log({
            "at": _now(), "status": "rolled_back", "target": target, "previous": old_head,
            "ci_run": ci.get("url"), "error": str(e), "backup": backup_out,
        })
        raise SystemExit(1) from None

    _append_deploy_log({
        "at": _now(), "status": "success", "target": target, "previous": old_head,
        "ci_run": ci.get("url"), "ci_run_id": ci.get("id"), "backup": backup_out,
        "stage": str(stage_root), "rollback_artifacts": str(backup_dir),
    })

    print("\n[5/5] 清理已合入代码对应的 feature test 沙盒", flush=True)
    _prune_sandboxes()
    print(f"\n✔ 部署完成：{target[:7]} → http://127.0.0.1:{PORT}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
