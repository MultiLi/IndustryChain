import { expertSummary } from './knowledge'
import { label } from './types'
import type {
  Assumption, Capability, CapabilityEdge, Dataset, Framework, Prediction, StateVar,
} from './types'

/**
 * 面向人类阅读的「科技信息」派生层。
 *
 * 只做读取、归组和展示排序：把能力依赖（边）还原成它对应的关键技术条目，
 * 把状态观测/承重假设/可证伪预测挂回它们指向的能力。这里不新增事实，
 * 也不改口径；缺字段就留空，由页面显式说明。
 */

export interface TechDependency {
  edge: CapabilityEdge
  src?: Capability
  dst?: Capability
  srcName: string
  dstName: string
  /** 去掉核验追加行后的专家解读；没有就为空串 */
  note: string
}

/** 表中多值引用列以分号分隔；兼容中文分号与空白。 */
export function splitRefs(value: string | undefined | null): string[] {
  return (value ?? '').toString().split(/[;；\s]+/).map((s) => s.trim()).filter(Boolean)
}

export function buildTechDependencies(data: Dataset): TechDependency[] {
  const caps = new Map(data.capabilities.map((c) => [c.id, c]))
  return data.capabilityEdges.map((edge) => {
    const src = caps.get(edge.src)
    const dst = caps.get(edge.dst)
    return {
      edge,
      src,
      dst,
      srcName: src?.name_zh || src?.name || edge.src,
      dstName: dst?.name_zh || dst?.name || edge.dst,
      note: expertSummary(edge.note),
    }
  })
}

export function techDependencySearchText(d: TechDependency): string {
  return [
    d.edge.id,
    d.edge.item,
    d.edge.note,
    d.edge.alt_capabilities,
    d.srcName,
    d.dstName,
    d.src?.name,
    d.dst?.name,
    d.src?.spec,
    d.dst?.spec,
    d.src?.note,
    d.dst?.note,
  ]
    .join('\n')
    .toLowerCase()
}

/** subst_level 从高到低；同级内按交付/扩产周期从长到短，再按 id。 */
export function sortTechDependencies(list: TechDependency[]): TechDependency[] {
  return list.slice().sort(
    (a, b) =>
      Number(b.edge.subst_level || 0) - Number(a.edge.subst_level || 0) ||
      Number(b.edge.lead_time_months || 0) - Number(a.edge.lead_time_months || 0) ||
      a.edge.id.localeCompare(b.edge.id),
  )
}

/** 观测指标展示顺序：产能/稼动/交期/价格/库存/认证/良率/资本开支。 */
export const STATE_VAR_ORDER = [
  'capacity', 'utilization', 'lead_time', 'price', 'inventory', 'qualification', 'yield', 'capex',
]

export function sortStateVars(list: StateVar[]): StateVar[] {
  const rank = (v: string) => {
    const i = STATE_VAR_ORDER.indexOf(v)
    return i >= 0 ? i : STATE_VAR_ORDER.length
  }
  return list.slice().sort(
    (a, b) =>
      rank(a.var) - rank(b.var) ||
      (b.date || '').localeCompare(a.date || '') ||
      (a.id || '').localeCompare(b.id || ''),
  )
}

export function stateVarsForCapability(data: Dataset, capabilityId: string): StateVar[] {
  return sortStateVars(
    data.stateVars.filter((v) => v.target_type === 'capability' && v.target_id === capabilityId),
  )
}

export function stateVarsForNode(data: Dataset, nodeId: string): StateVar[] {
  return sortStateVars(
    data.stateVars.filter((v) => v.target_type === 'node' && v.target_id === nodeId),
  )
}

export function assumptionsForCapability(data: Dataset, capabilityId: string): Assumption[] {
  return data.assumptions.filter((a) => splitRefs(a.depends_on_refs).includes(capabilityId))
}

export function predictionsForCapability(data: Dataset, capabilityId: string): Prediction[] {
  return data.predictions.filter((p) => splitRefs(p.basis_refs).includes(capabilityId))
}

export function stateVarSearchText(v: StateVar, targetName: string): string {
  return [v.id, v.var, v.value, v.unit, v.basis, v.evidence, v.note, v.target_id, targetName]
    .join('\n')
    .toLowerCase()
}

export function assumptionSearchText(a: Assumption): string {
  return [a.id, a.statement, a.breaks_if, a.watch_signals, a.note, a.depends_on_refs, a.tier]
    .join('\n')
    .toLowerCase()
}

export function predictionSearchText(p: Prediction): string {
  return [p.id, p.claim, p.trigger, p.mechanism, p.falsifier, p.basis_refs, p.tier_basis, p.outcome]
    .join('\n')
    .toLowerCase()
}

/**
 * 引用 id → 人读标签。假设/预测的 depends_on_refs / basis_refs 可以引用能力、
 * 能力依赖、状态观测、持有关系与假设；界面上不该让人对着裸编号猜。
 */
export function buildRefNames(data: Dataset, fw: Framework): Record<string, string> {
  const out: Record<string, string> = {}
  for (const c of data.capabilities) out[c.id] = c.name_zh || c.name || c.id
  for (const n of data.nodes) out[n.id] = n.name_zh || n.name || n.id
  for (const v of data.stateVars) {
    const varLabel = label(fw, 'state_var', v.var) || v.var
    out[v.id] = `观测 · ${varLabel} ${v.value}${v.unit ? ` ${v.unit}` : ''}`
  }
  for (const e of data.capabilityEdges) out[e.id] = `依赖 · ${e.item}`
  for (const h of data.holders) {
    out[h.id] = `持有 · ${out[h.node_id] ?? h.node_id} → ${out[h.capability_id] ?? h.capability_id}`
  }
  return out
}
