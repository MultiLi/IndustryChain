"""MCP 外部接口（工作台服务端 `/mcp`）契约测试。

锁住的是「外部服务」应具备的性质，而不是「能调通」：
- 凭证/席位授权在服务端；读与写权限分离；未知参数/未知工具按 JSON-RPC 拒绝；
- MCP 协议握手、通知、批量、资源读取与错误语义；
- 写工具复用内容层规则（原件门禁、set/amend、复核、判决、批量逐条独立）；
- 写成功与发布失败分离；配置从环境/数据根读取且 fail-closed。
"""
from __future__ import annotations

import http.client
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from ic import config, mcp, raw, registry, runner, seats, serve, studio, tables
from ic.mcp import McpConfig, McpConfigError, McpCredential
from ic.studio import Actor, StudioError, StudioService
from tools import mcp_auth

TOKEN = "mcp-test-token-0123456789abcdef"
TOKEN2 = "mcp-test-second-token-0123456789"
MCP_ENV_KEYS = (
    "IC_MCP_TOKEN", "IC_MCP_TOKEN_FILE", "IC_MCP_SEATS", "IC_MCP_PRINCIPAL",
    "IC_MCP_ALLOWED_ORIGINS", "IC_MCP_MAX_BODY_BYTES",
)


def _json_body(resp_body: bytes):
    return json.loads(resp_body.decode("utf-8")) if resp_body else None


