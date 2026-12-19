import type { Framework } from './types'

/**
 * 给人看的业务用语。只影响展示，不参与任何判断或校验；服务端仍是字段名、枚举与权限的真源。
 * 面向人的页面先用业务名组织内容，原始表名/列名只在「查看原始字段」里出现。
 */
export interface TableCopy {
  label: string
  task: string
  group: '阅读结构' | '核验与观测' | '过程记录'
}

export const TABLES: Record<string, TableCopy> = {
  capabilities: { label: '能力档案', task: '一项能力的基本信息、规格与说明', group: '阅读结构' },
  capability_edges: { label: '能力依赖', task: '一项能力必须依赖哪项上游能力（含关键技术与周期）', group: '阅读结构' },
  capability_holders: { label: '能力持有', task: '哪家公司以什么角色持有这项能力、份额如何', group: '阅读结构' },
  nodes: { label: '公司 / 机构节点', task: '公司、机构等实体节点与所属环节', group: '阅读结构' },
  edges: { label: '公司关系', task: '公司之间的供给、技术、基建等关系与强度', group: '阅读结构' },
  shadow_edges: { label: '影子边（待印证）', task: '尚未完成核验的线索关系，不参与结论', group: '核验与观测' },
  state_vars: { label: '状态观测', task: '产能、利用率、良率、价格等可更新判断的指标观测', group: '核验与观测' },
  predictions: { label: '可证伪预测', task: '写明到期日、判定口径与证伪条件的预测', group: '核验与观测' },
  assumptions: { label: '承重假设', task: '一旦被推翻会改变结论的关键前提', group: '核验与观测' },
  buffers: { label: '缓冲参数', task: '库存、长协覆盖与双源比例等缓冲能力参数', group: '核验与观测' },
  status_log: { label: '状态变化日志', task: '关系状态（正常/偏紧/受限/中断）的变化与触发证据', group: '过程记录' },
  status_logs: { label: '状态变化日志', task: '关系状态（正常/偏紧/受限/中断）的变化与触发证据', group: '过程记录' },
  fin_quarterly: { label: '季度财务', task: '公司季度收入、毛利、资本开支与订单等观测', group: '过程记录' },
  actor_actions: { label: '写入动作', task: '谁在什么时候做了哪类写入', group: '过程记录' },
  amendments: { label: '修订记录', task: '改了什么、为什么改、改前改后是什么', group: '过程记录' },
  reviews: { label: '复核意见', task: '独立复核人给出的意见与范围', group: '过程记录' },
  evidence_links: { label: '原文证据链', task: '结论与不可变原文原件之间的绑定', group: '过程记录' },
}

export function tableCopy(table: string): TableCopy {
  return TABLES[table] ?? { label: table, task: '业务记录', group: '过程记录' }
}

/** 列的业务名。未登记的列回退机器列名，不在前端猜含义。 */
export const COLUMNS: Record<string, string> = {
  id: '编号',
  name: '英文名',
  name_zh: '中文名',
  item: '技术 / 物料条目',
  kind: '类别',
  layer: '所属环节',
  spec: '规格与说明',
  source_expect: '来源预期',
  last_verified: '最近核验',
  verify_by: '核验人',
  note: '备注',
  src: '供给方 / 上游',
  dst: '使用方 / 下游',
  relation: '关系',
  subst_level: '不可替代性（1–5）',
  alt_capabilities: '替代能力',
  alt_suppliers: '替代供应商',
  evidence: '证据等级',
  lead_time_months: '交付 / 扩产周期（月）',
  verifiability: '可核验性',
  capability_id: '能力',
  node_id: '公司 / 机构',
  role: '角色',
  share: '份额',
  share_basis: '份额口径',
  segments: '业务板块',
  region: '地区',
  listed: '是否上市',
  ticker: '股票代码',
  type: '关系类型',
  strength: '强度',
  strength_basis: '强度依据',
  status: '状态',
  claim_source: '线索来源',
  claim_date: '线索日期',
  promoted_to: '已升级为',
  date: '日期',
  value: '数值',
  unit: '单位',
  basis: '口径',
  target_type: '目标类型',
  target_id: '目标',
  var: '指标',
  source_url: '来源链接',
  created: '创建日期',
  tier_basis: '主要依据层',
  basis_refs: '依据引用',
  claim: '预测内容',
  mechanism: '传导机制',
  horizon_date: '到期日',
  falsifier: '证伪条件',
  confidence: '置信度',
  resolved_at: '判定日期',
  outcome: '实际结果',
  postmortem: '复盘',
  statement: '假设内容',
  tier: '知识层',
  depends_on_refs: '依赖引用',
  breaks_if: '何时被推翻',
  watch_signals: '值得盯住的信号',
  last_reviewed: '最近复核',
  trigger: '触发原因',
  clock: '时间',
  edge_id: '公司关系',
  inventory_months: '库存可支撑（月）',
  contract_cover_months: '长协覆盖（月）',
  dual_source_ratio: '双源比例',
  period: '季度',
  revenue_usd_m: '收入（百万美元）',
  rev_yoy: '收入同比',
  gross_margin: '毛利率',
  op_margin: '营业利润率',
  rd_ratio: '研发费用率',
  capex_usd_m: '资本开支（百万美元）',
  backlog_usd_m: '在手订单（百万美元）',
  dio_days: '库存周转天数',
  cr5: '前五大客户占比',
  ocf_to_ni: '经营现金流 / 净利润',
  source: '来源',
  source_date: '来源日期',
  recorded_at: '时间',
  action: '动作',
  actor_id: '成员',
  expert_type: '专家类型',
  domain: '领域',
  specialty: '专长',
  profile_version: '画像版本',
  expert_registry_version: '注册表版本',
  ref_id: '对象',
  amended_at: '修订日期',
  amended_by: '修订人',
  amended_by_id: '修订人',
  table: '对象表',
  row_id: '记录',
  column: '字段',
  old_value: '修订前',
  new_value: '修订后',
  reason: '理由',
  raw_id: '原文原件',
  reviewer: '复核人',
  scope: '复核范围',
  verdict: '结论',
  reviewed_at: '复核日期',
  verified_at: '核验日期',
  seat: '席位',
  excerpt: '原文摘录',
}

