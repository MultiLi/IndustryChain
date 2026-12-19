export interface Node {
  id: string
  name: string
  name_zh: string
  layer: string
  segments: string
  region: string
  listed: string
  ticker: string
  role: string
  last_verified: string
  note: string
}

export interface Edge {
  id: string
  src: string
  dst: string
  type: string
  item: string
  subst_level: number
  alt_suppliers: string
  evidence: string
  strength: string
  strength_basis: string
  status: string
  source_expect: string
  last_verified: string
  verify_by: string
  verifiability: string
  note: string
  bucket: 'core' | 'provisional'
}

export interface ShadowEdge {
  id: string
  src: string
  dst: string
  type: string
  item: string
  evidence: string
  claim_source: string
  claim_date: string
  status: string
  promoted_to: string
  note: string
}

export interface QueueRow {
  tier: string
  ref_id: string
  reason: string
  priority: string
  src: string
  dst: string
  item: string
  subst_level: string
  evidence: string
  verifiability: string
  source_expect: string
  verify_by: string
  evidence_excerpt: string
  reviewer: string
  decision: string
  decided_at: string
}

export interface Meta {
  built_at: string
  db_fingerprint: string
  counts: {
    nodes: number
    edges: number
    /** 公司关系已核验数。能力依赖单独统计，两层节点语义不同不可混算 */
    core: number
    provisional: number
    capability_core: number
    capability_provisional: number
    shadow: number
    pending_verify: number
    pending_verify_capability: number
    single_point_candidates: number
    capabilities: number
    capability_edges: number
    holders: number
    predictions: number
    assumptions: number
    state_vars: number
    reviews: number
    review_debt: number
    evidence_total: number
    evidence_covered: number
    evidence_missing: number
    evidence_by_tier: Record<string, EvidenceCoverageTier>
  }
}

export interface Capability {
  id: string
  name: string
  name_zh: string
  kind: string
  layer: string
  spec: string
  source_expect: string
  last_verified: string
  verify_by: string
  note: string
}

export interface ColSchema {
  name: string
  kind: string
  required: boolean
  enum: string
  ref: string
  multi: boolean
  filled: number
}

export interface TableInfo {
  name: string
  path: string
  key: string
  rows: number
  tier: string
  /** 有 last_verified 列的表才有核验进度；其余为 null（不是 0） */
  verified: number | null
  cols: ColSchema[]
}

export interface Tier {
  id: string
  name: string
  node_semantics: string
  edge_semantics: string
  stability: string
  verify_cost: string
  strategy: string
  queue_weight: number
  rows: number
  verified: number
  checkable: number
  tables: TableInfo[]
}

export interface PipelineStep {
  step: number
  from: string
  to: string
  what: string
}

export interface PriorityTerm {
  term: string
  why: string
}

export interface Priority {
  formula: string
  terms: PriorityTerm[]
  verifiability_weight: Record<string, number>
  role_weight?: Record<string, number>
  subst_weight?: number
  reach_cap: number
}

export interface CapabilityDecl {
  id: string
  kind: string
  title: string
  status: string
  schedule: string
  inputs: string[]
  outputs: string[]
  depends_on: string[]
  idempotent: boolean
}

export interface Framework {
  version: number
  principle: string
  /** 领域包身份：id / version / 指纹由后端 framework.export 写入 */
  domain?: { id: string; name: string; version: number; description: string; fingerprint: string }
  tiers: Tier[]
  pipeline: PipelineStep[]
  rules: string[]
  priority: Priority
  buckets: {
    core_evidence: string[]
    shadow_evidence: string[]
    non_flow_types: string[]
    hard_relations?: string[]
    soft_relations?: string[]
    sole_roles?: string[]
    single_point_threshold?: number
  }
  /** 空列的口径说明：key 是表名或「表.列」，由领域包 framework.json 维护 */
  field_notes: Record<string, string>
  subst_meaning: Record<string, string>
  enum_labels: Record<string, Record<string, string>>
  capabilities: CapabilityDecl[]
  total_rows: number
}

export interface Candidate {
  cand_id: string
  proposed_cap_id: string
  item: string
  kind_hint: string
  layer_hint: string
  max_subst: string
  n_edges: string
  suppliers: string
  consumers: string
  edge_ids: string
  evidence: string
  decision: string
  capability_id: string
  merge_into: string
  spec: string
  note: string
}

