"""工作台服务端：静态前端 + 前端 API + MCP 可编程接口（同一服务、同一应用层）。

    python3 -m ic.serve [端口]        默认 8787，仅绑定 127.0.0.1

发布版前端是纯静态包，没有这些接口，前端会自动进入只读模式。
本地与发布共用同一份 dist 产物——你测的就是发布的那个包。

同一服务端的两类交界面：
    前端：GET /、/api/ping、/api/raw/<raw_id>/text、/data/*.json（只读静态/动态快照）
    MCP： POST /mcp（Streamable HTTP / JSON-RPC 2.0，Bearer 凭证）；GET /health
          MCP 既是 agent 的正式接口，也是前端写入的唯一通道：页面绑定 MCP 凭证后
          直接调用 `POST /mcp` 的 `studio_*` 工具，与 agent 使用同一应用层
          `ic/studio.py`、同一把写锁、同一套发布与错误语义。
          未配置凭证时仅 /mcp 返回 503，读页面照常工作。
          工具清单与语义见 `ic/mcp.py` 与 `ic/studio.py`。

前端不再暴露 `/api/verify`、`/api/review` 这类无认证、自报 actor 的写接口：
写权限只认 Bearer 凭证绑定的 principal，读页面（静态 JSON、raw 文本）不加认证。

**prod 下核验写回会被 store 守卫拒绝**（策展数据只读）。要在 prod 核验，
必须以 `IC_ALLOW_PROD_WRITE=1` 启动——那是明确的"我要写判断资产"声明；
MCP 另有 Bearer 凭证与席位授权，见 `docs/MCP.md`。
"""
from __future__ import annotations

import json
import logging
import sys
import time
from contextlib import suppress
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from . import config, mcp, store
from . import raw as raw_evidence

DIST = config.WEB_DIST
# 前端数据的 URL 前缀与导出子目录名。web.export 写 WEB_PUBLIC/<DATA_DIR>/，
# vite 构建时把 publicDir 原样拷进 dist——两者同名同结构，才能对位 overlay。
DATA_DIR = config.DATA_DIR
LOG = logging.getLogger("ic.serve")


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(DIST), **kw)

    def log_message(self, fmt, *args):  # 降噪
        if self.path.startswith(("/api/", "/mcp", "/health")):
            sys.stderr.write(f"  {self.command} {self.path}\n")

    def _json(self, code: int, body: dict, headers: dict[str, str] | None = None) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        with suppress(BrokenPipeError, ConnectionResetError):
            self.wfile.write(raw)

    def _empty(self, code: int, headers: dict[str, str] | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()

    def _mcp_cfg(self) -> mcp.McpConfig | None:
        return getattr(self.server, "mcp_config", None)

    def _mcp_disabled(self) -> None:
        self._json(503, {
            "error": "mcp_not_configured",
            "message": "MCP 未配置凭证：设置 IC_MCP_TOKEN / IC_MCP_TOKEN_FILE，"
                       "或在当前数据根创建 mcp/auth.json",
        })

    def _serve_fresh_data(self, rel: str) -> bool:
        """/data/*.json 优先读 web-public（导出真源），回落 dist（构建期快照）。

        失效模式：`web.export` 写 web-public/data/，vite 构建时把 publicDir
        原样拷进 dist/data/。若只读 dist，核验写回后接口返回 ok、SQLite 与派生库
        都已更新，但页面刷新仍是旧数据——用户会以为保存没生效，甚至重复提交。
        两者本应同源，优先读真源即可让写回即时可见，无需为一次核验重跑 vite。
        """
        prefix = DATA_DIR + "/"
        if not rel.startswith(prefix):
            return False
        name = rel[len(prefix):]
        if not name.endswith(".json") or "/" in name or ".." in name:
            return False
        fresh = config.WEB_PUBLIC / DATA_DIR / name
        if not fresh.is_file():
            return False
        raw = store.read_bytes(fresh)
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)
        return True

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            started = getattr(self.server, "started_monotonic", None)
            return self._json(200, mcp.health_payload(self._mcp_cfg(), started))
        if path == "/mcp":
            if self._mcp_cfg() is None:
                return self._mcp_disabled()
            return self._json(
                405,
                {"error": "method_not_allowed",
                 "message": "GET /mcp 未提供 server-initiated SSE；请使用 POST /mcp"},
                {"Allow": "POST"},
            )
        if path == "/api/ping":
            # mode=local 表示本机有 Studio 服务端（可读本地 raw 全文、可调 /mcp）；
            # mcp=False 时页面仍可读，但没有写入通道。
            return self._json(200, {
                "mode": "local",
                "mcp": self._mcp_cfg() is not None,
                "write_requires_token": True,
            })
        if path.startswith("/api/raw/"):
            parts = path.strip("/").split("/")
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "raw" and parts[3] == "text":
                rid = parts[2]
                try:
                    text = raw_evidence.extract_text(rid)
                except raw_evidence.RawError as e:
                    return self._json(400, {"ok": False, "error": str(e)})
                return self._json(200, {"ok": True, "id": rid, "text": text, "length": len(text)})
            return self._json(404, {"ok": False, "error": "未知原始凭证接口"})
        if path.startswith("/data/") and self._serve_fresh_data(path.lstrip("/")):
            return None
        return super().do_GET()

    # ------------------------------------------------------------------ MCP 服务端传输

    def _handle_mcp_post(self) -> None:
        cfg = self._mcp_cfg()
        if cfg is None:
            return self._mcp_disabled()
        port = self.server.server_address[1]

        origin = self.headers.get("Origin")
        if origin is not None and not mcp.origin_allowed(cfg, origin, port):
            LOG.warning("reject MCP origin=%r", origin)
            return self._json(403, {"error": "forbidden_origin",
                                    "message": "Origin 不在允许列表内"})

        cred = cfg.authenticate(self.headers.get("Authorization", ""))
        if cred is None:
            LOG.warning("reject MCP unauthorized request from %s", self.address_string())
            return self._json(
                401,
                {"error": "unauthorized", "message": "需要有效的 Bearer 凭证"},
                {"WWW-Authenticate": 'Bearer realm="industrychain-studio"'},
            )

        ctype = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            return self._json(
                415,
                {"error": "unsupported_media_type",
                 "message": "Content-Type 必须是 application/json"},
                {"Accept-Post": "application/json"},
            )

        pv = self.headers.get("MCP-Protocol-Version")
        if pv is not None and pv.strip() not in mcp.PROTOCOL_VERSIONS:
            return self._json(400, mcp._rpc_error(
                None, -32600,
                f"Unsupported MCP-Protocol-Version: {pv!r}; "
                f"支持 {list(mcp.PROTOCOL_VERSIONS)}",
            ))

        length_header = self.headers.get("Content-Length")
        if length_header is None:
            return self._json(411, {
                "error": "length_required",
                "message": "缺少 Content-Length；本服务不接受 chunked 请求体",
            })
        try:
            length = int(length_header)
        except ValueError:
            return self._json(400, {"error": "invalid_content_length"})
        if length < 0:
            return self._json(400, {"error": "invalid_content_length"})
        if length > cfg.max_body_bytes:
            return self._json(413, {
                "error": "payload_too_large",
                "message": f"请求体超过上限 {cfg.max_body_bytes} 字节",
            })
        body = self.rfile.read(length) if length else b""
        if len(body) != length:
            return self._json(400, mcp._rpc_error(None, -32700, "Parse error: 请求体不完整"))
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            return self._json(400, mcp._rpc_error(None, -32700, f"Parse error: {e}"))

        actor = mcp.Actor(cred.principal, cred.allowed_seats)
        if isinstance(payload, list):
            if not payload:
                return self._json(400, mcp._rpc_error(
                    None, -32600, "Invalid Request: 空批量请求"))
            responses = [r for r in (mcp.handle_message(cfg, actor, item) for item in payload)
                         if r is not None]
            if not responses:
                return self._empty(202)
            return self._json(200, responses)
        if not isinstance(payload, dict):
            return self._json(400, mcp._rpc_error(
                None, -32600, "Invalid Request: 需要 JSON-RPC 消息或批量数组"))
        response = mcp.handle_message(cfg, actor, payload)
        if response is None:
            return self._empty(202)
        self._json(200, response)

    def do_POST(self):
        route = self.path.split("?")[0]
        if route == "/mcp":
            return self._handle_mcp_post()
        # 所有写操作只走同一服务端的 `/mcp`（Bearer 凭证 → StudioService）；
        # 旧的 `/api/verify`、`/api/review` 无认证写入口已移除。
        return self._json(404, {"ok": False, "error": "未知接口；写操作请走同一服务端的 /mcp"})

    def _method_not_allowed(self) -> None:
        route = self.path.split("?")[0]
        if route in ("/mcp", "/health"):
            allow = "POST" if route == "/mcp" else "GET"
            return self._json(
                405,
                {"error": "method_not_allowed", "message": "请求方法不受支持"},
                {"Allow": allow},
            )
        self.send_error(501, "Unsupported method")

    do_PUT = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_DELETE = _method_not_allowed
    do_OPTIONS = _method_not_allowed


