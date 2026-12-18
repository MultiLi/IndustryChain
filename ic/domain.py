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
import re
import tomllib
from pathlib import Path

from . import config, experts

PACK_FILES = ("pack.toml", "enums.json", "framework.json", "responsibilities.json")
REQUIRED_FIELDS = {"id": str, "name": str, "version": int, "description": str}
PLAYBOOK_MIN_CHARS = 40
_SOURCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_SOURCE_KEYS = {"id", "title", "url", "purpose", "kind", "expert_types", "specialties", "notes"}
_SOURCE_REQUIRED = ("id", "title", "url", "purpose")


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


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(config.ROOT.resolve()).as_posix()
    except ValueError:
        return str(path)


def playbooks() -> dict[str, dict]:
    """本领域可选的 ``playbooks/<expert_type>.md`` 战术层。

    只有确实存在领域独到检索/判读战术时才写；没有就由全局
    ``experts/<type>/playbook.md`` 兜底。返回 ``{type: {path, chars}}``。
    """
    d = config.DOMAIN_DIR / "playbooks"
    if not d.exists():
        return {}
    if not d.is_dir():
        raise PackError(f"领域包 {config.DOMAIN!r} 的 playbooks 必须是目录：{d}")
    profiles = experts.load()["profiles"]
    out: dict[str, dict] = {}
    for path in sorted(d.iterdir(), key=lambda p: p.name):
        if path.is_dir():
            raise PackError(f"playbooks 下只允许平铺 <expert_type>.md，发现目录 {path.name!r}")
        if path.suffix != ".md":
            raise PackError(f"playbooks 下只允许 <expert_type>.md，发现 {path.name!r}")
        et = path.stem
        if et not in profiles:
            raise PackError(
                f"playbooks/{path.name} 引用了未在全局 experts/ 登记的专家类型 {et!r}"
            )
        try:
            body = path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise PackError(f"无法读取领域 playbook {path}：{e}") from e
        if len(body) < PLAYBOOK_MIN_CHARS:
            raise PackError(
                f"领域 playbook {path.name} 过短，至少 {PLAYBOOK_MIN_CHARS} 字符；"
                f"没有独到战术就不要创建这个文件"
            )
        out[et] = {"path": _rel(path), "chars": len(body)}
    return out


def _sources_raw() -> dict | None:
    path = config.DOMAIN_DIR / "sources.toml"
    if not path.exists():
        return None
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise PackError(f"无法读取领域 sources.toml：{e}") from e
    except tomllib.TOMLDecodeError as e:
        raise PackError(f"领域 sources.toml 不是合法 TOML：{e}") from e
    if not isinstance(raw, dict):
        raise PackError("领域 sources.toml 顶层必须是对象")
    return raw