export interface CapabilityEdge {
  id: string
  src: string
  dst: string
  relation: string
  item: string
  subst_level: number
  alt_capabilities: string
  evidence: string
  lead_time_months: number
  verifiability: string
  source_expect: string
  last_verified: string
  verify_by: string
  note: string
  bucket: 'core' | 'provisional'
}

export interface Holder {
  id: string
  capability_id: string
  node_id: string
  role: string
  share: string
  share_basis: string
  evidence: string
  verifiability: string
  source_expect: string
  last_verified: string
  verify_by: string
  note: string
}

/** 状态观测：产能、良率、交期、价格、capex 等可计算指标，必须带口径 basis。 */
export interface StateVar {
  id: string
  date: string
  target_type: string
  target_id: string
  var: string
  value: string
  unit: string
  basis: string
  evidence: string
  source_url: string
  note: string
}

/** 可证伪预测：结论必须带证伪条件、时间窗口与依据引用。 */
export interface Prediction {
  id: string
  created: string
  tier_basis: string
  basis_refs: string
  trigger: string
  claim: string
  mechanism: string
  horizon_date: string
  falsifier: string
  confidence: string
  status: string
  resolved_at: string
  outcome: string
  postmortem: string
}

/** 承重假设：写明靠什么撑住、什么情况下会被推翻、盯哪些信号。 */
export interface Assumption {
  id: string
  statement: string
  tier: string
  depends_on_refs: string
  breaks_if: string
  watch_signals: string
  status: string
  last_reviewed: string
  note: string
}

export type ReviewScope = 'evidence' | 'technical' | 'structural'
export type ReviewVerdict = 'uphold' | 'challenge' | 'insufficient'

/** 一条已落地的原始凭证（raw/<id>/）的元信息 + 归一化文本快照。 */
export interface RawCapture {
  id: string
  captured_at: string
  captured_by: string
  source_kind: string
  source: string
  final_url: string
  media_type: string
  charset: string
  size: number
  sha256: string
  original_file: string
  text_extractable: boolean
  /** 有界预览（前 4000 字符）；全文在本地模式经 /api/raw/<id>/text 按需读取 */
  text_preview: string
  text_length: number
  text_truncated: boolean
  integrity: string
  error: string
}

/** raw → 判断的证据链（data/store.sqlite 的 evidence_links 表，append-only）。 */
export interface EvidenceLink {
  verified_at: string
  raw_id: string
  tier: string
  ref_id: string
  reviewer: string
  seat: string
  excerpt: string
}

export interface EvidenceData {
  raws: RawCapture[]
  links: EvidenceLink[]
}

export interface JudgmentSummary {
  concluded: number
  weight_bearing: number
  covered: number
  debt: number
  debt_by_tier: Record<string, { weight_bearing: number; covered: number; debt: number; unconcluded: number }>
  reviewed_any: number
  total_reviews: number
}

/** 原文证据链覆盖：当前记录在 evidence_links 至少绑定一条 raw 证据链。 */
export interface EvidenceCoverageTier {
  total: number
  covered: number
  missing: number
  missing_by_decision: Record<string, number>
}

export interface EvidenceCoverage {
  by_tier: Record<string, EvidenceCoverageTier>
  total: EvidenceCoverageTier
}

export interface Judgment {
  summary: JudgmentSummary
  evidence: EvidenceCoverage
}

/** 盲态复核任务：与 MCP `studio_reviewable` 同源，不含原 verdict/note/摘录/复核理由。 */
export interface ReviewableTask {
  tier: string
  ref_id: string
  item: string
  src: string
  dst: string
  concluded: boolean
  weight_bearing: boolean
  weight_reasons: string[]
  scopes: ReviewScope[]
  missing_scopes: string[]
  required: 'two_scopes_with_structural' | 'single_scope'
}

export interface ReviewableData {
  blind: boolean
  by_seat: Record<string, ReviewableTask[]>
}

/** 协作台账明细：与 MCP `studio_records` 可读的工作表一致，值为数据库行的原样投影。 */
export type LedgerRow = Record<string, string>

export interface LedgerData {
  actor_actions: LedgerRow[]
  amendments: LedgerRow[]
  status_log: LedgerRow[]
  buffers: LedgerRow[]
  fin_quarterly: LedgerRow[]
}

/** 状态观测按 (target, var, basis) 分组的同口径投影；multi_valued=同口径多值冲突。 */
export interface StateGroup {
  target_id: string
  var: string
  basis: string
  count: number
  multi_valued: boolean
  rows: StateVar[]
}

