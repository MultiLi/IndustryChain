"""运行期 actor 指派控制面（数据根内，随环境隔离）。

三层权限在运行期取交集：
1. 调用凭证/交界面声明的内容席位（MCP 凭证的 seats 或 CLI/网页显式 seat）；
2. 本模块的 actor 指派：``actor_id × expert_type × domain × specialties[] × active``；
3. 全局 ``experts/`` 与领域 ``responsibilities.json`` 编译的生效职责矩阵。

文件位于 ``<数据根>/<env>/work/actors.json``，属于运行期调度数据而非仓内契约：

    {
      "version": 1,
      "domain": "ai-compute",
      "experts_registry_version": 1,
      "assignments": [
        {"actor_id": "tech-1", "expert_type": "technical", "domain": "ai-compute",
         "specialties": ["equipment", "material"], "active": true}
      ]
    }

每次成功写回都会在 ``actor_actions`` 追加 actor_id、expert_type、domain、specialty、
profile_version 与 expert_registry_version，历史结论才可解释。MCP 入口以已认证
``principal`` 作为 actor_id；CLI/网页本地入口没有认证，``--actor`` / 表单值是自报标识，
用于防误用与追溯，不是安全边界。
"""
from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from . import config, experts, seats, store, tables

CONTROL_VERSION = 1
_ACTOR_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")
_ROOT_KEYS = {"version", "domain", "experts_registry_version", "assignments"}
_ASSIGN_KEYS = {"actor_id", "expert_type", "domain", "specialties", "active"}


class ActorError(seats.SeatError):
    """actor 未登记、指派停用、专长不符或控制面文件损坏。"""


def _registry() -> dict:
    return experts.load()


def empty_data() -> dict:
    return {
        "version": CONTROL_VERSION,
        "domain": config.DOMAIN,
        "experts_registry_version": _registry()["version"],
        "assignments": [],
    }


def _validate_data(data: Any) -> list[str]:
    """返回控制面语义错误清单；文件缺失时不调用。"""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["actors 控制面顶层必须是对象"]
    unknown = sorted(set(data) - _ROOT_KEYS)
    if unknown:
        errors.append(f"actors 控制面含未知字段 {unknown}")
    missing = sorted(_ROOT_KEYS - set(data))
    if missing:
        errors.append(f"actors 控制面缺少字段 {missing}")
        return errors
    reg = _registry()
    profiles = reg["profiles"]
    domain_specs = list(seats.specialties())
    spec_set = set(domain_specs)
    if data["version"] != CONTROL_VERSION:
        errors.append(f"actors.version 必须为 {CONTROL_VERSION}，实际 {data['version']!r}")
    if data["domain"] != config.DOMAIN:
        errors.append(
            f"actors.domain={data['domain']!r} 与当前领域 {config.DOMAIN!r} 不一致；"
            f"一个数据根只绑定一个领域包"
        )
    if data["experts_registry_version"] != reg["version"]:
        errors.append(
            f"actors.experts_registry_version={data['experts_registry_version']!r} "
            f"与当前专家注册表 version={reg['version']} 不一致"
        )
    rows = data["assignments"]
    if not isinstance(rows, list):
        errors.append("actors.assignments 必须是数组")
        return errors
    seen: set[tuple[str, str, str]] = set()
    for i, a in enumerate(rows):
        where = f"assignments[{i}]"
        if not isinstance(a, dict):
            errors.append(f"{where} 必须是对象")
            continue
        extra = sorted(set(a) - _ASSIGN_KEYS)
        miss = sorted(_ASSIGN_KEYS - set(a))
        if extra or miss:
            errors.append(f"{where} 字段不合法：缺 {miss}，多 {extra}")
            continue
        aid = a["actor_id"]
        if not isinstance(aid, str) or not _ACTOR_RE.match(aid):
            errors.append(
                f"{where}.actor_id={aid!r} 非法（只允许小写字母/数字/下划线/点/连字符，1-64）"
            )
            continue
        et = a["expert_type"]
        if et not in profiles:
            errors.append(f"{where}.expert_type={et!r} 未在全局专家注册表声明")
            continue
        if a["domain"] != config.DOMAIN:
            errors.append(f"{where}.domain={a['domain']!r} 与当前领域 {config.DOMAIN!r} 不一致")
        specs = a["specialties"]
        if not isinstance(specs, list) or any(not isinstance(s, str) or not s.strip() for s in specs):
            errors.append(f"{where}.specialties 必须是字符串数组")
        else:
            if len(set(specs)) != len(specs):
                errors.append(f"{where}.specialties 不得重复")
            bad = sorted(set(specs) - spec_set)
            if bad:
                errors.append(f"{where}.specialties 含领域包未声明的专长 {bad}")
            if seats.requires_specialty(et) and not specs:
                errors.append(f"{where} {et} 指派必须至少声明一个 specialty")
        if not isinstance(a["active"], bool):
            errors.append(f"{where}.active 必须是布尔值")
        key = (str(aid), et, str(a["domain"]))
        if key in seen:
            errors.append(f"{where} 重复指派：{key}")
        seen.add(key)
    return errors


