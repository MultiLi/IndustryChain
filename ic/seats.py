"""生效权限矩阵：全局专家注册表 ∩ 领域职责矩阵。

三层真源：
- 专家类型（方法/动作/复核资格/competency）在 `experts/<type>/profile.toml`，全局、领域无关；
- 领域职责（哪个判断槽位归哪类专家、用哪个 competency）在
  `domains/<domain>/responsibilities.json`，只引用专家 id 与 competency id；
- 本模块把两者编译成运行时消费的生效矩阵（保持原有 `matrix()` 形状），并做交叉校验。

M:N 不产生 M×N 份权限表：新增领域只写领域职责；新增专家类型只写 experts/；两者通过 id 引用。
运行期 actor 指派（谁以哪类专家身份服务哪个领域/专长）是下一步控制面，不在本模块。
"""
from __future__ import annotations

from functools import lru_cache

from . import domain, experts, tables


class SeatError(Exception):
    """席位不具备该动作资格，或专家/职责契约不可用。"""


def _compile(reg: dict, resp: dict) -> dict:
    profiles = reg["profiles"]
    order = reg["order"]
    E = tables.enums()
    seats = {
        eid: {"name": p["name"], "owns": p["owns"], "version": p["version"]}
        for eid, p in profiles.items()
    }
    table_owners = {t: list(m) for t, m in resp["table_owners"].items()}
    field_overrides = {k: list(m) for k, m in resp["field_overrides"].items()}
    conditional = {
        t: {"column": spec["column"],
            "owners": {v: list(m) for v, m in spec["owners"].items()}}
        for t, spec in resp["conditional"].items()
    }
    review_scopes: dict[str, list[str]] = {}
    review_domain_required: dict[str, bool] = {}
    for scope in E.get("review_scope", []):
        owners = [eid for eid in order if scope in profiles[eid]["review_scopes"]]
        if owners:
            review_scopes[scope] = owners
            review_domain_required[scope] = any(
                scope in profiles[eid]["review_scopes_requiring_specialty"] for eid in owners
            )
    return {
        "seats": seats,
        "expert_order": list(order),
        "expert_registry_version": reg["version"],
        "requires_specialty": {
            eid: bool(profiles[eid]["review_scopes_requiring_specialty"])
            for eid in order
        },
        "responsibility_version": resp["version"],
        "specialties": list(resp["specialties"]),
        "table_owners": table_owners,
        "public_fields": list(resp["public_fields"]),
        "public_field_owners": list(resp["public_field_owners"]),
        "field_overrides": field_overrides,
        "conditional": conditional,
        "actions": {
            "capture": [eid for eid in order if "capture" in profiles[eid]["actions"]],
            "decide_candidate": [
                eid for eid in order if "decide_candidate" in profiles[eid]["actions"]
            ],
            "verify": {tier: list(m) for tier, m in resp["actions"]["verify"].items()},
            "review_scopes": review_scopes,
            "review_domain_required": review_domain_required,
        },
    }


@lru_cache(maxsize=1)
def matrix() -> dict:
    try:
        reg = experts.load()
        resp = domain.responsibilities()
        return _compile(reg, resp)
    except (experts.RegistryError, domain.PackError) as e:
        raise SeatError(f"专家/职责契约无法加载：{e}") from e


def expert_profiles() -> dict:
    """完整专家类型定义（有序，供 agent 清单与测试消费）。"""
    reg = experts.load()
    return {
        "version": reg["version"],
        "order": reg["order"],
        "fingerprint": experts.fingerprint(),
        "profiles": reg["profiles"],
    }


def specialties() -> list[str]:
    """本领域认可的复核专长（specialty）列表，来自 responsibilities.json。"""
    return list(matrix()["specialties"])


def requires_specialty(expert_type: str) -> bool:
    """该专家类型是否必须有领域专长（来自全局 profile 派生，不另列名单）。"""
    return bool(matrix().get("requires_specialty", {}).get(str(expert_type or "").strip(), False))


def specialty_expert_types() -> tuple[str, ...]:
    """按专家顺序返回按 specialty 授权与切片的专家类型（technical / llm_compute …）。"""
    req = matrix().get("requires_specialty", {})
    return tuple(et for et in matrix()["expert_order"] if req.get(et))


def content_seats() -> tuple[str, ...]:
    return tuple(matrix()["seats"])


def seat_names() -> dict:
    return {k: v["name"] for k, v in matrix()["seats"].items()}


