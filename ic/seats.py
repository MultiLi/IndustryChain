"""席位权限矩阵：内容侧谁能写什么、谁有资格做哪种复核。

原则真源是 docs/COLLAB.md；本模块读取 schema/seats.json，把可执行部分
提供给 content / desk / 测试消费。其他模块不得另硬编码一份席位权限。
"""
from __future__ import annotations

import json
from functools import lru_cache

from . import config


class SeatError(Exception):
    """席位不具备该动作资格。"""


@lru_cache(maxsize=1)
def matrix() -> dict:
    return json.loads((config.SCHEMA / "seats.json").read_text(encoding="utf-8"))


def content_seats() -> tuple[str, ...]:
    return tuple(matrix()["seats"])


def seat_names() -> dict[str, str]:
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


def ensure_review(scope: str, seat: str, domain: str = "") -> None:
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
    if matrix()["actions"]["review_domain_required"].get(scope) and not domain.strip():
        raise SeatError(f"scope={scope} 必须填写复核领域 --domain（例如 memory / foundry）。")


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
