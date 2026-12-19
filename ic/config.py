"""路径与常量。唯一真源，其他模块不得自行拼路径。

## 数据在代码仓之外

数据与产物全部落在代码仓外的数据根（`IC_DATA_ROOT` 可覆盖，默认值见 `_default_root`），
代码仓只留代码与契约。这样做的理由不是"整洁"，而是**污染不可逆**：
策展数据是判断资产，一次误跑就可能把实验结果写进 prod。
把数据放在仓外，仓里的任何操作（切分支、rebase、worktree 切换、`git clean`）
都不可能碰到它。

**所有读写必须经 `ic/store.py`。** 直接对数据路径调 `open`/`write_text`
会绕过 prod 只读守卫，`tools/arch_check.py` 会拦住这种写法。

## 领域包（Domain Pack）

内核（代码/表结构/推理原语）领域无关。专家类型（技术/行研/宏观）是全局注册表
`experts/<type>/`（profile.toml + playbook.md）；领域包在 `domains/<domain>/`
（`pack.toml` `enums.json` `framework.json` `responsibilities.json` 与合成种子 `seed.json`）
只引用专家类型与 competency，由 `ic/domain.py` / `ic/experts.py` 加载。

`IC_DOMAIN` 选择领域包，默认 `ai-compute`（既有 AI 算力链）。**领域与数据根必须绑定**：
非默认领域必须显式指定 `IC_DATA_ROOT`，否则拒绝启动——防止换包后读写默认数据根里
另一个领域的判断资产。`IC_DOMAIN_DIR` 仅供开发/一致性测试指向仓内固定夹具。

## 两个环境：prod / test

通过环境变量 `IC_ENV` 切换，取值 `prod`（默认）| `test`：

    IC_ENV=prod python3 -m ic check
    IC_ENV=test python3 -m ic run-all

目录布局：

    <IC_DATA_ROOT>/
      prod/                      # 唯一正式环境，长期保留
      test/<sandbox-id>/         # 每个 feature/worktree 一个隔离沙盒

`test` 的沙盒 id 由 `IC_TEST_SANDBOX` 指定；未指定时从当前 git 分支（或
detached worktree 的短 commit）推导为合法 slug。显式值必须通过校验，
禁止 `/`、`..`、旧共享目录名，避免逃出 `test/`。

**分环境的是数据与产物，不分环境的是代码与契约。**

| 类别 | 路径 | 随环境 | 理由 |
|---|---|---|---|
| 策展数据 | `data/store.sqlite` `docs/` | 是 | 判断资产，test 的实验改动不得污染 prod |
| 派生产物 | `derived/` `marts/` `reports/` `runs/` | 是 | 可重建，但混用会让人分不清结论出自哪份数据 |
| 前端产物 | `web-public/` `web-dist/` | 是 | 构建期固化，必须与数据同源 |
| 采集落地 | `raw/` | 是 | 原始凭证，环境间不共享 |
| 代码 | `ic/` `tools/` `tests/` | **否** | 同一份代码跑所有环境，否则测试失去意义 |
| 契约 | `domains/` `capabilities.toml` | **否** | 若分环境，framework 校验就抓不到漂移 |

## prod 只读

prod 的**策展数据**（`data/store.sqlite`、`docs/`；队列与财务表也在 `data/store.sqlite`）
默认只读——开发过程中读多少都行，
写入需要显式 `IC_ALLOW_PROD_WRITE=1`。派生产物（`derived/` `marts/` `reports/`
`runs/` `web-*`）是缓存，允许重建，否则 prod 连 `run-all` 都跑不了。

守卫在 `assert_writable()`，由 `store` 的每个文件写入口与 `store.open_db(..., write=True)` 调用。
**环境是数据边界，不是安全边界**：守卫防的是误操作，不是恶意绕过（`IC_ALLOW_PROD_WRITE=1`
或直接改这个文件都能突破）。真正的安全边界是文件系统权限。
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

ENVS = ("prod", "test")
_env = os.environ.get("IC_ENV", "prod").strip() or "prod"
if _env not in ENVS:
    raise SystemExit(f"IC_ENV 必须是 {ENVS} 之一，实际 {_env!r}")
ENV = _env

# ---------- 领域包：仓内契约 ----------
DEFAULT_DOMAIN = "ai-compute"
_DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
DOMAIN = (os.environ.get("IC_DOMAIN", "").strip() or DEFAULT_DOMAIN)
if not _DOMAIN_RE.match(DOMAIN):
    raise SystemExit(f"IC_DOMAIN 只允许小写字母/数字/连字符，长度 1-64，实际 {DOMAIN!r}")
DOMAINS = ROOT / "domains"
_domain_dir_override = os.environ.get("IC_DOMAIN_DIR", "").strip()
DOMAIN_DIR = (Path(_domain_dir_override).expanduser().resolve()
              if _domain_dir_override else DOMAINS / DOMAIN)
DOMAIN_PACK_FILE = DOMAIN_DIR / "pack.toml"

# ---------- 数据根：仓外 ----------
# 默认数据根定义见 _default_root；IC_DATA_ROOT 用于把数据放到别处
# （例如外接磁盘、CI 临时目录），其下仍按 prod/ 与 test/<sandbox>/ 组织。
_default_root = Path.home() / "WorkBuddy" / "IndustryChain-data"
_explicit_data_root = os.environ.get("IC_DATA_ROOT", "").strip()
DATA_ROOT = Path(_explicit_data_root or _default_root).expanduser()
if DOMAIN != DEFAULT_DOMAIN:
    _same_as_default = DATA_ROOT.resolve() == _default_root.expanduser().resolve()
    if not _explicit_data_root or _same_as_default:
        raise SystemExit(
            f"IC_DOMAIN={DOMAIN!r} 是非默认领域，必须显式设置独立的 IC_DATA_ROOT：\n"
            f"  默认数据根属于 {DEFAULT_DOMAIN} 的判断资产，换包复用会读/写另一个领域的库。\n"
            f"  领域与数据实例一对多，但一个数据根只绑定一个领域包。"
        )
TEST_ROOT = DATA_ROOT / "test"

# 旧共享 test/ 下曾有这些目录；它们不能作为沙盒 id，避免把旧目录当沙盒删除。
_RESERVED_SANDBOX_IDS = {
    "data", "derived", "docs", "fin", "marts", "raw", "reports", "runs",
    "work", "web-dist", "web-public", "logs", "prod",
}
_SANDBOX_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def git_branch() -> str:
    """当前 worktree 的分支名；detached 时用 detached-<短 commit>。"""
    try:
        r = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        branch = r.stdout.strip()
        if r.returncode == 0 and branch and branch != "HEAD":
            return branch
        r = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short=7", "HEAD"],
            capture_output=True, text=True, timeout=5, check=False,
        )
        short = r.stdout.strip() or "unknown"
        return f"detached-{short}"
    except (OSError, subprocess.SubprocessError):
        return ROOT.name


def slugify_sandbox(raw: str) -> str:
    """把分支/worktree 名转成小写连字符 slug；非 ASCII 分支退回哈希。"""
    s = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    if not s:
        s = "sb-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:10]
    if len(s) > 48:
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8]
        s = s[:39].rstrip("-") + "-" + digest
    if s in _RESERVED_SANDBOX_IDS:
        s = "sb-" + s
    return s


def validate_sandbox_id(value: str) -> str:
    """显式 sandbox id 的硬校验：防路径逃逸、防撞旧共享目录。"""
    if not _SANDBOX_RE.match(value) or value in _RESERVED_SANDBOX_IDS:
        raise SystemExit(
            f"非法 IC_TEST_SANDBOX={value!r}：只允许小写字母/数字/连字符，"
            f"长度 1-64，且不能是旧共享目录名（{', '.join(sorted(_RESERVED_SANDBOX_IDS))}）"
        )
    return value


def resolve_test_sandbox_id() -> str:
    """当前 test 沙盒 id：IC_TEST_SANDBOX 显式优先，否则跟随 git 分支。"""
    explicit = os.environ.get("IC_TEST_SANDBOX", "").strip()
    if explicit:
        return validate_sandbox_id(explicit)
    return validate_sandbox_id(slugify_sandbox(git_branch()))


if ENV == "prod":
    SANDBOX = ""
    BASE = DATA_ROOT / "prod"
else:
    SANDBOX = resolve_test_sandbox_id()
    BASE = TEST_ROOT / SANDBOX

# ---------- 随环境：数据与产物 ----------
RAW = BASE / "raw"
CURATED = BASE / "data"
FIN = BASE / "fin"
# 人读文档：半导体技术与行业说明，写的是原文而非派生结论。
# 与 data/ fin/ work/ 同属策展区——它不可重建，覆盖即丢失。
DOCS = BASE / "docs"
DERIVED = BASE / "derived"
MARTS = BASE / "marts"
REPORTS = BASE / "reports"
RUNS = BASE / "runs"
WORK = BASE / "work"
WEB_PUBLIC = BASE / "web-public"
WEB_DIST = BASE / "web-dist"

# 结构化信息唯一真源：curated 知识表（原 data/*.csv、fin/quarterly.csv）
# 与工作台队列表（原 work/*.csv）都在这个 SQLite 库里。
STORE_DB = CURATED / "store.sqlite"
# 派生分析表（分桶 / 割边 / 单点）也落 SQLite，不再产出 CSV。
MARTS_DB = MARTS / "marts.sqlite"
# 派生图缓存：由 STORE_DB 重建，可随时删除。
DB = DERIVED / "graph.sqlite"
RUNLOG = RUNS / "runs.jsonl"
# 运行期 actor 指派控制面（数据根内、随环境隔离；不是仓内契约）。
# 写入口在 ic/actors.py，与判断资产同受 prod 只读守卫与备份保护。
ACTORS_FILE = WORK / "actors.json"

# 备份根：**跨环境共享**，不在 <env>/ 下。prod 的判断资产要能被单独留存，
# 且 test 的实验备份不该混进 prod 的恢复序列。
BACKUP_ROOT = DATA_ROOT / "backup"
# 备份覆盖判断资产与原始凭证。派生产物可重建，备份它们只是浪费空间。
# raw/ 不是判断资产，但它是核验的锚点（原件不可再生），必须与判断一起留存。
BACKUP_TARGETS = ("data", "fin", "work", "docs", "raw")

# 前端数据子目录名。web.export 写 WEB_PUBLIC/<DATA_DIR>/，vite 构建时把 publicDir
# 原样拷进 WEB_DIST/<DATA_DIR>/；ic.serve 按同名对位 overlay，让核验写回即时可见。
# 放这里而非各能力各写一份：两处拼错一个字符，前端就会静默读到旧快照。
DATA_DIR = "data"

# 策展区：判断资产，prod 下默认只读。派生产物不在此列。
CURATED_ROOTS = (CURATED, FIN, WORK, DOCS)

# 内容侧「发布」允许重跑的能力。发布 = 让刚写下的判断在页面上可见，
# 因此只能重建**派生产物**，绝不碰判断资产。
#
# 为什么必须显式白名单，而不是"按依赖自动推导"：
#   推导会把 graph.verify_queue / capability.seed_candidates 拉进来——它们写
#   work/（策展区）。这两个能力确实会保留人工字段，但"保留"依赖各自实现里的
#   HUMAN_FIELDS 逻辑，不是契约。发布是内容席位高频动作，不能建立在
#   "但愿它没覆盖我的判断"上。白名单里只放 outputs 全在派生区的能力，
#   这条性质由 tools/arch_check.py 机械校验。
#
# 为什么不含 collect.* / fin.* / predict.*：它们读外部数据或写 fin/，
# 属于"重建数据"而非"发布判断"，跑一次可能几分钟且会动判断资产。
PUBLISH_CHAIN = (
    "derived.build",
    "web.export",
    "evidence.export",
    "framework.export",
    "docs.export",
)

# 上述能力不得写入的产物命名空间（arch_check 校验 PUBLISH_CHAIN 用）。
#
# 命名空间名与目录名**不一一对应**：策展区的 `data/` 目录在 registry 里叫
# `curated`。因此这里必须同时列两种写法，只写目录名会漏掉 `curated.*`，
# 只写命名空间名会漏掉 `docs.library`——守卫的盲区比没有守卫更危险。
PUBLISH_FORBIDDEN_OUTPUT_NS = ("curated", "data", "fin", "work", "docs")

# ---------- 不随环境：代码与契约 ----------
WEB = ROOT / "web"
EXPERTS = ROOT / "experts"
CAPABILITIES = ROOT / "capabilities.toml"


def prod_write_allowed() -> bool:
    """prod 策展区写入是否已被显式放行。"""
    return os.environ.get("IC_ALLOW_PROD_WRITE", "").strip() in ("1", "true", "yes")


class ProdReadOnlyError(SystemExit):
    """prod 策展区只读守卫触发。继承 SystemExit 以保持 CLI 的非零退出语义；
    MCP/StudioService 捕获后映射为独立 ENV_READONLY 错误码，不混同为内容规则拒绝。"""


def assert_writable(path: Path) -> None:
    """写数据前的守卫：prod 策展区默认只读。

    失效模式：开发时在 prod 跑 `run-all` 或 `serve` 核验写回，实验结论
    直接覆盖判断资产。git 能回滚代码，但仓外数据没有版本历史——覆盖即丢失。

    只锁策展区，不锁派生产物：prod 要能重建缓存才能出报告。
    """
    if ENV != "prod" or prod_write_allowed():
        return
    try:
        resolved = path.resolve()
    except OSError:
        return
    for root in CURATED_ROOTS:
        try:
            resolved.relative_to(root.resolve())
        except ValueError:
            continue
        raise ProdReadOnlyError(
            f"prod 策展数据只读，拒绝写入：{path}\n"
            f"  原因：prod 的 data/ fin/ work/ docs/ 是判断资产，仓外数据没有版本历史，覆盖即丢失。\n"
            f"  写判断请用 IC_ENV=prod IC_ALLOW_PROD_WRITE=1（先 make backup ENV=prod）；\n"
            f"  test 沙盒只用于隔离试验，写进去的结论不会回流 prod。"
        )


def ensure_layout() -> None:
    """建出数据目录骨架。幂等，由 runner 与 store 启动时调用。

    不在 import 时执行：只读操作（读报告、跑 check）不该有副作用，
    也不该在无权限的机器上创建目录。
    """
    for d in (RAW, CURATED, FIN, DOCS, DERIVED, MARTS, REPORTS, RUNS, WORK, WEB_PUBLIC, WEB_DIST):
        d.mkdir(parents=True, exist_ok=True)


def describe() -> str:
    """环境自述，供 CLI 与日志使用。"""
    mode = "只读" if (ENV == "prod" and not prod_write_allowed()) else "可写"
    label = f"{ENV}[{SANDBOX}]" if SANDBOX else ENV
    return f"{label}（领域 {DOMAIN}，数据根 {BASE}，策展区{mode}）"