export interface ActorAssignment {
  actor_id: string
  expert_type: string
  domain: string
  specialties: string[]
  active: boolean
  profile_version?: number
}

export interface BoardAssignment extends ActorAssignment {
  profile_version: number
}

export interface BoardQuality {
  pending: number
  concluded: number
  weight_bearing: number
  covered: number
  review_debt: number
  verifications: number
  reviews_submitted: number
  evidence_links: number
  evidence_total: number
  evidence_covered: number
  evidence_missing: number
  actions: number
}

export interface BoardGoal {
  goal_id: string
  goal: string
  seat: string
  expert_type?: string
  specialty?: string
  gap: number | null
  gap_unit: string
  done_when?: string
  not_this?: string
}

export interface BoardSlice {
  domain: string
  expert_type: string
  specialty: string
  actors: string[]
  goal_count: number
  goals: BoardGoal[]
  quality: BoardQuality
}

export interface BoardData {
  domain: { id: string; name: string; description: string }
  expert_types: { id: string; name: string; version: number }[]
  actors: {
    control_file: string
    fingerprint: string
    total_assignments: number
    active_assignments: number
    assignments: BoardAssignment[]
  }
  slices: BoardSlice[]
  evidence: EvidenceCoverage
  unattributed: Record<string, number>
}

/** 状态大盘：web.export 导出的信息流转投影（ic/flowboard.py）。 */
export interface FlowRawStats {
  total: number
  bound: number
  unbound: number
  extractable: number
  broken_meta: number
  by_seat: Record<string, number>
  by_source_kind: Record<string, number>
  by_media: Record<string, number>
}

export interface FlowTierCoverage {
  total: number
  covered: number
  missing: number
  missing_by_decision: Record<string, number>
}

export interface FlowEvidence {
  links: number
  linked_raws: number
  orphan_links: number
  by_tier: Record<string, FlowTierCoverage>
  total: FlowTierCoverage
  coverage_rate: number
  link_seats: Record<string, number>
  link_tiers: Record<string, number>
}

export interface FlowQueue {
  total: number
  decided: number
  pending: number
  by_decision: Record<string, number>
  by_tier: Record<string, { pending: number; decided: number }>
  max_pending_priority: number | null
}

export interface FlowTierRow {
  tier: string
  total: number
  concluded: number
  weight_bearing: number
  review_covered: number
  review_debt: number
  evidence_total: number
  evidence_covered: number
  evidence_missing: number
  evidence_missing_by_decision: Record<string, number>
  reviews: number
}

export interface FlowConclusions {
  total_records: number
  concluded: number
  weight_bearing: number
  covered: number
  debt: number
  reviewed_any: number
  by_decision: Record<string, number>
  queue: FlowQueue
  tiers: FlowTierRow[]
}

export interface FlowDebtTier {
  weight_bearing: number
  covered: number
  debt: number
  unconcluded: number
}

export interface FlowReviews {
  total: number
  by_scope: Record<string, number>
  by_verdict: Record<string, number>
  matrix: Record<string, Record<string, number>>
  by_tier: Record<string, number>
  distinct_reviewers: number
  weight_bearing: number
  covered: number
  debt: number
  reviewed_any: number
  debt_by_tier: Record<string, FlowDebtTier>
}

export interface FlowCandidates {
  total: number
  decided: number
  pending: number
  by_decision: Record<string, number>
  no_reason: number
  split_without_note: number
}

export interface FlowObservations {
  state_vars: number
  state_targets: number
  state_by_var: Record<string, number>
  predictions: { total: number; by_status: Record<string, number> }
  assumptions: { total: number; by_status: Record<string, number> }
  shadow: { total: number; by_status: Record<string, number>; promoted: number }
  status_log: number
  buffers: number
  amendments: number
}

export interface FlowTopActor {
  actor_id: string
  expert_type: string
  specialty: string
  count: number
}

export interface FlowCollaboration {
  actions_total: number
  actions_by_type: Record<string, number>
  actions_by_expert_type: Record<string, number>
  top_actors: FlowTopActor[]
  amendments: number
  active_assignments: number
  active_actors: number
}

export interface FlowPublishStep {
  id: string
  title: string
  kind: string
  state: string
}

export interface FlowPublish {
  chain: FlowPublishStep[]
  total: number
  active: number
  planned: number
}

export type FlowAlertSeverity = 'danger' | 'warn' | 'info'