def sources() -> list[dict]:
    """本领域检索来源清单；无 sources.toml 时返回空列表（沿用全局方法）。"""
    raw = _sources_raw()
    if raw is None:
        return []
    unknown = sorted(set(raw) - {"version", "sources"})
    if unknown:
        raise PackError(f"sources.toml 含未知顶层字段 {unknown}")
    version = raw.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise PackError(f"sources.toml version 必须是正整数，实际 {version!r}")
    items = raw.get("sources", [])
    if not isinstance(items, list):
        raise PackError("sources.toml sources 必须是数组")
    profiles = experts.load()["profiles"]
    order = experts.load()["order"]
    domain_specs = list(responsibilities().get("specialties") or [])
    spec_set = set(domain_specs)
    out: list[dict] = []
    seen: set[str] = set()
    for i, s in enumerate(items):
        where = f"sources[{i}]"
        if not isinstance(s, dict):
            raise PackError(f"{where} 必须是表")
        extra = sorted(set(s) - _SOURCE_KEYS)
        missing = [k for k in _SOURCE_REQUIRED if k not in s]
        if extra or missing:
            raise PackError(f"{where} 字段不合法：缺 {missing}，多 {extra}")
        sid = s["id"]
        if not isinstance(sid, str) or not _SOURCE_ID_RE.match(sid):
            raise PackError(f"{where}.id={sid!r} 非法（小写字母/数字/下划线/连字符，1-64）")
        if sid in seen:
            raise PackError(f"{where}.id 重复：{sid}")
        seen.add(sid)
        for key in ("title", "url", "purpose"):
            if not isinstance(s.get(key), str) or not s[key].strip():
                raise PackError(f"{where}.{key} 必须是非空字符串")
        url = s["url"].strip()
        if not url.startswith(("http://", "https://")):
            raise PackError(f"{where}.url 必须是 http/https URL，实际 {url!r}")
        if len(s["purpose"].strip()) < 8:
            raise PackError(f"{where}.purpose 太短，至少 8 字符，说明查它用来核对什么")
        ets = s.get("expert_types", list(order))
        if (not isinstance(ets, list) or not ets
                or any(not isinstance(x, str) or x not in profiles for x in ets)
                or len(set(ets)) != len(ets)):
            raise PackError(f"{where}.expert_types 必须是全局专家类型的不重复非空列表")
        specs = s.get("specialties", [])
        if (not isinstance(specs, list)
                or any(not isinstance(x, str) or x not in spec_set for x in specs)
                or len(set(specs)) != len(specs)):
            raise PackError(f"{where}.specialties 必须是本领域 specialties 的不重复子集")
        kind = s.get("kind", "")
        if not isinstance(kind, str):
            raise PackError(f"{where}.kind 必须是字符串")
        notes = s.get("notes", "")
        if not isinstance(notes, str):
            raise PackError(f"{where}.notes 必须是字符串")
        out.append({
            "id": sid,
            "title": s["title"].strip(),
            "url": url,
            "purpose": s["purpose"].strip(),
            "kind": kind.strip(),
            "expert_types": list(ets),
            "specialties": list(specs),
            "notes": notes.strip(),
        })
    return out


def sources_for(expert_type: str, specialty: str = "") -> list[dict]:
    """某专家类型/专长适用的领域来源；未声明专长的来源对所有专长适用。"""
    out = []
    for s in sources():
        if expert_type not in s["expert_types"]:
            continue
        if (experts.requires_specialty(expert_type) and specialty
                and s["specialties"] and specialty not in s["specialties"]):
            continue
        out.append(s)
    return out


def asset_errors() -> list[str]:
    """领域可选的 playbook/sources 契约校验；由 arch_check 调用。"""
    errors: list[str] = []
    try:
        playbooks()
    except PackError as e:
        errors.append(str(e))
    try:
        sources()
    except PackError as e:
        errors.append(str(e))
    return errors


def buckets() -> dict:
    return framework()["buckets"]


def priority() -> dict:
    return framework()["priority"]


def seed() -> dict:
    """领域包的合成种子（仅 test 沙盒使用，prod 永不 seed）。"""
    return _load_json("seed.json")


def fingerprint() -> str:
    """领域包内容指纹：核心契约 + 可选领域 playbooks/sources。全局专家注册表另有指纹。"""
    h = hashlib.sha256()
    files: list[tuple[str, Path]] = [(name, config.DOMAIN_DIR / name) for name in PACK_FILES]
    try:
        pb = playbooks()
    except (PackError, experts.RegistryError):
        pb = {}
    for et, meta in sorted(pb.items()):
        rel = meta["path"]
        path = config.DOMAIN_DIR / "playbooks" / f"{et}.md"
        if not Path(rel).is_absolute():
            path = config.ROOT / rel
        files.append((f"playbooks/{et}.md", path))
    src = config.DOMAIN_DIR / "sources.toml"
    if src.exists():
        files.append(("sources.toml", src))
    for name, path in files:
        h.update(name.encode("utf-8") + b"\0")
        try:
            h.update(path.read_bytes())
        except OSError:
            h.update(b"<missing>")
        h.update(b"\0")
    return h.hexdigest()[:16]