class StudioHTTPServer(ThreadingHTTPServer):
    """工作台服务端：静态前端 + 前端 API + MCP 共用一台监听进程。"""

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], mcp_config: mcp.McpConfig | None = None,
                 handler: type[Handler] = Handler):
        self.mcp_config = mcp_config
        self.started_monotonic = time.monotonic()
        super().__init__(address, handler)


def main() -> int:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8787
    logging.basicConfig(
        level=logging.INFO,
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        mcp_cfg = mcp.McpConfig.load()
    except mcp.McpConfigError as e:
        print(f"MCP 配置错误：{e}", file=sys.stderr)
        return 1
    store.ensure_layout()
    if not (DIST / "index.html").exists():
        print(f"未找到 {DIST}/index.html，请先执行：make release ENV={config.ENV}")
        return 1
    srv = StudioHTTPServer(("127.0.0.1", port), mcp_config=mcp_cfg)
    print(f"IndustryChain 工作台服务  http://127.0.0.1:{port}")
    print(f"环境: {config.describe()}")
    if mcp_cfg is None:
        print("MCP: 未配置凭证，/mcp 未启用（设置 IC_MCP_TOKEN / IC_MCP_TOKEN_FILE，"
              "或在当前数据根创建 mcp/auth.json）")
    else:
        creds = mcp_cfg.all_credentials()
        if len(creds) == 1:
            seats_label = ",".join(creds[0].allowed_seats) or "只读"
            print(f"MCP: http://127.0.0.1:{port}/mcp（主体 {creds[0].principal}；写席位 {seats_label}）")
        else:
            print(f"MCP: http://127.0.0.1:{port}/mcp（{len(creds)} 个 actor 凭证；写席位按凭证隔离）")
        print(f"健康检查: http://127.0.0.1:{port}/health")
    if config.ENV == "prod" and not config.prod_write_allowed():
        print("核验写回已禁用（prod 策展数据只读）。写判断请带 IC_ALLOW_PROD_WRITE=1 启动。")
    print("仅监听 127.0.0.1；Ctrl+C 结束")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