export function columnLabel(name: string): string {
  return COLUMNS[name] ?? name
}

export const ACTION_LABELS: Record<string, string> = {
  capture: '捕获原文',
  verify: '核验结论',
  review: '独立复核',
  set: '补空列',
  append: '追加记录',
  add: '新增结构',
  amend: '修订已有值',
  decide: '候选判决',
  decide_candidate: '候选判决',
  publish: '重建发布',
}

export function actionLabel(action: string): string {
  return ACTION_LABELS[action] ?? action
}

/** 云日期按本地时区显示成「12月19日 12:45」；无时区的日期原样保留。 */
export function friendlyTime(raw: string): string {
  const s = String(raw ?? '').trim()
  if (!s) return '未记录时间'
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) {
    const [, m, d] = s.split('-')
    return `${Number(m)}月${Number(d)}日`
  }
  const d = new Date(s)
  if (Number.isNaN(d.getTime())) return s
  const mm = d.getMonth() + 1
  const dd = d.getDate()
  const hh = String(d.getHours()).padStart(2, '0')
  const mi = String(d.getMinutes()).padStart(2, '0')
  return `${mm}月${dd}日 ${hh}:${mi}`
}

export function dateKey(raw: string): string {
  const s = String(raw ?? '')
  if (/^\d{4}-\d{2}-\d{2}/.test(s)) return s.slice(0, 10)
  const d = new Date(s)
  if (Number.isNaN(d.getTime())) return '未知日期'
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/** 把枚举机器值换成领域包里的中文标签；模板覆盖缺失时回退机器值。 */
export function enumText(fw: Framework, group: string, value: string): string {
  return fw.enum_labels?.[group]?.[value] ?? value
}

/** 记录展示名的候选字段顺序：中文名优先，其次业务条目/说明，不要让主键成为唯一识别信息。 */
export function recordTitle(row: Record<string, unknown>, idKey = 'id'): string {
  const pick = (k: string): string => String(row[k] ?? '').trim()
  const id = pick(idKey) || pick('id')
  const names = [pick('name_zh'), pick('item'), pick('claim'), pick('statement'), pick('trigger'), pick('note')]
    .filter(Boolean)
  const name = names[0] ?? ''
  if (id && name && name !== id) return `${name}（${id}）`
  return name || id || '未命名记录'
}

/** 折叠前的短文本，保留语义而不是截成半个字段名。 */
export function shortText(raw: unknown, max = 56): string {
  const s = String(raw ?? '').replace(/\s+/g, ' ').trim()
  if (s.length <= max) return s
  return `${s.slice(0, max - 1)}…`
}

export function groupByDate<T>(rows: T[], keyOf: (row: T) => string): { day: string; rows: T[] }[] {
  const m = new Map<string, T[]>()
  for (const r of rows) {
    const k = dateKey(keyOf(r))
    const arr = m.get(k) ?? []
    arr.push(r)
    m.set(k, arr)
  }
  return [...m.entries()]
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([day, list]) => ({ day, rows: list }))
}
