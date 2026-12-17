"""领域包（Domain Pack）加载。

领域包是仓内契约，不是用户数据：它描述一个领域的词表、规则权重、口径说明、
职责矩阵（只引用全局 `experts/` 的专家类型与 competency）与合成种子。
内核代码与表结构保持领域无关，同一份代码通过 `IC_DOMAIN`
加载不同领域包；数据在仓外，一个数据实例只绑定一个领域包（见 config 的守卫）。

边界：
- 可配置：领域词表取值与标签、分层权重、核验优先级权重、证据分桶、非流边类型、
  硬依赖/软关系分类、唯一来源角色、口径说明、来源提示、专长列表与领域职责矩阵。
- 内核稳定：六类知识层 id 与表结构、review 流程动作、append-only/原件锚定/
  prod 只读等证据纪律。改这些是内核变更，必须随代码与测试走。
"""
from __future__ import annotations

import hashlib
import json
import tomllib
from pathlib import Path

from . import config

PACK_FILES = ("pack.toml", "enums.json", "framework.json", "responsibilities.json")
REQUIRED_FIELDS = {"id": str, "name": str, "version": int, "description": str}


class PackError(Exception):
    """领域包缺失、格式错误或与 IC_DOMAIN 不一致。"""


def _read_text(name: str) -> str:
    path = config.DOMAIN_DIR / name
    try:
        return path.read_text(encoding="utf-8")
    except OSError as e:
        raise PackError(f"领域包 {config.DOMAIN!r} 缺少 {name}（{path}）：{e}") from e


def pack() -> dict:
    try:
        raw = tomllib.loads(_read_text("pack.toml"))
    except tomllib.TOMLDecodeError as e:
        raise PackError(f"领域包 {config.DOMAIN!r} 的 pack.toml 不是合法 TOML：{e}") from e
    for key, typ in REQUIRED_FIELDS.items():
        val = raw.get(key)
        if not isinstance(val, typ):
            raise PackError(f"领域包 pack.toml 字段 {key} 缺失或类型错误（应为 {typ.__name__}）")
        if typ is str and not val.strip():
            raise PackError(f"领域包 pack.toml 字段 {key} 不能为空")
    if raw["version"] < 1:
        raise PackError(f"领域包 version 必须为正整数，实际 {raw['version']!r}")
    if raw["id"] != config.DOMAIN:
        raise PackError(
            f"领域包身份不一致：IC_DOMAIN={config.DOMAIN!r}，pack.toml id={raw['id']!r}"
        )
    return raw


def _load_json(name: str) -> dict:
    try:
        data = json.loads(_read_text(name))
    except json.JSONDecodeError as e:
        raise PackError(f"领域包文件 {name} 不是合法 JSON：{e}") from e
    if not isinstance(data, dict):
        raise PackError(f"领域包文件 {name} 顶层必须是对象")
    return data


def enums() -> dict:
    return _load_json("enums.json")


def framework() -> dict:
    return _load_json("framework.json")


def responsibilities() -> dict:
    """领域职责矩阵：判断槽位 -> 全局专家类型 + competency（不复制专家定义）。"""
    return _load_json("responsibilities.json")


def buckets() -> dict:
    return framework()["buckets"]


def priority() -> dict:
    return framework()["priority"]


def seed() -> dict:
    """领域包的合成种子（仅 test 沙盒使用，prod 永不 seed）。"""
    return _load_json("seed.json")


def fingerprint() -> str:
    """领域包内容指纹：pack/enums/framework/responsibilities。全局专家注册表另有指纹。"""
    h = hashlib.sha256()
    for name in PACK_FILES:
        path: Path = config.DOMAIN_DIR / name
        h.update(name.encode("utf-8") + b"\0")
        try:
            h.update(path.read_bytes())
        except OSError:
            h.update(b"<missing>")
        h.update(b"\0")
    return h.hexdigest()[:16]
