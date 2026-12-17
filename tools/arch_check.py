"""架构约束自检：把「设计上不允许的事」变成 CI 里会红的检查。

这些规则单靠 code review 守不住——它们都是"看起来能跑、但会慢慢腐蚀结构"的写法。
每条规则都对应一个真实的失效模式，写在 check 的 docstring 里。

只做静态扫描，不执行被检查的代码，因此不会因为业务数据状态而误报。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IC = ROOT / "ic"

# 内部模块：允许 `from . import x` 之外的非标准库顶层名。
INTERNAL = {"ic"}
# 路径真源：这两个模块本身就是"路径长什么样"的声明，不受 no-hardcoded-path 约束。
PATH_SOURCE_MODULES = {"config.py", "tables.py"}


class Violation:
    def __init__(self, path: Path, line: int, rule: str, msg: str):
        self.path, self.line, self.rule, self.msg = path, line, rule, msg

    def __str__(self) -> str:
        rel = self.path.relative_to(ROOT)
        return f"{rel}:{self.line}  [{self.rule}] {self.msg}"


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def _imports(tree: ast.Module) -> list[tuple[int, str, str]]:
    """返回 (行号, 顶层模块名, 完整点分路径)。"""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out.append((node.lineno, a.name.split(".")[0], a.name))
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # 相对导入
                mod = "." * node.level + (node.module or "")
                out.append((node.lineno, "", mod))
            else:
                out.append((node.lineno, (node.module or "").split(".")[0], node.module or ""))
    return out


def check_no_third_party(violations: list[Violation]) -> None:
    """禁止第三方依赖。

    失效模式：某个能力顺手 `import requests`，本机跑得通，CI 与其他机器没有这个包；
    或者更糟——它能跑，但把"零依赖可复现"这个前提悄悄废掉了。

    判据用 sys.stdlib_module_names 而非手写白名单：白名单必然漏项，
    漏项就会把标准库误报成第三方，久了没人再看这份报告。
    """
    stdlib = sys.stdlib_module_names
    for path in sorted(IC.rglob("*.py")):
        for lineno, top, _full in _imports(_parse(path)):
            if not top or top in stdlib or top in INTERNAL:
                continue
            violations.append(Violation(
                path, lineno, "no-third-party",
                f"引入了非标准库模块 '{top}'——运行时必须零第三方依赖",
            ))


def check_capability_isolation(violations: list[Violation]) -> None:
    """能力之间不得横向 import。

    失效模式：A 能力直接调用 B 能力的函数，绕过了 capabilities.toml 的 depends_on。
    拓扑排序就再也说明不了执行顺序，run-all 的"按依赖顺序"变成谎言，
    而某个能力被单独 `run` 时会神秘地失败或产出旧结果。
    """
    cap_dir = IC / "capabilities"
    for path in sorted(cap_dir.glob("*.py")):
        if path.name == "__init__.py":
            continue
        for lineno, _top, full in _imports(_parse(path)):
            if full.startswith("..capabilities") or full.startswith("...capabilities"):
                violations.append(Violation(
                    path, lineno, "capability-isolation",
                    f"横向引用其他能力 '{full}'——依赖必须通过 capabilities.toml 的 depends_on 声明",
                ))


def check_no_hardcoded_paths(violations: list[Violation]) -> None:
    """不得硬编码产物路径。

    失效模式：能力里写死 "data/store.sqlite#edges"，存储分层一改就漏改一处；
    或者更隐蔽——它绕过了 registry.artifact_path，产物命名空间的校验形同虚设。
    """
    # 允许出现在文档字符串与注释里，因此只看字符串字面量且要求形如路径。
    prefixes = ("data/", "fin/", "marts/", "reports/", "work/", "derived/", "raw/", "web/")
    for path in sorted(IC.rglob("*.py")):
        if path.name in PATH_SOURCE_MODULES:
            continue  # 表结构声明与 config 就是路径真源本身
        tree = _parse(path)
        # 排除 docstring：模块/类/函数体的第一个字符串表达式。
        docstrings = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                body = getattr(node, "body", [])
                if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                        and isinstance(body[0].value.value, str):
                    docstrings.add(id(body[0].value))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Constant) or not isinstance(node.value, str):
                continue
            if id(node) in docstrings:
                continue
            v = node.value
            if v.startswith(prefixes) and len(v) < 60:
                violations.append(Violation(
                    path, node.lineno, "no-hardcoded-path",
                    f"硬编码产物路径 {v!r}——请用 config 常量或 registry.artifact_path()",
                ))


def check_graphops_pure(violations: list[Violation]) -> None:
    """graphops 必须是纯函数模块：不得有文件 IO。

    失效模式：图算法里混进一次 sqlite 读取或文件写入，算法就不再可单测，
    而"口径"与"取数"耦合后，没人敢改算法——因为不知道会动到哪张表。
    """
    path = IC / "graphops.py"
    tree = _parse(path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name in {"open", "connect", "read_text", "write_text", "read_bytes"}:
                violations.append(Violation(
                    path, node.lineno, "graphops-pure",
                    f"图算法模块出现 IO 调用 '{name}()'——graphops 必须无 IO",
                ))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for lineno, top, _full in _imports(ast.Module(body=[node], type_ignores=[])):
                if top in {"sqlite3", "csv", "json", "pathlib", "os"}:
                    violations.append(Violation(
                        path, lineno, "graphops-pure",
                        f"图算法模块导入了 IO 模块 '{top}'——graphops 必须无 IO",
                    ))


def check_runlog_single_writer(violations: list[Violation]) -> None:
    """runs.jsonl 只能由 runner 写。

    失效模式：某个能力自己往 run log 追加一条，执行记录里就混进了非调度器视角的条目，
    "这个结论基于哪版数据"的可回溯性失效——而这正是 run log 存在的唯一理由。
    """
    for path in sorted(IC.rglob("*.py")):
        if path.name == "runner.py":
            continue
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "RUNLOG":
                violations.append(Violation(
                    path, node.lineno, "runlog-single-writer",
                    "只有 runner 可以写 RUNLOG——执行日志必须来自统一调度入口",
                ))


def check_capability_entry_contract(violations: list[Violation]) -> None:
    """capabilities.toml 里每个 active 能力的 entry 必须能解析出可调用对象。

    失效模式：声明了 entry 但模块没实现、或函数名拼错——加载清单时不会报错，
    要到 run-all 跑到一半才炸，此时前面几个能力的产物已经落盘，状态是半新半旧的。

    只查 active：planned 能力按定义就是"还没实现"，查它等于禁止规划。
    """
    sys.path.insert(0, str(ROOT))
    from ic import registry

    caps = registry.load()
    for cid, cap in caps.items():
        if cap.status != "active":
            continue
        mod_name, func_name = cap.entry.split(":")
        try:
            mod = __import__(mod_name, fromlist=[func_name])
        except Exception as e:
            violations.append(Violation(
                ROOT / "capabilities.toml", 0, "entry-contract",
                f"能力 {cid} 的 entry 模块 {mod_name} 无法导入: {type(e).__name__}: {e}",
            ))
            continue
        fn = getattr(mod, func_name, None)
        if not callable(fn):
            violations.append(Violation(
                ROOT / "capabilities.toml", 0, "entry-contract",
                f"能力 {cid} 的 entry 函数 {cap.entry} 不存在或不可调用",
            ))


def check_data_write_via_store(violations: list[Violation]) -> None:
    """数据写入必须经 ic/store.py。

    失效模式：能力里直接 `path.write_text(...)` 或 `open(p, "w")`，
    绕过了 store 的 prod 只读守卫。仓外数据**没有版本历史**——
    一次误跑覆盖 prod 策展数据，git 救不回来。

    只查 ic/：tools/ 与 tests/ 是运维与测试脚本，本来就该直接操作文件。
    store.py 自身是入口、config.py 负责建目录骨架，两者豁免。

    判据是**接收者**而非方法名：`store.write_text()` 合法，
    `some_path.write_text()` 违规——两者方法名相同，靠名字判会全部误报。
    """
    banned_calls = {"write_text", "write_bytes", "unlink", "mkdir"}
    exempt = {"store.py", "config.py"}
    for path in sorted(IC.rglob("*.py")):
        if path.name in exempt:
            continue
        tree = _parse(path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if name not in banned_calls and name != "open":
                continue
            # 接收者是 store 模块（store.x / self.store.x）则放行。
            recv = fn.value if isinstance(fn, ast.Attribute) else None
            recv_name = ""
            if isinstance(recv, ast.Name):
                recv_name = recv.id
            elif isinstance(recv, ast.Attribute):
                recv_name = recv.attr
            if recv_name == "store":
                continue
            if name == "open":
                # open(..., "w"/"a") 同样能写文件；只读模式放行。
                if len(node.args) > 1 and isinstance(node.args[1], ast.Constant) \
                        and isinstance(node.args[1].value, str) \
                        and ("w" in node.args[1].value or "a" in node.args[1].value):
                    violations.append(Violation(
                        path, node.lineno, "data-write-via-store",
                        f"直接 open(..., {node.args[1].value!r}) 写文件——必须经 store",
                    ))
                continue
            violations.append(Violation(
                path, node.lineno, "data-write-via-store",
                f"对 {recv_name or '路径'} 直接调用 '{name}()'——数据写入必须经 store，"
                f"否则绕过 prod 只读守卫",
            ))


def check_data_read_via_store(violations: list[Violation]) -> None:
    """结构化数据读写必须经 store/tables。

    失效模式：能力里直接 `sqlite3.connect(...)` 就绕过了 store 的 prod 只读守卫
    与只读 URI；而 CSV 已被 SQLite 取代，重新引入 csv 读写会把两套口径带回来。
    连接只允许在 store.open_db 里创建。

    只查 ic/；store.py 自身豁免（它是唯一连接入口）。
    """
    for path in sorted(IC.rglob("*.py")):
        if path.name == "store.py":
            continue
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name == "csv" or a.name.startswith("csv."):
                        violations.append(Violation(
                            path, node.lineno, "csv-storage-removed",
                            "引入了 csv 模块——结构化数据已统一为 SQLite，禁止重新引入 CSV",
                        ))
            elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "csv":
                violations.append(Violation(
                    path, node.lineno, "csv-storage-removed",
                    "引入了 csv 模块——结构化数据已统一为 SQLite，禁止重新引入 CSV",
                ))
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "connect"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "sqlite3"):
                violations.append(Violation(
                    path, node.lineno, "db-connect-via-store",
                    "直接 sqlite3.connect 绕过 store.open_db——会绕过 prod 只读守卫与只读连接",
                ))


def check_no_repo_data_paths(violations: list[Violation]) -> None:
    """数据路径不得指向代码仓内，也不得用仓根做相对化。

    两种失效模式：
      1. `config.ROOT / "data"` 拼路径——数据被写回代码仓，隔离失效。
      2. `path.relative_to(config.ROOT)` 展示数据路径——数据在仓外时
         直接抛 ValueError，整条能力在跑了一半时炸掉（真实踩过）。
    """
    data_names = {"data", "fin", "work", "marts", "reports", "derived", "raw", "runs"}
    for path in sorted(IC.rglob("*.py")):
        if path.name in PATH_SOURCE_MODULES:
            continue
        tree = _parse(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                left, right = node.left, node.right
                if not (isinstance(left, ast.Attribute) and left.attr == "ROOT"):
                    continue
                if isinstance(right, ast.Constant) and right.value in data_names:
                    violations.append(Violation(
                        path, node.lineno, "no-repo-data-path",
                        f"用 config.ROOT 拼数据路径 {right.value!r}"
                        f"——数据在仓外，请用 config 的环境路径常量",
                    ))
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in {"relative_to", "is_relative_to"}:
                arg = node.args[0] if node.args else None
                if isinstance(arg, ast.Attribute) and arg.attr == "ROOT":
                    violations.append(Violation(
                        path, node.lineno, "no-repo-data-path",
                        f"对数据路径调用 {node.func.attr}(config.ROOT)"
                        f"——数据在仓外会抛 ValueError，请用 config.BASE",
                    ))


def check_publish_chain_safe(violations: list[Violation]) -> None:
    """`config.PUBLISH_CHAIN` 里的能力不得写策展区。

    失效模式：内容席位的唯一发布入口是 `ic.desk publish`，它跑这条白名单。
    白名单是**内容侧唯一被允许重建产物**的通路，因此它必须不可能碰到判断资产：
    策展数据在仓外、没有版本历史，一次覆盖即永久丢失，而内容席位会高频
    调用这条命令——他们没有能力判断某个能力"大概不会覆盖我的核验"。

    判据是 outputs 的命名空间，不是能力名或 kind：能力可以改名、换 kind，
    但"它写哪里"是唯一与数据安全相关的事实。
    `curated` / `fin` / `work` / `docs` 四个命名空间对应 config.CURATED_ROOTS。
    """
    sys.path.insert(0, str(ROOT))
    from ic import config, registry

    caps = registry.load()
    forbidden = set(config.PUBLISH_FORBIDDEN_OUTPUT_NS)
    for cid in config.PUBLISH_CHAIN:
        cap = caps.get(cid)
        if cap is None:
            violations.append(Violation(
                ROOT / "ic" / "config.py", 0, "publish-chain-safe",
                f"PUBLISH_CHAIN 里的 {cid} 未在 capabilities.toml 注册——"
                f"publish 会在运行时才发现并中止",
            ))
            continue
        if cap.status != "active":
            violations.append(Violation(
                ROOT / "ic" / "config.py", 0, "publish-chain-safe",
                f"PUBLISH_CHAIN 里的 {cid} 状态为 {cap.status}——"
                f"publish 只跑 active 能力，写进来等于发布时静默跳过",
            ))
        for out in cap.outputs:
            ns = out.split(".", 1)[0] if "." in out else out
            if ns in forbidden:
                violations.append(Violation(
                    ROOT / "ic" / "config.py", 0, "publish-chain-safe",
                    f"PUBLISH_CHAIN 里的 {cid} 输出 {out} 落在策展区 '{ns}'——"
                    f"内容席位的发布动作会写判断资产，仓外数据无版本历史，覆盖即丢失",
                    ))


def check_seat_matrix(violations: list[Violation]) -> None:
    """席位矩阵必须覆盖全部内容写入口且只在领域包 seats.json 定义。

    失效模式：新增一张可写表或一个可写列却忘了登记席位，默认变成「谁都能写」；
    或某角色在代码里另写一份 scope 名单，与 COLLAB/矩阵漂移。
    """
    import json

    sys.path.insert(0, str(ROOT))
    from ic import config, content, seats, tables

    path = config.DOMAIN_DIR / "seats.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:
        violations.append(Violation(path, 0, "seat-matrix", f"无法解析领域包 seats.json：{e}"))
        return
    seat_keys = set(raw.get("seats", {}))
    if seat_keys != set(seats.content_seats()):
        violations.append(Violation(path, 0, "seat-matrix",
                                    f"seats.json 席位与运行时不一致：{sorted(seat_keys)}"))
    writable = (set(content.EDITABLE_FIELDS) | set(content.APPENDABLE_TABLES)
                | set(content.STRUCTURAL_ADDS) | set(content.AMENDABLE_TABLES))
    missing = sorted(writable - set(raw.get("table_owners", {})))
    if missing:
        violations.append(Violation(path, 0, "seat-matrix",
                                    f"可写表未登记席位归属：{missing}"))
    for table, owners in raw.get("table_owners", {}).items():
        if not owners or not set(owners) <= seat_keys:
            violations.append(Violation(path, 0, "seat-matrix",
                                        f"table_owners[{table}] 非法：{owners}"))
    enums = tables.enums()
    allowed_scopes = set(enums.get("review_scope", []))
    scopes = raw.get("actions", {}).get("review_scopes", {})
    if set(scopes) != allowed_scopes:
        violations.append(Violation(path, 0, "seat-matrix",
                                    f"review_scopes={sorted(scopes)} 与枚举不一致"))
    for scope, owners in scopes.items():
        if not owners or not set(owners) <= seat_keys:
            violations.append(Violation(path, 0, "seat-matrix",
                                        f"review scope {scope} 的席位非法：{owners}"))
    for table, fields in content.EDITABLE_FIELDS.items():
        declared = {c.name for c in tables.TABLES[table].cols}
        for field in fields:
            if field not in declared:
                violations.append(Violation(path, 0, "seat-matrix",
                                            f"可写字段不存在：{table}.{field}"))
    for key in raw.get("field_overrides", {}):
        table, _, field = key.partition(".")
        if table not in tables.TABLES or field not in {
                c.name for c in tables.TABLES[table].cols}:
                violations.append(Violation(path, 0, "seat-matrix",
                                            f"field_overrides 指向不存在的列：{key}"))


def check_domain_pack(violations: list[Violation]) -> None:
    """领域包必须自洽：pack.toml / framework.json / enums.json 与 TABLES 对齐。

    失效模式：权重、分桶或标签只改了一边，校验通过但实际排序与页面展示各说各话。
    framework 现在是执行配置，必须以领域包为单位通过校验——不再和代码常量对账。
    """
    sys.path.insert(0, str(ROOT))
    from ic import config, tables

    errors, _warns = tables.validate_framework()
    for e in errors:
        violations.append(Violation(config.DOMAIN_PACK_FILE, 0, "domain-pack", e))


CHECKS = (
    check_no_third_party,
    check_capability_isolation,
    check_no_hardcoded_paths,
    check_graphops_pure,
    check_runlog_single_writer,
    check_data_write_via_store,
    check_data_read_via_store,
    check_no_repo_data_paths,
    check_capability_entry_contract,
    check_publish_chain_safe,
    check_seat_matrix,
    check_domain_pack,
)


def main() -> int:
    violations: list[Violation] = []
    for check in CHECKS:
        before = len(violations)
        check(violations)
        status = "ok" if len(violations) == before else f"{len(violations) - before} 处违规"
        print(f"  · {check.__name__:<34} {status}")
    if violations:
        print(f"\n架构约束违规 {len(violations)} 处：\n")
        for v in violations:
            print(f"  {v}")
        return 1
    print("\n架构约束全部满足")
    return 0


if __name__ == "__main__":
    sys.exit(main())