class _McpEnv(unittest.TestCase):
    """每个用例独立的数据库 + raw + 服务端；发布链用 stub 记录调用。"""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        orig_rows = {name: tables.read_table(name) for name in tables.ALL_TABLES}
        self.db = self.dir / "store.sqlite"
        self._patch(tables, "table_path", lambda _name: self.db)
        for name, rows in orig_rows.items():
            tables.write_table(name, rows)
        self.raw_root = self.dir / "raw"
        self._patch(config, "RAW", self.raw_root)
        self._patch(config, "DERIVED", self.dir / "derived")
        self.publish_calls: list[bool] = []

        def fake_publish(svc_self):
            self.publish_calls.append(True)
            return {
                "rebuilt": ["derived.build"],
                "titles": {"derived.build": "构建派生库"},
                "artifact_dir": str(self.dir / "web-public"),
                "preview_url": "http://127.0.0.1:8787",
                "preview_up": False,
            }

        self._real_publish_locked = StudioService._publish_locked
        self._patch(StudioService, "_publish_locked", fake_publish)
        self.server = None
        self.port = 0
        self.addCleanup(self._stop_server)
        self._use_server(McpConfig(
            token=TOKEN,
            allowed_seats=("technical", "research", "macro"),
            principal="tester",
        ))

    def _patch(self, obj, name, value):
        patcher = mock.patch.object(obj, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _stop_server(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def _use_server(self, cfg):
        self._stop_server()
        self.server = serve.StudioHTTPServer(("127.0.0.1", 0), mcp_config=cfg)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.port = self.server.server_address[1]

    def _request(self, method: str, path: str, *, body: bytes | None = None,
                 headers: dict[str, str] | None = None) -> tuple[int, bytes, dict]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, data, {k.lower(): v for k, v in resp.getheaders()}
        finally:
            conn.close()

    def _post_raw(self, payload, *, auth: str | None = TOKEN,
                  headers: dict[str, str] | None = None,
                  path: str = "/mcp") -> tuple[int, object, dict]:
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
        hdrs = {"Content-Type": "application/json"}
        if auth is not None:
            hdrs["Authorization"] = f"Bearer {auth}"
        hdrs.update(headers or {})
        status, data, out_headers = self._request("POST", path, body=body, headers=hdrs)
        ctype = out_headers.get("content-type", "")
        return status, (_json_body(data) if "application/json" in ctype else data), out_headers

    def _rpc(self, method: str, params=None, *, req_id=1, auth: str | None = TOKEN,
             headers: dict[str, str] | None = None):
        msg: dict = {"jsonrpc": "2.0", "id": req_id, "method": method}
        if params is not None:
            msg["params"] = params
        status, body, _ = self._post_raw(msg, auth=auth, headers=headers)
        return status, body

    def _tool(self, name: str, args: dict | None = None, *, auth: str | None = TOKEN):
        status, body = self._rpc("tools/call", {"name": name, "arguments": args or {}},
                                 auth=auth)
        self.assertEqual(status, 200, body)
        self.assertIn("result", body, body)
        result = body["result"]
        payload = json.loads(result["content"][0]["text"])
        self.assertEqual(result["structuredContent"], payload)
        return result, payload

    def _pending_company(self) -> str:
        row = next(r for r in tables.read_table("verify_queue")
                   if r.get("tier") == "company"
                   and not (r.get("decision") or "").strip())
        return row["ref_id"]

    def _capture_text(self, text: str, name: str = "source.txt") -> str:
        p = self.dir / name
        p.write_text(text, encoding="utf-8")
        return raw.capture_file(str(p), "research", actor="research-1")["id"]


class ConfigLoading(_McpEnv):
    def _load_with_env(self, **env):
        merged = dict.fromkeys(MCP_ENV_KEYS, "")
        merged.update(env)
        with mock.patch.dict(os.environ, merged, clear=False):
            return McpConfig.load()

    def test_no_credentials_means_mcp_disabled(self):
        with mock.patch.object(config, "BASE", self.dir / "empty-base"):
            self.assertIsNone(self._load_with_env())

    def test_env_token_and_seats_scopes(self):
        cfg = self._load_with_env(IC_MCP_TOKEN=TOKEN, IC_MCP_SEATS="research,technical",
                                  IC_MCP_PRINCIPAL="alice")
        self.assertEqual(cfg.token, TOKEN)
        self.assertEqual(cfg.allowed_seats, ("research", "technical"))
        self.assertEqual(cfg.principal, "alice")

    def test_unset_seats_default_read_only(self):
        cfg = self._load_with_env(IC_MCP_TOKEN=TOKEN)
        self.assertEqual(cfg.allowed_seats, ())

    def test_token_file_and_validation(self):
        tf = self.dir / "token.txt"
        tf.write_text(TOKEN + "\n", encoding="utf-8")
        cfg = self._load_with_env(IC_MCP_TOKEN_FILE=str(tf), IC_MCP_SEATS="all")
        self.assertEqual(cfg.allowed_seats, tuple(seats.content_seats()))
        with self.assertRaises(McpConfigError):
            self._load_with_env(IC_MCP_TOKEN="short")
        with self.assertRaises(McpConfigError):
            self._load_with_env(IC_MCP_TOKEN=TOKEN, IC_MCP_SEATS="research,bogus")

    def test_auth_file_in_data_root(self):
        base = self.dir / "data-base"
        (base / "mcp").mkdir(parents=True)
        auth = base / "mcp" / "auth.json"
        auth.write_text(json.dumps({"token": TOKEN, "principal": "file-user",
                                    "seats": ["research"]}), encoding="utf-8")
        auth.chmod(0o600)
        with mock.patch.object(config, "BASE", base):
            cfg = self._load_with_env()
        self.assertEqual(cfg.principal, "file-user")
        self.assertEqual(cfg.allowed_seats, ("research",))

    def test_malformed_auth_file_fails_closed(self):
        base = self.dir / "bad-base"
        (base / "mcp").mkdir(parents=True)
        (base / "mcp" / "auth.json").write_text("{not-json", encoding="utf-8")
        with mock.patch.object(config, "BASE", base), self.assertRaises(McpConfigError):
            self._load_with_env()

    def test_multi_credential_auth_file_binds_each_token_to_its_actor(self):
        base = self.dir / "multi-base"
        (base / "mcp").mkdir(parents=True)
        auth = base / "mcp" / "auth.json"
        auth.write_text(json.dumps({"credentials": [
            {"token": TOKEN, "principal": "research-1", "seats": ["research"]},
            {"token": TOKEN2, "principal": "macro-1", "seats": ["macro"]},
        ]}), encoding="utf-8")
        auth.chmod(0o600)
        with mock.patch.object(config, "BASE", base):
            cfg = self._load_with_env()
        self.assertEqual(len(cfg.all_credentials()), 2)
        first = cfg.authenticate(f"Bearer {TOKEN}")
        second = cfg.authenticate(f"Bearer {TOKEN2}")
        self.assertEqual((first.principal, first.allowed_seats), ("research-1", ("research",)))
        self.assertEqual((second.principal, second.allowed_seats), ("macro-1", ("macro",)))
        self.assertIsNone(cfg.authenticate("Bearer wrong-token-0123456789"))

    def test_multi_credential_auth_file_rejects_ambiguous_or_duplicate_entries(self):
        base = self.dir / "bad-multi"
        (base / "mcp").mkdir(parents=True)
        auth = base / "mcp" / "auth.json"
        bad_docs = [
            {"credentials": []},
            {"credentials": [{"token": TOKEN, "seats": []}]},
            {"credentials": [
                {"token": TOKEN, "principal": "a", "seats": []},
                {"token": TOKEN, "principal": "b", "seats": []},
            ]},
            {"credentials": [
                {"token": TOKEN, "principal": "a", "seats": []},
                {"token": TOKEN2, "principal": "a", "seats": []},
            ]},
            {"credentials": [{"token": TOKEN, "principal": "a", "seats": []}],
             "token": TOKEN2},
            {"credentials": [{"token": TOKEN, "principal": "a", "seats": ["bogus"]}]},
        ]
        for doc in bad_docs:
            auth.write_text(json.dumps(doc), encoding="utf-8")
            with mock.patch.object(config, "BASE", base), \
                    self.assertRaises(McpConfigError, msg=json.dumps(doc)):
                self._load_with_env()

    def test_auth_tool_add_rotate_remove_independent_actor(self):
        base = self.dir / "multi-tool-base"
        path = base / "mcp" / "auth.json"
        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["init", "--seats", "research",
                                            "--principal", "research-1"]), 0)
        first = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("credentials", first)
        self.assertEqual(first["principal"], "research-1")

        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["add", "--principal", "macro-1",
                                            "--seats", "macro"]), 0)
        added_out = out.getvalue()
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(doc["credentials"]), 2)
        by_principal = {c["principal"]: c for c in doc["credentials"]}
        self.assertEqual(by_principal["research-1"]["token"], first["token"])
        self.assertEqual(by_principal["macro-1"]["seats"], ["macro"])
        self.assertIn(by_principal["macro-1"]["token"], added_out)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["list"]), 0)
        listing = out.getvalue()
        self.assertIn("macro-1", listing)
        self.assertNotIn(by_principal["macro-1"]["token"], listing)

        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["show", "--principal", "macro-1",
                                            "--token"]), 0)
        shown = out.getvalue()
        self.assertIn(by_principal["macro-1"]["token"], shown)
        self.assertNotIn(first["token"], shown)

        old_macro = by_principal["macro-1"]["token"]
        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["rotate", "--principal", "macro-1"]), 0)
        doc = json.loads(path.read_text(encoding="utf-8"))
        by_principal = {c["principal"]: c for c in doc["credentials"]}
        self.assertNotEqual(by_principal["macro-1"]["token"], old_macro)
        self.assertEqual(by_principal["macro-1"]["seats"], ["macro"])
        self.assertEqual(by_principal["research-1"]["token"], first["token"])

        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["remove", "--principal", "macro-1"]), 0)
        doc = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(doc["principal"], "research-1")
        self.assertNotIn("credentials", doc)

    def test_auth_tool_creates_rotates_and_shows_file(self):
        base = self.dir / "tool-base"
        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            rc = mcp_auth.main(["init", "--seats", "research", "--principal", "alice"])
        self.assertEqual(rc, 0)
        path = base / "mcp" / "auth.json"
        self.assertTrue(path.is_file())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        first = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(first["principal"], "alice")
        self.assertEqual(first["seats"], ["research"])
        self.assertGreaterEqual(len(first["token"]), 16)
        self.assertIn(first["token"], out.getvalue())
        with mock.patch.object(config, "BASE", base), redirect_stdout(StringIO()):
            self.assertEqual(mcp_auth.main(["init"]), 1, "默认不能静默覆盖已有凭证")
            self.assertEqual(mcp_auth.main(["init", "--seats", "none", "--rotate"]), 0)
        second = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotEqual(second["token"], first["token"])
        self.assertEqual(second["seats"], [])
        out = StringIO()
        with mock.patch.object(config, "BASE", base), redirect_stdout(out):
            self.assertEqual(mcp_auth.main(["show"]), 0)
        self.assertIn("（只读）", out.getvalue())
        self.assertNotIn(second["token"], out.getvalue())