def _load_raw() -> Any:
    try:
        return store.read_json(config.ACTORS_FILE)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        raise ActorError(f"无法读取 actor 控制面 {config.ACTORS_FILE}：{e}") from e


def validation_errors() -> list[str]:
    """仓内/沙盒控制面文件结构校验；文件不存在视为尚未配置（返回空）。"""
    if not config.ACTORS_FILE.is_file():
        return []
    try:
        data = _load_raw()
    except ActorError as e:
        return [str(e)]
    return _validate_data(data)


def _normalize(data: dict) -> dict:
    rows = sorted(
        (dict(a, specialties=list(a["specialties"])) for a in data["assignments"]),
        key=lambda a: (a["actor_id"], a["expert_type"], a["domain"]),
    )
    return {
        "version": CONTROL_VERSION,
        "domain": config.DOMAIN,
        "experts_registry_version": _registry()["version"],
        "assignments": rows,
    }


def load() -> dict:
    """加载当前环境的控制面；文件缺失时返回空指派（读取不报错）。"""
    try:
        data = _load_raw()
    except ActorError:
        raise
    if data is None:
        return empty_data()
    errors = _validate_data(data)
    if errors:
        raise ActorError("actor 控制面不合法：" + "；".join(errors))
    return _normalize(data)


def save(data: dict) -> None:
    normalized = _normalize(data)
    errors = _validate_data(normalized)
    if errors:
        raise ActorError("actor 控制面不合法：" + "；".join(errors))
    store.write_json(config.ACTORS_FILE, normalized)


def fingerprint() -> str:
    """控制面文件指纹，供 run log / manifest 追溯；缺失时返回空串。"""
    if not config.ACTORS_FILE.is_file():
        return ""
    try:
        return hashlib.sha256(store.read_bytes(config.ACTORS_FILE)).hexdigest()[:16]
    except OSError:
        return ""


def assignments(include_inactive: bool = True) -> list[dict]:
    rows = load()["assignments"]
    if not include_inactive:
        rows = [a for a in rows if a["active"]]
    return [dict(a, specialties=list(a["specialties"])) for a in rows]


def for_actor(actor_id: str, include_inactive: bool = True) -> list[dict]:
    aid = str(actor_id or "").strip()
    rows = [a for a in assignments(include_inactive) if a["actor_id"] == aid]
    return rows


def normalize_specialties(raw: list[str] | tuple[str, ...] | None) -> list[str]:
    """按领域包 specialties 的稳定顺序去重；未知专长留给校验报错。"""
    vals = [str(s or "").strip() for s in (raw or []) if str(s or "").strip()]
    order = {s: i for i, s in enumerate(seats.specialties())}
    out = sorted(dict.fromkeys(vals), key=lambda s: (order.get(s, len(order)), s))
    return out