def ensure_seat(seat: str) -> str:
    s = (seat or "").strip()
    if s not in matrix()["seats"]:
        known = " / ".join(f"{k}（{v['name']}）" for k, v in matrix()["seats"].items())
        raise SeatError(f"必须指定内容席位（--seat 或 IC_SEAT）：{known}；实际 {seat!r}")
    return s


def row_owners(table: str, row: dict) -> tuple[str, ...]:
    cond = matrix().get("conditional", {}).get(table)
    if cond:
        value = (row.get(cond["column"]) or "").strip()
        owners = cond["owners"].get(value)
        return tuple(owners or ())
    return tuple(matrix()["table_owners"].get(table, ()))


def field_owners(table: str, field: str, row: dict) -> tuple[str, ...]:
    if field in matrix()["public_fields"]:
        return tuple(matrix()["public_field_owners"])
    override = matrix().get("field_overrides", {}).get(f"{table}.{field}")
    if override is not None:
        return tuple(override)
    return row_owners(table, row)


def _names(seats) -> str:
    names = seat_names()
    return " / ".join(f"{s}({names.get(s, s)})" for s in seats) or "（无）"


def ensure_row(table: str, row: dict, seat: str, action: str = "写") -> None:
    seat = ensure_seat(seat)
    owners = row_owners(table, row)
    if seat not in owners:
        cond = matrix().get("conditional", {}).get(table)
        hint = ""
        if cond:
            hint = f"（按 {cond['column']}={row.get(cond['column'], '')!r} 判定）"
        raise SeatError(
            f"{seat} 不可{action} {table}{hint}：该记录归 {_names(owners)}。"
        )


def ensure_field(table: str, field: str, row: dict, seat: str) -> None:
    seat = ensure_seat(seat)
    owners = field_owners(table, field, row)
    if seat not in owners:
        raise SeatError(
            f"{seat} 不可写 {table}.{field}：该字段归 {_names(owners)}。"
        )


def verify_owners(tier: str) -> tuple[str, ...]:
    return tuple(matrix()["actions"]["verify"].get(tier, ()))


def ensure_verify(tier: str, seat: str) -> None:
    seat = ensure_seat(seat)
    owners = verify_owners(tier)
    if seat not in owners:
        raise SeatError(
            f"{seat} 不可核验 {tier}：该层核验归 {_names(owners)}。"
        )


def review_scope_owners(scope: str) -> tuple[str, ...]:
    return tuple(matrix()["actions"]["review_scopes"].get(scope, ()))


def ensure_review(scope: str, seat: str, specialty: str = "") -> None:
    seat = ensure_seat(seat)
    owners = review_scope_owners(scope)
    if not owners:
        raise SeatError(
            f"未知复核 scope {scope!r}，可选：{sorted(matrix()['actions']['review_scopes'])}"
        )
    if seat not in owners:
        raise SeatError(
            f"{seat} 不具备 {scope} 复核资格：该 scope 归 {_names(owners)}。"
        )
    if matrix()["actions"]["review_domain_required"].get(scope) and not specialty.strip():
        raise SeatError(
            f"scope={scope} 必须填写复核专长 --specialty（兼容别名 --domain；"
            f"例如 {', '.join(specialties()[:3])}）。"
        )


def capture_owners() -> tuple[str, ...]:
    """可捕获 raw 原文凭证的席位。raw 不是判断，但它是核验的锚点，必须留捕获人。"""
    return tuple(matrix()["actions"].get("capture", ()))


def ensure_capture(seat: str) -> None:
    seat = ensure_seat(seat)
    owners = capture_owners()
    if seat not in owners:
        raise SeatError(
            f"{seat} 不可捕获 raw 原件：该动作归 {_names(owners)}。"
            f"宏观研究者只做 structural 复核与口径建议，不生产原始凭证。"
        )


def decide_candidate_owners() -> tuple[str, ...]:
    return tuple(matrix()["actions"]["decide_candidate"])


def ensure_decide_candidate(seat: str) -> None:
    seat = ensure_seat(seat)
    owners = decide_candidate_owners()
    if seat not in owners:
        raise SeatError(f"{seat} 不可判决候选能力：该动作归 {_names(owners)}。")


# ------------------------------------------------------------------ 契约校验


def _nonempty_str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _str_list(v) -> bool:
    return isinstance(v, list) and all(_nonempty_str(x) for x in v)