class ProtocolAndAuth(_McpEnv):
    def test_health_is_unauthenticated_and_reports_contract(self):
        status, data, _ = self._request("GET", "/health")
        self.assertEqual(status, 200)
        body = json.loads(data.decode("utf-8"))
        self.assertTrue(body["ok"])
        self.assertEqual(body["service"], mcp.SERVICE_NAME)
        self.assertEqual(body["contract_version"], mcp.CONTRACT_VERSION)
        self.assertTrue(body["mcp"]["enabled"])
        self.assertEqual(body["mcp"]["endpoint"], "/mcp")
        self.assertNotIn(TOKEN, data.decode("utf-8"))

    def test_disabled_mcp_returns_503_but_health_still_works(self):
        self._use_server(None)
        status, body, _ = self._post_raw({"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                         auth=None)
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "mcp_not_configured")
        health_status, health_data, _ = self._request("GET", "/health")
        self.assertEqual(health_status, 200)
        self.assertFalse(json.loads(health_data.decode())["mcp"]["enabled"])

    def test_bearer_required_before_jsonrpc(self):
        payload = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        for auth in (None, "wrong-token-0123456789", ""):
            status, body, headers = self._post_raw(payload, auth=auth)
            self.assertEqual(status, 401)
            self.assertEqual(body["error"], "unauthorized")
            self.assertIn("Bearer", headers.get("www-authenticate", ""))
        status, body, _ = self._post_raw(payload)
        self.assertEqual(status, 200)
        self.assertEqual(body, {"jsonrpc": "2.0", "id": 1, "result": {}})

    def test_initialize_negotiates_protocol_and_notification_is_202(self):
        status, body = self._rpc("initialize", {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1"},
        })
        self.assertEqual(status, 200)
        result = body["result"]
        self.assertEqual(result["protocolVersion"], "2025-06-18")
        self.assertEqual(result["serverInfo"]["name"], mcp.SERVICE_NAME)
        self.assertIn("tools", result["capabilities"])
        self.assertIn("resources", result["capabilities"])
        self.assertEqual(result["capabilities"]["tools"]["listChanged"], False)

        status, body = self._rpc("initialize", {"protocolVersion": "2099-01-01"})
        self.assertEqual(status, 200)
        self.assertEqual(body["result"]["protocolVersion"], mcp.LATEST_PROTOCOL_VERSION)

        notif = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        status, body, _ = self._post_raw(notif)
        self.assertEqual(status, 202)
        self.assertEqual(body, b"")

    def test_http_hardening_and_protocol_errors(self):
        status, data, _ = self._request("GET", "/mcp")
        self.assertEqual(status, 405)
        self.assertEqual(json.loads(data.decode())["error"], "method_not_allowed")
        status, data, headers = self._request("PUT", "/mcp")
        self.assertEqual(status, 405)
        self.assertEqual(headers.get("allow"), "POST")

        payload = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        status, body, _ = self._post_raw(payload, headers={"Content-Type": "text/plain"})
        self.assertEqual(status, 415)
        self.assertEqual(body["error"], "unsupported_media_type")
        status, body, _ = self._post_raw(
            payload, headers={"MCP-Protocol-Version": "2099-01-01"})
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], -32600)
        status, body, _ = self._post_raw(
            payload, headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        status, body, _ = self._post_raw(
            payload, headers={"Origin": f"http://127.0.0.1:{self.port}"})
        self.assertEqual(status, 200)
        status, body, _ = self._post_raw(b"{not-json")
        self.assertEqual(status, 400)
        self.assertEqual(body["error"]["code"], -32700)
        status, body, _ = self._post_raw({"jsonrpc": "2.0", "id": 1, "method": "ping"},
                                         headers={"MCP-Protocol-Version": "2025-06-18"})
        self.assertEqual(status, 200)

    def test_unknown_method_and_jsonrpc_batch(self):
        status, body = self._rpc("does/not/exist")
        self.assertEqual(status, 200)
        self.assertEqual(body["error"]["code"], -32601)
        batch = [
            {"jsonrpc": "2.0", "id": "a", "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": "b", "method": "tools/list"},
        ]
        status, body, _ = self._post_raw(batch)
        self.assertEqual(status, 200)
        self.assertEqual([r["id"] for r in body], ["a", "b"])
        status, body, _ = self._post_raw([{"jsonrpc": "2.0",
                                           "method": "notifications/initialized"}])
        self.assertEqual(status, 202)
        status, body, _ = self._post_raw([])
        self.assertEqual(status, 400)

    def test_tools_list_is_strict_and_complete(self):
        status, body = self._rpc("tools/list")
        self.assertEqual(status, 200)
        tools = body["result"]["tools"]
        names = [t["name"] for t in tools]
        self.assertEqual(len(names), len(set(names)))
        expected = {
            "studio_status", "studio_goals", "studio_next", "studio_reviewable",
            "studio_board",
            "studio_show", "studio_state", "studio_guide", "studio_records",
            "studio_raw_list", "studio_raw_text", "studio_docs",
            "studio_capture", "studio_verify",
            "studio_verify_batch", "studio_review", "studio_set", "studio_append",
            "studio_append_batch", "studio_add", "studio_amend", "studio_decide",
            "studio_publish",
        }
        self.assertEqual(set(names), expected)
        for tool in tools:
            schema = tool["inputSchema"]
            self.assertEqual(schema["type"], "object")
            self.assertIs(schema["additionalProperties"], False)
            self.assertTrue(tool["description"])
            self.assertIsInstance(tool["annotations"]["readOnlyHint"], bool)
            for key in schema.get("required", []):
                self.assertIn(key, schema["properties"])
            for prop in schema["properties"].values():
                self.assertIn("type", prop)
        read_only = {t["name"] for t in tools if t["annotations"]["readOnlyHint"]}
        self.assertTrue({"studio_status", "studio_next", "studio_records",
                         "studio_raw_text", "studio_docs"} <= read_only)
        self.assertNotIn("studio_verify", read_only)
        self.assertNotIn("studio_publish", read_only)

    def test_resources_list_and_read(self):
        status, body = self._rpc("resources/list")
        self.assertEqual(status, 200)
        uris = {r["uri"] for r in body["result"]["resources"]}
        self.assertEqual(uris, {"studio://status", "studio://schema/manifest",
                                "studio://schema/enums", "studio://guide/field-notes"})
        for uri in uris:
            status, body = self._rpc("resources/read", {"uri": uri})
            self.assertEqual(status, 200, body)
            content = body["result"]["contents"][0]
            self.assertEqual(content["uri"], uri)
            json.loads(content["text"])  # 必须是合法 JSON
        status, body = self._rpc("resources/read", {"uri": "studio://missing"})
        self.assertEqual(status, 200)
        self.assertEqual(body["error"]["code"], -32002)
        status, body = self._rpc("resources/templates/list")
        self.assertEqual(status, 200)
        self.assertEqual(body["result"], {"resourceTemplates": []})


class ReadTools(_McpEnv):
    def test_status_matches_application_service(self):
        result, payload = self._tool("studio_status")
        self.assertFalse(result["isError"])
        self.assertTrue(payload["ok"])
        svc = StudioService(Actor("tester", ("technical", "research", "macro")))
        self.assertEqual(payload["data"], svc.status())
        self.assertIn("evidence", payload["data"])
        self.assertEqual(
            set(payload["data"]["evidence"]["by_tier"]),
            {"capability", "holder", "company"},
        )

    def test_goals_are_wrapped_as_mcp_tools(self):
        _, payload = self._tool("studio_goals", {"seat": "technical"})
        data = payload["data"]
        self.assertEqual(data["interface"], "mcp")
        self.assertEqual(data["allowed_seats"], ["technical", "research", "macro"])
        self.assertEqual(data["actor_id"], "tester")
        self.assertTrue(data["goals"])
        for goal in data["goals"]:
            self.assertTrue(goal["commands"], goal["goal_id"])
            for cmd in goal["commands"]:
                self.assertTrue(cmd.startswith("studio_"), cmd)
                self.assertNotIn("python3", cmd)
        _, review = self._tool("studio_goals", {"seat": "macro"})
        names = {cmd for g in review["data"]["goals"] for cmd in g["commands"]}
        self.assertIn("studio_review", names)
        self.assertNotIn("studio_verify", names)

        _, board = self._tool("studio_board", {"seat": "technical", "specialty": "memory"})
        bdata = board["data"]
        self.assertEqual(len(bdata["slices"]), 1)
        self.assertEqual(bdata["slices"][0]["specialty"], "memory")
        self.assertEqual(bdata["slices"][0]["expert_type"], "technical")
        self.assertTrue(bdata["unattributed"])

    def test_next_show_guide_records(self):
        _, payload = self._tool("studio_next", {"limit": 2})
        data = payload["data"]
        self.assertEqual(len(data["items"]), 2)
        self.assertGreaterEqual(data["pending"], 2)
        self.assertGreaterEqual(int(data["items"][0]["priority"]),
                                int(data["items"][1]["priority"]))

        _, shown = self._tool("studio_show", {"ref_id": "E001"})
        self.assertEqual(shown["data"]["tier"], "company")
        self.assertTrue(shown["data"]["in_queue"])
        self.assertEqual(shown["data"]["record"]["id"], "E001")

        result, missing = self._tool("studio_show", {"ref_id": "NOPE"})
        self.assertTrue(result["isError"])
        self.assertEqual(missing["error"]["code"], "NOT_FOUND")

        _, guide = self._tool("studio_guide", {"key": "edges.strength"})
        self.assertEqual(guide["data"]["kind"], "note")
        self.assertIn("guidance", guide["data"])
        _, spec = self._tool("studio_guide", {"key": "edges.strength_basis"})
        self.assertEqual(spec["data"]["spec"]["type"], "str")
        _, listing = self._tool("studio_guide", {})
        self.assertIn("keys", listing["data"])

        _, records = self._tool("studio_records",
                                {"table": "nodes", "query": "asml", "limit": 10})
        self.assertEqual(records["data"]["total"], 1)
        self.assertEqual(records["data"]["rows"][0]["id"], "asml")

    def test_invalid_params_use_jsonrpc_error(self):
        status, body = self._rpc("tools/call", {"name": "studio_show", "arguments": {}})
        self.assertEqual(status, 200)
        self.assertEqual(body["error"]["code"], -32602)
        status, body = self._rpc("tools/call", {"name": "no_such_tool", "arguments": {}})
        self.assertEqual(status, 200)
        self.assertEqual(body["error"]["code"], -32602)
        status, body = self._rpc("tools/call", {"name": "studio_status",
                                                "arguments": {"bogus": 1}})
        self.assertEqual(body["error"]["code"], -32602)
        status, body = self._rpc("tools/call", {"name": "studio_records",
                                                "arguments": {"table": "not_a_table"}})
        self.assertEqual(body["error"]["code"], -32602)

    def test_blind_reviewable_does_not_leak_original_verdict(self):
        _, payload = self._tool("studio_reviewable", {"seat": "macro", "limit": 5})
        data = payload["data"]
        self.assertTrue(data["blind"])
        for item in data["items"]:
            for leaked in ("verdict", "note", "reason", "evidence_excerpt"):
                self.assertNotIn(leaked, item)

    def test_raw_read_is_chunked_and_never_leaks_path(self):
        text = "披露原文：NVIDIA 依赖 TSMC 制造绝大部分晶圆。\n" * 30
        rid = self._capture_text(text)
        _, listed = self._tool("studio_raw_list", {"limit": 10})
        item = next(x for x in listed["data"]["items"] if x["id"] == rid)
        self.assertNotIn("path", item)
        self.assertEqual(item["captured_by"], "research")

        _, chunk = self._tool("studio_raw_text", {"raw_id": rid, "offset": 4, "max_chars": 20})
        data = chunk["data"]
        self.assertEqual(data["raw_id"], rid)
        self.assertEqual(len(data["text"]), 20)
        self.assertEqual(data["offset"], 4)
        self.assertTrue(data["truncated"])
        self.assertGreater(data["total_length"], 20)

        result, missing = self._tool("studio_raw_text", {"raw_id": "R-0000000000000000"})
        self.assertTrue(result["isError"])
        self.assertEqual(missing["error"]["code"], "RAW_REJECTED")

    def test_docs_lists_metadata_and_reads_full_body(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "b.md").write_text(
                "---\ntitle: 第二篇\ncategory: 技术\norder: 2\nsummary: 摘要 B\n---\n\nB 正文\n\n",
                encoding="utf-8",
            )
            (root / "a.md").write_text(
                "---\ncategory: 技术\norder: 1\n---\n# 首篇\n\nA 正文\n",
                encoding="utf-8",
            )
            with mock.patch.object(config, "DOCS", root):
                _, listed = self._tool("studio_docs")
                data = listed["data"]
                self.assertEqual(data["total"], 2)
                # 与 docs.export 同一稳定排序：按 (category, order, id)
                self.assertEqual([x["id"] for x in data["items"]], ["a", "b"])
                for item in data["items"]:
                    self.assertNotIn("body", item)
                    self.assertIn("body_length", item)
                _, got = self._tool("studio_docs", {"doc_id": "b"})
                doc = got["data"]["doc"]
                self.assertEqual(doc["title"], "第二篇")
                self.assertIn("B 正文", doc["body"])
                self.assertEqual(doc["summary"], "摘要 B")
                result, missing = self._tool("studio_docs", {"doc_id": "nope"})
                self.assertTrue(result["isError"])
                self.assertEqual(missing["error"]["code"], "NOT_FOUND")


class WriteTools(_McpEnv):
    def test_review_requires_independent_authenticated_actor(self):
        ref = self._pending_company()
        result, held = self._tool("studio_verify", {
            "ref_id": ref, "tier": "company", "decision": "hold",
            "reviewer": "核验人A", "seat": "research",
        })
        self.assertFalse(result["isError"], held)
        result, same_actor = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "structural",
            "verdict": "uphold", "reason": "自复核", "seat": "macro",
        })
        self.assertTrue(result["isError"], same_actor)
        self.assertEqual(same_actor["error"]["code"], "CONTENT_REJECTED")
        self.assertIn("不得是原结论作者", same_actor["error"]["message"])
        self.assertEqual(tables.read_table("reviews"), [])

        self._use_server(McpConfig(
            token=TOKEN, allowed_seats=("technical", "research", "macro"),
            principal="reviewer",
        ))
        result, independent = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "structural",
            "verdict": "uphold", "reason": "结构自洽", "seat": "macro",
        })
        self.assertFalse(result["isError"], independent)
        self.assertEqual(tables.read_table("reviews")[-1]["reviewer"], "reviewer")

        self._use_server(McpConfig(
            token=TOKEN, allowed_seats=("research",), principal="unregistered-actor",
        ))
        result, ghost = self._tool("studio_verify", {
            "ref_id": self._pending_company(), "tier": "company", "decision": "hold",
            "reviewer": "Ghost", "seat": "research",
        })
        self.assertTrue(result["isError"], ghost)
        self.assertEqual(ghost["error"]["code"], "CONTENT_REJECTED")
        self.assertIn("尚未", ghost["error"]["message"])

    def test_second_credential_submits_independent_review_while_author_token_is_blocked(self):
        self._use_server(McpConfig(credentials=(
            McpCredential(token=TOKEN, principal="research-1", allowed_seats=("research",)),
            McpCredential(token=TOKEN2, principal="macro-1", allowed_seats=("macro",)),
        )))
        status, _, _ = self._post_raw(
            {"jsonrpc": "2.0", "id": 1, "method": "ping"}, auth="wrong-token-0123456789")
        self.assertEqual(status, 401)
        ref = self._pending_company()
        before_reviews = tables.read_table("reviews")
        result, held = self._tool("studio_verify", {
            "ref_id": ref, "tier": "company", "decision": "hold",
            "reviewer": "核验人A", "seat": "research",
        }, auth=TOKEN)
        self.assertFalse(result["isError"], held)
        self.assertEqual(tables.read_table("actor_actions")[-1]["actor_id"], "research-1")

        # 作者凭证即便换 reviewer 显示名也被 actor 独立性挡住
        result, self_review = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "evidence",
            "verdict": "uphold", "reason": "自复核", "reviewer": "另一个名字",
            "seat": "research",
        }, auth=TOKEN)
        self.assertTrue(result["isError"], self_review)
        self.assertEqual(self_review["error"]["code"], "CONTENT_REJECTED")
        self.assertIn("不得是原结论作者", self_review["error"]["message"])
        self.assertEqual(tables.read_table("reviews"), before_reviews)

        # 独立 actor 凭证 principal=macro-1 可提交 structural 复核
        result, independent = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "structural",
            "verdict": "uphold", "reason": "结构自洽", "seat": "macro",
        }, auth=TOKEN2)
        self.assertFalse(result["isError"], independent)
        reviews = tables.read_table("reviews")
        self.assertEqual(len(reviews), len(before_reviews) + 1)
        self.assertEqual(reviews[-1]["reviewer"], "macro-1")
        last = tables.read_table("actor_actions")[-1]
        self.assertEqual((last["action"], last["actor_id"], last["expert_type"]),
                         ("review", "macro-1", "macro"))

    def test_capture_verify_and_publish_semantics(self):
        source = self.dir / "disclosure.txt"
        source.write_text("年报原文：NVIDIA 依赖 TSMC 制造绝大部分晶圆。", encoding="utf-8")
        result, captured = self._tool("studio_capture", {
            "target": str(source), "seat": "research",
        })
        self.assertFalse(result["isError"], captured)
        data = captured["data"]
        self.assertRegex(data["raw_id"], r"^R-[0-9a-f]{16}$")
        self.assertEqual(data["id"], data["raw_id"])
        self.assertEqual(data["captured_by"], "research")
        self.assertTrue(data["published"])
        self.assertEqual(len(self.publish_calls), 1)
        self.assertNotIn("path", data)

        ref = self._pending_company()
        before = next(r for r in tables.read_table("edges") if r["id"] == ref)
        result, rejected = self._tool("studio_verify", {
            "ref_id": ref, "tier": "company", "decision": "promote",
            "raw": "", "excerpt": "NVIDIA 依赖 TSMC 制造绝大部分晶圆",
            "reviewer": "核验人A", "seat": "research",
        })
        self.assertTrue(result["isError"])
        self.assertEqual(rejected["error"]["code"], "CONTENT_REJECTED")
        after = next(r for r in tables.read_table("edges") if r["id"] == ref)
        self.assertEqual(after, before, "被拒的 promote 不得改判断")

        result, verified = self._tool("studio_verify", {
            "ref_id": ref, "tier": "company", "decision": "promote",
            "raw": data["raw_id"], "excerpt": "NVIDIA 依赖 TSMC 制造绝大部分晶圆",
            "reviewer": "核验人B", "seat": "research",
        })
        self.assertFalse(result["isError"], verified)
        vdata = verified["data"]
        self.assertTrue(vdata["published"])
        self.assertEqual(vdata["rebuilt"], ["derived.build"])
        self.assertEqual(len(self.publish_calls), 2)
        row = next(r for r in tables.read_table("edges") if r["id"] == ref)
        self.assertIn("NVIDIA 依赖 TSMC 制造绝大部分晶圆", row["note"])
        self.assertIn(data["raw_id"], row["note"])
        links = [x for x in tables.read_table("evidence_links") if x["ref_id"] == ref]
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0]["raw_id"], data["raw_id"])
        self.assertEqual(links[0]["seat"], "research")

    def test_set_amend_decide_review_batch(self):
        result, written = self._tool("studio_set", {
            "table": "edges", "row_id": "E001",
            "values": {"strength": "90%", "strength_basis": "10-K FY2025"},
            "seat": "research",
        })
        self.assertFalse(result["isError"], written)
        self.assertTrue(written["data"]["published"])
        row = next(r for r in tables.read_table("edges") if r["id"] == "E001")
        self.assertEqual(row["strength"], "90%")

        result, dup = self._tool("studio_set", {
            "table": "edges", "row_id": "E001", "values": {"strength": "95%"},
            "seat": "research",
        })
        self.assertTrue(result["isError"])
        self.assertEqual(dup["error"]["code"], "CONTENT_REJECTED")
        self.assertIn("amend", dup["error"]["message"])

        result, amended = self._tool("studio_amend", {
            "table": "edges", "row_id": "E001", "values": {"strength": "95%"},
            "reason": "更新年报披露", "seat": "research",
        })
        self.assertFalse(result["isError"], amended)
        am = tables.read_table("amendments")
        self.assertEqual(len(am), 1)
        self.assertEqual(am[0]["old_value"], "90%")
        self.assertEqual(am[0]["new_value"], "95%")
        self.assertEqual(am[0]["amended_by"], "tester", "by 缺省应绑定已认证主体")

        # 候选判决：reject 无需落点
        cands = tables.read_table("capability_candidates")
        if cands:
            cand_id = cands[0]["cand_id"]
            result, decided = self._tool("studio_decide", {
                "cand_id": cand_id, "decision": "reject",
                "note": "不构成独立能力", "seat": "technical", "specialty": "memory",
            })
            self.assertFalse(result["isError"], decided)
            row_c = next(r for r in tables.read_table("capability_candidates")
                         if r["cand_id"] == cand_id)
            self.assertEqual(row_c["decision"], "reject")

        # 复核：先核验出结论（hold 即可），再由宏观 structural 追加意见
        ref = self._pending_company()
        result, held = self._tool("studio_verify", {
            "ref_id": ref, "tier": "company", "decision": "hold",
            "reviewer": "核验人A", "seat": "research",
        })
        self.assertFalse(result["isError"], held)
        # 独立复核必须换 actor（MCP 由凭证 principal 绑定）：切到 reviewer 凭证
        self._use_server(McpConfig(
            token=TOKEN, allowed_seats=("technical", "research", "macro"),
            principal="reviewer",
        ))
        result, ok_review = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "structural",
            "verdict": "uphold", "reason": "结构自洽", "seat": "macro",
        })
        self.assertFalse(result["isError"], ok_review)
        reviews = tables.read_table("reviews")
        self.assertEqual(reviews[-1]["scope"], "structural")
        self.assertEqual(reviews[-1]["reviewer"], "reviewer", "reviewer 缺省应绑定主体")

        result, bad_review = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "structural",
            "verdict": "uphold", "reason": "越权复核", "seat": "research",
        })
        self.assertTrue(result["isError"])
        self.assertEqual(bad_review["error"]["code"], "CONTENT_REJECTED")

        # technical scope 必须带 specialty（领域包专长枚举），不能沿用旧的 domain 字段
        result, no_spec = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "technical", "verdict": "uphold",
            "reason": "缺专长", "seat": "technical",
        })
        self.assertTrue(result["isError"], no_spec)
        self.assertEqual(no_spec["error"]["code"], "CONTENT_REJECTED")
        result, tech_review = self._tool("studio_review", {
            "ref_id": ref, "tier": "company", "scope": "technical", "verdict": "uphold",
            "reason": "工艺可行", "specialty": "memory", "seat": "technical",
        })
        self.assertFalse(result["isError"], tech_review)

        # 批量核验：逐条独立成败，整批只发布一次
        ref2 = next(r["ref_id"] for r in tables.read_table("verify_queue")
                    if r.get("tier") == "company" and r["ref_id"] != ref
                    and not (r.get("decision") or "").strip())
        before_pub = len(self.publish_calls)
        result, batch = self._tool("studio_verify_batch", {
            "seat": "research",
            "items": [
                {"ref_id": ref2, "tier": "company", "decision": "hold",
                 "reviewer": "核验人C"},
                {"ref_id": "E003", "tier": "company", "decision": "hold",
                 "reviewer": "核验人D", "seat": "technical"},
            ],
        })
        self.assertFalse(result["isError"], batch)
        bdata = batch["data"]
        self.assertEqual(bdata["submitted"], 2)
        self.assertEqual(bdata["succeeded"], 1)
        self.assertFalse(bdata["all_succeeded"])
        self.assertEqual(len(bdata["results"]), 2)
        self.assertTrue(bdata["results"][0]["ok"])
        self.assertFalse(bdata["results"][1]["ok"])
        self.assertTrue(bdata["published"])
        self.assertEqual(len(self.publish_calls), before_pub + 1)

        # 批量追加：同样整批只发布一次，失败项带原因
        result, appended = self._tool("studio_append_batch", {
            "seat": "research",
            "items": [
                {"table": "status_log", "date": "2026-12-18", "edge_id": "E003",
                 "status": "tight", "trigger": "测试状态", "source_url": "", "note": "MCP 测试"},
                {"table": "not_appendable", "id": "X"},
            ],
        })
        self.assertFalse(result["isError"], appended)
        adata = appended["data"]
        self.assertEqual(adata["succeeded"], 1)
        self.assertFalse(adata["all_succeeded"])
        self.assertEqual(len(tables.read_table("status_log")), 2)

    def test_explicit_publish_and_token_scope(self):
        result, published = self._tool("studio_publish")
        self.assertFalse(result["isError"], published)
        self.assertTrue(published["data"]["published"])
        self.assertEqual(published["data"]["rebuilt"], ["derived.build"])

        # 只授予 research 的凭证：读可以，写 technical 被服务端拒绝
        self._use_server(McpConfig(token=TOKEN, allowed_seats=("research",),
                                   principal="research-only"))
        result, status = self._tool("studio_status")
        self.assertFalse(result["isError"])
        self.assertTrue(status["ok"])
        result, denied = self._tool("studio_set", {
            "table": "edges", "row_id": "E001",
            "values": {"strength": "90%", "strength_basis": "x"}, "seat": "technical",
        })
        self.assertTrue(result["isError"])
        self.assertEqual(denied["error"]["code"], "FORBIDDEN_SEAT")
        result, capture_denied = self._tool("studio_capture", {
            "target": str(self.dir / "x.txt"), "seat": "technical",
        })
        self.assertTrue(result["isError"])
        self.assertEqual(capture_denied["error"]["code"], "FORBIDDEN_SEAT")
        result, allowed = self._tool("studio_set", {
            "table": "edges", "row_id": "E001",
            "values": {"strength": "90%", "strength_basis": "x"}, "seat": "research",
        })
        self.assertFalse(result["isError"], allowed)

        # 只读凭证：读工具可用，一切写工具/发布被拒
        self._use_server(McpConfig(token=TOKEN, allowed_seats=(), principal="reader"))
        result, status = self._tool("studio_status")
        self.assertFalse(result["isError"])
        result, denied = self._tool("studio_publish")
        self.assertTrue(result["isError"])
        self.assertEqual(denied["error"]["code"], "FORBIDDEN_SEAT")
        result, denied = self._tool("studio_verify", {
            "ref_id": self._pending_company(), "decision": "hold",
            "reviewer": "r", "seat": "research",
        })
        self.assertTrue(result["isError"])
        self.assertEqual(denied["error"]["code"], "FORBIDDEN_SEAT")

    def test_oversized_body_rejected(self):
        self._use_server(McpConfig(
            token=TOKEN, allowed_seats=("research",), principal="tester", max_body_bytes=1024,
        ))
        big = {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": {"x": "a" * 2000}}
        status, _, _ = self._post_raw(big)
        self.assertEqual(status, 413)


class ServeSameServer(_McpEnv):
    """MCP 与前端 API 共用同一个服务端进程与监听端口。"""

    def test_frontend_ping_and_mcp_on_same_port(self):
        status, data, _ = self._request("GET", "/api/ping")
        self.assertEqual(status, 200)
        ping = json.loads(data.decode())
        self.assertEqual(ping["mode"], "local")
        self.assertTrue(ping["mcp"])
        self.assertTrue(ping["write_requires_token"])
        status, body = self._rpc("ping")
        self.assertEqual(status, 200)
        self.assertEqual(body["result"], {})

    def test_ping_reports_mcp_disabled_and_legacy_write_endpoints_are_gone(self):
        # 旧前端写接口直接调用 content.*、无认证自报 actor；已移除，所有写只走 /mcp。
        for path, payload in (
            ("/api/verify", {"edge_id": "E001", "actor": "local-editor", "seat": "research",
                             "decision": "hold", "reviewer": "local-editor"}),
            ("/api/review", {"ref_id": "E001", "actor": "local-editor", "seat": "research"}),
        ):
            status, body, _ = self._request(
                "POST", path,
                body=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 404, (path, body))
            data = json.loads(body.decode("utf-8"))
            self.assertFalse(data["ok"])
            self.assertIn("/mcp", data["error"])

    def test_frontend_human_write_uses_same_mcp_bearer_and_actor_binding(self):
        # 人的写入没有独立后端：同一 /mcp 工具 + Bearer 凭证；
        # 缺 token 401，凭证 principal 绑定 actor_id，表单不再自报 actor。
        before = tables.read_table("nodes")
        status, body, headers = self._request(
            "POST", "/mcp",
            body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": "studio_set", "arguments": {
                                 "table": "nodes", "row_id": "asml",
                                 "values": {"note": "x"}, "seat": "research",
                                 "actor": "local-editor"}}}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 401, body)
        self.assertIn("www-authenticate", headers)
        self.assertEqual(tables.read_table("nodes"), before)

        # 带有效凭证但传未知参数 actor（旧表单字段）→ 严格 schema 拒绝，不会自报身份。
        status, body = self._rpc("tools/call", {
            "name": "studio_set",
            "arguments": {"table": "nodes", "row_id": "asml", "values": {"note": "x"},
                          "seat": "research", "actor": "local-editor"},
        })
        self.assertEqual(status, 200)
        self.assertIn("error", body)
        self.assertEqual(body["error"]["code"], -32602)
        self.assertEqual(tables.read_table("nodes"), before)

        # 同一凭证 + 工具正常写回：principal=tester 必须是测试 actor（tester 有 research 指派）。
        result, payload = self._tool("studio_set", {
            "table": "nodes", "row_id": "asml", "values": {"note": "来自前端的写入"},
            "seat": "research",
        })
        self.assertFalse(result["isError"])
        self.assertTrue(payload["data"]["published"])
        row = next(r for r in tables.read_table("nodes") if r["id"] == "asml")
        self.assertEqual(row["note"], "来自前端的写入")
        action = tables.read_table("actor_actions")[-1]
        self.assertEqual(action["actor_id"], "tester")
        self.assertEqual(action["action"], "set")


