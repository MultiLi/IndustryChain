"""内容工作台应用服务：MCP 外部服务与后续前端共用的唯一操作面。

这一层只暴露「工作台能做的读操作和写操作」：
- 读：状态投影、席位目标、待办、盲态复核任务、单条记录、状态观测、口径说明、只读表查询、raw 凭证。
- 写：capture / verify / verify-batch / review / set / append / append-batch / add / amend /
  decide / publish。

它不处理 HTTP、JSON-RPC、Bearer token 这些传输与认证细节；这些在服务端 `ic/serve.py` 与
协议层 `ic/mcp.py`。
写入语义继续委托 `ic/content.py`，判断投影继续委托 `ic/judgment.py`，raw 取证继续委托
`ic/raw.py`——三处是行业沉淀的领域规则，本模块不另抄一份。

写操作由调用方（MCP 适配层）传入已认证的 `Actor`；`Actor.seats` 是凭证被授予的席位集合，
工具参数里的 `seat` 只能在集合内选择，再交 `ic.seats` 做字段/表/scope 归属校验。

写操作串行化：同一服务进程内用一把可重入锁包住「写库 + 自动发布」，避免并发请求把
SQLite 的读-改-写和派生产物重建交叉在一起。发布语义与 `ic.desk` 一致：写成功但发布失败
不把写回报告成失败，只在结果里给 `published=false` 与 `publish_error`，防止调用方重跑
promote 把摘录重复追加进 note。
"""
from __future__ import annotations

import sys
import threading
from contextlib import redirect_stdout
from dataclasses import dataclass
from typing import Any

from . import actors, config, content, judgment, seats, store, tables
from . import raw as raw_evidence

CONTRACT_VERSION = "1.0"
PREVIEW_PORT = 8787
MAX_BATCH_ITEMS = 500
_READABLE_TABLES = tuple(tables.ALL_TABLES)
_WRITE_LOCK = threading.RLock()

# 同一目标在 MCP 交界面上的命令提示（CLI 的 desk.goals() 仍保留 python3 命令文本）。
_MCP_GOAL_COMMANDS = {
    "verify-capability-dependencies": ["studio_next", "studio_show", "studio_capture",
                                       "studio_verify"],
    "verify-holder-company": ["studio_next", "studio_show", "studio_capture",
                              "studio_verify"],
    "fill-owned-fields": ["studio_status", "studio_guide", "studio_set"],
    "correct-written-row": ["studio_amend"],
    "extend-capability-data": ["studio_add"],
    "judge-candidate": ["studio_decide"],
    "record-technical-observations": ["studio_append", "studio_append_batch"],
    "record-research-observations": ["studio_append", "studio_append_batch"],
    "review-technical": ["studio_reviewable", "studio_review"],
    "review-evidence": ["studio_reviewable", "studio_review"],
    "review-structural": ["studio_reviewable", "studio_review"],
    "read-state": ["studio_state", "studio_amend"],
    "see-my-work": ["studio_status", "studio_publish"],
    "understand-gap": ["studio_goals", "studio_status", "studio_guide"],
}


