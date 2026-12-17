"""MCP 凭证文件管理（本地外部服务的运维小工具）。

    python3 -m tools.mcp_auth init --seats technical,research,macro --principal <名字>
    python3 -m tools.mcp_auth show [--token]

凭证落在当前数据根/环境的 `<IC_DATA_ROOT>/<env>/mcp/auth.json`（默认即
`~/WorkBuddy/IndustryChain-data/<env>/mcp/auth.json`，仓外、chmod 600）。
`ic.serve` 启动时若未设置 `IC_MCP_TOKEN / IC_MCP_TOKEN_FILE`，会自动读取它；
已有凭证时 `init` 默认拒绝覆盖，轮换令牌加 `--rotate`。
token 只写进 600 文件并在 init 时打印一次，日志与 `/health` 均不返回。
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


def cmd_init(args) -> int:
    path = auth_path()
    if path.exists() and not args.rotate:
        print(f"✘ MCP 凭证已存在：{path}（轮换请加 --rotate）")
        return 1
    existing: dict = {}
    if path.exists() and args.rotate:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except (OSError, json.JSONDecodeError):
            existing = {}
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
    token = secrets.token_urlsafe(32)
    payload = {"token": token, "principal": principal, "seats": list(allowed)}
    _write(path, payload)
    print(f"✔ 已写入 MCP 凭证：{path}（chmod 600）")
    print(f"  principal: {payload['principal']}")
    print(f"  write_seats: {','.join(allowed) or '（只读）'}")
    print("  token（仅本次显示，请放进 MCP 客户端 Authorization: Bearer 配置）：")
    print(f"  {token}")
    print("  启动/重启工作台服务后 /mcp 生效；可用 GET /health 确认 mcp.enabled=true。")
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
    print(f"path: {path}")
    print(f"principal: {raw.get('principal') or 'mcp-editor'}")
    seats = raw.get("seats") or []
    print(f"write_seats: {','.join(seats) if seats else '（只读）'}")
    if args.token:
        print(f"token: {raw.get('token', '')}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python3 -m tools.mcp_auth",
                                 description="管理当前数据根/环境的 MCP 凭证文件")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="生成 mcp/auth.json（默认拒绝覆盖）")
    p.add_argument("--seats", default=None,
                   help="允许写席位，逗号分隔；all=全部内容席位；none/空=只读；"
                        "首次缺省 all，轮换缺省沿用旧值")
    p.add_argument("--principal", default=None,
                   help="已认证主体标识；首次缺省 mcp-editor，轮换缺省沿用旧值")
    p.add_argument("--rotate", action="store_true", help="覆盖并轮换已有凭证")
    p = sub.add_parser("show", help="查看当前凭证元信息")
    p.add_argument("--token", action="store_true", help="同时打印 token")
    a = ap.parse_args(argv)
    return cmd_init(a) if a.cmd == "init" else cmd_show(a)


if __name__ == "__main__":
    raise SystemExit(main())
