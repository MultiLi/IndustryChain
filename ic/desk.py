"""内容工作台：技术专家 / 行研专家 / 宏观研究者的唯一入口（人与 agent 共用）。

    IC_SEAT=technical python3 -m ic.desk goals --json
    python3 -m ic.desk agent --json          面向 agent 的全量能力清单
    python3 -m ic.desk next 5 --json         按核验预算排序的待办（可按席位过滤）
    python3 -m ic.desk show <ref_id> --json  单条上下文（复核提交前不要用它看原判断）
    python3 -m ic.desk reviewable 5 --json   盲态复核任务（按席位资格与 scope 缺口）
    python3 -m ic.desk capture <URL|文件>    把原文原件落进 raw/，返回 raw id（promote 的凭证）
    python3 -m ic.desk verify ...            提交核验结论（--tier + --seat）
    python3 -m ic.desk review ...            追加 scope 复核意见（append-only，自动发布）
    python3 -m ic.desk set / append / add / amend / decide ...
    python3 -m ic.desk state <target_id>     按口径读回状态观测
    python3 -m ic.desk status --json         统一判断投影：核验/复核/候选/空列
    python3 -m ic.desk publish               重建派生产物

所有子命令支持 `--json`，输出统一信封 `{"ok", "command", "data"|"error"}`。
写命令必须显式声明内容席位：`--seat technical|llm_compute|research|macro` 或环境变量 `IC_SEAT`；
字段、表、行与复核 scope 的合法性由全局 experts/ 注册表 + 领域职责
responsibilities.json 经 ic/seats.py 编译校验。

## 边界

- 职责原则真源是 docs/COLLAB.md；专家类型定义在 experts/<type>/profile.toml，
  领域职责在 domains/<domain>/responsibilities.json，生效矩阵由 ic/seats.py 编译。
- 产品／架构／研发一体化角色负责代码、领域包（domains/）、枚举、口径、能力实现、写守卫、前端、测试；
  内容席位只写归属自己的判断数据，不跑能力、不构建前端、不改契约。
- 写回（含 review）默认自动发布派生产物；发布白名单只允许输出落在派生区的能力，不写判断资产。
- 清单、枚举、字段与缺口从 seats / tables / content / judgment 现算，不另抄口径。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import (
    actors,
    config,
    content,
    domain,
    experts,
    judgment,
    registry,
    seats,
    store,
    tables,
    workboard,
)
from . import raw as raw_evidence

# 内容工作台只允许写这几个区。写其它路径一律拒绝——那些是架构动作。
CONTENT_TABLES = (
    "nodes", "edges", "shadow_edges", "buffers",
    "capabilities", "capability_edges", "capability_holders",
    "status_log", "state_vars", "predictions", "assumptions",
)

BRIEF = f"""\
内容工作台 · IndustryChain
环境：{config.describe()}

分工原则见 docs/COLLAB.md；专家定义见 experts/，领域职责见 domains/<domain>/responsibilities.json。
内容侧席位：technical（技术专家）、llm_compute（大模型+算力专家）、research（行研专家）、
macro（宏观研究者）。写命令必须显式声明席位：--seat technical|llm_compute|research|macro，
或设置 IC_SEAT。

知识层不再用编号：
  能力依赖（capability）  capabilities / capability_edges
  能力持有（holder）      capability_holders
  公司关系（company）     nodes / edges / shadow_edges / buffers
  状态观测（state）       status_log / state_vars

先看自己该做什么：
  IC_SEAT=technical python3 -m ic.desk goals --json
  python3 -m ic.desk next 5 --json
  python3 -m ic.desk agent --json           机器可读全量清单

核验（生产结论）：
  python3 -m ic.desk show CE02 --json
  python3 -m ic.desk capture <URL|本地文件> --seat technical --json   # 先落 raw 原件
  python3 -m ic.desk verify CE02 --tier capability --decision promote \\
      --raw <raw_id> --excerpt '<披露原文>' --reviewer <核验人> --seat technical --json

复核（同领域盲态独立再取证，append-only）：
  python3 -m ic.desk reviewable 5 --json --seat macro
  python3 -m ic.desk review CE38 --tier capability --scope structural \\
      --verdict challenge --reason '<为什么质疑>' --reviewer <复核人> --seat macro --json
  复核 scope：evidence（具备资格的内容席位）| technical（技术类专家，须 --specialty）|
  structural（宏观研究者）。
  提交前不要用 show 查看原核验人的 note/verdict；reviewable 只给盲态任务信息。

写回与发布：
  set 只填空列且字段必须归本席位；改已写入的值一律 amend（旧值留 amendments）。
  写回成功后自动重建派生产物；批量连写可加 --no-publish，最后 publish 一次。
  不虚构数字；promote 必须引用 raw 原件且摘录能在原件中找到；状态变量必须写口径 basis。

架构动作（产品/架构/研发一体化角色负责）：代码、领域包（domains/）、枚举、口径、能力实现、前端、写守卫。
  ✗ 内容席位不改 ic/ tools/ tests/ web/ domains/ capabilities.toml
  ✗ 不跑 make ci / make data / make build / python3 -m ic run
  ✗ 不直接编辑结构化数据库（绕过 store 守卫与校验）