def upsert(actor_id: str, expert_type: str, specialties: list[str] | tuple[str, ...] = (),
           active: bool = True, domain: str | None = None) -> dict:
    """新增或更新一条 actor 指派（同 actor_id+expert_type+domain 覆盖）。"""
    aid = str(actor_id or "").strip()
    et = str(expert_type or "").strip()
    if not _ACTOR_RE.match(aid):
        raise ActorError(
            f"actor_id={aid!r} 非法：只允许小写字母/数字/下划线/点/连字符，1-64 字符"
        )
    if et not in _registry()["profiles"]:
        raise ActorError(
            f"未知 expert_type={et!r}；可选：{' / '.join(_registry()['order'])}"
        )
    data = load()
    dom = str(domain or config.DOMAIN).strip()
    row = {
        "actor_id": aid,
        "expert_type": et,
        "domain": dom,
        "specialties": normalize_specialties(specialties),
        "active": bool(active),
    }
    data["assignments"] = [
        a for a in data["assignments"]
        if not (a["actor_id"] == aid and a["expert_type"] == et and a["domain"] == dom)
    ]
    data["assignments"].append(row)
    save(data)
    return next(
        a for a in assignments()
        if a["actor_id"] == aid and a["expert_type"] == et and a["domain"] == dom
    )


def remove(actor_id: str, expert_type: str, domain: str | None = None) -> bool:
    aid = str(actor_id or "").strip()
    et = str(expert_type or "").strip()
    dom = str(domain or config.DOMAIN).strip()
    data = load()
    before = len(data["assignments"])
    data["assignments"] = [
        a for a in data["assignments"]
        if not (a["actor_id"] == aid and a["expert_type"] == et and a["domain"] == dom)
    ]
    if len(data["assignments"]) == before:
        return False
    save(data)
    return True


def authorize(actor_id: str, expert_type: str, specialty: str = "",
              domain: str | None = None) -> dict:
    """解析 actor 在本领域/专家类型的有效指派与 profile 版本。

    写动作必须在这里获得有效指派；technical 指派必须至少声明一个 specialty。
    有多个可选专长而未显式指定时拒绝，避免把写入归到猜测的专长。
    """
    aid = str(actor_id or "").strip()
    et = str(expert_type or "").strip()
    dom = str(domain or config.DOMAIN).strip()
    if not aid:
        raise ActorError(
            "缺少运行期 actor：MCP 由凭证 principal 自动绑定；CLI/网页必须显式提供 "
            "--actor <actor_id> 或 IC_ACTOR=<actor_id>。先由管理员在数据根登记："
            "python3 -m ic.desk actors set <actor_id> --expert <type> [--specialty <s>]"
        )
    reg = _registry()
    if et not in reg["profiles"]:
        raise ActorError(f"未知 expert_type={et!r}")
    try:
        data = load()
    except ActorError as e:
        raise ActorError(str(e)) from e
    mine = [a for a in data["assignments"]
            if a["actor_id"] == aid and a["domain"] == dom and a["expert_type"] == et]
    if not mine:
        known = [
            f"{a['expert_type']}({a['domain']})" for a in data["assignments"]
            if a["actor_id"] == aid
        ]
        hint = f"该 actor 当前已有指派：{'、'.join(known)}。" if known else ""
        raise ActorError(
            f"actor {aid!r} 尚未在领域 {dom!r} 被指派为 {et!r}，不能执行该动作。{hint}"
            f"由管理员登记：python3 -m ic.desk actors set {aid} --expert {et}"
            + (" --specialty <专长>" if seats.requires_specialty(et) else "")
        )
    a = mine[0]
    if not a["active"]:
        raise ActorError(
            f"actor {aid!r} 的 {et}({dom}) 指派已停用；"
            f"由管理员重新激活：python3 -m ic.desk actors set {aid} --expert {et} ..."
        )
    allowed = list(a["specialties"])
    spec = str(specialty or "").strip()
    if spec:
        if spec not in allowed:
            raise ActorError(
                f"actor {aid!r} 的 {et} 指派未包含专长 {spec!r}；"
                f"允许：{allowed or '无（该专家类型不按专长授权）'}"
            )
    elif len(allowed) == 1:
        spec = allowed[0]
    elif not allowed:
        spec = ""
    else:
        raise ActorError(
            f"actor {aid!r} 的 {et} 指派有多个专长 {allowed}，"
            f"本次写回必须用 specialty/--specialty 明确一个"
        )
    profile = reg["profiles"][et]
    return {
        "actor_id": aid,
        "expert_type": et,
        "domain": dom,
        "specialty": spec,
        "profile_version": int(profile["version"]),
        "expert_registry_version": int(reg["version"]),
    }