def _dup(v: list) -> bool:
    return len(v) != len(set(v))


def validation_errors() -> list[str]:
    """校验全局专家注册表语义 + 领域职责矩阵引用与覆盖；返回错误清单（空 = 通过）。

    由 `tools/arch_check.py`、`tests/test_experts.py` 与合成领域包一致性测试调用。
    """
    errors: list[str] = []
    try:
        reg = experts.load()
    except experts.RegistryError as e:
        return [f"[experts] {e}"]
    try:
        resp = domain.responsibilities()
    except domain.PackError as e:
        return [f"[responsibilities] {e}"]

    E = tables.enums()
    profiles = reg["profiles"]
    order = reg["order"]
    scope_enum = [str(v) for v in E.get("review_scope", [])]
    scope_requires: dict[str, bool] = {}

    # 1) 专家注册表语义：复核 scope 必须属于内核枚举；每个 scope 至少一位合格专家；
    #    同一 scope 对「是否需要 specialty」的要求必须一致。
    for eid in order:
        p = profiles[eid]
        for s in p["review_scopes"]:
            if s not in scope_enum:
                errors.append(f"[experts] 专家 {eid} 的 review_scope '{s}' 不在枚举 {scope_enum}")
                continue
            needs = s in p["review_scopes_requiring_specialty"]
            if s in scope_requires and scope_requires[s] != needs:
                errors.append(
                    f"[experts] scope '{s}' 在专家之间对 requires_specialty 要求不一致"
                )
            scope_requires[s] = needs
    for s in scope_enum:
        if s not in scope_requires:
            errors.append(f"[experts] 没有任何专家类型具备 scope '{s}' 的复核资格")

    # 2) 版本与专长
    if not isinstance(resp.get("version"), int) or isinstance(resp.get("version"), bool) \
            or resp["version"] < 1:
        errors.append(f"[responsibilities] version 必须是正整数，实际 {resp.get('version')!r}")
    if resp.get("experts_registry_version") != reg["version"]:
        errors.append(
            f"[responsibilities] experts_registry_version={resp.get('experts_registry_version')!r} "
            f"与全局专家注册表 version={reg['version']} 不一致；注册表变更需显式升级领域包"
        )
    layer_vals = {str(v) for v in E.get("layer", [])}
    spec = resp.get("specialties")
    if not _str_list(spec) or not spec or _dup(spec):
        errors.append("[responsibilities] specialties 必须是无重复的非空字符串数组")
    else:
        missing_spec = sorted(layer_vals - set(spec))
        extra_spec = sorted(set(spec) - layer_vals)
        if missing_spec or extra_spec:
            errors.append(
                f"[responsibilities] specialties 必须与 layer 枚举一致：缺 {missing_spec}，多 {extra_spec}"
            )

    def check_owner_map(obj, where: str) -> None:
        if not isinstance(obj, dict) or not obj:
            errors.append(f"[responsibilities] {where} 必须是非空对象（expert -> competency）")
            return
        for eid, comp in obj.items():
            p = profiles.get(eid)
            if p is None:
                errors.append(f"[responsibilities] {where} 引用未知专家类型 '{eid}'")
                continue
            if not p["writes"]:
                errors.append(f"[responsibilities] {where} 不能指派给不写字段的专家 '{eid}'")
            comp_ids = {c["id"] for c in p["competencies"]}
            if comp not in comp_ids:
                errors.append(
                    f"[responsibilities] {where} 的 competency '{comp}' 未在专家 {eid} 的 profile 中声明"
                )

    # 3) 表归属
    to = resp.get("table_owners")
    if not isinstance(to, dict):
        errors.append("[responsibilities] table_owners 必须是对象")
        to = {}
    for table, mapping in to.items():
        if table not in tables.TABLES:
            errors.append(f"[responsibilities] table_owners 含未知表 '{table}'")
        check_owner_map(mapping, f"table_owners.{table}")

    # 需要归属的可写表与内核动作来自代码；用局部导入避免与 content 的循环依赖。
    try:
        from . import content as _content
        writable = (set(_content.EDITABLE_FIELDS) | set(_content.APPENDABLE_TABLES)
                    | set(_content.STRUCTURAL_ADDS) | set(_content.AMENDABLE_TABLES))
        missing_owned = sorted(writable - set(to))
        if missing_owned:
            errors.append(f"[responsibilities] 可写表缺少归属规则（默认放权）：{missing_owned}")
    except Exception as e:  # pragma: no cover - 仅在循环导入异常时暴露
        errors.append(f"[responsibilities] 无法核对可写表覆盖：{e}")

    # 4) 公共字段与字段覆盖
    pf = resp.get("public_fields")
    if not _str_list(pf) or not pf or _dup(pf):
        errors.append("[responsibilities] public_fields 必须是无重复的非空字符串数组")
    else:
        all_cols = {c.name for t in tables.TABLES.values() for c in t.cols}
        for f in pf:
            if f not in all_cols:
                errors.append(f"[responsibilities] public_fields 含不存在的列名 '{f}'")
    pfo = resp.get("public_field_owners")
    if isinstance(pfo, dict):
        check_owner_map(pfo, "public_field_owners")
    else:
        errors.append("[responsibilities] public_field_owners 必须是对象（expert -> competency）")

    fo = resp.get("field_overrides", {})
    if not isinstance(fo, dict):
        errors.append("[responsibilities] field_overrides 必须是对象")
        fo = {}
    for key, mapping in fo.items():
        table, dot, field = str(key).partition(".")
        t = tables.TABLES.get(table)
        if not dot or t is None or field not in {c.name for c in t.cols}:
            errors.append(f"[responsibilities] field_overrides 指向不存在的列 '{key}'")
        check_owner_map(mapping, f"field_overrides.{key}")

    # 5) 条件归属：必须覆盖条件列枚举的全部取值，且列必须存在并是枚举列
    cond = resp.get("conditional", {})
    if not isinstance(cond, dict):
        errors.append("[responsibilities] conditional 必须是对象")
        cond = {}
    for table, spec2 in cond.items():
        where = f"conditional.{table}"
        t = tables.TABLES.get(table)
        if t is None:
            errors.append(f"[responsibilities] {where} 指向未知表")
            continue
        if not isinstance(spec2, dict) or "column" not in spec2 or "owners" not in spec2:
            errors.append(f"[responsibilities] {where} 必须包含 column 与 owners")
            continue
        col = next((c for c in t.cols if c.name == spec2["column"]), None)
        if col is None:
            errors.append(f"[responsibilities] {where}.column '{spec2['column']}' 不是表 {table} 的列")
            continue
        if not col.enum or col.enum not in E:
            errors.append(f"[responsibilities] {where}.column '{col.name}' 不是枚举列，不能做条件归属")
            continue
        om = spec2["owners"]
        if not isinstance(om, dict):
            errors.append(f"[responsibilities] {where}.owners 必须是对象")
            continue
        vals = [str(v) for v in E[col.enum]]
        missing = [v for v in vals if v not in om]
        extra = [v for v in om if v not in vals]
        if missing or extra:
            errors.append(
                f"[responsibilities] {where}.owners 必须覆盖枚举 {col.enum} 的全部取值："
                f"缺 {missing}，多 {extra}"
            )
        for value, mapping in om.items():
            check_owner_map(mapping, f"{where}.owners[{value}]")
        if table not in to:
            errors.append(f"[responsibilities] {where} 的条件表未出现在 table_owners")

    # 6) 动作：领域职责目前只配置 verify 的层级归属
    acts = resp.get("actions")
    if not isinstance(acts, dict):
        errors.append("[responsibilities] actions 必须是对象")
        acts = {}
    unknown_actions = sorted(set(acts) - {"verify"})
    if unknown_actions:
        errors.append(
            f"[responsibilities] actions 含内核未支持的动作 {unknown_actions}；"
            f"capture/decide_candidate/review 资格由全局专家 profile 决定"
        )
    verify = acts.get("verify")
    if not isinstance(verify, dict):
        errors.append("[responsibilities] actions.verify 必须是对象")
    else:
        try:
            from . import content as _content
            expected_tiers = set(_content.TIER_TABLE)
        except Exception:  # pragma: no cover
            expected_tiers = {"capability", "holder", "company"}
        missing_tiers = sorted(expected_tiers - set(verify))
        extra_tiers = sorted(set(verify) - expected_tiers)
        if missing_tiers or extra_tiers:
            errors.append(
                f"[responsibilities] actions.verify 必须覆盖核验层 {sorted(expected_tiers)}："
                f"缺 {missing_tiers}，多 {extra_tiers}"
            )
        for tier, mapping in verify.items():
            check_owner_map(mapping, f"actions.verify.{tier}")
    return errors