class StudioError(Exception):
    """应用层拒绝：带稳定机器码，供 MCP/前端映射，不依赖异常类名。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Actor:
    """已认证调用者。席位是凭证授予集合，不是请求体自报。"""

    principal: str
    seats: tuple[str, ...] = ()

    def require_write_seat(self, seat: Any) -> str:
        s = str(seat or "").strip()
        known = seats.content_seats()
        if s not in known:
            raise StudioError(
                "INVALID_SEAT",
                f"未知内容席位 {s!r}；可选：{' / '.join(known)}",
            )
        if s not in self.seats:
            allowed = "、".join(self.seats) or "（无，当前凭证只读）"
            raise StudioError(
                "FORBIDDEN_SEAT",
                f"凭证 {self.principal!r} 未被授予 {s} 席位写权限；允许：{allowed}",
            )
        return s

    def require_any_write_seat(self) -> None:
        if not self.seats:
            raise StudioError(
                "FORBIDDEN_SEAT",
                f"凭证 {self.principal!r} 没有内容席位权限，不能执行写操作",
            )


def _translate(fn):
    """把领域异常收敛成 StudioError；已经是 StudioError 的原样抛出。"""
    try:
        return fn()
    except StudioError:
        raise
    except content.ContentError as e:
        raise StudioError("CONTENT_REJECTED", str(e)) from e
    except seats.SeatError as e:
        raise StudioError("SEAT_DENIED", str(e)) from e
    except raw_evidence.RawError as e:
        raise StudioError("RAW_REJECTED", str(e)) from e
    except config.ProdReadOnlyError as e:
        raise StudioError("ENV_READONLY", str(e)) from e
    except SystemExit as e:
        raise StudioError("CONTENT_REJECTED", str(e)) from e


def _preview_url() -> str:
    """探测 8787 的页面服务是否在跑；不在也不把 URL 说成已就绪。"""
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        up = s.connect_ex(("127.0.0.1", PREVIEW_PORT)) == 0
    return f"http://127.0.0.1:{PREVIEW_PORT}" if up else ""


def _field_spec(table: str, col_name: str) -> dict:
    """某列的类型/枚举/依据要求/口径说明，全部来自真源。"""
    t = tables.TABLES[table]
    col = next((c for c in t.cols if c.name == col_name), None)
    spec: dict = {"field": col_name, "type": col.kind if col else "str"}
    if col and col.enum:
        spec["enum"] = tables.enums()[col.enum]
    pair = content.BASIS_PAIR.get((table, col_name))
    if pair:
        spec["requires_basis"] = pair[0]
    note = tables.framework().get("field_notes", {}).get(f"{table}.{col_name}")
    if note:
        spec["guidance"] = note
    return spec


class StudioService:
    """一次请求的工作台操作集合；构造时绑定已认证 Actor。"""

    def __init__(self, actor: Actor):
        self.actor = actor

    # ------------------------------------------------------------------ 读操作

    def status(self) -> dict:
        """与 `ic.desk status --json` 同一份统一投影（键与数值逐项对应）。"""
        from . import desk

        q = content.queue_rows()
        c = content.candidate_rows()
        pending_by_tier: dict[str, int] = {}
        for r in q:
            if not (r.get("decision") or "").strip():
                pending_by_tier[r["tier"]] = pending_by_tier.get(r["tier"], 0) + 1
        proj = judgment.projection()
        js = proj["summary"]
        concluded_by_tier: dict[str, int] = {}
        for t in proj["targets"]:
            if t["concluded"]:
                concluded_by_tier[t["tier"]] = concluded_by_tier.get(t["tier"], 0) + 1
        pending_total = sum(pending_by_tier.values())
        decided = [r for r in c if (r.get("decision") or "").strip()]
        no_reason = [r for r in decided if not (r.get("note") or "").strip()]
        split_gap = [r for r in decided
                     if r.get("decision") == "split" and not (r.get("note") or "").strip()]

        gaps: dict[str, list[str]] = {}
        for tname in desk.CONTENT_TABLES:
            rows = tables.read_table(tname)
            if not rows:
                continue
            t = tables.TABLES[tname]
            empty = [col.name for col in t.cols
                     if not any((r.get(col.name) or "").strip() for r in rows)]
            if empty:
                gaps[tname] = empty

        return {
            "verify": {
                "pending": pending_total,
                "decided": js["concluded"],
                "pending_by_tier": pending_by_tier,
                "decided_by_tier": concluded_by_tier,
                "by_tier": {
                    tier: {"pending": pending_by_tier.get(tier, 0),
                           "decided": concluded_by_tier.get(tier, 0)}
                    for tier in content.TIER_ORDER
                },
            },
            "review": js,
            "evidence": proj["evidence"],
            "candidates": {
                "total": len(c),
                "decided": len(decided),
                "no_reason": len(no_reason),
                "split_without_note": [r["item"] for r in split_gap],
            },
            "empty_columns": gaps,
        }

    def goals(self, seat: str = "all", specialty: str = "") -> dict:
        from . import desk

        s = str(seat or "all").strip()
        if s != "all" and s not in seats.content_seats():
            raise StudioError(
                "INVALID_ARGUMENTS",
                f"seat 可选 all / {' / '.join(seats.content_seats())}，实际 {s!r}",
            )
        spec = str(specialty or "").strip()
        if spec and spec not in seats.specialties():
            raise StudioError(
                "INVALID_ARGUMENTS",
                f"specialty 可选：{', '.join(seats.specialties())}，实际 {spec!r}",
            )
        items = []
        for g in desk.goals(spec):
            if s != "all" and g["seat"] not in (s, "all"):
                continue
            items.append({
                **g,
                "commands": list(_MCP_GOAL_COMMANDS.get(g["goal_id"], ())),
            })
        return {
            "seat": s,
            "specialty": spec,
            "interface": "mcp",
            "actor_id": self.actor.principal,
            # 凭证被授予的写席位上限（与运行期 actor 指派取交集后才构成有效写权限）。
            # 前端绑定凭证后据此显示可用写动作，不用让用户猜；只读凭证返回空数组。
            "allowed_seats": list(self.actor.seats),
            "assignments": actors.for_actor(self.actor.principal),
            "goals": items,
        }

    def board(self, seat: str = "", specialty: str = "") -> dict:
        """按 (domain, expert_type, specialty) 的目标缺口与质量看板。"""
        from . import desk

        s = str(seat or "").strip()
        if s and s not in seats.content_seats():
            raise StudioError("INVALID_ARGUMENTS", f"未知 seat {s!r}")
        spec = str(specialty or "").strip()
        if spec and spec not in seats.specialties():
            raise StudioError("INVALID_ARGUMENTS", f"未知 specialty {spec!r}")
        return desk.board_payload(seat_filter=s, specialty_filter=spec)

    def next_items(self, limit: int = 5, seat: str = "") -> dict:
        s = str(seat or "").strip()
        if s and s not in seats.content_seats():
            raise StudioError(
                "INVALID_ARGUMENTS",
                f"seat 可选 {' / '.join(seats.content_seats())}，实际 {s!r}",
            )
        rows = [r for r in content.queue_rows()
                if not (r.get("decision") or "").strip()
                and (not s or s in seats.verify_owners(r["tier"]))]
        rows.sort(key=lambda r: -int(r["priority"]))
        picked = rows[:limit]
        return {"seat": s, "pending": len(rows), "items": picked}

    def reviewable(self, seat: str, limit: int = 5) -> dict:
        s = str(seat or "").strip()
        if not s:
            raise StudioError("INVALID_ARGUMENTS", "reviewable 必须显式指定 seat")
        if s not in seats.content_seats():
            raise StudioError(
                "INVALID_ARGUMENTS",
                f"未知内容席位 {s!r}；可选：{' / '.join(seats.content_seats())}",
            )
        proj = judgment.projection()
        all_items = judgment.for_reviewable(proj, s)
        return {
            "seat": s,
            "total": len(all_items),
            "items": all_items[:limit],
            "blind": True,
            "note": "只返回对象、承重原因、已有/缺失 scope；不返回原 verdict/note/摘录。",
        }

    def show(self, ref_id: str) -> dict:
        rid = str(ref_id or "").strip()
        if not rid:
            raise StudioError("INVALID_ARGUMENTS", "ref_id 不能为空")
        hit = next((r for r in content.queue_rows() if r.get("ref_id") == rid), None)
        if hit is not None:
            tier = hit["tier"]
            return {
                "tier": tier,
                "ref_id": rid,
                "in_queue": True,
                "queue_row": hit,
                "record": content.record_of(tier, rid),
            }
        for tier in content.TIER_TABLE:
            row = content.record_of(tier, rid)
            if row is not None:
                return {"tier": tier, "ref_id": rid, "in_queue": False, "record": row}
        raise StudioError("NOT_FOUND", f"未找到 {rid}：既不在队列，也不是任何核验表的记录")

    def state(self, target_id: str = "", var: str = "") -> dict:
        groups = content.state_groups(str(target_id or ""), str(var or ""))
        multi = [g for g in groups if g["multi_valued"]]
        out: dict = {
            "target_id": str(target_id or ""),
            "var": str(var or ""),
            "groups": groups,
            "multi_valued_groups": len(multi),
        }
        if not groups:
            out["available_targets"] = content.state_targets()
        return out

    def docs(self, doc_id: str = "") -> dict:
        """人读文档库：与 `docs.export` 共用 ic.doclib 的解析与排序。纯读。"""
        from . import doclib

        docs = doclib.load_docs()
        did = str(doc_id or "").strip()
        if did:
            hit = next((d for d in docs if d["id"] == did), None)
            if hit is None:
                raise StudioError("NOT_FOUND", f"未找到文档 {did!r}")
            return {"doc": hit}
        items = [
            {**{k: v for k, v in d.items() if k != "body"}, "body_length": len(d["body"])}
            for d in docs
        ]
        return {"total": len(items), "items": items}

    def guide(self, key: str = "") -> dict:
        k = str(key or "").strip()
        notes = tables.framework().get("field_notes", {})
        if not k or k == "list":
            return {"keys": sorted(notes), "kind": "list"}
        if k in notes:
            return {"key": k, "guidance": notes[k], "kind": "note"}
        if "." in k:
            tname, col = k.split(".", 1)
            if tname in tables.TABLES:
                c = next((x for x in tables.TABLES[tname].cols if x.name == col), None)
                if c is not None:
                    return {
                        "key": k,
                        "spec": _field_spec(tname, col),
                        "table_note": notes.get(tname, ""),
                        "kind": "field",
                    }
        raise StudioError(
            "NOT_FOUND",
            f"未找到 {k!r} 的说明。可用键：{', '.join(sorted(notes))}；"
            f"也可传 表.列（例如 edges.strength）",
        )

    def records(self, table: str, query: str = "", limit: int = 50, offset: int = 0) -> dict:
        name = str(table or "").strip()
        if name not in tables.ALL_TABLES:
            raise StudioError(
                "INVALID_ARGUMENTS",
                f"未知表 {name!r}；可读表：{', '.join(_READABLE_TABLES)}",
            )
        rows = tables.read_table(name)
        q = str(query or "").strip().lower()
        if q:
            rows = [r for r in rows
                    if any(q in str(v).lower() for v in r.values())]
        total = len(rows)
        sliced = rows[offset:offset + limit]
        return {
            "table": name,
            "query": str(query or ""),
            "total": total,
            "offset": offset,
            "limit": limit,
            "returned": len(sliced),
            "rows": sliced,
        }

    def raw_list(self, limit: int = 50, offset: int = 0) -> dict:
        ids = raw_evidence.list_ids()
        sliced = ids[offset:offset + limit]
        items = []
        for rid in sliced:
            try:
                rec = raw_evidence.describe(raw_evidence.load(rid))
            except (raw_evidence.RawError, OSError, ValueError) as e:
                items.append({"id": rid, "error": str(e)})
                continue
            rec.pop("path", None)
            items.append(rec)
        return {
            "total": len(ids),
            "offset": offset,
            "limit": limit,
            "returned": len(items),
            "items": items,
        }

    def raw_text(self, raw_id: str, offset: int = 0, max_chars: int = 20000) -> dict:
        rid = str(raw_id or "").strip()
        if not rid:
            raise StudioError("INVALID_ARGUMENTS", "raw_id 不能为空")
        text = _translate(lambda: raw_evidence.extract_text(rid))
        total = len(text)
        chunk = text[offset:offset + max_chars]
        return {
            "raw_id": rid,
            "offset": offset,
            "total_length": total,
            "returned": len(chunk),
            "truncated": offset + len(chunk) < total,
            "text": chunk,
        }

    def manifest(self) -> dict:
        """给资源读取用的口径清单：字段归属、枚举、可写表与硬规则。"""
        from . import desk

        m = desk.agent_manifest()
        keys = (
            "seats", "seat_matrix", "enums", "writable_fields",
            "appendable_tables", "structural_add_tables", "amendable_tables",
            "not_writable", "hard_rules", "forbidden", "escalate_when",
            "actor_control_plane", "playbooks",
        )
        out = {"contract_version": CONTRACT_VERSION, "domain": config.DOMAIN}
        out.update({k: m[k] for k in keys})
        return out

    # ------------------------------------------------------------------ 写入基础设施

    def _finish_write(self, message: str, publish: bool, data: dict | None = None) -> dict:
        out: dict[str, Any] = {"message": message, **(data or {})}
        if publish:
            try:
                out.update(self._publish_locked())
                out["published"] = True
            except StudioError as e:
                out["published"] = False
                out["publish_error"] = e.message
        else:
            out["published"] = False
            out["next"] = "studio_publish"
        return out

    def _write(self, seat: Any, publish: bool, fn) -> dict:
        seat_name = self.actor.require_write_seat(seat)
        with _WRITE_LOCK:
            message = _translate(lambda: fn(seat_name))
            return self._finish_write(message, bool(publish))

    def _publish_locked(self) -> dict:
        from . import registry, runner

        caps = registry.load()
        chain = list(config.PUBLISH_CHAIN)
        missing = [cid for cid in chain if cid not in caps]
        if missing:
            raise StudioError("PUBLISH_FAILED", f"白名单里的能力未注册：{missing}")
        store.ensure_layout()
        done: list[str] = []
        titles: dict[str, str] = {}
        # runner 进度写 stdout；HTTP 服务里改道 stderr，避免污染服务标准输出。
        with redirect_stdout(sys.stderr):
            for cid in chain:
                cap = caps[cid]
                if not runner.run_one(cap):
                    raise StudioError(
                        "PUBLISH_FAILED",
                        f"{cid} 失败，后续未执行（已完成：{' → '.join(done) or '无'}）",
                    )
                done.append(cid)
                titles[cid] = cap.title
        url = _preview_url()
        return {
            "rebuilt": done,
            "titles": titles,
            "artifact_dir": str(config.WEB_PUBLIC / config.DATA_DIR),
            "preview_url": url or f"http://127.0.0.1:{PREVIEW_PORT}",
            "preview_up": bool(url),
        }

    def publish(self) -> dict:
        self.actor.require_any_write_seat()
        with _WRITE_LOCK:
            out = self._publish_locked()
            out["published"] = True
            return out

    # ------------------------------------------------------------------ 写操作

    def capture(self, target: str, seat: Any, publish: bool = True, specialty: str = "") -> dict:
        t = str(target or "").strip()
        if not t:
            raise StudioError("INVALID_ARGUMENTS", "target 不能为空")
        seat_name = self.actor.require_write_seat(seat)
        with _WRITE_LOCK:
            if t.lower().startswith(("http://", "https://")):
                rec = _translate(lambda: raw_evidence.capture_url(
                    t, seat_name, actor=self.actor.principal, specialty=specialty))
            else:
                rec = _translate(lambda: raw_evidence.capture_file(
                    t, seat_name, actor=self.actor.principal, specialty=specialty))
            data = raw_evidence.describe(rec)
            data.pop("path", None)
            data["raw_id"] = data.get("id", "")
            return self._finish_write(
                f"已捕获原文原件 {data.get('id', '')}（{data.get('media_type', '')}，"
                f"{data.get('size', 0)} 字节）",
                bool(publish),
                data,
            )

    def verify(self, ref_id: str, seat: Any, decision: str, tier: str = "company",
               raw: str = "", excerpt: str = "", reviewer: str = "", revise: bool = False,
               publish: bool = True, specialty: str = "") -> dict:
        rid = str(ref_id or "").strip()
        if not rid:
            raise StudioError("INVALID_ARGUMENTS", "ref_id 不能为空")
        reviewer_name = str(reviewer or "").strip() or self.actor.principal
        return self._write(
            seat, publish,
            lambda s: content.verify(
                str(tier or "company"), rid, str(decision or ""), str(excerpt or ""),
                reviewer_name, seat=s, revise=bool(revise), raw_id=str(raw or "").strip(),
                actor=self.actor.principal, specialty=specialty,
            ),
        )

    def verify_batch(self, items: list[dict], seat: Any = "", publish: bool = True,
                     specialty: str = "") -> dict:
        default_seat = str(seat or "").strip()
        if default_seat:
            self.actor.require_write_seat(default_seat)
        results: list[dict] = []
        succeeded = 0
        with _WRITE_LOCK:
            for i, it in enumerate(items, 1):
                try:
                    if not isinstance(it, dict):
                        raise StudioError("INVALID_ARGUMENTS", "每条必须是对象")
                    ref = str(it.get("ref_id") or it.get("edge_id") or "").strip()
                    item_seat = self.actor.require_write_seat(it.get("seat") or default_seat)
                    msg = _translate(lambda it=it, item_seat=item_seat, ref=ref: content.verify(
                        str(it.get("tier") or "company").strip(), ref,
                        str(it.get("decision") or "").strip(),
                        str(it.get("excerpt") or it.get("evidence_excerpt") or "").strip(),
                        str(it.get("reviewer") or "").strip() or self.actor.principal,
                        seat=item_seat,
                        revise=bool(it.get("revise") or False),
                        raw_id=str(it.get("raw") or it.get("raw_id") or "").strip(),
                        actor=self.actor.principal,
                        specialty=str(it.get("specialty") or specialty or "").strip(),
                    ))
                    results.append({"index": i, "ref_id": ref, "ok": True, "message": msg})
                    succeeded += 1
                except StudioError as e:
                    ref = str(it.get("ref_id") or it.get("edge_id") or "").strip() \
                        if isinstance(it, dict) else ""
                    results.append({"index": i, "ref_id": ref, "ok": False, "error": e.message,
                                    "code": e.code})
            data: dict = {
                "submitted": len(items),
                "succeeded": succeeded,
                "failed": len(items) - succeeded,
                "all_succeeded": succeeded == len(items),
                "results": results,
            }
            if succeeded and publish:
                try:
                    data.update(self._publish_locked())
                    data["published"] = True
                except StudioError as e:
                    data["published"] = False
                    data["publish_error"] = e.message
            elif succeeded:
                data["published"] = False
                data["next"] = "studio_publish"
            else:
                data["published"] = False
        return data

    def review(self, ref_id: str, scope: str, verdict: str, reason: str, seat: Any,
               tier: str = "company", reviewer: str = "", note: str = "", specialty: str = "",
               publish: bool = True) -> dict:
        rid = str(ref_id or "").strip()
        if not rid:
            raise StudioError("INVALID_ARGUMENTS", "ref_id 不能为空")
        reviewer_name = str(reviewer or "").strip() or self.actor.principal
        return self._write(
            seat, publish,
            lambda s: content.review(
                str(tier or "company"), rid, str(verdict or ""), reviewer_name,
                str(reason or ""), str(note or ""), str(scope or ""),
                specialty=str(specialty or ""), seat=s, actor=self.actor.principal,
            ),
        )

    def set_fields(self, table: str, row_id: str, values: dict[str, str], seat: Any,
                   publish: bool = True, specialty: str = "") -> dict:
        return self._write(
            seat, publish,
            lambda s: content.set_fields(str(table), str(row_id), values, s,
                                         actor=self.actor.principal, specialty=specialty),
        )

    def append(self, table: str, values: dict[str, str], seat: Any,
               publish: bool = True, specialty: str = "") -> dict:
        return self._write(
            seat, publish,
            lambda s: content.append_row(str(table), values, s,
                                         actor=self.actor.principal, specialty=specialty),
        )

    def append_batch(self, items: list[dict], seat: Any = "", publish: bool = True,
                     specialty: str = "") -> dict:
        default_seat = str(seat or "").strip()
        if default_seat:
            self.actor.require_write_seat(default_seat)
        out: list[dict] = []
        succeeded = 0
        with _WRITE_LOCK:
            for i, it in enumerate(items, 1):
                table = str(it.get("table") or "").strip() if isinstance(it, dict) else ""
                try:
                    if not isinstance(it, dict):
                        raise StudioError("INVALID_ARGUMENTS", "每条必须是对象")
                    if not table:
                        raise StudioError(
                            "INVALID_ARGUMENTS",
                            '每行必须带 "table" 字段，例如 {"table":"state_vars","id":"SV027",...}',
                        )
                    payload = it.get("values") if isinstance(it.get("values"), dict) else {
                        k: v for k, v in it.items() if k not in ("table", "seat")}
                    values = {str(k): ("" if v is None else str(v)) for k, v in payload.items()}
                    item_seat = self.actor.require_write_seat(it.get("seat") or default_seat)
                    item_spec = str(it.get("specialty") or specialty or "").strip()
                    actor_id = self.actor.principal
                    msg = _translate(
                        lambda table=table, values=values, item_seat=item_seat,
                        actor_id=actor_id, item_spec=item_spec:
                        content.append_row(
                            table, values, item_seat, actor=actor_id, specialty=item_spec,
                        )
                    )
                    out.append({"index": i, "table": table, "key": values.get("id", ""),
                                "ok": True, "message": msg})
                    succeeded += 1
                except StudioError as e:
                    out.append({"index": i, "table": table, "ok": False, "error": e.message,
                                "code": e.code})
            data: dict = {
                "submitted": len(items),
                "succeeded": succeeded,
                "failed": len(items) - succeeded,
                "all_succeeded": succeeded == len(items),
                "results": out,
            }
            if succeeded and publish:
                try:
                    data.update(self._publish_locked())
                    data["published"] = True
                except StudioError as e:
                    data["published"] = False
                    data["publish_error"] = e.message
            elif succeeded:
                data["published"] = False
                data["next"] = "studio_publish"
            else:
                data["published"] = False
        return data

    def add(self, table: str, values: dict[str, str], seat: Any,
            publish: bool = True, specialty: str = "") -> dict:
        return self._write(
            seat, publish,
            lambda s: content.add_row(str(table), values, s,
                                      actor=self.actor.principal, specialty=specialty),
        )

    def amend(self, table: str, row_id: str, values: dict[str, str], reason: str,
              seat: Any, by: str = "", publish: bool = True, specialty: str = "") -> dict:
        changed_by = str(by or "").strip() or self.actor.principal
        return self._write(
            seat, publish,
            lambda s: content.amend_row(
                str(table), str(row_id), values, str(reason or ""), changed_by, s,
                actor=self.actor.principal, specialty=specialty,
            ),
        )

    def decide(self, cand_id: str, decision: str, seat: Any, capability_id: str = "",
               merge_into: str = "", spec: str = "", note: str = "",
               publish: bool = True, specialty: str = "") -> dict:
        return self._write(
            seat, publish,
            lambda s: content.decide_candidate(
                str(cand_id), str(decision), str(capability_id or ""), str(merge_into or ""),
                str(spec or ""), str(note or ""), s,
                actor=self.actor.principal, specialty=specialty,
            ),
        )
