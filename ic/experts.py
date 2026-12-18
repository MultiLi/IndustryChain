"""全局专家类型注册表（与领域无关，仓内契约）。

    experts/
      registry.toml          # 版本 + 专家类型顺序
      <type>/profile.toml    # 方法边界、可执行动作、复核资格、competency 清单
      <type>/playbook.md     # 通用 playbook（领域战术放 domains/<domain>/playbooks/）

这里只定义「专家类型」（technical / research / macro …），不定义：
- 谁在什么时候上岗（运行期 actor 指派，后续控制面）；
- 某个判断归谁写（领域包 responsibilities.json，只引用这里的 id 与 competency）；
- 具体领域的检索来源与阈值（领域包 playbooks / sources）。

因此新增一个领域不需要碰本目录；新增一种专家类型才改这里，并经架构角色 PR + make ci。
"""
from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

from . import config

KNOWN_ACTIONS = ("capture", "decide_candidate")
_ID_RE = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_PROFILE_KEYS = {
    "version", "id", "name", "owns", "writes", "actions",
    "review_scopes", "review_scopes_requiring_specialty", "competencies",
}
_PLAYBOOK_MIN_CHARS = 40


class RegistryError(Exception):
    """全局专家注册表缺失、格式错误或字段不合法。"""


def _pos_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def _nonempty_str(v) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _str_list(v) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def _uniq(v: list) -> bool:
    return len(v) == len(set(v))


def _read_toml(path: Path, what: str) -> dict:
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as e:
        raise RegistryError(f"{what} 无法读取（{path}）：{e}") from e
    except tomllib.TOMLDecodeError as e:
        raise RegistryError(f"{what} 不是合法 TOML（{path}）：{e}") from e
    if not isinstance(raw, dict):
        raise RegistryError(f"{what} 顶层必须是对象（{path}）")
    return raw


