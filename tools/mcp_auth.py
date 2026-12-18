"""MCP 凭证文件管理（本地外部服务的运维小工具）。

    python3 -m tools.mcp_auth init --seats technical,llm_compute,research,macro --principal <主体>
    python3 -m tools.mcp_auth add --principal macro-1 --seats macro
    python3 -m tools.mcp_auth rotate --principal macro-1 [--seats macro]
    python3 -m tools.mcp_auth remove --principal macro-1
    python3 -m tools.mcp_auth list
    python3 -m tools.mcp_auth show [--principal <主体>] [--token]

凭证落在当前数据根/环境的 `<IC_DATA_ROOT>/<env>/mcp/auth.json`（默认即
`~/WorkBuddy/IndustryChain-data/<env>/mcp/auth.json`，仓外、chmod 600）。
`ic.serve` 启动时若未设置 `IC_MCP_TOKEN / IC_MCP_TOKEN_FILE`，会自动读取它；
单凭证写旧格式，多凭证写 `{"credentials": [...]}`，每个 actor 独立 token/principal/seats。
已有单凭证时 `init` 默认拒绝覆盖，轮换令牌加 `--rotate`；新增独立 actor 凭证用 `add`。
token 只写进 600 文件并在 init/add/rotate 时打印一次，日志与 `/health` 均不返回。
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from contextlib import suppress
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from ic import mcp  # noqa: E402


def auth_path() -> Path:
    from ic import config

    return config.BASE / mcp.AUTH_FILE_REL[0] / mcp.AUTH_FILE_REL[1]


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.chmod(0o600)
    os.replace(tmp, path)
    with suppress(OSError):
        path.parent.chmod(0o700)


def _read_credentials(path: Path) -> list[dict]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise mcp.McpConfigError(f"无法读取 {path}：{e}") from e
    parsed = mcp.parse_auth_payload(raw, str(path))
    return [
        {"token": c.token, "principal": c.principal, "seats": list(c.allowed_seats)}
        for c in parsed
    ]


def _write_credentials(path: Path, creds: list[dict]) -> None:
    if len(creds) == 1:
        c = creds[0]
        payload = {"token": c["token"], "principal": c["principal"],
                   "seats": list(c["seats"])}
    else:
        payload = {"credentials": [
            {"token": c["token"], "principal": c["principal"], "seats": list(c["seats"])}
            for c in creds
        ]}
    mcp.parse_auth_payload(payload, str(path))
    _write(path, payload)


def _new_credential(principal: str, raw_seats) -> dict:
    allowed = mcp.McpConfig.parse_seat_list(raw_seats, "--seats")
    return {
        "token": secrets.token_urlsafe(32),
        "principal": str(principal or "").strip(),
        "seats": list(allowed),
    }


def _print_issued(payload: dict, path: Path, action: str) -> None:
    if action == "init":
        print(f"✔ 已写入 MCP 凭证：{path}（chmod 600）")
    elif action == "add":
        print(f"✔ 已新增 MCP 凭证：{path}（chmod 600，保留既有凭证）")
    else:
        print(f"✔ 已轮换 MCP 凭证：{path}（chmod 600）")
    print(f"  principal: {payload['principal']}")
    seats = ",".join(payload["seats"])
    print(f"  write_seats: {seats or '（只读）'}")
    print("  token（仅本次显示，请放进 MCP 客户端 Authorization: Bearer 配置）：")
    print(f"  {payload['token']}")
    print("  启动/重启工作台服务后 /mcp 生效；可用 GET /health 确认 mcp.enabled=true。")


def cmd_init(args) -> int:
    path = auth_path()
    if path.exists() and not args.rotate:
        print(f"✘ MCP 凭证已存在：{path}（轮换请加 --rotate）")
        return 1
    existing: dict = {}
    if path.exists() and args.rotate:
        try:
            creds = _read_credentials(path)
        except mcp.McpConfigError as e:
            print(f"✘ {e}")
            return 2
        if len(creds) != 1:
            print(f"✘ {path} 含 {len(creds)} 条凭证；多凭证请用 rotate --principal 指定主体")
            return 2
        existing = creds[0]
    raw_seats = args.seats
    if raw_seats is None:
        raw_seats = existing.get("seats") if existing else "all"
    try:
        allowed = mcp.McpConfig.parse_seat_list(raw_seats, "--seats")
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    principal = (args.principal if args.principal is not None
                 else str(existing.get("principal") or "")).strip() or "mcp-editor"
    row = {"token": secrets.token_urlsafe(32), "principal": principal,
           "seats": list(allowed)}
    try:
        _write_credentials(path, [row])
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    _print_issued(row, path, "init")
    return 0


def cmd_add(args) -> int:
    path = auth_path()
    try:
        creds = _read_credentials(path) if path.exists() else []
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    principal = str(args.principal or "").strip()
    if any(c["principal"] == principal for c in creds):
        print(f"✘ 已存在 principal {principal!r}；轮换用 rotate --principal {principal}")
        return 1
    try:
        row = _new_credential(principal, args.seats)
        creds.append(row)
        _write_credentials(path, creds)
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    _print_issued(row, path, "add")
    return 0


def cmd_rotate(args) -> int:
    path = auth_path()
    if not path.exists():
        print(f"未配置 MCP 凭证：{path} 不存在")
        return 1
    try:
        creds = _read_credentials(path)
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    principal = str(args.principal or "").strip()
    target = next((c for c in creds if c["principal"] == principal), None)
    if target is None:
        print(f"✘ 未找到 principal {principal!r}")
        return 1
    try:
        if args.seats is None:
            allowed = tuple(target["seats"])
        else:
            allowed = mcp.McpConfig.parse_seat_list(args.seats, "--seats")
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    target["token"] = secrets.token_urlsafe(32)
    target["seats"] = list(allowed)
    try:
        _write_credentials(path, creds)
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    _print_issued(target, path, "rotate")
    return 0


def cmd_remove(args) -> int:
    path = auth_path()
    if not path.exists():
        print(f"未配置 MCP 凭证：{path} 不存在")
        return 1
    try:
        creds = _read_credentials(path)
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    principal = str(args.principal or "").strip()
    remaining = [c for c in creds if c["principal"] != principal]
    if len(remaining) == len(creds):
        print(f"✘ 未找到 principal {principal!r}")
        return 1
    if remaining:
        _write_credentials(path, remaining)
        print(f"✔ 已移除 principal {principal!r}；剩余 {len(remaining)} 条凭证")
    else:
        path.unlink()
        print(f"✔ 已移除最后一条凭证并删除 {path}；/mcp 将保持禁用直到重新 init")
    return 0


def cmd_list(args) -> int:
    path = auth_path()
    if not path.exists():
        print(f"未配置 MCP 凭证：{path} 不存在")
        return 1
    try:
        creds = _read_credentials(path)
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    print(f"path: {path}")
    print(f"credentials: {len(creds)}")
    for c in creds:
        seats = ",".join(c["seats"]) or "（只读）"
        print(f"  {c['principal']}\t{seats}")
    return 0


def cmd_show(args) -> int:
    path = auth_path()
    if not path.exists():
        print(f"未配置 MCP 凭证：{path} 不存在")
        return 1
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"✘ 无法读取 {path}：{e}")
        return 2
    try:
        creds = _read_credentials(path)
    except mcp.McpConfigError as e:
        print(f"✘ {e}")
        return 2
    selected = creds
    if args.principal is not None:
        selected = [c for c in creds if c["principal"] == args.principal]
        if not selected:
            print(f"✘ 未找到 principal {args.principal!r}")
            return 1
    multi_doc = isinstance(raw, dict) and "credentials" in raw
    print(f"path: {path}")
    if not multi_doc and len(selected) == 1 and args.principal is None:
        c = selected[0]
        print(f"principal: {c['principal']}")
        seats = ",".join(c["seats"]) or "（只读）"
        print(f"write_seats: {seats}")
        if args.token:
            print(f"token: {c['token']}")
        return 0
    if args.principal is not None and len(selected) == 1:
        c = selected[0]
        print(f"principal: {c['principal']}")
        seats = ",".join(c["seats"]) or "（只读）"
        print(f"write_seats: {seats}")
        if args.token:
            print(f"token: {c['token']}")
        return 0
    print(f"credentials: {len(selected)}")
    for c in selected:
        print(f"principal: {c['principal']}")
        seats = ",".join(c["seats"]) or "（只读）"
        print(f"write_seats: {seats}")
        if args.token:
            print(f"token: {c['token']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tools.mcp_auth",
                                 description="管理当前数据根/环境的 MCP 凭证文件")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="生成单凭证 mcp/auth.json（默认拒绝覆盖）")
    p.add_argument("--seats", default=None,
                   help="允许写席位，逗号分隔；all=全部内容席位；none/空=只读；"
                        "首次缺省 all，轮换缺省沿用旧值")
    p.add_argument("--principal", default=None,
                   help="已认证主体标识；首次缺省 mcp-editor，轮换缺省沿用旧值")
    p.add_argument("--rotate", action="store_true", help="覆盖并轮换已有单凭证")

    p = sub.add_parser("show", help="查看当前凭证元信息")
    p.add_argument("--principal", default=None, help="只看指定已认证主体")
    p.add_argument("--token", action="store_true", help="同时打印 token（敏感）")

    sub.add_parser("list", help="列出凭证主体与写席位（不打印 token）")

    p = sub.add_parser("add", help="新增一个 actor 的独立凭证（不改变既有凭证）")
    p.add_argument("--principal", required=True, help="已认证主体/actor_id（须已在 actors.json 指派）")
    p.add_argument("--seats", default=None,
                   help="允许写席位，逗号分隔；all=全部；留空=只读（最小权限默认只读）")

    p = sub.add_parser("rotate", help="轮换指定主体的 token")
    p.add_argument("--principal", required=True, help="要轮换的已认证主体")
    p.add_argument("--seats", default=None, help="同时更新允许写席位（省略则沿用原值）")

    p = sub.add_parser("remove", help="移除指定主体的凭证")
    p.add_argument("--principal", required=True, help="要移除的已认证主体")

    a = ap.parse_args(argv)
    handlers = {
        "init": cmd_init, "show": cmd_show, "list": cmd_list,
        "add": cmd_add, "rotate": cmd_rotate, "remove": cmd_remove,
    }
    return handlers[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