export interface FlowAlert {
  id: string
  severity: FlowAlertSeverity
  title: string
  detail: string
  nav?: { area: string; sub?: string }
}

export interface FlowTimeline {
  days: string[]
  series: Record<'raw' | 'links' | 'decisions' | 'reviews' | 'actions', number[]>
}

export interface FlowRecentItem {
  at: string
  kind: 'raw' | 'link' | 'decision' | 'review' | 'action' | 'amend' | 'status'
  subject: string
  detail?: string
  action?: string
  outcome?: string
  actor?: string
  seat?: string
}

export interface FlowData {
  raw: FlowRawStats
  evidence: FlowEvidence
  conclusions: FlowConclusions
  reviews: FlowReviews
  candidates: FlowCandidates
  observations: FlowObservations
  collaboration: FlowCollaboration
  publish: FlowPublish
  alerts: FlowAlert[]
  timeline: FlowTimeline
  recent: FlowRecentItem[]
}

/**
 * 人读文档：半导体技术与行业说明。
 * 正文是 Markdown 原文，frontmatter 字段由 docs.export 解析后平铺到这里。
 */
export interface Doc {
  id: string
  file: string
  title: string
  category: string
  summary: string
  updated: string
  source: string
  order: number
  body: string
}

/**
 * 工作台一级区（面向人类阅读的区在前，生产/参考区在后）：
 *   总览（读者入口）→ 关键技术（能力依赖里的技术与科技信息）→ 依赖网络（结构）
 *   → 核验（工作）→ 体系（承载的知识体系与信息网络）→ 工作台（自身能力与排活规则）。
 */
export type Area =
  | 'overview'
  | 'flow'
  | 'tech'
  | 'network'
  | 'verify'
  | 'board'
  | 'system'
  | 'workbench'

export interface Dataset {
  nodes: Node[]
  edges: Edge[]
  shadow: ShadowEdge[]
  queue: QueueRow[]
  capabilities: Capability[]
  capabilityEdges: CapabilityEdge[]
  holders: Holder[]
  stateVars: StateVar[]
  predictions: Prediction[]
  assumptions: Assumption[]
  meta: Meta
  framework: Framework
  candidates: Candidate[]
  docs: Doc[]
  judgment: Judgment
  reviewable: ReviewableData
  ledger: LedgerData
  stateGroups: StateGroup[]
  evidence: EvidenceData
  board: BoardData
  /** 旧发布产物可能缺 flow.json；页面显示可重建提示而不是整页失败 */
  flow: FlowData | null
}

/**
 * 枚举标签与口径一律来自 framework.json（真源 domains/<domain>/framework.json + ic/tables.py）。
 * 曾经在前端硬编码过一份，与后端 enums.json 漂移后页面会一本正经地展示不存在的口径。
 */
export function label(fw: Framework, group: string, value: string): string {
  return fw.enum_labels[group]?.[value] ?? value
}

export function substMeaning(fw: Framework, level: number | string): string {
  return fw.subst_meaning[String(level)] ?? ''
}

/** 层级中文名来自领域包；不要在前端写死“科技观测”等某个产业措辞。 */
export function tierName(fw: Framework, id: string, fallback = ''): string {
  return fw.tiers.find((t) => t.id === id)?.name ?? (fallback || id)
}

export function enumKeys(fw: Framework, group: string): string[] {
  return Object.keys(fw.enum_labels[group] ?? {})
}

/** 层级展示顺序来自真源，前端不再自己排。 */
export function tierOrder(fw: Framework): string[] {
  return fw.tiers.map((t) => t.id)
}

/**
 * 层级展示顺序与标签全部来自 framework.json（真源：domains/<domain>/framework.json + enums.json）。
 * 曾在前端硬编码过一份 LAYER_ORDER / LAYER_LABEL，与后端漂移后页面会展示不存在的口径。
 */
export function layerOrder(fw: Framework): string[] {
  return Object.keys(fw.enum_labels.layer ?? {})
}

/**
 * compat（模型/软件已适配某芯片）不是物料或资金流动，不参与断供传导与割边判定。
 * 混入会让"某国产 GPU 断供 → 模型公司失联"被算出来，而实际只是少一个可选平台。
 * 口径来自领域包 framework.buckets.non_flow_types，与后端 verify_queue/topology/judgment 同源。
 */
export function nonFlowTypes(fw: Framework): string[] {
  return fw.buckets.non_flow_types
}