def load() -> dict:
    """加载并做结构校验；返回 {"version", "order", "profiles": {id: profile}}。

    语义校验（review scope 是否属于内核枚举、是否覆盖全部 scope 等）在 seats.validation_errors，
    因为那需要读当前领域的 enums。
    """
    root = config.EXPERTS
    registry_path = root / "registry.toml"
    raw = _read_toml(registry_path, "专家注册表 registry.toml")
    version = raw.get("version")
    if not _pos_int(version):
        raise RegistryError(f"专家注册表 version 必须是正整数，实际 {version!r}")
    order = raw.get("order")
    if not _str_list(order) or not order:
        raise RegistryError("专家注册表 order 必须是非空字符串数组")
    if not _uniq(order):
        raise RegistryError(f"专家注册表 order 含重复 id：{order}")

    dirs = sorted(p.name for p in root.iterdir()
                  if p.is_dir() and not p.name.startswith(".") and p.name != "__pycache__")
    extra = sorted(set(dirs) - set(order))
    if extra:
        raise RegistryError(f"experts/ 下存在未登记的专家目录 {extra}；请加入 registry.toml order")
    missing = [eid for eid in order if not (root / eid).is_dir()]
    if missing:
        raise RegistryError(f"registry.toml 声明了不存在的专家目录 {missing}")

    profiles: dict[str, dict] = {}
    for eid in order:
        if not _ID_RE.match(eid):
            raise RegistryError(f"专家 id 非法（只允许小写字母/数字/下划线/点/连字符）：{eid!r}")
        pdir = root / eid
        profile_path = pdir / "profile.toml"
        playbook_path = pdir / "playbook.md"
        p = _read_toml(profile_path, f"专家 {eid} 的 profile.toml")
        unknown = sorted(set(p) - _PROFILE_KEYS)
        if unknown:
            raise RegistryError(f"专家 {eid} profile.toml 含未知字段 {unknown}，疑似拼写错误")
        if p.get("id") != eid:
            raise RegistryError(f"专家目录名 {eid!r} 与 profile.toml id={p.get('id')!r} 不一致")
        if not _pos_int(p.get("version")):
            raise RegistryError(f"专家 {eid} 的 version 必须是正整数")
        for key in ("name", "owns"):
            if not _nonempty_str(p.get(key)):
                raise RegistryError(f"专家 {eid} 缺少必填字段 {key}")
        if not isinstance(p.get("writes"), bool):
            raise RegistryError(f"专家 {eid} 的 writes 必须是布尔值")
        actions = p.get("actions")
        if not _str_list(actions) or not _uniq(actions):
            raise RegistryError(f"专家 {eid} 的 actions 必须是无重复字符串数组")
        bad_actions = sorted(set(actions) - set(KNOWN_ACTIONS))
        if bad_actions:
            raise RegistryError(f"专家 {eid} 含未知动作 {bad_actions}，内核动作：{list(KNOWN_ACTIONS)}")
        if not p["writes"] and actions:
            raise RegistryError(f"专家 {eid} writes=false，却声明了写动作 {actions}")
        scopes = p.get("review_scopes")
        if not _str_list(scopes) or not _uniq(scopes):
            raise RegistryError(f"专家 {eid} 的 review_scopes 必须是无重复字符串数组")
        needs = p.get("review_scopes_requiring_specialty")
        if not _str_list(needs) or not _uniq(needs):
            raise RegistryError(f"专家 {eid} 的 review_scopes_requiring_specialty 必须是无重复字符串数组")
        if not set(needs) <= set(scopes):
            raise RegistryError(
                f"专家 {eid} 的 review_scopes_requiring_specialty 必须是 review_scopes 的子集"
            )
        comps = p.get("competencies")
        if not isinstance(comps, list) or not comps:
            raise RegistryError(f"专家 {eid} 必须声明至少一个 competency")
        seen: set[str] = set()
        for i, c in enumerate(comps):
            where = f"专家 {eid} competencies[{i}]"
            if not isinstance(c, dict):
                raise RegistryError(f"{where} 必须是对象")
            if set(c) != {"id", "name", "desc"}:
                raise RegistryError(f"{where} 必须且只能包含 id/name/desc，实际 {sorted(c)}")
            if not isinstance(c.get("id"), str) or not _ID_RE.match(c["id"]):
                raise RegistryError(f"{where} 的 id 非法：{c.get('id')!r}")
            if c["id"] in seen:
                raise RegistryError(f"专家 {eid} competency id 重复：{c['id']}")
            seen.add(c["id"])
            for key in ("name", "desc"):
                if not _nonempty_str(c.get(key)):
                    raise RegistryError(f"{where} 缺少 {key}")
        try:
            playbook = playbook_path.read_text(encoding="utf-8").strip()
        except OSError as e:
            raise RegistryError(f"专家 {eid} 缺少通用 playbook.md（{playbook_path}）：{e}") from e
        if len(playbook) < _PLAYBOOK_MIN_CHARS:
            raise RegistryError(f"专家 {eid} 的 playbook.md 过短，至少 {_PLAYBOOK_MIN_CHARS} 字符")
        profiles[eid] = {
            "version": p["version"],
            "id": eid,
            "name": p["name"].strip(),
            "owns": p["owns"].strip(),
            "writes": p["writes"],
            "actions": list(actions),
            "review_scopes": list(scopes),
            "review_scopes_requiring_specialty": list(needs),
            "competencies": [
                {"id": c["id"], "name": c["name"].strip(), "desc": c["desc"].strip()}
                for c in comps
            ],
            "playbook": f"experts/{eid}/playbook.md",
        }
    return {"version": version, "order": list(order), "profiles": profiles}


def fingerprint() -> str:
    """注册表内容指纹（registry + 各 profile + playbook），用于 run log 归因。"""
    root = config.EXPERTS
    h = hashlib.sha256()
    files = [root / "registry.toml"]
    try:
        raw = _read_toml(root / "registry.toml", "registry.toml")
        order = raw.get("order") if _str_list(raw.get("order")) else []
    except RegistryError:
        order = []
    for eid in order:
        files.append(root / eid / "profile.toml")
        files.append(root / eid / "playbook.md")
    for path in files:
        h.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        try:
            h.update(path.read_bytes())
        except OSError:
            h.update(b"<missing>")
        h.update(b"\0")
    return h.hexdigest()[:16]


def requires_specialty(expert_type: str) -> bool:
    """该专家类型是否按领域专长（specialty）授权、切片与复核必填。

    由 profile 的 review_scopes_requiring_specialty 声明派生，不维护第二份名单：
    `technical` / `llm_compute` 等技术类专家没有专长就不能上岗或做 technical 复核；
    `research` / `macro` 可全域工作，专长可空。
    """
    profile = load()["profiles"].get(str(expert_type or "").strip())
    return bool(profile and profile["review_scopes_requiring_specialty"])