def action_row(auth: dict, action: str, tier: str = "", ref_id: str = "") -> dict:
    """构造 actor_actions 一行；调用方应与判断写入放进同一事务。"""
    row = {c.name: "" for c in tables.TABLES["actor_actions"].cols}
    row.update({
        "recorded_at": datetime.now(UTC).astimezone().isoformat(timespec="seconds"),
        "action": str(action),
        "actor_id": str(auth.get("actor_id") or ""),
        "expert_type": str(auth.get("expert_type") or ""),
        "domain": str(auth.get("domain") or ""),
        "specialty": str(auth.get("specialty") or ""),
        "profile_version": str(auth.get("profile_version") or ""),
        "expert_registry_version": str(auth.get("expert_registry_version") or ""),
        "tier": str(tier or ""),
        "ref_id": str(ref_id or ""),
    })
    return row


def read_actions() -> list[dict]:
    return tables.read_table("actor_actions")


def _seed_test_data() -> dict:
    specs = list(seats.specialties())
    first = [specs[0]] if specs else []

    def row(aid: str, et: str, sp: list[str] | None = None) -> dict:
        return {
            "actor_id": aid, "expert_type": et, "domain": config.DOMAIN,
            "specialties": list(specs if sp is None and seats.requires_specialty(et) else (sp or [])),
            "active": True,
        }

    rows = [
        row("tester", "technical", specs),
        row("tester", "llm_compute", specs),
        row("tester", "research"),
        row("tester", "macro"),
        row("reviewer", "technical", specs),
        row("reviewer", "llm_compute", specs),
        row("reviewer", "research"),
        row("reviewer", "macro"),
        row("research-only", "research"),
        row("research-1", "research"),
        row("research-2", "research"),
        row("macro-1", "macro"),
        row("tech-1", "technical", specs),
        row("ci-technical", "technical", first),
        row("llm-1", "llm_compute", specs),
    ]
    return {
        "version": CONTROL_VERSION,
        "domain": config.DOMAIN,
        "experts_registry_version": _registry()["version"],
        "assignments": sorted(rows, key=lambda a: (a["actor_id"], a["expert_type"])),
    }


def seed_test() -> None:
    """仅 test 沙盒种子使用：写入一组合成 actor 指派，绝不调用于 prod。"""
    if config.ENV != "test":
        raise ActorError("actors.seed_test 只允许在 test 环境调用")
    data = _seed_test_data()
    errors = _validate_data(data)
    if errors:
        raise ActorError("测试 actor 种子不合法：" + "；".join(errors))
    store.write_json(config.ACTORS_FILE, _normalize(data))