"""

# 全局输出模式。--json 时所有子命令走统一信封。
JSON_MODE = False


def _emit(command: str, data, lines: list[str]) -> int:
    if JSON_MODE:
        print(json.dumps({"ok": True, "command": command, "data": data},
                         ensure_ascii=False, indent=2))
    else:
        for ln in lines:
            print(ln)
    return 0


def _fail(command: str, message: str) -> int:
    if JSON_MODE:
        print(json.dumps({"ok": False, "command": command, "error": message},
                         ensure_ascii=False, indent=2))
    else:
        print(f"✘ {message}")
    return 1


# ------------------------------------------------------------------ 目标映射

def _empty_columns() -> dict[str, list[str]]:
    """每张内容表的空列。缺口现算，不写死。"""
    gaps: dict[str, list[str]] = {}
    for tname in CONTENT_TABLES:
        rows = tables.read_table(tname)
        if not rows:
            continue
        t = tables.TABLES[tname]
        empty = [c.name for c in t.cols
                 if not any((r.get(c.name) or "").strip() for r in rows)]
        if empty:
            gaps[tname] = empty
    return gaps


def _fillable_gap() -> int:
    """可由内容侧填写的空列总数——这是「补空列」这个目标的实时工作量。"""
    gaps = _empty_columns()
    n = 0
    for tname, cols in gaps.items():
        editable = set(content.EDITABLE_FIELDS.get(tname, ()))
        n += sum(1 for c in cols if c in editable)
    return n


def _slice_index() -> workboard.SpecialtyIndex:
    names = ("nodes", "edges", "capabilities", "capability_edges",
             "capability_holders", "state_vars")
    return workboard.SpecialtyIndex({n: tables.read_table(n) for n in names})


def _dangling_refs(specialty: str = "",
                   idx: workboard.SpecialtyIndex | None = None) -> list[dict]:
    """推导层引用悬空的条目（引用指向不存在的 id）。

    这是「纠正已写入的行」这个目标的实时缺口：引用写错时机器现在能查出来，
    以前只有等人真去追溯才发现是空的。
    """
    valid: set[str] = set()
    for name in tables.REF_UNIVERSE:
        key = tables.TABLES[name].key
        if key:
            valid |= {r[key] for r in tables.read_table(name)}
    out = []
    for name, col in (("predictions", "basis_refs"), ("assumptions", "depends_on_refs")):
        for r in tables.read_table(name):
            if specialty and idx is not None and idx.row_specialty(name, r) != specialty:
                continue
            for ref in tables._split_multi(r.get(col) or ""):
                if ref not in valid:
                    out.append({"table": name, "id": r["id"], "column": col, "ref": ref})
    return out


def _missing_basis(specialty: str = "",
                   idx: workboard.SpecialtyIndex | None = None) -> int:
    """未登记口径（basis）的状态变量条数——「读回状态变量」目标的实时缺口。"""
    return sum(
        1 for r in tables.read_table("state_vars")
        if not (r.get("basis") or "").strip()
        and (not specialty or idx is None or idx.row_specialty("state_vars", r) == specialty)
    )


def _unlanded_accepts(specialty: str = "",
                      idx: workboard.SpecialtyIndex | None = None) -> list[dict]:
    """已判决 accept、但 capability_id 还没进能力表的候选。

    机器只提议、人确认落库。判决了却不落库等于判断停在中间态：
    候选表说「这是能力」，能力图里没有。
    """
    caps = {r["id"] for r in tables.read_table("capabilities")}
    return [
        r for r in content.candidate_rows()
        if (r.get("decision") or "").strip() == "accept"
        and (r.get("capability_id") or "").strip()
        and r["capability_id"] not in caps
        and (not specialty or idx is None
             or idx.row_specialty("capability_candidates", r) == specialty)
    ]


def _owned_editable_gaps(seat: str, specialty: str = "",
                         idx: workboard.SpecialtyIndex | None = None) -> dict[str, int]:
    """该席位可填但当前为空的字段格数（按表汇总）。"""
    out: dict[str, int] = {}
    for tname, fields in content.EDITABLE_FIELDS.items():
        rows = tables.read_table(tname)
        if not rows:
            continue
        n = 0
        for r in rows:
            if specialty and idx is not None and idx.row_specialty(tname, r) != specialty:
                continue
            for f in fields:
                if (r.get(f) or "").strip():
                    continue
                try:
                    if seat in seats.field_owners(tname, f, r):
                        n += 1
                except Exception:
                    continue
        if n:
            out[tname] = n
    return out


def _owned_state_count(seat: str, specialty: str = "",
                       idx: workboard.SpecialtyIndex | None = None) -> int:
    n = 0
    for tname in ("state_vars", "predictions", "assumptions"):
        for r in tables.read_table(tname):
            if seat in seats.row_owners(tname, r) and (
                not specialty or idx is None
                or idx.row_specialty(tname, r) == specialty
            ):
                n += 1
    return n


def goals(specialty: str = "") -> list[dict]:
    """按内容席位给出目标、实时缺口、命令、完成判据与禁令。

    权限与归属来自 experts/ 全局专家注册表 + 领域包 responsibilities.json 编译的生效矩阵；
    复核待办来自统一判断投影。
    """
    spec = str(specialty or "").strip()
    if spec and spec not in seats.specialties():
        raise seats.SeatError(
            f"未知 specialty {spec!r}；可选：{', '.join(seats.specialties())}"
        )
    idx = _slice_index()
    proj = judgment.projection()
    cands = [
        r for r in content.candidate_rows()
        if not spec or idx.row_specialty("capability_candidates", r) == spec
    ]
    undecided = [r for r in cands if not (r.get("decision") or "").strip()]
    dangling = _dangling_refs(spec, idx)
    unlanded = _unlanded_accepts(spec, idx)
    missing_basis = _missing_basis(spec, idx)
    tech_fill = _owned_editable_gaps("technical", spec, idx)
    research_fill = _owned_editable_gaps("research", spec, idx)
    llm_fill = _owned_editable_gaps("llm_compute", spec, idx)

    def in_slice(tasks: list[dict], seat: str = "") -> list[dict]:
        if not spec:
            return tasks
        return [
            t for t in tasks
            if (idx.specialty_for(t.get("tier", ""), t.get("ref_id", ""), seat)
                if seat else idx.target_specialty(t.get("tier", ""), t.get("ref_id", ""))) == spec
        ]

    def pending_for(seat: str, tiers: tuple[str, ...]) -> list[dict]:
        out = []
        for r in content.queue_rows():
            if (r.get("decision") or "").strip() or r.get("tier") not in tiers:
                continue
            tier = r.get("tier", "")
            ref = r.get("ref_id", "")
            owner = idx.owner_type(tier, ref)
            if seat and owner != seat:
                continue
            if spec and idx.specialty_for(tier, ref, owner) != spec:
                continue
            out.append(r)
        return out

    items = [
        {
            "goal_id": "verify-capability-dependencies",
            "goal": "核验能力依赖：确认能力之间是否真的存在这条物理/技术依赖",
            "seat": "technical",
            "gap": len(pending_for("technical", ("capability",))),
            "gap_unit": "条待核",
            "commands": [
                "python3 -m ic.desk next 5 --json --seat technical",
                "python3 -m ic.desk show <ref_id> --json",
                "python3 -m ic.desk capture <URL|本地文件> --seat technical --json  # 先落 raw 原件",
                "python3 -m ic.desk verify <ref_id> --tier capability --decision promote "
                "--raw <raw_id> --excerpt '<原文摘录>' --reviewer <核验人> --seat technical --json",
            ],
            "done_when": "decision 已写入且 promote 引用 raw 原件、摘录可在原件中找到"
                          "并登记 evidence_links；需要时补 verify_by",
            "not_this": "查不到就用 hold，不要为清队列 promote；不要写 verifiability（归行研）。",
            "batch": "python3 -m ic.desk verify-batch --file items.jsonl --seat technical --json",
        },
        {
            "goal_id": "verify-capability-dependencies",
            "goal": "核验大模型算法/负载对芯片、数据中心能力的依赖：训练/推理需要什么能力",
            "seat": "llm_compute",
            "gap": len(pending_for("llm_compute", ("capability",))),
            "gap_unit": "条待核",
            "commands": [
                "python3 -m ic.desk next 5 --json --seat llm_compute",
                "python3 -m ic.desk show <ref_id> --json",
                "python3 -m ic.desk capture <URL|本地文件> --seat llm_compute "
                "--specialty <model|cloud|...> --json",
                "python3 -m ic.desk verify <ref_id> --tier capability --decision promote "
                "--raw <raw_id> --excerpt '<原文摘录>' --reviewer <核验人> --seat llm_compute "
                "--specialty <model|cloud|...> --json",
            ],
            "done_when": "decision 已写入且 promote 引用 raw 原件、摘录可在原件中找到并登记 evidence_links；"
                          "需要时补 verify_by",
            "not_this": "查不到就用 hold；不写硬件层 capability 定义（归 technical）、不写 share/strength "
                        "或 verifiability（归行研）；不改代码与口径。",
            "batch": "python3 -m ic.desk verify-batch --file items.jsonl --seat llm_compute --json",
        },
        {
            "goal_id": "verify-holder-company",
            "goal": "核验能力持有与公司关系：谁具备该能力、谁向谁供货/依赖",
            "seat": "research",
            "gap": len(pending_for("research", ("holder", "company"))),
            "gap_unit": "条待核",
            "commands": [
                "python3 -m ic.desk next 5 --json --seat research",
                "python3 -m ic.desk show <ref_id> --json",
                "python3 -m ic.desk capture <URL|本地文件> --seat research --json  # 先落 raw 原件",
                "python3 -m ic.desk verify <ref_id> --tier holder --decision promote "
                "--raw <raw_id> --excerpt '<原文摘录>' --reviewer <核验人> --seat research --json",
                "# 公司关系用 --tier company；单条 id 所属层不确定时看 show 返回的 tier",
            ],
            "done_when": "decision 已写入且 promote 引用 raw 原件、摘录可在原件中找到"
                          "并登记 evidence_links；需要时补 verify_by",
            "not_this": "查不到就用 hold；能力持有的新增/role/share 与公司关系都由行研主笔。",
            "batch": "python3 -m ic.desk verify-batch --file items.jsonl --seat research --json",
        },
        {
            "goal_id": "fill-owned-fields",
            "goal": "补本席位负责的空判断列",
            "seat": "technical",
            "gap": sum(tech_fill.values()),
            "gap_unit": "个可填空格",
            "per_table_gap": tech_fill,
            "commands": [
                "python3 -m ic.desk status --json",
                "python3 -m ic.desk guide <表>.<列> --json",
                "python3 -m ic.desk set <表> <id> 列=值 --seat technical --json",
            ],
            "done_when": "本席位拥有的列已写入；成对字段（strength+strength_basis）同一条命令给齐",
            "not_this": "set 只填空列；已有值只能 amend。技术专家不改 share/strength（行研），"
                        "subst_level 变更走 amend。",
        },
        {
            "goal_id": "fill-owned-fields",
            "goal": "补大模型+算力席位负责的空判断列（模型层能力、能力依赖边与预测）",
            "seat": "llm_compute",
            "gap": sum(llm_fill.values()),
            "gap_unit": "个可填空格",
            "per_table_gap": llm_fill,
            "commands": [
                "python3 -m ic.desk status --json",
                "python3 -m ic.desk guide <表>.<列> --json",
                "python3 -m ic.desk set <表> <id> 列=值 --seat llm_compute --specialty <model|...> --json",
            ],
            "done_when": "本席位拥有的列已写入（模型层能力、能力依赖边与 capability/state 预测）；"
                          "成对字段同一条命令给齐",
            "not_this": "set 只填空列；已有值只能 amend。不写 share/strength（行研）、"
                        "不写 hardware 层能力节点（technical）、不写 buffers。",
        },
        {
            "goal_id": "fill-owned-fields",
            "goal": "补本席位负责的空判断列",
            "seat": "research",
            "gap": sum(research_fill.values()),
            "gap_unit": "个可填空格",
            "per_table_gap": research_fill,
            "commands": [
                "python3 -m ic.desk status --json",
                "python3 -m ic.desk guide <表>.<列> --json",
                "python3 -m ic.desk set <表> <id> 列=值 --seat research --json",
            ],
            "done_when": "本席位拥有的列已写入；strength/share 与各自 basis 成对同条命令给齐",
            "not_this": "set 只填空列；已有值只能 amend。verifiability 跨层归行研；不写能力边技术字段。",
        },
        {
            "goal_id": "correct-written-row",
            "goal": "纠正本席位负责的已写入判断，保留旧值与理由",
            "seat": "technical",
            "gap": len(dangling),
            "gap_unit": "处引用悬空",
            "commands": [
                "python3 -m ic.desk amend <表> <id> <列>=<值> --reason '<为什么改>' "
                "--by <你的标识> --seat technical --json",
            ],
            "done_when": "值已改且 amendments 有对应旧值+理由+修改人记录",
            "not_this": "不手改数据库表，也不能覆盖已有值；改引用/取值走 amend。",
        },
        {
            "goal_id": "correct-written-row",
            "goal": "纠正大模型+算力席位负责的已写入判断，保留旧值与理由",
            "seat": "llm_compute",
            "gap": len(dangling),
            "gap_unit": "处引用悬空",
            "commands": [
                "python3 -m ic.desk amend <表> <id> <列>=<值> --reason '<为什么改>' "
                "--by <你的标识> --seat llm_compute --specialty <model|...> --json",
            ],
            "done_when": "值已改且 amendments 有对应旧值+理由+修改人记录",
            "not_this": "不手改数据库表，也不能覆盖已有值；改引用/取值走 amend。",
        },
        {
            "goal_id": "correct-written-row",
            "goal": "纠正本席位负责的已写入判断，保留旧值与理由",
            "seat": "research",
            "gap": len(dangling),
            "gap_unit": "处引用悬空",
            "commands": [
                "python3 -m ic.desk amend <表> <id> <列>=<值> --reason '<为什么改>' "
                "--by <你的标识> --seat research --json",
            ],
            "done_when": "值已改且 amendments 有对应旧值+理由+修改人记录",
            "not_this": "不手改数据库表；status 变更走 append status_log；改结论需原核验人重跑 verify。",
        },
        {
            "goal_id": "extend-capability-data",
            "goal": "新增/修订能力与能力依赖数据（能力侧结构化数据行）",
            "seat": "technical",
            "gap": len(unlanded),
            "gap_unit": "项已判 accept 但未落库",
            "commands": [
                "python3 -m ic.desk add capabilities --col id <id> --col name '<英文名>' "
                "--col kind <process|packaging|...> --col layer <memory|...> --seat technical --json",
                "python3 -m ic.desk add capability_edges --col id CE<nn> --col src <能力> "
                "--col dst <能力> --col relation <requires|enables|substitutes> --col item '<依赖内容>' "
                "--col subst_level <1-5> --col evidence <A|B|C> --seat technical --json",
            ],
            "done_when": "行已写入且 make check 通过；note 写清判断依据",
            "not_this": "结构数据不是代码/领域包；但也不是人人可写。能力侧新增/修订归技术专家，校验仍强制。",
        },
        {
            "goal_id": "extend-capability-data",
            "goal": "新增大模型算法/负载能力节点及其对芯片、数据中心能力的依赖边",
            "seat": "llm_compute",
            "gap": len(unlanded),
            "gap_unit": "项已判 accept 但未落库",
            "commands": [
                "python3 -m ic.desk add capabilities --col id <id> --col name '<英文名>' "
                "--col kind <ip|process|capacity|...> --col layer model --seat llm_compute "
                "--specialty model --json",
                "python3 -m ic.desk add capability_edges --col id CE<nn> --col src <模型/负载能力> "
                "--col dst <芯片/数据中心能力> --col relation <requires|enables|substitutes> "
                "--col item '<依赖内容>' --col subst_level <1-5> --col evidence <A|B|C> "
                "--seat llm_compute --specialty model --json",
            ],
            "done_when": "行已写入且 make check 通过；模型层节点 layer=model 由本席位定义，"
                          "依赖边写清模型负载到芯片/数据中心能力的规格依据",
            "not_this": "不把公司名/产品型号/合同建成能力节点；硬件层能力节点由 technical 定义；"
                        "不改枚举、代码或领域包。",
        },
        {
            "goal_id": "judge-candidate",
            "goal": "判决候选能力：判断它是不是一个能力",
            "seat": "technical",
            "gap": len(undecided),
            "gap_unit": "项待判决",
            "commands": [
                "python3 -m ic.desk decide <cand_id> --decision accept "
                "--capability-id <id> --note '<理由>' --seat technical --json",
            ],
            "done_when": "decision 已写入；accept 给 capability_id、merge 给 merge_into、split 写清拆成什么",
            "not_this": "候选表只是判决记录；接受后仍需 add capabilities / capability_holders 落库。",
        },
        {
            "goal_id": "judge-candidate",
            "goal": "判决候选能力：判断它是不是一个独立的大模型/算力能力",
            "seat": "llm_compute",
            "gap": len(undecided),
            "gap_unit": "项待判决",
            "commands": [
                "python3 -m ic.desk decide <cand_id> --decision accept "
                "--capability-id <id> --note '<理由>' --seat llm_compute --specialty <model|...> --json",
            ],
            "done_when": "decision 已写入；accept 给 capability_id、merge 给 merge_into、split 写清拆成什么",
            "not_this": "候选表只是判决记录；接受后仍需 add capabilities 落库；"
                        "产品型号/商业合同不是能力。",
        },
        {
            "goal_id": "record-technical-observations",
            "goal": "登记技术侧状态观测、预测与承重假设",
            "seat": "technical",
            "gap": _owned_state_count("technical", spec, idx),
            "gap_unit": "条已有相关记录（0 表示未使用）",
            "commands": [
                "python3 -m ic.desk append state_vars --col id SV<nnn> --col date <YYYY-MM-DD> "
                "--col target_type <capability|node|edge> --col target_id <id> "
                "--col var <capacity|utilization|lead_time|yield|qualification> "
                "--col value <v> --col unit <单位与粒度> --col basis <wafer_starts|...> "
                "--col evidence <A|B|C> --seat technical --json",
                "python3 -m ic.desk append predictions --col id P<nnn> --col created <date> "
                "--col tier_basis capability --col basis_refs '<CE...;...>' --col claim '<预测>' "
                "--col mechanism '<为什么>' --col horizon_date <date> --col falsifier '<证伪条件>' "
                "--col confidence <high|medium|low> --col status open --seat technical --json",
                "# 多条一次写：python3 -m ic.desk append-batch --file items.jsonl --seat technical --json",
            ],
            "done_when": "已追加；state_vars.basis 已写，predictions.falsifier 非空",
            "not_this": "不虚构数字；同口径多值保留冲突不取平均。"
                        "inventory 与 state 层预测/假设可由技术或行研登记。",
        },
        {
            "goal_id": "record-technical-observations",
            "goal": "登记大模型+算力侧的预测与承重假设（算法演进 → 芯片/数据中心需求）",
            "seat": "llm_compute",
            "gap": _owned_state_count("llm_compute", spec, idx),
            "gap_unit": "条已有相关记录（0 表示未使用）",
            "commands": [
                "python3 -m ic.desk append predictions --col id P<nnn> --col created <date> "
                "--col tier_basis capability --col basis_refs '<CE...;...>' --col claim '<预测>' "
                "--col mechanism '<为什么>' --col horizon_date <date> --col falsifier '<证伪条件>' "
                "--col confidence <high|medium|low> --col status open --seat llm_compute "
                "--specialty <model|...> --json",
                "python3 -m ic.desk append assumptions --col id A<nnn> --col statement '<承重假设>' "
                "--col tier capability --col depends_on_refs '<CE...;...>' "
                "--col breaks_if '<可观测的推翻条件>' --col status standing --seat llm_compute "
                "--specialty <model|...> --json",
                "# 多条一次写：python3 -m ic.desk append-batch --file items.jsonl --seat llm_compute --json",
            ],
            "done_when": "已追加；basis_refs/depends_on_refs 引用真实存在，"
                          "tier_basis/tier=capability 或 state，falsifier/breaks_if 非空",
            "not_this": "不虚构算力/带宽/性能数字；不写 state_vars（容量/价格/capex 归技术与行研）；"
                        "不把同架构改名或营销口径直接写成需求跃迁。",
        },
        {
            "goal_id": "record-research-observations",
            "goal": "登记行研侧状态观测、预测与假设，以及公司状态变化",
            "seat": "research",
            "gap": _owned_state_count("research", spec, idx),
            "gap_unit": "条已有相关记录（0 表示未使用）",
            "commands": [
                "python3 -m ic.desk append state_vars --col id SV<nnn> --col date <YYYY-MM-DD> "
                "--col target_type <capability|node|edge> --col target_id <id> "
                "--col var <price|capex|inventory> "
                "--col value <v> --col unit <单位与粒度> --col basis <price|revenue|...> "
                "--col evidence <A|B|C> --seat research --json",
                "python3 -m ic.desk append predictions --col id P<nnn> --col created <date> "
                "--col tier_basis company --col basis_refs '<E...;...>' --col claim '<预测>' "
                "--col mechanism '<为什么>' --col horizon_date <date> --col falsifier '<证伪条件>' "
                "--col confidence <high|medium|low> --col status open --seat research --json",
                "python3 -m ic.desk append status_log --col date <YYYY-MM-DD> --col edge_id <E?> "
                "--col status <normal|tight|constrained|disrupted> --col trigger '<事件>' "
                "--seat research --json",
            ],
            "done_when": "已追加；basis / falsifier 按各自规则必填",
            "not_this": "不写技术侧 subst_level/alt_suppliers/buffers；100% 来源可核验性由行研负责。",
        },
        {
            "goal_id": "review-technical",
            "goal": "复核技术判断：scope=technical，独立再取证工艺可行性与替代周期",
            "seat": "technical",
            "gap": len(in_slice(judgment.for_reviewable(proj, "technical", weight_only=True))),
            "gap_unit": "条待复核/可补 scope",
            "commands": [
                "python3 -m ic.desk reviewable 5 --json --seat technical",
                "# 只读盲态任务；不要先用 show 看原核验人的 note/verdict/摘录",
                "python3 -m ic.desk review <ref_id> --tier <capability|company> --scope technical "
                "--specialty <memory|foundry|...> --verdict <uphold|challenge|insufficient> "
                "--reason '<为什么>' --reviewer <你的标识> --seat technical --json",
            ],
            "done_when": "reviews 追加一条 scope=technical 的记录；原结论不被修改",
            "not_this": "不要用 verify 表达不同意见或覆盖原核验结论；不复核超出封闭清单的内容；"
                        "不改原记录；证据核对用 scope=evidence，不替代技术判断。",
        },
        {
            "goal_id": "review-technical",
            "goal": "复核大模型算力技术判断：scope=technical，独立再取证依赖是否成立与替代边界",
            "seat": "llm_compute",
            "gap": len(in_slice(
                judgment.for_reviewable(proj, "llm_compute", weight_only=True), "llm_compute")),
            "gap_unit": "条待复核/可补 scope",
            "commands": [
                "python3 -m ic.desk reviewable 5 --json --seat llm_compute",
                "# 只读盲态任务；不要先用 show 看原核验人的 note/verdict/摘录",
                "python3 -m ic.desk review <ref_id> --tier <capability|company> --scope technical "
                "--specialty <model|cloud|...> --verdict <uphold|challenge|insufficient> "
                "--reason '<为什么>' --reviewer <你的标识> --seat llm_compute --json",
            ],
            "done_when": "reviews 追加一条 scope=technical 的记录；原结论不被修改",
            "not_this": "不要用 verify 表达不同意见或覆盖原核验结论；不判公司份额/结构自洽；"
                        "不改原记录；证据核对用 scope=evidence，不替代技术判断。",
        },
        {
            "goal_id": "review-evidence",
            "goal": "一手核对：scope=evidence，核对摘录数字与原文是否一致（任何内容席位可兼任）",
            "seat": "research",
            "gap": len(in_slice(judgment.for_reviewable(proj, "research", weight_only=True))),
            "gap_unit": "条待复核/可补 scope",
            "commands": [
                "python3 -m ic.desk reviewable 5 --json --seat research",
                "# 只读盲态任务；独立查原文后再提交",
                "python3 -m ic.desk review <ref_id> --tier <capability|holder|company> --scope evidence "
                "--verdict <uphold|challenge|insufficient> --reason '<原文核对结论>' "
                "--reviewer <你的标识> --seat research --json",
            ],
            "done_when": "reviews 追加一条 scope=evidence 的记录；不覆盖原核验结论",
            "not_this": "不借复核改原记录；不改 share/share_basis 原字段。"
                        "evidence scope 由技术/行研承担，原字段主落库。",
        },
        {
            "goal_id": "review-evidence",
            "goal": "一手核对：scope=evidence，核对模型/算力原文、口径与摘录",
            "seat": "llm_compute",
            "gap": len(in_slice(
                judgment.for_reviewable(proj, "llm_compute", weight_only=True), "llm_compute")),
            "gap_unit": "条待复核/可补 scope",
            "commands": [
                "python3 -m ic.desk reviewable 5 --json --seat llm_compute",
                "# 只读盲态任务；独立查原文后再提交",
                "python3 -m ic.desk review <ref_id> --tier <capability|holder|company> --scope evidence "
                "--verdict <uphold|challenge|insufficient> --reason '<原文核对结论>' "
                "--reviewer <你的标识> --seat llm_compute --specialty <model|...> --json",
            ],
            "done_when": "reviews 追加一条 scope=evidence 的记录；不覆盖原核验结论",
            "not_this": "不借复核改原记录；不改 share/share_basis 或 capability_edges.verifiability；"
                        "原文没有的数字不凭记忆补。",
        },
        {
            "goal_id": "review-structural",
            "goal": "结构复核：scope=structural，检查自洽性、冲突、证据强度与承重覆盖",
            "seat": "macro",
            "gap": len(in_slice(judgment.for_reviewable(proj, "macro", weight_only=True))),
            "gap_unit": "条承重目标待 structural 复核",
            "commands": [
                "python3 -m ic.desk reviewable 5 --json --seat macro",
                "# 盲态：先不看原 verdict/note/摘录；共享口径与定义",
                "python3 -m ic.desk review <ref_id> --tier <capability|holder|company> --scope structural "
                "--verdict <uphold|challenge|insufficient> --reason '<结构矛盾/强度超证据/归组问题>' "
                "--reviewer <你的标识> --seat macro --json",
            ],
            "done_when": "reviews 追加一条 scope=structural 的记录；原结论不被修改",
            "not_this": "不用 verify 覆盖原结论；不直接写判断字段、不改 core/bucket/单点派生；"
                        "口径问题反馈给一体化架构角色。",
        },
        {
            "goal_id": "read-state",
            "goal": "读回状态观测：这个数在数什么、和谁可比",
            "seat": "all",
            "gap": missing_basis,
            "gap_unit": "条状态观测未登记口径",
            "commands": [
                "python3 -m ic.desk state <target_id> --json",
                "python3 -m ic.desk state hbm --var capacity --json",
                "# 口径未登记：由该条观测所属席位 amend state_vars <id> basis=<口径> "
                "--reason ... --by ... --seat ...",
            ],
            "done_when": "同一目标能按口径分开看数值；同口径多值已判或注明冲突来源",
            "not_this": "不同口径的数不得相加或取平均；没有 basis 的数不可与同目标其它数字比较。",
        },
        {
            "goal_id": "see-my-work",
            "goal": "看到刚写的判断与复核状态：确认派生已重建、缺口已变化",
            "seat": "all",
            "gap": None,
            "gap_unit": "",
            "commands": [
                "python3 -m ic.desk status --json",
                "# 写回命令返回 published / preview_url；服务没跑时 make preview",
            ],
            "done_when": "返回 published=true 且 status 中进度/复核欠账已变化；复核意见在页面上可见",
            "not_this": "不跑 make data 代替发布；发布只重建派生产物，不写判断资产。",
        },
        {
            "goal_id": "understand-gap",
            "goal": "搞清楚现在最该做什么：按本席位看目标与实时缺口",
            "seat": "all",
            "gap": None,
            "gap_unit": "",
            "commands": [
                "python3 -m ic.desk goals --json --seat <technical|llm_compute|research|macro>",
                "python3 -m ic.desk status --json",
                "python3 -m ic.desk guide --list --json",
            ],
            "done_when": "已选定一个目标并知道其完成判据与禁令",
            "not_this": "先确认席位与目标再动手；知识层只用能力依赖/能力持有/公司关系/状态观测。",
        },
    ]
    for g in items:
        g["domain"] = config.DOMAIN
        g["expert_type"] = g["seat"]
        g["specialty"] = spec if g["seat"] != "all" else ""
    return items


def board_payload(seat_filter: str = "", specialty_filter: str = "") -> dict:
    """协作看板载荷：切片质量 + 每个切片的 goals（缺口现算）。"""
    def provider(expert_type: str, spec: str) -> list[dict]:
        if seat_filter and expert_type != seat_filter:
            return []
        return [g for g in goals(spec) if g["seat"] == expert_type]

    payload = workboard.dashboard(provider)
    if seat_filter:
        payload["slices"] = [
            s for s in payload["slices"] if s["expert_type"] == seat_filter
        ]
    if specialty_filter:
        payload["slices"] = [
            s for s in payload["slices"] if s["specialty"] == specialty_filter
        ]
    return payload


def _board_lines(payload: dict) -> list[str]:
    lines = [
        f"协作看板 · 领域 {payload['domain']['name']}（{payload['domain']['id']}）",
        f"actor 指派：{payload['actors']['active_assignments']} active / "
        f"{payload['actors']['total_assignments']} total",
        "",
        "按 domain × expert_type × specialty 切片（缺口与质量现算）:",
    ]
    for s in payload["slices"]:
        q = s["quality"]
        who = ",".join(s["actors"]) or "（无 active actor）"
        lines.append(
            f"  {s['expert_type']:<10} {s['specialty'] or '全域':<14} "
            f"actors={who}  待核={q['pending']} 已结论={q['concluded']} "
            f"复核欠账={q['review_debt']} 复核={q['reviews_submitted']} "
            f"核验={q['verifications']} 原文缺口={q['evidence_missing']} "
            f"目标={s['goal_count']}"
        )
    lines.append("")
    lines.append("机器可读：python3 -m ic.desk board --json")
    return lines


def cmd_goals(a) -> int:
    seat = _seat_from(a) or "all"
    spec = _specialty_from(a)
    if seat != "all" and seat not in seats.content_seats():
        return _fail("goals", f"未知席位 {seat!r}；可选 all / {' / '.join(seats.content_seats())}")
    if spec and spec not in seats.specialties():
        return _fail("goals", f"未知 specialty {spec!r}；可选：{', '.join(seats.specialties())}")
    if getattr(a, "group_by", "flat") == "slice":
        data = board_payload(
            seat_filter="" if seat == "all" else seat,
            specialty_filter=spec,
        )
        data["group_by"] = "slice"
        data["seat"] = seat
        data["shared_goals"] = [g for g in goals() if g["seat"] == "all"]
        if JSON_MODE:
            return _emit("goals", data, [])
        lines = _board_lines(data)
        for s in data["slices"]:
            lines += ["", f"▸ [{s['expert_type']} · {s['specialty'] or '全域'}]"]
            for g in s["goals"]:
                gap = f"缺口 {g['gap']} {g['gap_unit']}" if g["gap"] is not None else "—"
                lines.append(f"  - {g['goal_id']}  {gap}  {g['goal']}")
        return _emit("goals", data, lines)
    items = goals(spec)
    if seat != "all":
        items = [g for g in items if g["seat"] in (seat, "all")]
    data = {"seat": seat, "specialty": spec, "goals": items}
    if not JSON_MODE:
        lines = [f"环境：{config.describe()}", "",
                 "席位 → 目标（缺口为实时现算；写命令必须显式 --seat 或 IC_SEAT）", ""]
        for g in items:
            gap = f"缺口 {g['gap']} {g['gap_unit']}" if g["gap"] is not None else "—"
            lines += [f"▸ {g['goal_id']}  [{g['seat']}]  {gap}", f"  目标：{g['goal']}"]
            lines += [f"    {c}" for c in g["commands"]]
            lines += [f"  完成判据：{g['done_when']}", f"  不要：{g['not_this']}", ""]
        lines.append("按专长切片：python3 -m ic.desk goals --json --group-by slice")
        lines.append("机器可读：python3 -m ic.desk goals --json "
                     "--seat <technical|llm_compute|research|macro>")
        return _emit("goals", data, lines)
    return _emit("goals", data, [])


def cmd_board(a) -> int:
    seat = _seat_from(a)
    if seat and seat not in seats.content_seats():
        return _fail("board", f"未知席位 {seat!r}")
    spec = _specialty_from(a)
    if spec and spec not in seats.specialties():
        return _fail("board", f"未知 specialty {spec!r}")
    payload = board_payload(seat_filter=seat, specialty_filter=spec)
    return _emit("board", payload, _board_lines(payload))


# ------------------------------------------------------------------ agent 清单

def _field_spec(table: str, col_name: str) -> dict:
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


def agent_manifest() -> dict:
    """面向 agent 的自描述清单。枚举、席位矩阵、可写列全部来自真源。"""
    q = content.queue_rows()
    pending = [r for r in q if not (r.get("decision") or "").strip()]
    by_tier: dict[str, int] = {}
    for r in pending:
        by_tier[r["tier"]] = by_tier.get(r["tier"], 0) + 1
    return {
        "role": "content-seat",
        "entry": "python3 -m ic.desk",
        "start_here": "内容侧对外经 Studio 前端或 MCP（studio_*），CLI 保留为本地运维/兼容入口。"
                      "写命令必须声明席位与运行期 actor：MCP 由凭证 principal + seat 自动绑定；"
                      "CLI 用 --seat/--actor（或 IC_SEAT/IC_ACTOR）。先跑 goals 或 goals --group-by slice "
                      "拿当前 actor 的专长切片、目标、实时缺口与完成判据。",
        "interface_note": "MCP 是认证主入口：凭证 principal 是 actor_id，凭证 seats 是席位上限；"
                          "actor 控制面（work/actors.json）再限定 expert_type/domain/specialties。"
                          "有效写权限 = 凭证席位 ∩ actor 指派 ∩ 专家 profile/领域职责矩阵。",
        "actor_control_plane": {
            "file": config.ACTORS_FILE.relative_to(config.BASE).as_posix(),
            "managed_by": "architecture/ops（数据根内运行期数据，不入 git）",
            "model": ["actor_id", "expert_type", "domain", "specialties[]", "active"],
            "profile_pinning": "run log 记录 actors 指纹；actor_actions 落库 actor_id + expert_type + "
                               "domain + specialty + profile_version + expert_registry_version",
            "review_separation": "复核人 actor_id 与 reviewer 标识都不得等于该目标任一结论作者",
            "assignments": actors.assignments(include_inactive=True),
            "fingerprint": actors.fingerprint(),
            "manage_commands": [
                "python3 -m ic.desk actors list --json",
                "python3 -m ic.desk actors set <actor_id> --expert technical --specialty <领域专长> --json",
                "python3 -m ic.desk actors set <actor_id> --expert llm_compute --specialty <领域专长> --json",
                "python3 -m ic.desk actors set <actor_id> --expert research --json",
                "python3 -m ic.desk actors set <actor_id> --expert macro --json",
                "python3 -m ic.desk actors set <actor_id> --expert technical --inactive --json",
                "python3 -m ic.desk actors remove <actor_id> --expert <type> --json",
                "python3 -m ic.desk actors bootstrap --from-ledger --json  # 首次迁移，从旧台账推导",
            ],
        },
        "seats": {k: v["name"] + "：" + v["owns"] for k, v in seats.matrix()["seats"].items()},
        "architecture_note": "产品/架构/前后端研发为同一个一体化角色，拥有代码、领域包（domains/）、枚举、"
                             "口径、能力实现、写守卫与前端；不写内容判断列。角色原则见 docs/COLLAB.md。",
        "environment": {
            "describe": config.describe(),
            "env": config.ENV,
            "writable": not (config.ENV == "prod" and not config.prod_write_allowed()),
            "prod_note": "判断写 prod：写前 make backup ENV=prod，写命令以 "
                         "IC_ENV=prod IC_ALLOW_PROD_WRITE=1 执行。test 是 feature 隔离沙盒，不回流 prod。",
        },
        "output_contract": {
            "flag": "--json",
            "envelope": {"ok": "bool", "command": "str",
                         "data": "成功载荷", "error": "失败原因"},
            "note": "agent 一律加 --json，不解析中文表格文本。",
        },
        "workflow": [
            "0. 确认 actor 已指派：MCP 凭证 principal 在 work/actors.json 中 active，且席位/专长匹配本次任务",
            "1. IC_SEAT=<technical|llm_compute|research|macro> python3 -m ic.desk agent --json  读清单",
            "2. python3 -m ic.desk goals --seat <席位> --json；按专长切片加 --specialty 或 --group-by slice",
            "3. python3 -m ic.desk next 5 --json --seat <席位>  取本席位按预算排序的待办",
            "4. python3 -m ic.desk show <ref_id> --json  看原始判断与应查出处",
            "5. 在工作台之外检索原文并核对；读到原文的那一刻先落 raw："
            "python3 -m ic.desk capture <URL|文件> --seat <席位> --json（返回 raw_id）",
            "6. python3 -m ic.desk verify <ref_id> --tier <capability|holder|company> "
            "--decision promote --raw <raw_id> --excerpt '<从原件逐字摘录>'"
            " --reviewer <核验人> --seat <席位> --json"
            "（hold/reject 不需要 raw；摘录必须能在 raw 原件中找到）",
            "7. 写回（含 capture）成功后自动发布；批量连写可加 --no-publish，最后 publish 一次；"
            "verify-batch 每行带 raw",
            "8. 复核：按 scope 盲态独立再取证，先 reviewable，不用 show 偷看原 verdict/note/摘录",
            "9. 写错用 amend（留旧值+理由）；set 只填空列且不覆盖已有值",
        ],
        "commands": [
            {"cmd": "goals",
             "args": ["--seat all|technical|llm_compute|research|macro", "--specialty?",
                      "--group-by flat|slice"],
             "purpose": "席位/切片 → 目标、缺口、命令、完成判据"},
            {"cmd": "board", "args": ["--seat?", "--specialty?"],
             "purpose": "协作看板：actor 指派 + 按 (domain, expert_type, specialty) "
                        "的目标/质量"},
            {"cmd": "agent", "args": [], "purpose": "机器可读清单、权限矩阵、枚举与禁令"},
            {"cmd": "next", "args": ["n?", "--seat?"], "purpose": "按核验预算排序的待办（可按席位过滤）"},
            {"cmd": "show", "args": ["ref_id"], "purpose": "单条记录完整上下文；复核提交前勿用它看原判断"},
            {"cmd": "capture",
             "args": ["<URL|本地文件>", "--seat", "--actor", "--specialty?", "--no-publish"],
             "purpose": "不可变捕获原文原件到 raw/（技术/行研）；返回 raw_id 供 promote 引用；"
                        "不改判断；默认自动发布到原始凭证页"},
            {"cmd": "verify", "args": ["ref_id", "--tier", "--decision", "--raw", "--excerpt",
                                       "--reviewer", "--seat", "--actor", "--specialty?",
                                       "--revise", "--no-publish"],
             "purpose": "提交核验结论（能力依赖归技术；能力持有/公司关系归行研）；"
                        "promote/--revise 必须带 --raw，且摘录能在 raw 原件中找到"},
            {"cmd": "verify-batch",
             "args": ["--file <jsonl> 或 stdin", "--seat", "--actor", "--specialty?",
                      "--no-publish"],
             "purpose": "批量核验，逐条独立成败，整批只发布一次"},
            {"cmd": "reviewable", "args": ["n?", "--seat"],
             "purpose": "盲态复核任务：按承重缺口与本席位资格筛选，不展示原 verdict/理由"},
            {"cmd": "review", "args": ["ref_id", "--tier", "--scope", "--verdict", "--reason",
                                       "--reviewer", "--seat", "--actor", "--specialty",
                                       "--note", "--no-publish"],
             "purpose": "追加 scope 复核意见：evidence 技术/行研/大模型+算力；technical 技术类专家且给专长；"
                        "structural 宏观研究者。append-only，写完自动发布"},
            {"cmd": "set", "args": ["table", "row_id", "列=值 ...", "--seat", "--actor",
                                    "--specialty?", "--no-publish"],
             "purpose": "补空列；字段必须归本席位，默认且只能填空列，不覆盖已有值"},
            {"cmd": "append", "args": ["table", "--<列> <值> ...", "--seat", "--actor",
                                       "--specialty?", "--no-publish"],
             "purpose": "追加状态观测/预测/假设/缓冲/状态日志；reviews 只能走 review"},
            {"cmd": "append-batch",
             "args": ["--file <jsonl> 或 stdin", "--seat", "--actor", "--specialty?",
                      "--no-publish"],
             "purpose": "批量追加增量行，逐条独立成败"},
            {"cmd": "add", "args": ["table", "--<列> <值> ...", "--seat", "--actor",
                                    "--specialty?", "--no-publish"],
             "purpose": "新增结构数据行：能力侧归技术，节点/公司关系/影子边/持有关系归行研"},
            {"cmd": "amend", "args": ["table", "row_id", "列=值 ...", "--reason", "--by",
                                      "--seat", "--actor", "--specialty?", "--no-publish"],
             "purpose": "纠正本席位负责的已写入值，旧值+理由进 amendments"},
            {"cmd": "state", "args": ["target_id?", "--var <变量>"],
             "purpose": "按目标+变量+口径读回状态观测"},
            {"cmd": "decide", "args": ["cand_id", "--decision", "--capability-id", "--merge-into",
                                       "--note", "--seat", "--actor", "--specialty?", "--no-publish"],
             "purpose": "候选能力判决（归技术专家）；accept 后仍需 add 落库"},
            {"cmd": "status", "args": [], "purpose": "核验进度、复核覆盖与欠账、候选判决、空列"},
            {"cmd": "publish", "args": [],
             "purpose": "重建派生产物；写回默认自动发布，用于 --no-publish 后统一发布"},
            {"cmd": "guide", "args": ["table.field", "--list"], "purpose": "列口径说明"},
            {"cmd": "actors", "args": ["list|set|remove|bootstrap"],
             "purpose": "运行期 actor 指派控制面（数据根内；架构/运维管理）"},
        ],
        "enums": {
            "tier": list(content.TIER_TABLE),
            "tier_basis": ["capability", "holder", "company", "state"],
            "decision": list(content.VALID_DECISIONS),
            "candidate_decision": list(content.VALID_CANDIDATE_DECISIONS),
            "review_verdict": list(content.VALID_REVIEW_VERDICTS),
            "review_scope": list(content.VALID_REVIEW_SCOPES),
        },
        "seat_matrix": seats.matrix(),
        "specialties": seats.specialties(),
        "expert_registry": seats.expert_profiles(),
        "playbooks": {
            et: {
                "global": f"experts/{et}/playbook.md",
                "domain": domain.playbooks().get(et, {}).get("path", ""),
                "sources": domain.sources_for(et),
            }
            for et in experts.load()["order"]
        },
        "writable_fields": {
            t: [
                {**_field_spec(t, f),
                 "owners": (["any"] if f in seats.matrix()["public_fields"] else
                            seats.matrix().get("field_overrides", {}).get(f"{t}.{f}", ["row_owner"]))}
                for f in fields
            ]
            for t, fields in content.EDITABLE_FIELDS.items()
        },
        "appendable_tables": {
            t: {"required": [c.name for c in tables.TABLES[t].cols if c.required],
                "columns": tables.TABLES[t].header}
            for t in content.APPENDABLE_TABLES
        },
        "structural_add_tables": {
            t: {"required": [c.name for c in tables.TABLES[t].cols if c.required],
                "columns": tables.TABLES[t].header,
                "enums": {c.name: tables.enums()[c.enum]
                          for c in tables.TABLES[t].cols if c.enum},
                "refs": {c.name: (c.ref or "/".join(c.ref_any or ()))
                         for c in tables.TABLES[t].cols if (c.ref or c.ref_any)}}
            for t in content.STRUCTURAL_ADDS
        },
        "amendable_tables": {
            t: {"key": tables.TABLES[t].key,
                "blocked_columns": sorted(
                    set(content.AMEND_BLOCKED_COLUMNS)
                    | {c for (tb, c) in content.AMEND_BLOCKED_FIELDS if tb == t})}
            for t in content.AMENDABLE_TABLES
        },
        "not_writable": {
            "unowned_field": "字段不归本席位时拒绝；不能靠覆盖已有值或手改数据库绕过",
            "last_verified": "只能经 verify 写",
            "edges_status": "状态变更必须 append status_log，不能直接改 edges.status",
            "reviews": "只能经 review 追加；不可 amend，不在通用 append 列表",
        },
        "hard_rules": [
            "不虚构数字：share / strength 必须来自实际披露，并同时写 basis",
            "口径必须结构化：state_vars.basis 写清数什么；同口径多值保留冲突，不合并、不取平均",
            "无核验不升级：promote 必须附 raw 原件与能在原件中找到的原文摘录，"
            "证据链追加进 evidence_links；查不到原文用 hold，不要凭记忆重打摘录",
            "已有 promote 结论不可静默覆盖；修订须显式 --revise 并附新 raw/摘录，旧摘录保留",
            "已否认 ≠ 尚未证实：shadow edge refuted 写明谁在何时否认",
            "set 只填空列；改已写入值用 amend 留旧值与理由",
            "复核分 scope 且盲态独立；不得用 verify 覆盖他人结论表达不同意",
        ],
        "forbidden": [
            "内容席位改 ic/ tools/ tests/ web/ domains/ capabilities.toml",
            "跑 make ci / make data / make build / python3 -m ic run",
            "改口径（优先级公式、权重、枚举取值、席位矩阵）",
            "直接编辑 data/store.sqlite 等策展数据库",
            "越席位写不属于自己的字段/表/scope",
        ],
        "seeing_your_work": {
            "command": "python3 -m ic.desk status --json",
            "then": "写回返回 published / preview_url；服务未起则 make preview",
            "what_updates": "核验/复核结论、core/provisional 分桶、状态观测与判断列、复核欠账",
            "what_does_not": "队列文件由发布重建；已结论条目按 decision 过滤，不再重复计数",
        },
        "escalate_when": [
            "需要新列、改枚举、改口径或席位矩阵",
            "需要新增系统能力实现（capabilities.toml 的一条 capability）",
            "校验报错原因在代码/口径而非数据",
            "发现优先级排序或复核覆盖口径不合理",
        ],
        "queue": {
            "pending_total": len(pending),
            "pending_by_tier": by_tier,
            "review": judgment.projection()["summary"],
            "evidence": judgment.evidence_coverage(),
            "note": "预算按稳定性分配：能力依赖 > 能力持有 > 公司关系；公司关系按季度更新。",
        },
    }


def cmd_agent(a) -> int:
    m = agent_manifest()
    if JSON_MODE or not a.text:
        print(json.dumps({"ok": True, "command": "agent", "data": m},
                         ensure_ascii=False, indent=2))
        return 0
    lines = [f"环境：{m['environment']['describe']}",
             f"待核 {m['queue']['pending_total']} 条 "
             f"（{m['queue']['pending_by_tier']}）", "",
             "工作流："]
    lines += [f"  {s}" for s in m["workflow"]]
    lines += ["", "可写表："]
    for t, fields in m["writable_fields"].items():
        lines.append(f"  {t}: {', '.join(f['field'] for f in fields)}")
    lines += ["", "可追加表：" + "、".join(m["appendable_tables"]),
              "可增结构表：" + "、".join(m["structural_add_tables"]),
              "可改（amend）表：" + "、".join(m["amendable_tables"]), "", "禁令："]
    lines += [f"  ✗ {s}" for s in m["forbidden"]]
    lines += ["", "机器可读：python3 -m ic.desk agent --json"]
    return _emit("agent", m, lines)


def cmd_brief(_a) -> int:
    return _emit("brief", {"brief": BRIEF,
                           "agent_entry": "python3 -m ic.desk agent --json"},
                 [BRIEF])


# ------------------------------------------------------------------ 席位与待办

def _seat_from(a) -> str:
    """从 --seat（全局或子命令后）或 IC_SEAT 取显式席位。"""
    return str(getattr(a, "seat_sub", None) or getattr(a, "seat_top", None)
               or os.environ.get("IC_SEAT", "") or "").strip()


def _actor_from(a) -> str:
    """从 --actor（全局或子命令后）或 IC_ACTOR 取运行期 actor。"""
    return str(getattr(a, "actor_sub", None) or getattr(a, "actor_top", None)
               or getattr(a, "actor", None) or os.environ.get("IC_ACTOR", "") or "").strip()


def _specialty_from(a) -> str:
    """从 --specialty（兼容旧名 --domain）取本次动作声明的专长。"""
    return str(getattr(a, "specialty_sub", None) or getattr(a, "specialty_top", None)
               or getattr(a, "specialty", None) or "").strip()


def _pending_rows(seat: str = "") -> list[dict]:
    rows = [r for r in content.queue_rows() if not (r.get("decision") or "").strip()]
    if seat:
        rows = [r for r in rows if seat in seats.verify_owners(r["tier"])]
    rows.sort(key=lambda r: -int(r["priority"]))
    return rows


def cmd_next(a) -> int:
    seat = _seat_from(a)
    rows = _pending_rows(seat)
    if not rows:
        scope = f"{seat} 席位下" if seat else ""
        return _emit("next", {"seat": seat, "pending": 0, "items": []},
                     [f"队列已清空——{scope}没有待核项。"])
    picked = rows[:a.n or 5]
    lines = [f"{'本席位' if seat else '全部'}待核 {len(rows)} 条，按核验预算排序，前 {len(picked)} 条：", ""]
    for i, r in enumerate(picked, 1):
        tier = r["tier"]
        ver = r.get("verifiability") or "未登记"
        lines += [
            f"{i}. [{content.TIER_LABELS[tier]}] {r['ref_id']}  优先级 {r['priority']}",
            f"   {r['src']} → {r['dst']}：{r['item']}",
            f"   证据 {r['evidence']}｜可核验性 {ver}｜不可替代性 "
            f"{r['subst_level'] or '（按 role 计分）'}",
            f"   应查：{r.get('source_expect') or '（未登记出处——先确认该查什么）'}",
            "",
        ]
    lines.append("看单条详情：python3 -m ic.desk show <ref_id>")
    return _emit("next", {"seat": seat, "pending": len(rows), "items": picked}, lines)


# ------------------------------------------------------------------ 复核

def cmd_reviewable(a) -> int:
    seat = _seat_from(a)
    if not seat:
        return _fail("reviewable",
                     f"必须用 --seat {'|'.join(seats.content_seats())} 指定复核席位。")
    try:
        seats.ensure_seat(seat)
    except seats.SeatError as e:
        return _fail("reviewable", str(e))
    proj = judgment.projection()
    all_items = judgment.for_reviewable(proj, seat)
    picked = all_items[:a.n or 5]
    if not all_items:
        return _emit("reviewable", {"seat": seat, "total": 0, "items": []},
                     [f"{seat} 席位当前没有可补缺口的复核任务。"])
    lines = [f"{seat} 席位待复核（盲态）{len(all_items)} 条；前 {len(picked)} 条：", "",
             "只展示对象、承重原因与缺失 scope；不展示原 verdict / note / 摘录。", ""]
    for i, r in enumerate(picked, 1):
        reason = "、".join(r["weight_reasons"]) or "非承重（单尺度）"
        lines += [
            f"{i}. [{content.TIER_LABELS[r['tier']]}] {r['ref_id']}  {r['item']}",
            f"   承重：{reason}｜已有 scope：{'、'.join(r['scopes']) or '无'}｜"
            f"缺口：{'、'.join(r['missing_scopes'])}",
            "",
        ]
    lines += [
        "盲态取原文独立复核后再提交（不要先用 show 看原判断）：",
        f"  python3 -m ic.desk review <ref_id> --tier {picked[0]['tier']} --scope <scope> \\",
        "      --verdict <uphold|challenge|insufficient> --reason '<依据>' \\",
        f"      --reviewer <你的标识> --seat {seat} --json"
        + (" --specialty <专长>" if seats.requires_specialty(seat) else ""),
    ]
    return _emit("reviewable", {"seat": seat, "total": len(all_items), "items": picked}, lines)


def cmd_review(a) -> int:
    return _run_write("review", lambda: content.review(
        a.tier, a.ref_id, a.verdict, a.reviewer, a.reason, a.note,
        a.scope, _specialty_from(a), _seat_from(a), actor=_actor_from(a)),
        publish=not a.no_publish)


def cmd_show(a) -> int:
    hit = next((r for r in content.queue_rows() if r.get("ref_id") == a.ref_id), None)

    # 已核验移出队列的记录仍可 lookup；复核人盲态阶段不要调用 show。
    if hit is None:
        for tier in content.TIER_TABLE:
            row = content.record_of(tier, a.ref_id)
            if row:
                lines = [f"═══ {content.TIER_LABELS[tier]} {a.ref_id}（不在核验队列）═══", ""]
                lines += [f"  {k:18} {v}" for k, v in row.items() if v]
                lines += [f"\n修订结论：python3 -m ic.desk verify {a.ref_id} --tier {tier} \\",
                          "    --decision promote --raw <新捕获的 raw_id> --excerpt '<新摘录>' "
                          "--reviewer <你的名字> --seat <所属席位>"]
                return _emit("show", {"tier": tier, "ref_id": a.ref_id,
                                      "in_queue": False, "record": row}, lines)
        return _fail("show", f"未找到 {a.ref_id}：既不在队列，也不是任何核验表的记录。")

    tier = hit["tier"]
    lines = [
        f"═══ {content.TIER_LABELS[tier]} {hit['ref_id']} ═══", "",
        f"上游 → 下游 : {hit['src']} → {hit['dst']}",
        f"依赖内容    : {hit['item']}",
        f"不可替代性  : {hit['subst_level'] or '（能力持有无此字段，按 role 计分）'}",
        f"证据等级    : {hit['evidence']}",
        f"可核验性    : {hit.get('verifiability') or '未登记'}",
        f"优先级      : {hit['priority']}",
        f"入队原因    : {hit['reason']}",
        f"复验到期    : {hit.get('verify_by') or '（未设）'}",
        f"\n应查出处    : {hit.get('source_expect') or '（未登记）'}",
    ]
    if hit.get("decision"):
        lines += [f"\n已有结论    : {hit['decision']}（{hit.get('decided_at')}，"
                  f"核验人 {hit.get('reviewer') or '未记'}）",
                  f"证据摘录    : {hit.get('evidence_excerpt') or '（未填）'}"]
    lines += ["\n⚠ 复核人：提交 review 前请只用 reviewable 的盲态任务信息，不要用本页原 verdict/note/摘录。"]

    record = content.record_of(tier, hit["ref_id"])
    if record:
        lines.append(f"\n─── 原始记录（{content.TIER_TABLE[tier]}）───")
        lines += [f"  {k:18} {v}" for k, v in record.items() if v]

    lines += [
        "\n先捕获原文（原件落 raw/，promote 必须引用）：",
        "  python3 -m ic.desk capture <URL|本地文件> --seat <所属席位> --json",
        "\n提交核验结论：",
        f"  python3 -m ic.desk verify {hit['ref_id']} --tier {tier} --seat <所属席位> \\",
        "      --decision promote --raw <raw_id> --excerpt '<从原件逐字摘录>' --reviewer <你的名字>",
        "\n  promote 证据成立 → 升级为 core，移出队列（必须附 raw 原件，且摘录能在原件中找到）",
        "  reject  证据不成立 → 只记录，不自动改结构（降级影子图需手动）",
        "  hold    暂缓 → 保留在队列",
    ]
    return _emit("show", {"tier": tier, "ref_id": hit["ref_id"],
                          "in_queue": True, "queue_row": hit, "record": record}, lines)


# ------------------------------------------------------------------ 写回

def _auto_publish(command: str, lines: list[str], data: dict) -> tuple[list[str], dict]:
    """写回成功后自动重建派生产物。返回 (追加的提示行, 追加的 JSON 字段)。

    为什么默认自动而不是提示人手动跑：写回只改 store.sqlite，页面读的是派生产物。
    中间那层重建如果靠人记得去做，失效模式就是「判断写进去了、页面没变」——
    人会以为没生效而重复提交，或者以为生效了而没发现写错。**发布必须是写回的
    一部分，不是写回之后的另一个动作。**

    为什么不干脆合并进 content.verify：那会让写回语义（判断资产）依赖派生产物
    （缓存），而 `ic/serve.py` 的网页写回也在用同一份 content 语义。发布是
    desk/serve 这一层的职责，内容层不该知道页面长什么样。

    失败不当作写回失败：判断已经落库了，报失败会让人重跑一遍 verify，
    而重跑 promote 会把 note 里的摘录再追加一条。写回成功、发布失败要分开说。
    """
    done, _stats, err = _rebuild()
    if err:
        lines += ["", f"⚠ 写回已成功，但派生产物重建失败：{err}",
                  "  页面仍是旧数据。重跑发布即可，不要重跑写回：",
                  "  python3 -m ic.desk publish"]
        data["published"] = False
        data["publish_error"] = err
        return lines, data

    url = _preview_url()
    data["published"] = True
    data["rebuilt"] = done
    data["preview_url"] = url or f"http://127.0.0.1:{PREVIEW_PORT}"
    data["preview_up"] = bool(url)
    lines += ["", f"✔ 已发布（{' → '.join(done)}）"]
    if url:
        lines.append(f"  打开 {url} 刷新页面即可看到。")
    else:
        lines += [f"  服务没在跑：make preview，然后打开 "
                  f"http://127.0.0.1:{PREVIEW_PORT}"]
    return lines, data


def _run_write(command: str, fn, publish: bool | None = True) -> int:
    """跑一次写回。`publish` 三态：

    True  自动发布（默认）
    False 跳过发布，且明确告诉调用者页面还是旧数据（--no-publish）
    None  这条写回本来就不影响页面产物，无需发布也不必提示（review）
    """
    try:
        msg = fn()
    except content.ContentError as e:
        return _fail(command, str(e))
    except SystemExit as e:
        return _fail(command, str(e))
    lines = [f"✔ {msg}"]
    data: dict = {"message": msg}
    if publish is True:
        lines, data = _auto_publish(command, lines, data)
    elif publish is False:
        # 显式关掉发布时必须说清楚后果，否则「页面没变」会被当成 bug。
        lines += ["", "已跳过发布（--no-publish）：页面仍是旧数据。",
                  "  全部写完后跑一次：python3 -m ic.desk publish"]
        data["published"] = False
        data["next"] = "python3 -m ic.desk publish"
    return _emit(command, data, lines)


def cmd_capture(a) -> int:
    """把原文原件落进 raw/，返回 raw id。不改判断；默认自动发布，让工作台凭证库可见。"""
    target = str(a.target or "").strip()
    seat = _seat_from(a)
    actor = _actor_from(a)
    specialty = _specialty_from(a)
    try:
        if target.lower().startswith(("http://", "https://")):
            rec = raw_evidence.capture_url(target, seat, actor=actor, specialty=specialty)
        else:
            rec = raw_evidence.capture_file(target, seat, actor=actor, specialty=specialty)
    except (raw_evidence.RawError, seats.SeatError) as e:
        return _fail("capture", str(e))
    data = raw_evidence.describe(rec)
    rid = data["id"]
    dedup = "（同一内容已捕获过，复用既有凭证）" if data.get("deduplicated") else ""
    lines = [
        f"✔ 已捕获原文 {rid}（{data['media_type']}，{data['size']} 字节）{dedup}",
        f"  原件: {data['path']}",
        f"  来源: {data['source']}",
        f"  抓取: {data['captured_at']} · {data['captured_by']} · sha256 {data['sha256']}",
    ]
    if data.get("final_url") and data["final_url"] != data["source"]:
        lines.append(f"  重定向后: {data['final_url']}")
    if data["text_extractable"]:
        lines.append(f"  下一步：verify ... --decision promote --raw {rid} "
                     f"--excerpt '<从该原件逐字摘录>'")
    else:
        lines.append("  ⚠ 此类型不能抽取可比对文本：原件已存档，但不能单独作为 promote 的摘录比对凭证；"
                     "请另行捕获同一披露的文字版（HTML/TXT/MD）。")
    if not getattr(a, "no_publish", False):
        lines, data = _auto_publish("capture", lines, data)
    else:
        lines += ["", "已跳过发布（--no-publish）：页面的原始凭证库仍是旧数据。",
                  "  全部写完后跑一次：python3 -m ic.desk publish"]
        data["published"] = False
        data["next"] = "python3 -m ic.desk publish"
    return _emit("capture", data, lines)


def cmd_verify(a) -> int:
    return _run_write("verify", lambda: content.verify(
        a.tier, a.ref_id, a.decision, a.excerpt, a.reviewer, _seat_from(a),
        bool(getattr(a, "revise", False)), str(getattr(a, "raw", "") or "").strip(),
        actor=_actor_from(a), specialty=_specialty_from(a)),
        publish=not a.no_publish)


def cmd_verify_batch(a) -> int:
    raw = _read_input(a.file)
    items = []
    for i, line in enumerate(raw.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            return _fail("verify-batch", f"第 {i} 行不是合法 JSON：{e}")
        if not isinstance(obj, dict):
            return _fail("verify-batch", f"第 {i} 行应为 JSON 对象，实际 {type(obj).__name__}")
        items.append(obj)
    if not items:
        return _fail("verify-batch", "没有任何条目。每行一个 JSON 对象："
                     '{"ref_id","tier","decision","raw","excerpt","reviewer","seat"}'
                     "（promote 必须带 raw：先 capture 得到 raw id）")
    results = content.verify_batch(items, _seat_from(a),
                                   default_actor=_actor_from(a),
                                   default_specialty=_specialty_from(a))
    ok = sum(1 for r in results if r["ok"])
    lines = [f"提交 {len(results)} 条，成功 {ok}，失败 {len(results) - ok}。", ""]
    for r in results:
        mark = "✔" if r["ok"] else "✘"
        ref = r["ref_id"] or f"#{r['index']}"
        lines.append(f"  {mark} {ref}：{r.get('message') or r.get('error')}")
    data = {"submitted": len(results), "succeeded": ok, "results": results}
    # 整批只发布一次：逐条发布会让 100 条的批次跑 100 次全链路（约 5 分钟），
    # 而产物只在最后一次才有意义。
    if ok and not a.no_publish:
        lines, data = _auto_publish("verify-batch", lines, data)
    elif not a.no_publish:
        lines += ["", "全部失败，没有可发布的内容。"]
        data["published"] = False
    else:
        lines += ["", "已跳过发布（--no-publish）：页面仍是旧数据。",
                  "  全部写完后跑一次：python3 -m ic.desk publish"]
        data["published"] = False
        data["next"] = "python3 -m ic.desk publish"
    if JSON_MODE:
        print(json.dumps({"ok": ok == len(results), "command": "verify-batch",
                          "data": data}, ensure_ascii=False, indent=2))
        return 0 if ok == len(results) else 1
    for ln in lines:
        print(ln)
    return 0 if ok == len(results) else 1


def _read_input(path: str | None) -> str:
    """读 JSONL 输入。走 store 而非直接 open——arch 约束要求读策展数据经 store。"""
    if not path or path == "-":
        return sys.stdin.read()
    return store.read_text(Path(path))


def cmd_set(a) -> int:
    values: dict[str, str] = {}
    for item in a.pairs:
        if "=" not in item:
            return _fail("set", f"'{item}' 不是 列=值 形式。"
                              f"例：set edges E001 verifiability=disclosed")
        k, v = item.split("=", 1)
        k = k.strip()
        if not k:
            return _fail("set", f"'{item}' 缺少列名")
        if k in values:
            return _fail("set", f"列 '{k}' 重复给出")
        values[k] = v
    return _run_write("set", lambda: content.set_fields(
        a.table, a.row_id, values, _seat_from(a),
        actor=_actor_from(a), specialty=_specialty_from(a)), publish=not a.no_publish)


def cmd_append(a) -> int:
    # argparse 对 nargs=2 的 --col 原样保留列名，不做连字符转换。
    values = dict(a.col or [])
    return _run_write("append", lambda: content.append_row(
        a.table, values, _seat_from(a), actor=_actor_from(a),
        specialty=_specialty_from(a)),
                      publish=not a.no_publish)


def cmd_append_batch(a) -> int:
    """批量追加：26 条状态变量一次写完，逐条独立成败。"""
    raw = _read_input(a.file)
    items = []
    for i, line in enumerate(raw.splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as e:
            return _fail("append-batch", f"第 {i} 行不是合法 JSON：{e}")
        if not isinstance(obj, dict):
            return _fail("append-batch", f"第 {i} 行应为 JSON 对象，实际 {type(obj).__name__}")
        items.append(obj)
    if not items:
        return _fail("append-batch", '没有任何条目。每行一个 JSON：'
                     '{"table":"state_vars","id":"SV027","date":"...",...}')
    results = content.append_batch(items, _seat_from(a),
                                   default_actor=_actor_from(a),
                                   default_specialty=_specialty_from(a))
    ok = sum(1 for r in results if r["ok"])
    lines = [f"提交 {len(results)} 条，成功 {ok}，失败 {len(results) - ok}。", ""]
    for r in results:
        mark = "✔" if r["ok"] else "✘"
        label = r.get("key") or f"#{r['index']}"
        lines.append(f"  {mark} {r['table']} {label}："
                     f"{r.get('message') or r.get('error')}")
    data = {"submitted": len(results), "succeeded": ok, "results": results}
    if ok and not a.no_publish:
        lines, data = _auto_publish("append-batch", lines, data)
    elif not a.no_publish:
        lines += ["", "全部失败，没有可发布的内容。"]
        data["published"] = False
    else:
        lines += ["", "已跳过发布（--no-publish）：页面仍是旧数据。",
                  "  全部写完后跑一次：python3 -m ic.desk publish"]
        data["published"] = False
        data["next"] = "python3 -m ic.desk publish"
    if JSON_MODE:
        print(json.dumps({"ok": ok == len(results), "command": "append-batch",
                          "data": data}, ensure_ascii=False, indent=2))
        return 0 if ok == len(results) else 1
    for ln in lines:
        print(ln)
    return 0 if ok == len(results) else 1


def cmd_add(a) -> int:
    values = dict(a.col or [])
    return _run_write("add", lambda: content.add_row(
        a.table, values, _seat_from(a), actor=_actor_from(a),
        specialty=_specialty_from(a)),
                      publish=not a.no_publish)


def cmd_amend(a) -> int:
    values: dict[str, str] = {}
    for item in a.pairs:
        if "=" not in item:
            return _fail("amend", f"'{item}' 不是 列=值 形式。"
                                  f"例：amend predictions P001 basis_refs='hbm;dram;SV001'")
        k, v = item.split("=", 1)
        k = k.strip()
        if not k:
            return _fail("amend", f"'{item}' 缺少列名")
        if k in values:
            return _fail("amend", f"列 '{k}' 重复给出")
        values[k] = v
    return _run_write("amend", lambda: content.amend_row(
        a.table, a.row_id, values, a.reason, a.by, _seat_from(a),
        actor=_actor_from(a), specialty=_specialty_from(a)),
        publish=not a.no_publish)


def cmd_state(a) -> int:
    """按目标读回状态变量。组键是 (目标, 变量, 口径)。

    平铺一张表看不出"这两个数能不能比"；按口径归组之后，
    "同口径下有几个值"才是能判的东西。
    """
    groups = content.state_groups(a.target_id, a.var)
    if not groups:
        targets = content.state_targets()
        if not targets:
            return _fail("state", "state_vars 还没有任何记录——先用 append 登记一条观测")
        return _fail("state", f"没有匹配的状态变量。已有目标：{'、'.join(targets)}"
                              f"（用法：state <target_id> [--var capacity]）")
    multi = [g for g in groups if g["multi_valued"]]
    lines = [f"═══ 状态变量 · {a.target_id or '全部目标'}"
             f"{' · ' + a.var if a.var else ''} ═══", ""]
    for g in groups:
        head = (f"{g['target_id']} · {g['var']} · 口径 {g['basis']}"
                f"（{g['count']} 条）")
        if g["multi_valued"]:
            head += "  ⚠ 同口径多值"
        lines.append(head)
        for r in g["rows"]:
            lines.append(f"  {r['id']}  {r['date']}  {r['value']} {r['unit']}"
                         f"｜证据 {r['evidence']}｜{r['source_url'] or '无 source_url'}")
            if r["note"]:
                lines.append(f"      {r['note'][:120]}")
        lines.append("")
    if multi:
        lines += [f"⚠ {len(multi)} 组在同一口径下有多个不同数值——需要人判："
                  "哪些只是来源/时点不同，哪些是真的冲突。"
                  "口径上分列保留，不合并、不取平均。", ""]
    return _emit("state", {"target_id": a.target_id, "var": a.var,
                           "groups": groups, "multi_valued_groups": len(multi)}, lines)


def cmd_decide(a) -> int:
    return _run_write("decide", lambda: content.decide_candidate(
        a.cand_id, a.decision, a.capability_id, a.merge_into, a.spec, a.note,
        _seat_from(a), actor=_actor_from(a), specialty=_specialty_from(a)),
        publish=not a.no_publish)


# ------------------------------------------------------------------ actor 控制面

def cmd_actors(a) -> int:
    """运行期 actor 指派控制面：list / set / remove / bootstrap。"""
    action = getattr(a, "actors_cmd", "")
    try:
        if action == "list":
            rows = actors.assignments(include_inactive=not a.active)
            data = {
                "file": str(config.ACTORS_FILE),
                "domain": config.DOMAIN,
                "experts_registry_version": experts.load()["version"],
                "assignments": rows,
            }
            lines = [f"actor 控制面：{config.ACTORS_FILE}（{len(rows)} 条指派）", ""]
            for r in rows:
                state = "active" if r["active"] else "inactive"
                spec = ",".join(r["specialties"]) or "—"
                lines.append(
                    f"  {r['actor_id']:<20} {r['expert_type']:<10} "
                    f"domain={r['domain']}  specialties={spec}  [{state}]"
                )
            if not rows:
                lines.append(
                    "  （尚未登记；测试沙盒由 seed 提供合成 actor，"
                    "prod 需显式 actors set/bootstrap）"
                )
            return _emit("actors", data, lines)

        if action == "set":
            specs = list(getattr(a, "actor_specialties", []) or [])
            if getattr(a, "inactive", False) and not specs:
                existing = next(
                    (x for x in actors.assignments(include_inactive=True)
                     if x["actor_id"] == a.actor_id and x["expert_type"] == a.expert
                     and x["domain"] == config.DOMAIN),
                    None,
                )
                if existing:
                    specs = list(existing["specialties"])
            rec = actors.upsert(
                a.actor_id, a.expert, specs,
                active=not getattr(a, "inactive", False),
            )
            data = {"assignment": rec, "file": str(config.ACTORS_FILE)}
            lines = [
                f"✔ actor {rec['actor_id']} 已设为 {rec['expert_type']}"
                f"（domain={rec['domain']}，specialties={rec['specialties'] or '—'}，"
                f"{'active' if rec['active'] else 'inactive'}）",
            ]
            if not getattr(a, "no_publish", False):
                lines, data = _auto_publish("actors", lines, data)
            return _emit("actors", data, lines)

        if action == "remove":
            ok = actors.remove(a.actor_id, a.expert)
            if not ok:
                return _fail("actors", f"未找到 actor {a.actor_id!r} 的 {a.expert} 指派")
            data = {"removed": {"actor_id": a.actor_id, "expert_type": a.expert,
                                "domain": config.DOMAIN}}
            lines = [f"✔ 已移除 actor {a.actor_id} 的 {a.expert} 指派"]
            if not getattr(a, "no_publish", False):
                lines, data = _auto_publish("actors", lines, data)
            return _emit("actors", data, lines)

        if action == "bootstrap":
            if not getattr(a, "from_ledger", False):
                return _fail("actors", "bootstrap 必须显式加 --from-ledger：从现有核验/复核台账推导指派，"
                                       "不擅自覆盖已有控制面")
            res = actors.bootstrap_from_ledger()
            data = res
            lines = [
                f"✔ 已从台账登记 {res['assigned']} 条 actor 指派：{config.ACTORS_FILE}",
            ]
            for r in res["assignments"]:
                lines.append(
                    f"  {r['actor_id']:<20} {r['expert_type']:<10} "
                    f"specialties={','.join(r['specialties']) or '—'}"
                )
            if res["skipped"]:
                lines += ["", "未自动授权的歧义/缺专长项（请管理员显式 actors set）："]
                for aid, marks in res["skipped"].items():
                    lines.append(f"  {aid}: {marks}")
            if not getattr(a, "no_publish", False):
                lines, data = _auto_publish("actors", lines, data)
            return _emit("actors", data, lines)

        return _fail("actors", f"未知 actor 子命令 {action!r}；可选 list/set/remove/bootstrap")
    except (actors.ActorError, seats.SeatError) as e:
        return _fail("actors", str(e))


# ------------------------------------------------------------------ 发布

PREVIEW_PORT = 8787


def _preview_url() -> str:
    """预览地址。服务没在跑时照样给 URL——但要让调用者知道它是否可达。

    硬编码一个死 URL 是内容席位最常踩的坑：publish 打印「打开
    http://127.0.0.1:8787」，人点过去是连接被拒，于是以为发布没生效、
    甚至重复提交同一条核验。这里探测一下，让提示能区分「刷新即可」与
    「先起服务」。
    """
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        up = s.connect_ex(("127.0.0.1", PREVIEW_PORT)) == 0
    return f"http://127.0.0.1:{PREVIEW_PORT}" if up else ""


def _rebuild() -> tuple[list[str], dict[str, str], str]:
    """跑白名单里的派生链路。返回 (已重建的能力, 标题, 失败原因)。

    抽成函数是因为它有两个调用者：显式的 `publish`，和写回命令的自动发布。
    两条路径必须跑**同一份**链路——各写一份就会漂移，漂移后会出现
    「手动 publish 能看到、自动发布看不到」这种最难查的差异。
    """
    from . import runner

    caps = registry.load()
    chain = [cid for cid in config.PUBLISH_CHAIN if cid in caps]
    missing = [cid for cid in config.PUBLISH_CHAIN if cid not in caps]
    if missing:
        return [], {}, (f"白名单里的能力未注册：{missing}——"
                        f"config.PUBLISH_CHAIN 与 capabilities.toml 漂移了")

    # 派生库是缓存，prod 下允许重建（config.assert_writable 只锁策展区），
    # 因此 publish 不需要 IC_ALLOW_PROD_WRITE=1——它不写判断资产。
    store.ensure_layout()
    done: list[str] = []
    stats: dict[str, str] = {}

    # runner 会往 stdout 打进度（▶ / ✔ / ctx.note）。--json 模式下这会污染信封，
    # agent 拿到一串非 JSON 前缀必然解析失败——而 desk 的输出契约明确写着
    # 「agent 一律加 --json，不要解析中文表格文本」。契约与实现不符就是 bug。
    # 因此 JSON 模式把进度改道 stderr：人看得到过程，机器拿到干净信封。
    stdout = sys.stdout
    if JSON_MODE:
        sys.stdout = sys.stderr
    try:
        for cid in chain:
            if not runner.run_one(caps[cid]):
                return done, stats, f"{cid} 失败，后续未执行。"
            done.append(cid)
            stats[cid] = caps[cid].title
    finally:
        sys.stdout = stdout
    return done, stats, ""


def cmd_publish(_a) -> int:
    """重建派生产物，让刚写下的判断在页面上可见。

    为什么内容侧需要这条命令：核验写回改的是 store.sqlite，而页面读的是派生库与
    web-public/data/*.json。两者之间隔着一层重建。此前唯一的重建入口是
    `make data`，而 AGENTS.md 禁止内容席位跑它——于是内容席位写完判断后
    **没有任何途径看到自己的产出**，只能找架构侧代跑。工作因此无法闭环：
    人无法确认自己写的东西是否生效，也就没法发现写错了。

    为什么这不是架构动作：白名单里的能力 outputs 全在派生区
    （derived/ 与 web-public/），一个字节都不写 data/ fin/ work/ docs/。
    `tools/arch_check.py` 会机械校验这一点——白名单若混进写策展区的能力，
    `make arch` 直接红。

    刻意**不**包含 graph.verify_queue 与 capability.seed_candidates：
    它们写 work/（策展区）。这两个能力确实保留人工字段，但那是各自实现里的
    HUMAN_FIELDS 逻辑，不是契约；把内容席位的高频动作建立在"但愿它没覆盖
    我的判断"上，是把最贵的资产押在最脆的假设上。队列要刷新由架构侧
    `make data` 做——它同时会重跑采集与财务口径，那确实不是内容工作。

    写回命令默认已经自动跑这条链路，本命令用于：批量写回时用了
    `--no-publish` 之后统一发一次，或产物被外部改动后手动重建。
    """
    done, stats, err = _rebuild()
    if err:
        return _fail("publish", f"{err} 派生产物可能半新半旧，请交回架构侧跑 make data。")

    url = _preview_url()
    lines = [
        "✔ 派生产物已重建，判断现在可以在页面上看到。",
        "",
        f"  重建：{' → '.join(done)}",
        f"  产物：{config.WEB_PUBLIC / config.DATA_DIR}",
        "",
    ]
    if url:
        lines += [f"下一步：打开 {url} 刷新页面即可。",
                  "  「概览」看核验进度，「核验队列」看待办变化"]
    else:
        lines += ["下一步：服务没在跑，先起它（另开一个终端）：",
                  f"  make preview      # 然后打开 http://127.0.0.1:{PREVIEW_PORT}"]
    lines += [
        "",
        "注意：核验队列表本身（verify_queue）没有重建——",
        "  它属于策展区，由架构侧 make data 刷新。已核验的条目要等那次重建才移出队列。",
    ]
    return _emit("publish", {
        "rebuilt": done,
        "titles": stats,
        "artifact_dir": str(config.WEB_PUBLIC / config.DATA_DIR),
        "preview_url": url or f"http://127.0.0.1:{PREVIEW_PORT}",
        "preview_up": bool(url),
        "note": "队列表未重建（属策展区）；核验结论已写入派生库，页面数字已更新。",
    }, lines)


# ------------------------------------------------------------------ 只读视图

def cmd_status(_a) -> int:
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

    tier_note = {"capability": "依赖什么：物理/技术依赖，一次核验管多年",
                 "holder": "谁具备能力：决定断供后谁能补位",
                 "company": "谁和谁发生关系：供货、订单、股权，按季度变化"}
    lines = ["═══ 核验进度（统一判断投影）═══", "",
             f"{'知识层':<12}{'键':<12}{'待核':>6}{'已结论':>8}   说明", "-" * 72]
    for tier in content.TIER_ORDER:
        lines.append(f"{content.TIER_LABELS[tier]:<12}{tier:<12}"
                     f"{pending_by_tier.get(tier, 0):>6}{concluded_by_tier.get(tier, 0):>8}   "
                     f"{tier_note[tier]}")
    pending_total = sum(pending_by_tier.values())
    lines.append(f"\n队列待核 {pending_total} 条；统一投影已结论 {js['concluded']} 条"
                 "（含 hold/reject/promote）。")

    ev = proj["evidence"]
    lines += ["", "═══ 原文证据链覆盖（evidence_links → raw 原件）═══", ""]
    for tier in content.TIER_ORDER:
        v = ev["by_tier"][tier]
        miss = v["missing_by_decision"]
        lines.append(
            f"  {content.TIER_LABELS[tier]:<8} 已有原文链 {v['covered']:>3}/{v['total']:<3} "
            f"缺 {v['missing']}（hold {miss['hold']} / reject {miss['reject']} / "
            f"promote 无链 {miss['promote']} / 未结论 {miss['undecided']}）"
        )
    ev_total = ev["total"]
    ev_miss = ev_total["missing_by_decision"]
    lines.append(
        f"  全知识层：已有原文链 {ev_total['covered']}/{ev_total['total']}，"
        f"缺 {ev_total['missing']}（hold {ev_miss['hold']} / reject {ev_miss['reject']} / "
        f"promote 无链 {ev_miss['promote']} / 未结论 {ev_miss['undecided']}）。"
    )
    lines.append("  注意：队列待核=0、复核欠账=0 是另外两个口径，不等于全部判断已核对原文。")

    lines += ["", "═══ 复核覆盖（承重 = core ∪ 单点候选 ∪ sole）═══", ""]
    lines.append(f"承重目标 {js['weight_bearing']} 个｜已覆盖 {js['covered']}｜"
                 f"复核欠账 {js['debt']}（每项需 ≥2 个不同 scope 且含 structural；仅警告不拦写）")
    for tier, v in js["debt_by_tier"].items():
        lines.append(f"  {content.TIER_LABELS[tier]:<8} 承重 {v['weight_bearing']} / "
                     f"覆盖 {v['covered']} / 欠账 {v['debt']} / 其中尚未显式结论 {v['unconcluded']}")
    lines.append(f"  全部 reviews 记录 {js['total_reviews']} 条；"
                 f"已有任一 scope 复核的已结论目标 {js['reviewed_any']} 个")

    lines += ["", "═══ 候选能力判决 ═══", ""]
    decided = [r for r in c if (r.get("decision") or "").strip()]
    lines.append(f"候选 {len(c)} 项，已判决 {len(decided)} 项，"
                 f"待判断 {len(c) - len(decided)} 项。")
    no_reason = [r for r in decided if not (r.get("note") or "").strip()]
    if no_reason:
        lines.append(f"其中 {len(no_reason)} 项只有结论没有理由——理由是判断资产，别只留结论。")
    split_gap = [r for r in decided if r["decision"] == "split"
                 and not (r.get("note") or "").strip()]
    if split_gap:
        lines.append(f"⚠ {len(split_gap)} 项 split 判决没写拆成了哪几个能力："
                     f"{'、'.join(r['item'] for r in split_gap)}")
        lines.append("  下次重跑候选时无人知道当时的判断——请用 "
                     "`python3 -m ic.desk decide <cand_id> --decision split "
                     "--note '拆为 A / B' --seat technical` 补上。")

    lines += ["", "═══ 关键列填充率 ═══", "", "（这些列全空是当前最大的内容缺口）", ""]
    gaps: dict[str, list[str]] = {}
    for tname in CONTENT_TABLES:
        rows = tables.read_table(tname)
        if not rows:
            continue
        t = tables.TABLES[tname]
        empty = [col.name for col in t.cols
                 if not any((r.get(col.name) or "").strip() for r in rows)]
        if empty:
            gaps[tname] = empty
            lines.append(f"  {tname:<20} 空列 {len(empty)} 个：{'、'.join(empty)}")

    return _emit("status", {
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
        "evidence": ev,
        "candidates": {"total": len(c), "decided": len(decided),
                       "no_reason": len(no_reason),
                       "split_without_note": [r["item"] for r in split_gap]},
        "empty_columns": gaps,
    }, lines)


def cmd_guide(a) -> int:
    """某列为什么空、怎么填。口径来自 framework.json 的 field_notes（真源）。"""
    notes = tables.framework().get("field_notes", {})
    key = a.key
    if key in notes:
        return _emit("guide", {"key": key, "guidance": notes[key]},
                     [f"═══ {key} ═══", "", notes[key], "",
                      "可用口径：python3 -m ic.desk guide --list"])
    if "." in key:
        tname, col = key.split(".", 1)
        if tname in tables.TABLES:
            c = next((x for x in tables.TABLES[tname].cols if x.name == col), None)
            if c:
                spec = _field_spec(tname, col)
                lines = [f"═══ {key} ═══", "",
                         f"类型：{c.kind}｜必填：{'是' if c.required else '否'}"
                         f"｜枚举：{c.enum or '无'}"]
                if notes.get(tname):
                    lines.append(f"\n整表说明：{notes[tname]}")
                lines.append("\n（framework.json 未给这一列单独说明）")
                return _emit("guide", {"key": key, "spec": spec,
                                       "table_note": notes.get(tname, "")}, lines)
    return _fail("guide", f"未找到 {key}。可用：python3 -m ic.desk guide --list")


def cmd_guide_list(_a) -> int:
    keys = sorted(tables.framework().get("field_notes", {}))
    lines = ["有说明的列：", ""] + [f"  {k}" for k in keys]
    lines.append("\n查某列：python3 -m ic.desk guide edges.strength")
    return _emit("guide", {"keys": keys}, lines)


# ------------------------------------------------------------------ 入口

def main(argv: list[str] | None = None) -> int:
    global JSON_MODE
    ap = argparse.ArgumentParser(
        prog="ic.desk",
        description="内容工作台：按席位核验、填判断、盲态复核（不碰代码与口径）")
    # --json / --seat 全局与子命令后都接：agent 常把 flag 放末尾。
    ap.add_argument("--json", action="store_true", dest="json_top",
                    help="输出 JSON 信封 {ok, command, data|error}")
    ap.add_argument("--seat", dest="seat_top", default=None,
                    help="内容席位：technical | llm_compute | research | macro（也可用 IC_SEAT）")
    ap.add_argument("--actor", dest="actor_top", default=None,
                    help="运行期 actor_id（也可用 IC_ACTOR；MCP 由凭证 principal 绑定）")
    ap.add_argument("--specialty", "--domain", dest="specialty_top", default=None,
                    help="本次动作的领域专长（技术类专家写/复核；--domain 为兼容别名）")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", dest="json_sub",
                        help="输出 JSON 信封（与全局 --json 等价）")
    common.add_argument("--seat", dest="seat_sub", default=None,
                        help="内容席位：technical | llm_compute | research | macro（也可用 IC_SEAT）")
    common.add_argument("--actor", dest="actor_sub", default=None,
                        help="运行期 actor_id（也可用 IC_ACTOR）")
    write_common = argparse.ArgumentParser(add_help=False)
    write_common.add_argument("--no-publish", action="store_true",
                              help="写回后不自动重建派生产物；全部写完后跑 publish")
    write_common.add_argument("--specialty", "--domain", dest="specialty_sub", default=None,
                              help="本次动作的专长（技术类专家写/复核；--domain 为兼容别名）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("agent", parents=[common], help="面向 agent 的自描述清单（JSON）")
    p.add_argument("--text", action="store_true", help="输出人读摘要而非 JSON")

    p = sub.add_parser("goals", parents=[common], help="席位 → 目标映射（带实时缺口）")
    p.add_argument("--group-by", choices=["flat", "slice"], default="flat",
                   help="flat（默认）或 slice：按 domain × expert_type × specialty 切片")
    p.add_argument("--specialty", "--domain", dest="specialty_sub", default="",
                   help="只计算某领域专长的缺口（按专长授权的专家切片；--domain 兼容别名）")

    p = sub.add_parser("board", parents=[common],
                       help="协作看板：actor 指派与按 (domain, expert_type, specialty) 切片的目标/质量")
    p.add_argument("--specialty", "--domain", dest="specialty_sub", default="",
                   help="只看某专长切片（可选）")

    sub.add_parser("brief", parents=[common], help="我是谁、该做什么、我不该做什么")

    p = sub.add_parser("next", parents=[common], help="按优先级给出接下来的 N 条待办")
    p.add_argument("n", nargs="?", type=int, default=5)

    p = sub.add_parser("show", parents=[common], help="单条记录完整上下文（复核前勿用来看原判断）")
    p.add_argument("ref_id")

    p = sub.add_parser("verify", parents=[common, write_common],
                       help="提交核验结论（写完自动发布）")
    p.add_argument("ref_id")
    p.add_argument("--tier", default="company", choices=list(content.TIER_TABLE),
                   help="capability（技术）| holder / company（行研）")
    p.add_argument("--decision", required=True, choices=list(content.VALID_DECISIONS))
    p.add_argument("--excerpt", default="", help="证据原文摘录（promote 必填）")
    p.add_argument("--raw", default="",
                   help="raw 原件 id（promote 必填；先 capture，摘录必须能在该原件中找到）")
    p.add_argument("--reviewer", required=True, help="核验人标识")
    p.add_argument("--revise", action="store_true",
                   help="已有 promote 结论时显式修订；必须附新摘录与 raw，旧摘录保留")

    p = sub.add_parser("capture", parents=[common, write_common],
                       help="把原文原件落进 raw/（URL 抓取或本地文件），返回 promote 的 raw id；"
                            "默认自动发布到凭证库")
    p.add_argument("target", help="http/https URL，或本地文件路径")

    p = sub.add_parser("verify-batch", parents=[common, write_common],
                       help="批量核验（JSONL，逐条独立成败；整批只发布一次）")
    p.add_argument("--file", default="-", help="JSONL 文件路径，缺省读 stdin")

    p = sub.add_parser("reviewable", parents=[common],
                       help="盲态复核任务（按席位资格与缺口筛选，不展示原 verdict/理由）")
    p.add_argument("n", nargs="?", type=int, default=5)

    p = sub.add_parser("review", parents=[common, write_common],
                       help="追加 scope 复核意见（append-only，写完自动发布）")
    p.add_argument("ref_id")
    p.add_argument("--tier", default="company", choices=list(content.TIER_TABLE))
    p.add_argument("--scope", required=True, choices=list(content.VALID_REVIEW_SCOPES),
                   help="evidence | technical | structural")
    p.add_argument("--verdict", required=True, choices=list(content.VALID_REVIEW_VERDICTS))
    p.add_argument("--reason", required=True, help="复核理由（必填）")
    p.add_argument("--reviewer", required=True, help="复核人标识")
    p.add_argument("--note", default="")

    p = sub.add_parser("set", parents=[common, write_common],
                       help="补空判断列（字段须归本席位；不能覆盖已有值；写完自动发布）")
    p.add_argument("table", choices=sorted(content.EDITABLE_FIELDS))
    p.add_argument("row_id")
    p.add_argument("pairs", nargs="+", metavar="列=值",
                   help="一个或多个 列=值。成对约束（如 strength+strength_basis）必须同条给齐")

    p = sub.add_parser("append", parents=[common, write_common],
                       help="向增量表追加一行（写完自动发布）")
    p.add_argument("table", choices=sorted(content.APPENDABLE_TABLES))
    p.add_argument("--col", action="append", nargs=2, metavar=("列", "值"),
                   help="可重复，每组一个列名与值")

    p = sub.add_parser("append-batch", parents=[common, write_common],
                       help="批量追加增量行（JSONL，逐条独立成败；整批只发布一次）")
    p.add_argument("--file", default="-", help="JSONL 文件路径，缺省读 stdin")

    p = sub.add_parser("add", parents=[common, write_common],
                       help="新增结构数据行（能力侧归技术；节点/公司关系/持有关系归行研）")
    p.add_argument("table", choices=sorted(content.STRUCTURAL_ADDS))
    p.add_argument("--col", action="append", nargs=2, metavar=("列", "值"),
                   help="可重复，每组一个列名与值")

    p = sub.add_parser("amend", parents=[common, write_common],
                       help="纠正本席位负责的已写入值（旧值与理由进 amendments）")
    p.add_argument("table", choices=sorted(content.AMENDABLE_TABLES))
    p.add_argument("row_id")
    p.add_argument("pairs", nargs="+", metavar="列=值")
    p.add_argument("--reason", required=True, help="为什么改（必填）")
    p.add_argument("--by", required=True, help="谁改的（必填）")

    p = sub.add_parser("state", parents=[common],
                       help="按目标 + 变量 + 口径读回状态观测")
    p.add_argument("target_id", nargs="?", default="")
    p.add_argument("--var", default="", help="只看某个变量，如 capacity / price")

    p = sub.add_parser("decide", parents=[common, write_common],
                       help="提交候选能力判决（技术专家；写完自动发布）")
    p.add_argument("cand_id")
    p.add_argument("--decision", required=True,
                   choices=list(content.VALID_CANDIDATE_DECISIONS))
    p.add_argument("--capability-id", default="")
    p.add_argument("--merge-into", default="")
    p.add_argument("--spec", default="")
    p.add_argument("--note", default="")

    p = sub.add_parser("actors", parents=[common],
                       help="运行期 actor 指派控制面（数据根内，不是仓内契约）")
    asp = p.add_subparsers(dest="actors_cmd", required=True)
    a_list = asp.add_parser("list", parents=[common], help="列出 actor 指派（默认含停用）")
    a_list.add_argument("--active", action="store_true", help="只列 active 指派")
    a_set = asp.add_parser("set", parents=[common], help="新增/更新一条 actor 指派（可停用）")
    a_set.add_argument("actor_id")
    a_set.add_argument("--expert", required=True, choices=list(seats.content_seats()),
                       help="专家类型（technical/llm_compute/research/macro）")
    a_set.add_argument("--specialty", "--domain", dest="actor_specialties",
                       action="append", default=[],
                       help="可重复；技术类专家至少一个；须属于领域 specialties")
    a_set.add_argument("--inactive", action="store_true", help="停用该指派")
    a_set.add_argument("--no-publish", action="store_true", help="变更后不自动发布看板")
    a_rm = asp.add_parser("remove", parents=[common], help="移除一条 actor 指派")
    a_rm.add_argument("actor_id")
    a_rm.add_argument("--expert", required=True, choices=list(seats.content_seats()))
    a_rm.add_argument("--no-publish", action="store_true")
    a_boot = asp.add_parser("bootstrap", parents=[common],
                            help="从既有核验/复核台账推导 actor 指派（仅首次迁移）")
    a_boot.add_argument("--from-ledger", action="store_true", required=True,
                        help="显式确认从 evidence_links/reviews/verify_queue 推导")
    a_boot.add_argument("--no-publish", action="store_true")

    sub.add_parser("status", parents=[common], help="核验/复核/候选进度总览")
    sub.add_parser("publish", parents=[common],
                   help="重建派生产物（写回默认自动发布；用于 --no-publish 后统一发布）")

    p = sub.add_parser("guide", parents=[common], help="某列口径说明")
    p.add_argument("key", nargs="?", default="")
    p.add_argument("--list", action="store_true")

    a = ap.parse_args(argv)
    JSON_MODE = bool(getattr(a, "json_top", False) or getattr(a, "json_sub", False))
    handlers = {
        "agent": cmd_agent, "brief": cmd_brief, "next": cmd_next, "show": cmd_show,
        "capture": cmd_capture, "verify": cmd_verify, "verify-batch": cmd_verify_batch, "set": cmd_set,
        "append": cmd_append, "append-batch": cmd_append_batch,
        "add": cmd_add, "amend": cmd_amend, "state": cmd_state,
        "decide": cmd_decide, "status": cmd_status,
        "guide": cmd_guide, "reviewable": cmd_reviewable, "review": cmd_review,
        "goals": cmd_goals, "board": cmd_board, "publish": cmd_publish,
        "actors": cmd_actors,
    }
    if a.cmd == "guide" and a.list:
        return cmd_guide_list(a)
    return handlers[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