class ServiceSemantics(_McpEnv):
    def test_prod_readonly_guard_maps_to_env_readonly_code(self):
        # prod 只读守卫不是内容规则错误：必须给稳定独立码，agent 才知道是环境拒绝而非内容被拒。
        with self.assertRaises(StudioError) as ctx:
            studio._translate(lambda: (_ for _ in ()).throw(
                config.ProdReadOnlyError("prod 策展数据只读")))
        self.assertEqual(ctx.exception.code, "ENV_READONLY")

    def test_publish_failure_does_not_fail_successful_write(self):
        def failing_publish(_svc):
            raise StudioError("PUBLISH_FAILED", "web.export 失败")

        with mock.patch.object(StudioService, "_publish_locked", failing_publish):
            svc = StudioService(Actor("tester", ("research",)))
            got = svc.set_fields("nodes", "asml", {"note": "写成功但发布失败"},
                                 "research")
        self.assertIn("message", got)
        self.assertFalse(got["published"])
        self.assertIn("web.export", got["publish_error"])
        row = next(r for r in tables.read_table("nodes") if r["id"] == "asml")
        self.assertEqual(row["note"], "写成功但发布失败")
        # 被拒的二次 promote 等由 content 层保证；这里确认结果仍可读回
        self.assertEqual(svc.status()["candidates"]["total"],
                         len(tables.read_table("capability_candidates")))

    def test_explicit_publish_runs_whitelist_chain(self):
        caps = {cid: mock.Mock(title=f"标题 {cid}") for cid in config.PUBLISH_CHAIN}
        with mock.patch.object(registry, "load", return_value=caps), \
                mock.patch.object(runner, "run_one", return_value=True) as run_one, \
                mock.patch.object(studio.store, "ensure_layout"), \
                mock.patch.object(studio, "_preview_url", return_value=""), \
                mock.patch.object(StudioService, "_publish_locked",
                                  self._real_publish_locked):
            got = StudioService(Actor("tester", ("technical",))).publish()
        self.assertTrue(got["published"])
        self.assertEqual(got["rebuilt"], list(config.PUBLISH_CHAIN))
        self.assertEqual(run_one.call_count, len(config.PUBLISH_CHAIN))
        self.assertEqual(set(got["titles"]), set(config.PUBLISH_CHAIN))

    def test_actor_without_seat_cannot_write(self):
        svc = StudioService(Actor("reader", ()))
        with self.assertRaises(StudioError) as ctx:
            svc.set_fields("nodes", "asml", {"note": "x"}, "research")
        self.assertEqual(ctx.exception.code, "FORBIDDEN_SEAT")
        with self.assertRaises(StudioError) as ctx:
            svc.publish()
        self.assertEqual(ctx.exception.code, "FORBIDDEN_SEAT")


if __name__ == "__main__":
    unittest.main()