def from_ledger() -> dict:
    """从既有核验/复核台账推导一份 actor 指派草案（迁移工具，不自动写文件）。

    可确定的信息：evidence_links 的 seat（作者类型，technical 专长取目标领域 layer）；
    reviews 的 scope（technical -> technical + reviewer_domain；structural -> macro）。
    仅有 evidence scope 且未在任何 evidence_links 出现的复核人无法判断属于技术还是行研，
    放进 skipped，由管理员显式决定，不擅自授予写权限。
    """
    specs = set(seats.specialties())
    reg = _registry()
    found: dict[tuple[str, str], set[str]] = {}
    skipped: dict[str, dict[str, int]] = {}

    def add(aid: str, et: str, more: list[str] | None = None) -> None:
        if not _ACTOR_RE.match(aid) or et not in reg["profiles"]:
            skipped.setdefault(aid or "<blank>", {"invalid_or_unknown": 1})["invalid_or_unknown"] = (
                skipped.get(aid or "<blank>", {}).get("invalid_or_unknown", 0) + 1
            )
            return
        vals = [s for s in (more or []) if s in specs] if seats.requires_specialty(et) else []
        found.setdefault((aid, et), set()).update(vals)

    try:
        from . import workboard
    except Exception:  # pragma: no cover - 仅导入失败时退化
        workboard = None

    for link in tables.read_table("evidence_links"):
        aid = (link.get("reviewer") or "").strip()
        seat = (link.get("seat") or "").strip()
        if seat not in reg["profiles"] or "capture" not in reg["profiles"][seat]["actions"]:
            skipped.setdefault(aid or "<blank>", {}).setdefault("unknown_seat", 0)
            skipped[aid or "<blank>"]["unknown_seat"] += 1
            continue
        more: list[str] = []
        if seats.requires_specialty(seat) and workboard is not None:
            spec = workboard.record_specialty(link.get("tier", ""), link.get("ref_id", ""))
            if spec:
                more.append(spec)
        add(aid, seat, more)

    for r in tables.read_table("reviews"):
        aid = (r.get("reviewer") or "").strip()
        scope = (r.get("scope") or "").strip()
        if scope == "technical":
            spec = (r.get("reviewer_domain") or "").strip()
            add(aid, "technical", [spec] if spec else [])
        elif scope == "structural":
            add(aid, "macro")
        else:
            known = [et for (actor, et) in found if actor == aid]
            if not known:
                entry = skipped.setdefault(aid or "<blank>", {})
                entry["evidence_only_reviewer"] = entry.get("evidence_only_reviewer", 0) + 1

    for q in tables.read_table("verify_queue"):
        aid = (q.get("reviewer") or "").strip()
        if aid and not (q.get("decision") or "").strip():
            continue
        if aid and not any(actor == aid for (actor, _et) in found):
            entry = skipped.setdefault(aid, {})
            entry["queue_decision_without_ledger_seat"] = (
                entry.get("queue_decision_without_ledger_seat", 0) + 1
            )

    rows = []
    unresolved_technical = []
    for (aid, et), specs_found in sorted(found.items()):
        if seats.requires_specialty(et) and not specs_found:
            unresolved_technical.append(aid)
            continue
        rows.append({
            "actor_id": aid,
            "expert_type": et,
            "domain": config.DOMAIN,
            "specialties": (normalize_specialties(list(specs_found))
                            if seats.requires_specialty(et) else []),
            "active": True,
        })
    for aid in unresolved_technical:
        skipped.setdefault(aid, {})["technical_without_specialty"] = (
            skipped.get(aid, {}).get("technical_without_specialty", 0) + 1
        )
    for _aid, marks in skipped.items():
        for t in ("technical_without_specialty",):
            if t in marks:
                marks["count"] = marks.get("count", 0) + marks.pop(t)
    return {
        "version": CONTROL_VERSION,
        "domain": config.DOMAIN,
        "experts_registry_version": reg["version"],
        "assignments": rows,
        "skipped": {k: v for k, v in sorted(skipped.items()) if k},
    }


def bootstrap_from_ledger() -> dict:
    """把 from_ledger 的赋值写入控制面（仅当当前没有指派时允许）。"""
    existing = load()
    if existing["assignments"]:
        raise ActorError(
            f"actor 控制面已有 {len(existing['assignments'])} 条指派；"
            f"拒绝自动 bootstrap 覆盖，请用 actors set/remove 显式调整"
        )
    plan = from_ledger()
    if not plan["assignments"]:
        raise ActorError("台账中未找到可确定的 actor 指派；未写入")
    data = {
        "version": CONTROL_VERSION,
        "domain": config.DOMAIN,
        "experts_registry_version": plan["experts_registry_version"],
        "assignments": plan["assignments"],
    }
    save(data)
    return {"assigned": len(plan["assignments"]), "assignments": assignments(),
            "skipped": plan["skipped"]}
