"""Studio 服务端的 MCP 协议层：Streamable HTTP + JSON-RPC 2.0，零第三方依赖。

MCP 是工作台服务端（`ic.serve`）的一个交界面，与前端同级；不单独起进程、不另设端口。
`ic.serve` 负责 HTTP 监听、路由 `/mcp` 与 `/health`、Bearer 校验与请求体限制；本模块只做：

- 协议：`initialize` / `ping` / `tools/*` / `resources/*`，JSON-RPC 2.0。
- 工具契约：`tools/list` 是唯一工具清单，严格 inputSchema，未知参数拒绝。
- 应用调用：读/写工具全部转交 `ic.studio.StudioService`，业务规则仍在 `ic/content.py`。
- 凭证配置：`McpConfig.load()` 从环境变量或数据根 `mcp/auth.json` 读取令牌、主体与席位；
  支持多凭证 `credentials` 数组，使不同 actor（如独立复核人）各自持有独立 Bearer 凭证。

凭证明细：
- `IC_MCP_TOKEN`（或 `IC_MCP_TOKEN_FILE`）直接提供令牌；`IC_MCP_SEATS` 指定允许的
  写席位（`technical,research,macro` / `all`；留空=只读）。`IC_MCP_PRINCIPAL` 是已认证主体。
- 无环境变量时读取 `<IC_DATA_ROOT>/<env>/mcp/auth.json`：
  单凭证 `{"token": "...", "principal": "...", "seats": ["technical", "research"]}`，
  或多凭证 `{"credentials": [{"token": "...", "principal": "...", "seats": [...]}, ...]}`。
  凭证文件不在代码仓内，建议 `chmod 600`；该数据根/环境未配置时 `/mcp` 返回 503，
  前端与其他服务照常工作。
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import config, content, seats, store, tables
from . import studio as studio_ops
from .studio import Actor, StudioError, StudioService

LOG = logging.getLogger("ic.mcp")

SERVICE_NAME = "industrychain-studio"
SERVICE_TITLE = "IndustryChain Studio"
SERVICE_VERSION = "0.1.0"
CONTRACT_VERSION = studio_ops.CONTRACT_VERSION
LATEST_PROTOCOL_VERSION = "2025-06-18"
PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26")
DEFAULT_MAX_BODY_BYTES = 8 * 1024 * 1024
MIN_TOKEN_LENGTH = 16
MAX_BATCH_ITEMS = studio_ops.MAX_BATCH_ITEMS
AUTH_FILE_REL = ("mcp", "auth.json")

INSTRUCTIONS = (
    "IndustryChain Studio 内容工作台（外部 MCP 服务）。先 tools/list 发现工具，"
    "再用 tools/call 调用。所有读工具需有效 Bearer 凭证；写工具还要求凭证被授予对应 "
    "seat 参数（技术=technical / 行研=research / 宏观=macro）。写回成功后默认自动发布，"
    "返回 published 与 publish_error 分离；批量逐条独立成败。复核前先 reviewable，"
    "不要用 show 查看原结论；复核只用 review 追加意见，禁止用 verify 覆盖他人结论。"
)


class McpConfigError(Exception):
    """MCP 凭证/配置缺失或非法：启动时报错，不静默禁用或放宽权限。"""


@dataclass(frozen=True)
class McpCredential:
    """一条 MCP Bearer 凭证：令牌绑定一个已认证主体与可写席位上限。"""

    token: str
    principal: str = "mcp-editor"
    allowed_seats: tuple[str, ...] = ()


def _validate_principal(principal: str, source: str) -> str:
    p = str(principal or "").strip()
    if not p:
        raise McpConfigError(f"{source} 的 principal 不能为空")
    if len(p) > 120 or any(ord(c) < 32 for c in p):
        raise McpConfigError(f"{source} 的 MCP principal 必须是 1-120 字符的可见文本")
    return p


def _check_unique_credentials(creds: tuple[McpCredential, ...] | list[McpCredential],
                              source: str) -> None:
    seen_tokens: set[str] = set()
    seen_principals: set[str] = set()
    for cred in creds:
        if cred.token in seen_tokens:
            raise McpConfigError(f"{source} 含重复令牌（每条凭证必须有独立 token）")
        if cred.principal in seen_principals:
            raise McpConfigError(
                f"{source} 含重复 principal {cred.principal!r}（一个 actor 只保留一条凭证，轮换请替换）"
            )
        seen_tokens.add(cred.token)
        seen_principals.add(cred.principal)


def parse_auth_payload(raw: Any, source: str) -> tuple[McpCredential, ...]:
    """解析 MCP 凭证文件：兼容单凭证旧格式与多凭证 credentials 数组。"""
    if not isinstance(raw, dict):
        raise McpConfigError(f"{source} 顶层必须是对象")
    if "credentials" in raw:
        mixed = sorted(set(raw) & {"token", "principal", "seats"})
        unknown = sorted(set(raw) - {"credentials", "token", "principal", "seats"})
        if mixed:
            raise McpConfigError(
                f"{source} 不能同时使用 credentials 与单凭证字段 {mixed}"
            )
        if unknown:
            raise McpConfigError(f"{source} 含未知字段：{unknown}")
        items = raw.get("credentials")
        if not isinstance(items, list) or not items:
            raise McpConfigError(f"{source} 的 credentials 必须是非空数组")
        creds: list[McpCredential] = []
        for i, item in enumerate(items):
            where = f"{source} credentials[{i}]"
            if not isinstance(item, dict):
                raise McpConfigError(f"{where} 必须是对象")
            extra = sorted(set(item) - {"token", "principal", "seats"})
            if extra:
                raise McpConfigError(f"{where} 含未知字段：{extra}")
            token = McpConfig._validate_token(str(item.get("token") or ""), where)
            if not str(item.get("principal") or "").strip():
                raise McpConfigError(f"{where} 缺少 principal（已认证主体不得留空）")
            principal = _validate_principal(str(item.get("principal") or ""), where)
            allowed = McpConfig.parse_seat_list(item.get("seats"), where)
            creds.append(McpCredential(
                token=token, principal=principal, allowed_seats=allowed,
            ))
        _check_unique_credentials(creds, source)
        return tuple(creds)

    unknown_keys = sorted(set(raw) - {"token", "principal", "seats"})
    if unknown_keys:
        raise McpConfigError(f"{source} 含未知字段：{unknown_keys}")
    token = McpConfig._validate_token(str(raw.get("token") or ""), source)
    principal = _validate_principal(
        str(raw.get("principal") or "").strip() or "mcp-editor", source
    )
    allowed = McpConfig.parse_seat_list(raw.get("seats"), source)
    return (McpCredential(token=token, principal=principal, allowed_seats=allowed),)


@dataclass(frozen=True)
class McpConfig:
    # 单凭证字段保留给环境变量入口与既有调用；多凭证时用 credentials。
    token: str = ""
    allowed_seats: tuple[str, ...] = ()
    principal: str = "mcp-editor"
    max_body_bytes: int = DEFAULT_MAX_BODY_BYTES
    allowed_origins: tuple[str, ...] | None = None
    credentials: tuple[McpCredential, ...] = ()

    @staticmethod
    def _validate_token(token: str, source: str) -> str:
        token = str(token or "").strip()
        if not token:
            raise McpConfigError(f"{source} 的令牌为空")
        if len(token) < MIN_TOKEN_LENGTH:
            raise McpConfigError(f"{source} 的令牌太短：至少 {MIN_TOKEN_LENGTH} 个字符")
        if any(ord(c) < 32 for c in token):
            raise McpConfigError(f"{source} 的令牌不能包含控制字符")
        return token

    @staticmethod
    def parse_seat_list(raw: Any, source: str) -> tuple[str, ...]:
        known = seats.content_seats()
        if raw is None:
            return ()
        if isinstance(raw, str):
            val = raw.strip()
            if not val or val.lower() in ("none", "readonly", "read-only"):
                return ()
            if val.lower() in ("all", "*"):
                return tuple(known)
            items = [s.strip() for s in val.split(",") if s.strip()]
        elif isinstance(raw, list):
            if any(not isinstance(s, str) for s in raw):
                raise McpConfigError(f"{source} 的 seats 必须是字符串数组")
            items = [s.strip() for s in raw if s.strip()]
        else:
            raise McpConfigError(f"{source} 的 seats 必须是字符串数组或逗号分隔字符串")
        allowed = tuple(dict.fromkeys(items))
        unknown = [s for s in allowed if s not in known]
        if unknown:
            raise McpConfigError(
                f"{source} 含未知席位 {unknown}；可选：{' / '.join(known)}，或 all / 留空（只读）"
            )
        return allowed

    def all_credentials(self) -> tuple[McpCredential, ...]:
        if self.credentials:
            return self.credentials
        if self.token:
            return (McpCredential(
                token=self.token, principal=self.principal, allowed_seats=self.allowed_seats,
            ),)
        return ()

    def authenticate(self, authorization: str) -> McpCredential | None:
        """按 Authorization 头匹配一条凭证；返回凭证绑定的 principal/seats。"""
        for cred in self.all_credentials():
            if hmac.compare_digest(authorization, f"Bearer {cred.token}"):
                return cred
        return None

    @classmethod
    def load(cls) -> McpConfig | None:
        """加载 MCP 凭证；未配置返回 None（服务端禁用 /mcp，返回 503）。

        环境变量优先：`IC_MCP_TOKEN` 或 `IC_MCP_TOKEN_FILE`（单凭证）；
        否则读数据根的 `mcp/auth.json`（单凭证旧格式或 credentials 数组）。
        配置存在但非法时抛 McpConfigError（fail-closed）。
        """
        env_token = os.environ.get("IC_MCP_TOKEN", "").strip()
        env_token_file = os.environ.get("IC_MCP_TOKEN_FILE", "").strip()
        auth_path = config.BASE / AUTH_FILE_REL[0] / AUTH_FILE_REL[1]
        single_entry: McpCredential | None = None
        multi_credentials: tuple[McpCredential, ...] = ()
        if env_token or env_token_file:
            source = "IC_MCP_TOKEN" if env_token else "IC_MCP_TOKEN_FILE"
            if env_token:
                token = env_token
            else:
                try:
                    token = store.read_text(Path(env_token_file).expanduser()).strip()
                except OSError as e:
                    raise McpConfigError(f"无法读取 IC_MCP_TOKEN_FILE：{e}") from e
            principal = _validate_principal(
                os.environ.get("IC_MCP_PRINCIPAL", "").strip() or "mcp-editor", source
            )
            allowed = cls.parse_seat_list(os.environ.get("IC_MCP_SEATS", ""), "IC_MCP_SEATS")
            single_entry = McpCredential(
                token=cls._validate_token(token, source),
                principal=principal,
                allowed_seats=allowed,
            )
        elif auth_path.is_file():
            source = str(auth_path)
            try:
                raw = store.read_json(auth_path)
            except (OSError, ValueError) as e:
                raise McpConfigError(f"无法解析 MCP 凭证文件 {auth_path}：{e}") from e
            creds = parse_auth_payload(raw, f"MCP 凭证文件 {auth_path}")
            try:
                mode_bits = auth_path.stat().st_mode & 0o077
            except OSError:
                mode_bits = 0
            if mode_bits:
                LOG.warning("MCP 凭证文件 %s 权限过宽（建议 chmod 600）", auth_path)
            if len(creds) == 1:
                single_entry = creds[0]
            else:
                multi_credentials = creds
        else:
            return None

        origin_env = os.environ.get("IC_MCP_ALLOWED_ORIGINS", "").strip()
        origins: tuple[str, ...] | None = None
        if origin_env:
            origins = tuple(o.strip() for o in origin_env.split(",") if o.strip())

        raw_max = os.environ.get("IC_MCP_MAX_BODY_BYTES", "").strip()
        max_body = DEFAULT_MAX_BODY_BYTES
        if raw_max:
            try:
                max_body = int(raw_max)
            except ValueError as e:
                raise McpConfigError(
                    f"IC_MCP_MAX_BODY_BYTES 必须是正整数：{raw_max!r}"
                ) from e
            if max_body < 1024:
                raise McpConfigError("IC_MCP_MAX_BODY_BYTES 至少 1024")
        if multi_credentials:
            return cls(credentials=multi_credentials, max_body_bytes=max_body,
                       allowed_origins=origins)
        assert single_entry is not None
        return cls(token=single_entry.token, allowed_seats=single_entry.allowed_seats,
                   principal=single_entry.principal, max_body_bytes=max_body,
                   allowed_origins=origins)

# ------------------------------------------------------------------ JSON-RPC / MCP

class RpcError(Exception):
    def __init__(self, code: int, message: str, data: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


class ToolArgsError(Exception):
    """工具参数不符合 schema：按 JSON-RPC Invalid params (-32602) 返回。"""


def _rpc_result(msg_id: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _rpc_error(msg_id: Any, code: int, message: str, data: dict | None = None) -> dict:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": msg_id, "error": err}


def _tool_envelope(tool: str, data: dict) -> dict:
    return {"ok": True, "tool": tool, "data": data}


def _tool_error_envelope(tool: str, code: str, message: str) -> dict:
    return {"ok": False, "tool": tool, "error": {"code": code, "message": message}}


def _tool_result_content(payload: dict, is_error: bool) -> dict:
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return {
        "content": [{"type": "text", "text": text}],
        "structuredContent": payload,
        "isError": is_error,
    }


# ------------------------------------------------------------------ 工具 schema

def _s(desc: str, enum: list[str] | None = None, default: str | None = None) -> dict:
    d: dict[str, Any] = {"type": "string", "description": desc}
    if enum is not None:
        d["enum"] = enum
    if default is not None:
        d["default"] = default
    return d


def _i(desc: str, minimum: int | None = None, maximum: int | None = None,
       default: int | None = None) -> dict:
    d: dict[str, Any] = {"type": "integer", "description": desc}
    if minimum is not None:
        d["minimum"] = minimum
    if maximum is not None:
        d["maximum"] = maximum
    if default is not None:
        d["default"] = default
    return d


def _b(desc: str, default: bool | None = None) -> dict:
    d: dict[str, Any] = {"type": "boolean", "description": desc}
    if default is not None:
        d["default"] = default
    return d


def _obj(desc: str) -> dict:
    return {"type": "object", "description": desc, "additionalProperties": {}}


def _schema(props: dict[str, dict] | None = None,
            required: list[str] | None = None) -> dict:
    d: dict[str, Any] = {
        "type": "object",
        "properties": props or {},
        "additionalProperties": False,
    }
    if required:
        d["required"] = required
    return d


def _seat_prop(desc: str) -> dict:
    return _s(desc, enum=list(seats.content_seats()))


def _tool(name: str, title: str, description: str, schema: dict, *,
          read_only: bool, destructive: bool = False, idempotent: bool = False,
          open_world: bool = False) -> dict:
    return {
        "name": name,
        "title": title,
        "description": description,
        "inputSchema": schema,
        "annotations": {
            "title": title,
            "readOnlyHint": read_only,
            "destructiveHint": destructive,
            "idempotentHint": idempotent,
            "openWorldHint": open_world,
        },
    }


def tool_definitions() -> list[dict]:
    """工具的稳定契约清单。顺序即 tools/list 顺序（确定性输出）。"""
    seat_enum = list(seats.content_seats())
    table_read = sorted(tables.ALL_TABLES)
    return [
        _tool(
            "studio_status", "工作台现状",
            "读取统一判断投影：核验进度、复核覆盖/欠账、候选判决与空列缺口。"
            "纯读操作，所有有效凭证可用；贡献者也可以用它当读者看整体进度。",
            _schema(), read_only=True, idempotent=True,
        ),
        _tool(
            "studio_goals", "席位目标与缺口",
            "按内容席位返回目标、实时缺口、完成判据、命令提示与禁令；"
            "seat=all（默认）返回全部内容席位与共享只读目标；可给 specialty 查看 "
            "actor 当前指派及其专长切片。纯读操作。",
            _schema({
                "seat": _s("all 或某个内容席位", enum=["all", *seat_enum],
                           default="all"),
                "specialty": _s("可选：领域专长切片（technical 专长，须属于领域 specialties）",
                                default=""),
            }),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_board", "协作质量看板",
            "读取按 (domain, expert_type, specialty) 切片的 goals 与质量指标：actor 指派、"
            "待核/已结论、复核欠账、actor 实际产出、历史证据链；纯读操作。",
            _schema({
                "seat": _s("可选：只看某个专家类型切片", enum=seat_enum, default=""),
                "specialty": _s("可选：只看某个领域专长切片", default=""),
            }),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_next", "按预算排序的待办",
            "按核验预算优先级返回待核条目；可选 seat 过滤本席位负责的层。"
            "纯读操作，不改变队列。",
            _schema({
                "limit": _i("返回条数上限（默认 5）", minimum=1, maximum=100, default=5),
                "seat": _s("可选：只返回该内容席位负责核验的层", enum=seat_enum,
                           default=""),
            }),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_reviewable", "盲态复核任务",
            "返回某内容席位的盲态复核任务：只含对象、承重原因、已有/缺失 scope；"
            "不返回原 verdict/note/摘录/复核理由。复核提交前不要让该上下文查看原判断。",
            _schema({
                "seat": _seat_prop("复核席位（必填）：technical / research / macro"),
                "limit": _i("返回条数上限（默认 5）", minimum=1, maximum=100, default=5),
            }, required=["seat"]),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_show", "单条记录上下文",
            "按 ref_id 返回队列行、原始记录与应查出处。注意：盲态复核人提交 review 前"
            "不得调用本工具查看原 verdict/note/摘录；普通生产核验可用来查上下文。",
            _schema({"ref_id": _s("记录 id（如 CE01 / H001 / E001）")},
                    required=["ref_id"]),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_state", "状态观测读回",
            "按目标+变量+口径（basis）归组读回 state_vars；同口径多值会标记 multi_valued，"
            "不同口径不相加不平均。纯读操作。",
            _schema({
                "target_id": _s("目标 id（能力/公司/边/持有关系）；留空返回全部目标",
                                default=""),
                "var": _s("可选变量过滤，如 capacity / price / inventory", default=""),
            }),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_guide", "字段口径说明",
            "查 field_notes 或 表.列 的类型、枚举、成对依据要求与口径说明；"
            "key 留空（或 'list'）列出所有有说明的键。纯读操作。",
            _schema({"key": _s("field_notes 键，或形如 edges.strength 的 表.列；留空列出可用键",
                               default="")}),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_records", "只读表查询",
            "分页读取工作台表（判断内容与工作/派生表均可读），支持在行内任意字段做"
            "大小写不敏感子串查找。只读，不暴露任意 SQL。读者也可用本工具浏览内容。",
            _schema({
                "table": _s("表名", enum=table_read),
                "query": _s("可选：行内子串搜索；留空不过滤", default=""),
                "limit": _i("每页条数（默认 50，最大 200）", minimum=1, maximum=200,
                            default=50),
                "offset": _i("偏移量（默认 0）", minimum=0, maximum=10_000_000, default=0),
            }, required=["table"]),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_raw_list", "原始凭证清单",
            "分页列出已捕获的 raw 原件元信息（来源、哈希、媒体类型、捕获席位等）；"
            "不返回本地路径，不读全文。纯读操作。",
            _schema({
                "limit": _i("每页条数（默认 50，最大 200）", minimum=1, maximum=200,
                            default=50),
                "offset": _i("偏移量（默认 0）", minimum=0, maximum=10_000_000, default=0),
            }),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_raw_text", "读取 raw 原文",
            "按 raw_id 读取已校验哈希的可比对文本（支持分页切片，避免百万字原件一次撑爆"
            "上下文）。纯读操作；原件被改动或不可抽取文本时返回明确错误。",
            _schema({
                "raw_id": _s("raw 原件 id（形如 R-0123456789abcdef）"),
                "offset": _i("字符偏移（默认 0）", minimum=0, maximum=10_000_000, default=0),
                "max_chars": _i("最多返回字符数（默认 20000，最大 100000）",
                                minimum=1, maximum=100_000, default=20_000),
            }, required=["raw_id"]),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_docs", "人读文档库",
            "只读列出数据根 docs/*.md 的深度文章（id/title/category/summary/updated/source/"
            "order/body_length），或传 doc_id 读取该篇元信息与完整正文。与前端深度文章共用"
            "ic.doclib 同一份解析与排序；正文未出现在列表中，按需取单篇。纯读操作。",
            _schema({
                "doc_id": _s("可选：文档 id（文件名去扩展名）；留空列出全部文档元信息",
                             default=""),
            }),
            read_only=True, idempotent=True,
        ),
        _tool(
            "studio_capture", "捕获原文原件",
            "把 URL 抓取或本地文件原样保存到 raw/，返回 raw_id。凭证需含 technical 或 "
            "research 席位；同一内容重复捕获幂等、不覆盖首次凭证。默认自动发布；"
            "抓取 URL 会访问外部网络（可以传 http/https 或本地文件路径）。",
            _schema({
                "target": _s("http/https URL，或本地文件路径（由服务主机读取）"),
                "seat": _seat_prop("执行捕获的内容席位（technical / research；macro 不可）"),
                "specialty": _s("技术侧动作可选的专长（actor 指派多个专长时必填）", default=""),
                "publish": _b("写后是否自动重建派生产物（默认 true）", default=True),
            }, required=["target", "seat"]),
            read_only=False, idempotent=True, open_world=True,
        ),
        _tool(
            "studio_verify", "提交核验结论",
            "提交一条核验结论（promote/reject/hold）。promote 必须带 raw 与可在该原件中"
            "逐字找到的 excerpt；已 promote 结论重跑必须显式 revise=true。tier 与 seat "
            "由服务端按席位矩阵校验。写完默认自动发布；发布失败与写回成败分离。",
            _schema({
                "ref_id": _s("记录 id"),
                "tier": _s("知识层", enum=list(content.TIER_TABLE), default="company"),
                "decision": _s("核验结论", enum=list(content.VALID_DECISIONS)),
                "raw": _s("raw 原件 id（promote/revise 必须；先调用 studio_capture）",
                          default=""),
                "excerpt": _s("从 raw 原件逐字摘录的原文（promote/revise 必须）",
                              default=""),
                "reviewer": _s("核验人标识；留空用已认证主体 principal 默认", default=""),
                "revise": _b("已 promote 结论的显式修订（须附新 raw 与新摘录）", default=False),
                "seat": _seat_prop("执行核验的内容席位（层归属由服务端校验）"),
                "specialty": _s("专长（actor 指派多个专长时必填；须属于领域 specialties）",
                                default=""),
                "publish": _b("写后是否自动重建派生产物（默认 true）", default=True),
            }, required=["ref_id", "decision", "seat"]),
            read_only=False, destructive=True,
        ),
        _tool(
            "studio_verify_batch", "批量核验",
            "批量提交核验，逐条独立成败、单条失败不影响其余，整批最多发布一次。"
            "每项字段同 studio_verify（ref_id/tier/decision/raw/excerpt/reviewer/revise/seat）；"
            "可给顶层 seat 作默认。返回 results 与 succeeded/failed/all_succeeded。",
            _schema({
                "items": {
                    "type": "array", "description": "核验条目数组（最多 500 项）",
                    "minItems": 1, "maxItems": MAX_BATCH_ITEMS, "items": {"type": "object"},
                },
                "seat": _s("可选：所有条目的默认核验席位", enum=seat_enum, default=""),
                "specialty": _s("可选：所有条目的默认专长（单条可覆盖）", default=""),
                "publish": _b("任一条成功时是否发布一次（默认 true）", default=True),
            }, required=["items"]),
            read_only=False, destructive=True,
        ),
        _tool(
            "studio_review", "追加复核意见",
            "对已有结论追加 scope 复核（append-only，永不覆盖原结论）。scope 资格："
            "evidence=技术/行研，technical=仅技术且须 specialty，structural=仅宏观。"
            "写前先取 reviewable 做盲态独立取证，不要调用 show 看原 verdict/note/摘录。",
            _schema({
                "ref_id": _s("被复核记录 id"),
                "tier": _s("知识层", enum=list(content.TIER_TABLE), default="company"),
                "scope": _s("复核 scope", enum=list(content.VALID_REVIEW_SCOPES)),
                "verdict": _s("复核结论", enum=list(content.VALID_REVIEW_VERDICTS)),
                "reason": _s("复核理由（必填；challenge 写清重新查什么）"),
                "reviewer": _s("复核人标识；留空用已认证主体 principal 默认", default=""),
                "note": _s("可选补充说明", default=""),
                "specialty": _s(
                    "复核专长（technical scope 必填；取值见领域包 specialties，如 memory/foundry）",
                    default="",
                ),
                "seat": _seat_prop("执行复核的内容席位"),
                "publish": _b("写后是否自动重建派生产物（默认 true）", default=True),
            }, required=["ref_id", "scope", "verdict", "reason", "seat"]),
            read_only=False, destructive=False,
        ),
        _tool(
            "studio_set", "补空判断列",
            "填写本席位负责的空列（values 是 列→值 对象）。已有值不覆盖，改已有值走 "
            "studio_amend；成对字段（如 strength+strength_basis）在同一次里给齐。",
            _schema({
                "table": _s("可写表", enum=sorted(content.EDITABLE_FIELDS)),
                "row_id": _s("行主键"),
                "values": _obj("要填写的 列→值（至少一列）"),
                "seat": _seat_prop("执行写入的内容席位"),
                "specialty": _s("专长（actor 指派多个专长时必填）", default=""),
                "publish": _b("写后是否自动发布（默认 true）", default=True),
            }, required=["table", "row_id", "values", "seat"]),
            read_only=False, destructive=True,
        ),
        _tool(
            "studio_append", "追加增量记录",
            "向增量表追加一行（status_log/state_vars/predictions/assumptions/buffers）。"
            "values 是 列→值 对象；reviews 不在可追加表里，复核走 studio_review。",
            _schema({
                "table": _s("可追加表", enum=list(content.APPENDABLE_TABLES)),
                "values": _obj("新行的列→值（含必填列）"),
                "seat": _seat_prop("登记席位"),
                "specialty": _s("专长（actor 指派多个专长时必填）", default=""),
                "publish": _b("写后是否自动发布（默认 true）", default=True),
            }, required=["table", "values", "seat"]),
            read_only=False, destructive=False,
        ),
        _tool(
            "studio_append_batch", "批量追加增量记录",
            "批量追加增量行，逐条独立成败、整批最多发布一次。每项形如 "
            '{"table":"state_vars","id":"SV027",...}（列直接放顶层）或 '
            '{"table":"state_vars","values":{...}}，可选 "seat"。',
            _schema({
                "items": {
                    "type": "array", "description": "增量行数组（最多 500 项）",
                    "minItems": 1, "maxItems": MAX_BATCH_ITEMS, "items": {"type": "object"},
                },
                "seat": _s("可选：所有条目的默认席位", enum=seat_enum, default=""),
                "specialty": _s("可选：所有条目的默认专长（单条可覆盖）", default=""),
                "publish": _b("任一条成功时是否发布一次（默认 true）", default=True),
            }, required=["items"]),
            read_only=False, destructive=False,
        ),
        _tool(
            "studio_add", "新增结构数据行",
            "新增结构行（nodes/edges/shadow_edges/capabilities/capability_edges/"
            "capability_holders），校验必填、枚举、引用完整性与结构规则。",
            _schema({
                "table": _s("可新增结构表", enum=sorted(content.STRUCTURAL_ADDS)),
                "values": _obj("新行完整字段（含必填列）"),
                "seat": _seat_prop("主笔席位（能力侧归技术，节点/公司关系/持有关系归行研）"),
                "specialty": _s("专长（actor 指派多个专长时必填）", default=""),
                "publish": _b("写后是否自动发布（默认 true）", default=True),
            }, required=["table", "values", "seat"]),
            read_only=False, destructive=False,
        ),
        _tool(
            "studio_amend", "修订已写入值",
            "纠正本席位负责的已写入判断值；必须给 reason，by 留空则用已认证主体。"
            "旧值、理由与修改人进入 amendments（可追溯）。",
            _schema({
                "table": _s("可修订表", enum=list(content.AMENDABLE_TABLES)),
                "row_id": _s("行主键"),
                "values": _obj("要改的 列→新值（至少一列）"),
                "reason": _s("为什么改（必填）"),
                "by": _s("修改人标识；留空用已认证主体 principal", default=""),
                "seat": _seat_prop("执行修订的内容席位"),
                "specialty": _s("专长（actor 指派多个专长时必填）", default=""),
                "publish": _b("写后是否自动发布（默认 true）", default=True),
            }, required=["table", "row_id", "values", "reason", "seat"]),
            read_only=False, destructive=True,
        ),
        _tool(
            "studio_decide", "候选能力判决",
            "候选能力判决（归技术专家）。accept 必填 capability_id；merge 必填 "
            "merge_into；split 必填 note 说明拆成什么；reject 无需落点。",
            _schema({
                "cand_id": _s("候选 id（如 K001）"),
                "decision": _s("判决", enum=list(content.VALID_CANDIDATE_DECISIONS)),
                "capability_id": _s("accept 时的能力 id（必填）", default=""),
                "merge_into": _s("merge 时并入的能力 id（必填）", default=""),
                "spec": _s("可选规格补充", default=""),
                "note": _s("判决理由/拆分说明", default=""),
                "seat": _seat_prop("执行判决的内容席位（technical）"),
                "specialty": _s("专长（actor 指派多个专长时必填）", default=""),
                "publish": _b("写后是否自动发布（默认 true）", default=True),
            }, required=["cand_id", "decision", "seat"]),
            read_only=False, destructive=True,
        ),
        _tool(
            "studio_publish", "重建并发布派生产物",
            "重建 PUBLISH_CHAIN 派生库与前端导出，让刚写下的判断在页面上可见。"
            "写工具默认已自动发布，本工具用于批量写 publish=false 后统一发布或显式重试；"
            "不写判断资产；凭证需至少拥有一个内容席位。",
            _schema(), read_only=False, destructive=False, idempotent=True,
        ),
    ]


_TOOL_SCHEMAS: dict[str, dict] | None = None


def _schemas_by_name() -> dict[str, dict]:
    global _TOOL_SCHEMAS
    if _TOOL_SCHEMAS is None:
        _TOOL_SCHEMAS = {t["name"]: t for t in tool_definitions()}
    return _TOOL_SCHEMAS


# ------------------------------------------------------------------ 参数校验

def _no_extra(args: dict, allowed: tuple[str, ...]) -> None:
    extra = [k for k in args if k not in allowed]
    if extra:
        raise ToolArgsError(f"未知参数：{', '.join(map(str, extra))}")


def _s_arg(args: dict, key: str, *, default: str | None = None,
           required: bool = False) -> str:
    if key not in args or args[key] is None:
        if required:
            raise ToolArgsError(f"缺少必填参数 {key}")
        return "" if default is None else default
    val = args[key]
    if not isinstance(val, str):
        raise ToolArgsError(f"参数 {key} 必须是字符串")
    if required and not val.strip():
        raise ToolArgsError(f"参数 {key} 不能为空")
    return val


def _choice_arg(args: dict, key: str, choices: list[str] | tuple[str, ...], *,
                default: str | None = None, required: bool = True) -> str:
    val = _s_arg(args, key, default=default, required=required).strip()
    if val not in choices:
        raise ToolArgsError(f"参数 {key}={val!r} 不在可选值 {list(choices)}")
    return val


def _b_arg(args: dict, key: str, *, default: bool = True) -> bool:
    if key not in args or args[key] is None:
        return default
    val = args[key]
    if not isinstance(val, bool):
        raise ToolArgsError(f"参数 {key} 必须是布尔值")
    return val


def _i_arg(args: dict, key: str, *, default: int, minimum: int, maximum: int) -> int:
    if key not in args or args[key] is None:
        return default
    val = args[key]
    if not isinstance(val, int) or isinstance(val, bool):
        raise ToolArgsError(f"参数 {key} 必须是整数")
    if not minimum <= val <= maximum:
        raise ToolArgsError(f"参数 {key} 必须在 {minimum}-{maximum}，实际 {val}")
    return val


def _values_arg(args: dict, key: str) -> dict[str, str]:
    if key not in args or args[key] is None:
        raise ToolArgsError(f"缺少必填参数 {key}")
    raw = args[key]
    if not isinstance(raw, dict) or not raw:
        raise ToolArgsError(f"参数 {key} 必须是非空对象（列→值）")
    out: dict[str, str] = {}
    for k, v in raw.items():
        if not isinstance(k, str) or not k.strip():
            raise ToolArgsError(f"参数 {key} 的列名必须是非空字符串")
        if isinstance(v, (dict, list)):
            raise ToolArgsError(f"参数 {key}.{k} 必须是标量值，不能是对象或数组")
        out[k] = "" if v is None else str(v)
    return out


def _items_arg(args: dict, key: str) -> list[dict]:
    if key not in args or args[key] is None:
        raise ToolArgsError(f"缺少必填参数 {key}")
    raw = args[key]
    if not isinstance(raw, list) or not raw:
        raise ToolArgsError(f"参数 {key} 必须是非空数组")
    if len(raw) > MAX_BATCH_ITEMS:
        raise ToolArgsError(f"参数 {key} 最多 {MAX_BATCH_ITEMS} 项，实际 {len(raw)}")
    out: list[dict] = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ToolArgsError(f"参数 {key}[{i}] 必须是对象")
        if "values" in item and isinstance(item["values"], dict):
            for k, v in item["values"].items():
                if isinstance(v, (dict, list)):
                    raise ToolArgsError(f"参数 {key}[{i}].values.{k} 必须是标量")
        out.append(item)
    return out


def _call_tool(actor: Actor, name: str, args: dict) -> dict:
    """把 MCP 工具参数翻译成对 StudioService 的调用。所有业务规则在服务层。"""
    svc = StudioService(actor)
    if name == "studio_status":
        _no_extra(args, ())
        return svc.status()
    if name == "studio_goals":
        _no_extra(args, ("seat", "specialty"))
        seat = _s_arg(args, "seat", default="all").strip() or "all"
        if seat != "all" and seat not in seats.content_seats():
            raise ToolArgsError(f"参数 seat={seat!r} 不在可选值")
        specialty = _s_arg(args, "specialty", default="").strip()
        if specialty and specialty not in seats.specialties():
            raise ToolArgsError(f"参数 specialty={specialty!r} 不在本领域 specialties")
        return svc.goals(seat, specialty=specialty)
    if name == "studio_board":
        _no_extra(args, ("seat", "specialty"))
        seat = _s_arg(args, "seat", default="").strip()
        if seat and seat not in seats.content_seats():
            raise ToolArgsError(f"参数 seat={seat!r} 不在可选值")
        specialty = _s_arg(args, "specialty", default="").strip()
        if specialty and specialty not in seats.specialties():
            raise ToolArgsError(f"参数 specialty={specialty!r} 不在本领域 specialties")
        return svc.board(seat=seat, specialty=specialty)
    if name == "studio_next":
        _no_extra(args, ("limit", "seat"))
        limit = _i_arg(args, "limit", default=5, minimum=1, maximum=100)
        seat = _s_arg(args, "seat", default="").strip()
        if seat and seat not in seats.content_seats():
            raise ToolArgsError(f"参数 seat={seat!r} 不在可选值")
        return svc.next_items(limit=limit, seat=seat)
    if name == "studio_reviewable":
        _no_extra(args, ("seat", "limit"))
        seat = _choice_arg(args, "seat", list(seats.content_seats()))
        limit = _i_arg(args, "limit", default=5, minimum=1, maximum=100)
        return svc.reviewable(seat, limit)
    if name == "studio_show":
        _no_extra(args, ("ref_id",))
        return svc.show(_s_arg(args, "ref_id", required=True).strip())
    if name == "studio_state":
        _no_extra(args, ("target_id", "var"))
        return svc.state(_s_arg(args, "target_id", default="").strip(),
                         _s_arg(args, "var", default="").strip())
    if name == "studio_guide":
        _no_extra(args, ("key",))
        return svc.guide(_s_arg(args, "key", default="").strip())
    if name == "studio_records":
        _no_extra(args, ("table", "query", "limit", "offset"))
        table = _choice_arg(args, "table", list(tables.ALL_TABLES))
        query = _s_arg(args, "query", default="")
        limit = _i_arg(args, "limit", default=50, minimum=1, maximum=200)
        offset = _i_arg(args, "offset", default=0, minimum=0, maximum=10_000_000)
        return svc.records(table, query=query, limit=limit, offset=offset)
    if name == "studio_raw_list":
        _no_extra(args, ("limit", "offset"))
        limit = _i_arg(args, "limit", default=50, minimum=1, maximum=200)
        offset = _i_arg(args, "offset", default=0, minimum=0, maximum=10_000_000)
        return svc.raw_list(limit=limit, offset=offset)
    if name == "studio_raw_text":
        _no_extra(args, ("raw_id", "offset", "max_chars"))
        raw_id = _s_arg(args, "raw_id", required=True).strip()
        offset = _i_arg(args, "offset", default=0, minimum=0, maximum=10_000_000)
        max_chars = _i_arg(args, "max_chars", default=20_000, minimum=1, maximum=100_000)
        return svc.raw_text(raw_id, offset=offset, max_chars=max_chars)
    if name == "studio_docs":
        _no_extra(args, ("doc_id",))
        return svc.docs(_s_arg(args, "doc_id", default="").strip())
    if name == "studio_capture":
        _no_extra(args, ("target", "seat", "specialty", "publish"))
        return svc.capture(
            _s_arg(args, "target", required=True),
            _choice_arg(args, "seat", list(seats.content_seats())),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_verify":
        _no_extra(args, ("ref_id", "tier", "decision", "raw", "excerpt", "reviewer",
                         "revise", "seat", "specialty", "publish"))
        return svc.verify(
            _s_arg(args, "ref_id", required=True).strip(),
            _choice_arg(args, "seat", list(seats.content_seats())),
            _choice_arg(args, "decision", list(content.VALID_DECISIONS)),
            tier=_choice_arg(args, "tier", list(content.TIER_TABLE), default="company",
                             required=False),
            raw=_s_arg(args, "raw", default="").strip(),
            excerpt=_s_arg(args, "excerpt", default=""),
            reviewer=_s_arg(args, "reviewer", default="").strip(),
            revise=_b_arg(args, "revise", default=False),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_verify_batch":
        _no_extra(args, ("items", "seat", "specialty", "publish"))
        items = _items_arg(args, "items")
        seat = _s_arg(args, "seat", default="").strip()
        if seat:
            seat = _choice_arg(args, "seat", list(seats.content_seats()))
        return svc.verify_batch(
            items, seat=seat, publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_review":
        _no_extra(args, ("ref_id", "tier", "scope", "verdict", "reason", "reviewer",
                         "note", "specialty", "seat", "publish"))
        return svc.review(
            _s_arg(args, "ref_id", required=True).strip(),
            _choice_arg(args, "scope", list(content.VALID_REVIEW_SCOPES)),
            _choice_arg(args, "verdict", list(content.VALID_REVIEW_VERDICTS)),
            _s_arg(args, "reason", required=True),
            _choice_arg(args, "seat", list(seats.content_seats())),
            tier=_choice_arg(args, "tier", list(content.TIER_TABLE), default="company",
                             required=False),
            reviewer=_s_arg(args, "reviewer", default="").strip(),
            note=_s_arg(args, "note", default=""),
            specialty=_s_arg(args, "specialty", default="").strip(),
            publish=_b_arg(args, "publish", default=True),
        )
    if name == "studio_set":
        _no_extra(args, ("table", "row_id", "values", "seat", "specialty", "publish"))
        return svc.set_fields(
            _choice_arg(args, "table", sorted(content.EDITABLE_FIELDS)),
            _s_arg(args, "row_id", required=True).strip(),
            _values_arg(args, "values"),
            _choice_arg(args, "seat", list(seats.content_seats())),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_append":
        _no_extra(args, ("table", "values", "seat", "specialty", "publish"))
        return svc.append(
            _choice_arg(args, "table", list(content.APPENDABLE_TABLES)),
            _values_arg(args, "values"),
            _choice_arg(args, "seat", list(seats.content_seats())),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_append_batch":
        _no_extra(args, ("items", "seat", "specialty", "publish"))
        items = _items_arg(args, "items")
        seat = _s_arg(args, "seat", default="").strip()
        if seat:
            seat = _choice_arg(args, "seat", list(seats.content_seats()))
        return svc.append_batch(
            items, seat=seat, publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_add":
        _no_extra(args, ("table", "values", "seat", "specialty", "publish"))
        return svc.add(
            _choice_arg(args, "table", sorted(content.STRUCTURAL_ADDS)),
            _values_arg(args, "values"),
            _choice_arg(args, "seat", list(seats.content_seats())),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_amend":
        _no_extra(args, ("table", "row_id", "values", "reason", "by", "seat",
                         "specialty", "publish"))
        return svc.amend(
            _choice_arg(args, "table", list(content.AMENDABLE_TABLES)),
            _s_arg(args, "row_id", required=True).strip(),
            _values_arg(args, "values"),
            _s_arg(args, "reason", required=True),
            _choice_arg(args, "seat", list(seats.content_seats())),
            by=_s_arg(args, "by", default="").strip(),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_decide":
        _no_extra(args, ("cand_id", "decision", "capability_id", "merge_into",
                         "spec", "note", "seat", "specialty", "publish"))
        return svc.decide(
            _s_arg(args, "cand_id", required=True).strip(),
            _choice_arg(args, "decision", list(content.VALID_CANDIDATE_DECISIONS)),
            _choice_arg(args, "seat", list(seats.content_seats())),
            capability_id=_s_arg(args, "capability_id", default="").strip(),
            merge_into=_s_arg(args, "merge_into", default="").strip(),
            spec=_s_arg(args, "spec", default=""),
            note=_s_arg(args, "note", default=""),
            publish=_b_arg(args, "publish", default=True),
            specialty=_s_arg(args, "specialty", default="").strip(),
        )
    if name == "studio_publish":
        _no_extra(args, ())
        return svc.publish()
    raise ToolArgsError(f"未知工具 {name!r}")


# ------------------------------------------------------------------ 资源

def _resource_definitions() -> list[dict]:
    return [
        {
            "uri": "studio://status",
            "name": "studio-status",
            "title": "当前工作台状态",
            "description": "统一判断投影：核验进度、复核覆盖/欠账、候选与空列缺口",
            "mimeType": "application/json",
        },
        {
            "uri": "studio://schema/manifest",
            "name": "studio-manifest",
            "title": "口径清单：席位、可写字段、枚举与硬规则",
            "description": "与 studio_goals/guide 同源的机器可读契约清单",
            "mimeType": "application/json",
        },
        {
            "uri": "studio://schema/enums",
            "name": "studio-enums",
            "title": "当前领域包词表",
            "description": "domain pack 的枚举取值；不要假设是固定 AI 枚举",
            "mimeType": "application/json",
        },
        {
            "uri": "studio://guide/field-notes",
            "name": "studio-field-notes",
            "title": "字段口径说明",
            "description": "framework.field_notes 全量内容",
            "mimeType": "application/json",
        },
    ]


def _read_resource(actor: Actor, uri: str) -> dict:
    svc = StudioService(actor)
    if uri == "studio://status":
        data: Any = svc.status()
    elif uri == "studio://schema/manifest":
        data = svc.manifest()
    elif uri == "studio://schema/enums":
        data = {"domain": config.DOMAIN, "enums": tables.enums()}
    elif uri == "studio://guide/field-notes":
        data = tables.framework().get("field_notes", {})
    else:
        raise RpcError(-32002, f"Resource not found: {uri}", data={"uri": uri})
    return {
        "contents": [{
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(data, ensure_ascii=False),
        }],
    }


# ------------------------------------------------------------------ 方法分发

def _initialize_result(params: dict) -> dict:
    requested = params.get("protocolVersion")
    if isinstance(requested, str) and requested in PROTOCOL_VERSIONS:
        negotiated = requested
    else:
        negotiated = LATEST_PROTOCOL_VERSION
    return {
        "protocolVersion": negotiated,
        "capabilities": {
            "tools": {"listChanged": False},
            "resources": {"subscribe": False, "listChanged": False},
        },
        "serverInfo": {
            "name": SERVICE_NAME,
            "title": SERVICE_TITLE,
            "version": SERVICE_VERSION,
        },
        "instructions": INSTRUCTIONS,
    }


def handle_message(cfg: McpConfig, actor: Actor, msg: Any) -> dict | None:
    """处理单条 JSON-RPC 消息。通知返回 None（HTTP 层回 202）。"""
    if not isinstance(msg, dict):
        return _rpc_error(None, -32600, "Invalid Request: 消息必须是 JSON 对象")
    msg_id = msg.get("id")
    if "id" in msg and not (msg_id is None or (
            isinstance(msg_id, (str, int, float)) and not isinstance(msg_id, bool))):
        return _rpc_error(None, -32600, "Invalid Request: id 必须是字符串/数字")
    if msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _rpc_error(msg_id if "id" in msg else None, -32600,
                          "Invalid Request: 需要 jsonrpc='2.0' 与 method")
    method = msg["method"]
    params = msg.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _rpc_error(msg_id, -32602, "Invalid params: params 必须是对象")
    if "id" not in msg or method.startswith("notifications/"):
        return None

    try:
        if method == "initialize":
            result = _initialize_result(params)
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": tool_definitions()}
        elif method == "tools/call":
            result = _dispatch_tools_call(cfg, actor, params)
        elif method == "resources/list":
            result = {"resources": _resource_definitions()}
        elif method == "resources/templates/list":
            result = {"resourceTemplates": []}
        elif method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or not uri.strip():
                raise RpcError(-32602, "Invalid params: resources/read 需要 uri 字符串")
            result = _read_resource(actor, uri)
        else:
            raise RpcError(-32601, f"Method not found: {method}")
        return _rpc_result(msg_id, result)
    except RpcError as e:
        return _rpc_error(msg_id, e.code, e.message, e.data)
    except Exception:  # 未知内部错误：记录堆栈但不泄漏给客户端
        LOG.exception("mcp request failed method=%s", method)
        return _rpc_error(msg_id, -32603, "Internal error")


def _dispatch_tools_call(cfg: McpConfig, actor: Actor, params: dict) -> dict:
    name = params.get("name")
    schemas = _schemas_by_name()
    if not isinstance(name, str) or name not in schemas:
        raise RpcError(-32602, f"Unknown tool: {name!r}", data={"code": "UNKNOWN_TOOL"})
    args = params.get("arguments")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise RpcError(-32602, "Invalid params: arguments 必须是对象")
    started = time.monotonic()
    try:
        data = _call_tool(actor, name, args)
    except ToolArgsError as e:
        LOG.info("mcp tool=%s actor=%s outcome=invalid_args", name, actor.principal)
        raise RpcError(-32602, f"Invalid params: {e}",
                       data={"code": "INVALID_ARGUMENTS"}) from e
    except StudioError as e:
        LOG.info("mcp tool=%s actor=%s outcome=error code=%s", name, actor.principal, e.code)
        payload = _tool_error_envelope(name, e.code, e.message)
        return _tool_result_content(payload, True)
    except Exception:
        LOG.exception("mcp tool=%s actor=%s outcome=internal_error", name, actor.principal)
        payload = _tool_error_envelope(name, "INTERNAL_ERROR", "内部错误，详见服务日志")
        return _tool_result_content(payload, True)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    LOG.info("mcp tool=%s actor=%s outcome=ok ms=%d", name, actor.principal, elapsed_ms)
    return _tool_result_content(_tool_envelope(name, data), False)


# ------------------------------------------------------------------ 服务端辅助（供 ic.serve 使用）

def origin_allowed(cfg: McpConfig, origin: str, port: int) -> bool:
    """浏览器 Origin 校验（DNS rebinding 防护）；无 Origin 的非浏览器客户端不受影响。"""
    if cfg.allowed_origins is not None:
        return "*" in cfg.allowed_origins or origin in cfg.allowed_origins
    return origin in (
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
        f"http://[::1]:{port}",
    )


def health_payload(cfg: McpConfig | None,
                   started_monotonic: float | None = None) -> dict:
    """`GET /health`：非敏感运行信息，可用于探活与契约发现。"""
    enabled = cfg is not None
    out: dict[str, Any] = {
        "ok": True,
        "service": SERVICE_NAME,
        "title": SERVICE_TITLE,
        "version": SERVICE_VERSION,
        "contract_version": CONTRACT_VERSION,
        "environment": {"env": config.ENV, "domain": config.DOMAIN},
        "mcp": {
            "enabled": enabled,
            "endpoint": "/mcp",
            "transport": "streamable-http-post",
            "auth_required": True,
            "protocol_versions": list(PROTOCOL_VERSIONS),
        },
    }
    if cfg is not None:
        out["mcp"].update({
            "max_body_bytes": cfg.max_body_bytes,
            "credentials": len(cfg.all_credentials()),
            "tools": len(tool_definitions()),
            "resources": len(_resource_definitions()),
        })
    if started_monotonic is not None:
        out["uptime_seconds"] = int(time.monotonic() - started_monotonic)
    return out
