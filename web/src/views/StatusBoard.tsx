import { useMemo, useState } from 'react'
import { label, tierName } from '../types'
import type { Area, Dataset, FlowAlert, FlowData, FlowRecentItem, Framework } from '../types'

type Go = (area: Exclude<Area, 'flow'>, sub?: string) => void

const DECISION_LABEL: Record<string, string> = {
  promote: '证实 promote',
  hold: '暂缓 hold',
  reject: '反驳 reject',
}

const ACTION_LABEL: Record<string, string> = {
  capture: '捕获原件',
  verify: '核验结论',
  review: '提交复核',
  set: '补写字段',
  append: '追加行',
  amend: '修订字段',
  add: '新增行',
  decide: '候选判决',
  publish: '发布产物',
}

const SERIES = [
  { key: 'raw', label: '原件捕获', color: '#58a6ff' },
  { key: 'links', label: '证据链绑定', color: '#39c5cf' },
  { key: 'decisions', label: '核验结论', color: '#3fb950' },
  { key: 'reviews', label: '复核提交', color: '#d2a8ff' },
  { key: 'actions', label: '写入动作', color: '#f0883e' },
] as const

type SeriesKey = (typeof SERIES)[number]['key']

const KIND_LABEL: Record<FlowRecentItem['kind'], string> = {
  raw: '原件',
  link: '证据链',
  decision: '核验',
  review: '复核',
  action: '动作',
  amend: '修订',
  status: '状态',
}

function pct(n: number, d: number): number {
  return d > 0 ? Math.round((n / d) * 100) : 0
}

function fmtStamp(value: string): string {
  const s = String(value || '')
  if (s.length >= 16 && s[10] === 'T') return `${s.slice(5, 10)} ${s.slice(11, 16)}`
  return s.length >= 10 ? s.slice(5, 10) : s
}

function ShortDecision({ value }: { value: string }) {
  return <span className={`dec dec-${value}`}>{DECISION_LABEL[value] ?? value}</span>
}

function ShortVerdict({ value, fw }: { value: string; fw: Framework }) {
  const text = label(fw, 'review_verdict', value) || value
  return <span className={`dec dec-${value}`}>{text}</span>
}

function StackRow({
  title,
  items,
}: {
  title: string
  items: { key: string; label: string; count: number; color: string }[]
}) {
  const total = items.reduce((n, it) => n + it.count, 0)
  return (
    <div className="flow-comp-block">
      <div className="flow-comp-head">
        <span>{title}</span>
        <span className="dim">{total} 条</span>
      </div>
      <div className="flow-stack" role="img" aria-label={`${title}构成`}>
        {total === 0 ? (
          <span className="flow-stack-empty">暂无数据</span>
        ) : (
          items.filter((it) => it.count > 0).map((it) => (
            <span
              key={it.key}
              title={`${it.label} ${it.count}（${pct(it.count, total)}%）`}
              style={{ width: `${(it.count / total) * 100}%`, background: it.color }}
            />
          ))
        )}
      </div>
      <div className="flow-comp-legend">
        {items.map((it) => (
          <span key={it.key} className="flow-comp-item">
            <i style={{ background: it.color }} />
            <span>{it.label}</span>
            <b>{it.count}</b>
            <em>{total > 0 ? `${pct(it.count, total)}%` : '—'}</em>
          </span>
        ))}
      </div>
    </div>
  )
}

function AlertCard({ alert, onNavigate }: { alert: FlowAlert; onNavigate: Go }) {
  const body = (
    <>
      <span className="flow-alert-dot" />
      <span className="flow-alert-body">
        <strong>{alert.title}</strong>
        <span>{alert.detail}</span>
      </span>
      {alert.nav && <span className="flow-alert-go">→</span>}
    </>
  )
  if (!alert.nav) return <div className={`flow-alert ${alert.severity}`}>{body}</div>
  return (
    <button
      className={`flow-alert ${alert.severity}`}
      onClick={() => onNavigate(alert.nav!.area as Exclude<Area, 'flow'>, alert.nav!.sub)}
    >
      {body}
    </button>
  )
}

function describeRecent(
  it: FlowRecentItem,
  fw: Framework,
): { title: string; subject: string; note: string } {
  switch (it.kind) {
    case 'raw':
      return {
        title: '捕获原始凭证',
        subject: it.subject,
        note: [it.detail, it.actor ? `席位 ${it.actor}` : ''].filter(Boolean).join(' · '),
      }
    case 'link':
      return {
        title: '绑定原文证据链',
        subject: it.subject,
        note: [`← ${it.detail}`, it.actor ? `复核 ${it.actor}` : ''].filter(Boolean).join(' · '),
      }
    case 'decision':
      return {
        title: '核验结论',
        subject: it.subject,
        note: it.actor ? `核验 ${it.actor}` : '',
      }
    case 'review':
      return {
        title: '提交复核',
        subject: it.subject,
        note: [
          it.detail ? label(fw, 'review_scope', it.detail).split('（')[0] : '',
          it.actor ? `复核人 ${it.actor}` : '',
        ].filter(Boolean).join(' · '),
      }
    case 'action':
      return {
        title: ACTION_LABEL[it.action ?? ''] ?? it.action ?? '写入动作',
        subject: it.subject,
        note: [it.seat ? `${it.seat}` : '', it.detail || '', it.actor ? `actor ${it.actor}` : '']
          .filter(Boolean).join(' · '),
      }
    case 'amend':
      return {
        title: '修订字段',
        subject: it.subject,
        note: [it.detail, it.actor ? `修订人 ${it.actor}` : ''].filter(Boolean).join(' · '),
      }
    case 'status':
      return {
        title: '状态观测',
        subject: it.subject,
        note: [it.outcome ? label(fw, 'status', it.outcome) : '', it.detail || '']
          .filter(Boolean).join(' · '),
      }
    default:
      return { title: it.kind, subject: it.subject, note: '' }
  }
}

function EmptyFlow() {
  return (
    <>
      <div className="note-box warn">
        <strong>当前发布产物里没有 flow.json</strong>
        <span>
          状态大盘由发布链的 <code>web.export</code>（<code>ic/flowboard.py</code>）导出。
          请在当前环境重建发布产物后刷新本页（<code>make release</code> 或核验写回触发的自动发布）。
        </span>
      </div>
    </>
  )
}

function OverviewPipe({ data, flow, onNavigate }: { data: Dataset; flow: FlowData; onNavigate: Go }) {
  const { raw, evidence, conclusions, reviews, publish } = flow
  const queue = conclusions.queue
  const built = fmtStamp(data.meta.built_at)
  const pubActive = publish.active
  const pubTotal = publish.total

  return (
    <section className="flow-pipe" aria-label="信息流转主链路">
      <button className="flow-stage" onClick={() => onNavigate('verify', 'evidence')}>
        <span className="flow-stage-top">
          <span className="flow-stage-step">01</span>
          <span className="flow-stage-name">原始凭证</span>
          <span className="flow-stage-go">↗</span>
        </span>
        <span className="flow-stage-value">
          {raw.total}
          <small>份</small>
        </span>
        <span className="flow-stage-sub">
          已被判断引用 <b>{raw.bound}</b>
          <em>{pct(raw.bound, raw.total)}%</em>
        </span>
        <span className="flow-meter">
          <i style={{ width: `${pct(raw.bound, raw.total)}%` }} />
        </span>
        <span className="flow-stage-foot">
          未引用 {raw.unbound} · 可机读类型 {raw.extractable}
        </span>
      </button>

      <button className="flow-stage" onClick={() => onNavigate('overview')}>
        <span className="flow-stage-top">
          <span className="flow-stage-step">02</span>
          <span className="flow-stage-name">原文证据链</span>
          <span className="flow-stage-go">↗</span>
        </span>
        <span className="flow-stage-value">
          {evidence.links}
          <small>条</small>
        </span>
        <span className="flow-stage-sub">
          覆盖当前记录 <b>{evidence.total.covered}/{evidence.total.total}</b>
          <em>{evidence.coverage_rate}%</em>
        </span>
        <span className="flow-meter">
          <i
            className={evidence.coverage_rate < 60 ? 'warn' : ''}
            style={{ width: `${evidence.coverage_rate}%` }}
          />
        </span>
        <span className="flow-stage-foot">
          涉及原件 {evidence.linked_raws} · 缺链 {evidence.total.missing}
        </span>
      </button>

      <button className="flow-stage" onClick={() => onNavigate('verify', 'queue')}>
        <span className="flow-stage-top">
          <span className="flow-stage-step">03</span>
          <span className="flow-stage-name">核验结论</span>
          <span className="flow-stage-go">↗</span>
        </span>
        <span className="flow-stage-value">
          {conclusions.concluded}
          <small>条</small>
        </span>
        <span className="flow-stage-sub">
          当前 <b>{conclusions.total_records}</b> 条
          <em>{pct(conclusions.concluded, conclusions.total_records)}%</em>
        </span>
        <span className="flow-meter">
          <i style={{ width: `${pct(conclusions.concluded, conclusions.total_records)}%` }} />
        </span>
        <span className="flow-stage-foot">
          待核 {queue.pending} · promote {conclusions.by_decision.promote ?? 0} · hold{' '}
          {conclusions.by_decision.hold ?? 0} · reject {conclusions.by_decision.reject ?? 0}
        </span>
      </button>

      <button className="flow-stage" onClick={() => onNavigate('verify', 'review')}>
        <span className="flow-stage-top">
          <span className="flow-stage-step">04</span>
          <span className="flow-stage-name">复核</span>
          <span className="flow-stage-go">↗</span>
        </span>
        <span className="flow-stage-value">
          {reviews.total}
          <small>条</small>
        </span>
        <span className="flow-stage-sub">
          承重覆盖 <b>{reviews.covered}/{reviews.weight_bearing}</b>
          <em>{pct(reviews.covered, reviews.weight_bearing)}%</em>
        </span>
        <span className="flow-meter">
          <i
            className={reviews.debt > 0 ? 'warn' : ''}
            style={{ width: `${pct(reviews.covered, reviews.weight_bearing)}%` }}
          />
        </span>
        <span className="flow-stage-foot">
          challenge {reviews.by_verdict.challenge ?? 0} · 不足 {reviews.by_verdict.insufficient ?? 0} ·
          欠账 {reviews.debt}
        </span>
      </button>

      <button className="flow-stage" onClick={() => onNavigate('workbench', 'capabilities')}>
        <span className="flow-stage-top">
          <span className="flow-stage-step">05</span>
          <span className="flow-stage-name">发布链</span>
          <span className="flow-stage-go">↗</span>
        </span>
        <span className="flow-stage-value">
          {pubActive}/{pubTotal}
          <small>生效</small>
        </span>
        <span className="flow-stage-sub">
          发布链能力
          <em>{pct(pubActive, pubTotal)}%</em>
        </span>
        <span className="flow-meter">
          <i style={{ width: `${pct(pubActive, pubTotal)}%` }} />
        </span>
        <span className="flow-stage-foot">
          产物构建 {built} · 指纹 {data.meta.db_fingerprint}
        </span>
      </button>
    </section>
  )
}

function TierMatrix({ data, flow, onNavigate }: { data: Dataset; flow: FlowData; onNavigate: Go }) {
  const fw = data.framework
  const { conclusions, reviews } = flow
  const layerClass = (tier: string) =>
    tier === 'capability' ? 'layer-capability' : tier === 'holder' ? 'layer-holder' : 'layer-company'
  const totalCov = pct(flow.evidence.total.covered, flow.evidence.total.total)

  return (
    <section className="card flow-card">
      <div className="flow-card-head">
        <div>
          <h2>分层质量矩阵</h2>
          <p>结论、原文证据链、复核是三个不同口径，按知识层分开看，不混成一个百分比</p>
        </div>
        <button className="linklike" onClick={() => onNavigate('overview')}>
          看总览覆盖 →
        </button>
      </div>
      <div className="flow-table-wrap">
        <table className="flow-table">
          <thead>
            <tr>
              <th>知识层</th>
              <th>记录</th>
              <th>已结论</th>
              <th>原文证据链</th>
              <th>复核覆盖（承重）</th>
              <th>复核欠账</th>
            </tr>
          </thead>
          <tbody>
            {conclusions.tiers.map((t) => {
              const cov = pct(t.evidence_covered, t.evidence_total)
              const rcov = pct(t.review_covered, t.weight_bearing)
              const md = t.evidence_missing_by_decision
              return (
                <tr key={t.tier}>
                  <td>
                    <span className={`layer ${layerClass(t.tier)}`}>
                      {tierName(fw, t.tier, t.tier)}
                    </span>
                  </td>
                  <td className="num">{t.total}</td>
                  <td>
                    <b>{t.concluded}</b>
                    <span className="dim"> / {t.total}</span>
                  </td>
                  <td>
                    <div className="flow-cell-bar">
                      <span className="flow-mini-track">
                        <i
                          style={{
                            width: `${cov}%`,
                            background:
                              cov >= 80 ? 'var(--up)' : cov >= 50 ? 'var(--accent)' : 'var(--down)',
                          }}
                        />
                      </span>
                      <b>{cov}%</b>
                      <span className="dim">
                        {t.evidence_covered}/{t.evidence_total}
                      </span>
                    </div>
                    <div className="flow-cell-sub">
                      {t.evidence_missing > 0
                        ? `缺 ${t.evidence_missing} · hold ${md.hold ?? 0} · reject ${md.reject ?? 0}` +
                          ((md.promote ?? 0) > 0 ? ` · promote无链 ${md.promote}` : '')
                        : '无缺口'}
                    </div>
                  </td>
                  <td>
                    <div className="flow-cell-bar">
                      <span className="flow-mini-track">
                        <i
                          style={{
                            width: `${rcov}%`,
                            background: rcov >= 95 ? 'var(--up)' : 'var(--accent)',
                          }}
                        />
                      </span>
                      <b>{t.review_covered}</b>
                      <span className="dim"> / {t.weight_bearing}</span>
                    </div>
                    <div className="flow-cell-sub">承重目标 · 复核 {t.reviews} 条</div>
                  </td>
                  <td>
                    {t.review_debt > 0 ? (
                      <span className="tag-danger">{t.review_debt}</span>
                    ) : (
                      <span className="tag-ok">0</span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
          <tfoot>
            <tr>
              <td className="dim">合计</td>
              <td className="num">{conclusions.total_records}</td>
              <td>
                <b>{conclusions.concluded}</b>
                <span className="dim"> / {conclusions.total_records}</span>
              </td>
              <td>
                <div className="flow-cell-bar">
                  <span className="flow-mini-track">
                    <i style={{ width: `${totalCov}%`, background: 'var(--accent)' }} />
                  </span>
                  <b>{totalCov}%</b>
                  <span className="dim">
                    {flow.evidence.total.covered}/{flow.evidence.total.total}
                  </span>
                </div>
              </td>
              <td>
                <div className="flow-cell-bar">
                  <span className="flow-mini-track">
                    <i
                      style={{
                        width: `${pct(reviews.covered, reviews.weight_bearing)}%`,
                        background: 'var(--accent)',
                      }}
                    />
                  </span>
                  <b>{reviews.covered}</b>
                  <span className="dim"> / {reviews.weight_bearing}</span>
                </div>
              </td>
              <td>
                {reviews.debt > 0 ? (
                  <span className="tag-danger">{reviews.debt}</span>
                ) : (
                  <span className="tag-ok">0</span>
                )}
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
      <p className="hint">
        「已结论」= 队列 decision 或结构表 last_verified（统一判断投影）；「原文证据链」= 当前记录在{' '}
        <code>evidence_links</code> 至少绑定一条 raw；「复核覆盖」= 承重目标满足 scope 覆盖要求（≥2
        个不同 scope 且含 structural）。三者互不替代。
      </p>
    </section>
  )
}

function TimelineCard({ flow }: { flow: FlowData }) {
  const { days, series } = flow.timeline
  const [hidden, setHidden] = useState<Record<string, boolean>>({})
  const [hover, setHover] = useState<number | null>(null)
  const visible = SERIES.filter((s) => !hidden[s.key])
  const hasData = days.length > 0
  const max = Math.max(
    1,
    ...visible.flatMap((s) => (series[s.key] ?? []) as number[]),
  )
  const totals = useMemo(() => {
    const out: Record<string, number> = {}
    for (const s of SERIES) {
      out[s.key] = (series[s.key] ?? []).reduce((n, v) => n + v, 0)
    }
    return out
  }, [series])
  const toggle = (key: SeriesKey) => {
    setHidden((prev) => ({ ...prev, [key]: !prev[key] }))
  }
  const readout = !hasData
    ? '当前数据里还没有带日期的流转事件'
    : hover !== null
      ? `${days[hover].slice(5)}：` +
        visible.map((s) => `${s.label} ${(series[s.key] ?? [])[hover] ?? 0}`).join(' · ')
      : `近 ${days.length} 天合计：` +
        visible.map((s) => `${s.label} ${totals[s.key]}`).join(' · ')

  return (
    <section className="card flow-card">
      <div className="flow-card-head">
        <div>
          <h2>流转趋势 · 近 {days.length || 14} 天</h2>
          <p>{readout}</p>
        </div>
        <div className="flow-legend">
          {SERIES.map((s) => (
            <button
              key={s.key}
              className={hidden[s.key] ? 'flow-legend-btn off' : 'flow-legend-btn'}
              onClick={() => toggle(s.key)}
              title="点击隐藏/显示该序列"
            >
              <i style={{ background: s.color }} />
              <span>{s.label}</span>
              <em>{totals[s.key]}</em>
            </button>
          ))}
        </div>
      </div>
      {!hasData ? (
        <p className="hint">暂无趋势数据：捕获、绑定证据链、核验结论、复核或写入动作后会自动出现。</p>
      ) : (
        <div className="flow-chart">
          <div className="flow-yaxis">
            <span>{max}</span>
            <span>{Math.round(max / 2)}</span>
            <span>0</span>
          </div>
          <div className="flow-plot">
            <div className="flow-gridlines" aria-hidden="true">
              <i />
              <i />
              <i />
            </div>
            <div className="flow-days" onMouseLeave={() => setHover(null)}>
              {days.map((d, i) => (
                <div
                  key={d}
                  className={hover === i ? 'flow-day on' : 'flow-day'}
                  onMouseEnter={() => setHover(i)}
                >
                  <div className="flow-bars">
                    {visible.map((s) => {
                      const v = (series[s.key] ?? [])[i] ?? 0
                      const h = (v / max) * 100
                      return (
                        <span
                          key={s.key}
                          className="flow-bar"
                          style={{
                            height: `${v > 0 ? Math.max(3, h) : 0}%`,
                            background: s.color,
                          }}
                          title={`${d} · ${s.label} ${v}`}
                        />
                      )
                    })}
                  </div>
                  <span className="flow-day-label">{d.slice(5)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </section>
  )
}

function CompositionCard({ data, flow }: { data: Dataset; flow: FlowData }) {
  const fw = data.framework
  const { conclusions, reviews, candidates } = flow
  const verdictColors: Record<string, string> = {
    uphold: '#3fb950',
    challenge: '#f85149',
    insufficient: '#f0883e',
  }
  const scopeColors: Record<string, string> = {
    evidence: '#58a6ff',
    technical: '#d2a8ff',
    structural: '#f0883e',
  }
  const candidateColors: Record<string, string> = {
    accept: '#3fb950',
    merge: '#58a6ff',
    split: '#d2a8ff',
    reject: '#f85149',
  }
  return (
    <section className="card flow-card">
      <div className="flow-card-head">
        <div>
          <h2>决策与复核构成</h2>
          <p>结论、复核、候选判决的分布；数字均来自当前表记录</p>
        </div>
      </div>
      <StackRow
        title="核验结论"
        items={['promote', 'hold', 'reject'].map((k) => ({
          key: k,
          label: DECISION_LABEL[k] ?? k,
          count: conclusions.by_decision[k] ?? 0,
          color: k === 'promote' ? '#3fb950' : k === 'hold' ? '#58a6ff' : '#f85149',
        }))}
      />
      <StackRow
        title="复核结论（verdict）"
        items={['uphold', 'challenge', 'insufficient'].map((k) => ({
          key: k,
          label: label(fw, 'review_verdict', k) || k,
          count: reviews.by_verdict[k] ?? 0,
          color: verdictColors[k] ?? '#8b949e',
        }))}
      />
      <StackRow
        title="复核范围（scope）"
        items={['evidence', 'technical', 'structural'].map((k) => ({
          key: k,
          label: label(fw, 'review_scope', k).split('（')[0] || k,
          count: reviews.by_scope[k] ?? 0,
          color: scopeColors[k] ?? '#8b949e',
        }))}
      />
      <StackRow
        title="候选能力判决"
        items={['accept', 'merge', 'split', 'reject'].map((k) => ({
          key: k,
          label: label(fw, 'candidate_decision', k) || k,
          count: candidates.by_decision[k] ?? 0,
          color: candidateColors[k] ?? '#8b949e',
        }))}
      />
      <div className="flow-comp-foot">
        <span>
          核验队列已判 <b>{conclusions.queue.decided}</b> / {conclusions.queue.total} · 待核{' '}
          <b>{conclusions.queue.pending}</b>
        </span>
        <span>
          复核人 <b>{reviews.distinct_reviewers}</b> 位 · 复核覆盖承重 <b>{reviews.covered}</b>/
          {reviews.weight_bearing}
        </span>
      </div>
    </section>
  )
}

function CollaborationCard({ data, flow }: { data: Dataset; flow: FlowData }) {
  const fw = data.framework
  const c = flow.collaboration
  const entries = Object.entries(c.actions_by_type)
  const max = Math.max(1, ...entries.map(([, n]) => n))
  const expertName = (id: string) =>
    data.board.expert_types.find((et) => et.id === id)?.name ?? id
  const specLabel = (spec: string) => (spec ? label(fw, 'layer', spec) || spec : '全领域')
  return (
    <section className="card flow-card">
      <div className="flow-card-head">
        <div>
          <h2>协作与写入动作</h2>
          <p>
            <code>actor_actions</code> 运行期写回记录；与当前覆盖率是不同口径
          </p>
        </div>
      </div>
      <div className="flow-collab-top">
        <div className="flow-collab-big">
          <span className="flow-big">{c.actions_total}</span>
          <span className="flow-big-label">写入动作</span>
        </div>
        <div className="flow-collab-side">
          <span>
            <b>{c.active_actors}</b> 在岗 actor
          </span>
          <span>
            <b>{c.active_assignments}</b> active 指派
          </span>
          <span>
            <b>{c.amendments}</b> 修订记录
          </span>
        </div>
      </div>
      {entries.length === 0 ? (
        <p className="hint">尚无运行期写回动作；actor 通过 Studio 前端或 MCP 写入后会记录在这里。</p>
      ) : (
        <div className="flow-action-list">
          {entries.map(([action, n]) => (
            <div key={action} className="flow-action-row">
              <span className="flow-action-name">
                {ACTION_LABEL[action] ?? action}
                <em>{action}</em>
              </span>
              <span className="flow-mini-track">
                <i style={{ width: `${(n / max) * 100}%` }} />
              </span>
              <b>{n}</b>
            </div>
          ))}
        </div>
      )}
      {c.top_actors.length > 0 && (
        <>
          <h3>主要写入 actor</h3>
          <div className="flow-actor-list">
            {c.top_actors.map((a) => (
              <div key={`${a.actor_id}:${a.expert_type}:${a.specialty}`} className="flow-actor-row">
                <code>{a.actor_id}</code>
                <span className="dim">
                  {expertName(a.expert_type)} · {specLabel(a.specialty)}
                </span>
                <b>{a.count}</b>
              </div>
            ))}
          </div>
        </>
      )}
    </section>
  )
}

function PublishCard({ data, flow }: { data: Dataset; flow: FlowData }) {
  const { publish } = flow
  return (
    <section className="card flow-card">
      <div className="flow-card-head">
        <div>
          <h2>发布链</h2>
          <p>
            <code>PUBLISH_CHAIN</code> 声明：写回后自动重建派生区，不写判断资产
          </p>
        </div>
        <span className={publish.active === publish.total ? 'tag-ok' : 'tag-danger'}>
          {publish.active}/{publish.total} 生效
        </span>
      </div>
      <div className="flow-pub-list">
        {publish.chain.map((step) => {
          const cls = step.state === 'active' ? 'ok' : 'idle'
          return (
            <div key={step.id} className="flow-pub-row">
              <span className={`flow-dot ${cls}`} />
              <div className="flow-pub-main">
                <code>{step.id}</code>
                <span>{step.title}</span>
              </div>
              <div className="flow-pub-meta">
                <span>{step.kind}</span>
              </div>
            </div>
          )
        })}
      </div>
      <p className="hint">
        产物构建 {fmtStamp(data.meta.built_at)} · 数据指纹 <code>{data.meta.db_fingerprint}</code>
      </p>
    </section>
  )
}

function RecentCard({ data, flow }: { data: Dataset; flow: FlowData }) {
  const fw = data.framework
  const [filter, setFilter] = useState('all')
  const { recent } = flow
  const kinds = useMemo(() => {
    const counts = new Map<string, number>()
    for (const it of recent) counts.set(it.kind, (counts.get(it.kind) ?? 0) + 1)
    return [...counts.entries()]
  }, [recent])
  const visible = recent.filter((it) => filter === 'all' || it.kind === filter)

  return (
    <section className="card flow-card flow-recent-card">
      <div className="flow-card-head">
        <div>
          <h2>最近流转</h2>
          <p>原件、证据链、结论、复核、写入动作与修订的最近事件（当前 {recent.length} 条）</p>
        </div>
        <div className="flow-filters">
          <button
            className={filter === 'all' ? 'flow-filter on' : 'flow-filter'}
            onClick={() => setFilter('all')}
          >
            全部<em>{recent.length}</em>
          </button>
          {kinds.map(([k, n]) => (
            <button
              key={k}
              className={filter === k ? 'flow-filter on' : 'flow-filter'}
              onClick={() => setFilter(k)}
            >
              {KIND_LABEL[k as FlowRecentItem['kind']] ?? k}
              <em>{n}</em>
            </button>
          ))}
        </div>
      </div>
      {visible.length === 0 ? (
        <p className="hint">
          {recent.length === 0
            ? '还没有可展示的流转事件；捕获原件、绑定证据链或提交核验后会出现在这里。'
            : '当前筛选下没有事件。'}
        </p>
      ) : (
        <div className="flow-feed">
          {visible.map((it, i) => {
            const d = describeRecent(it, fw)
            return (
              <div key={`${it.at}:${it.kind}:${it.subject}:${i}`} className="flow-feed-row">
                <span className="flow-feed-time">{fmtStamp(it.at)}</span>
                <span className={`flow-kind kind-${it.kind}`}>{KIND_LABEL[it.kind] ?? it.kind}</span>
                <span className="flow-feed-main">
                  <span className="flow-feed-title">
                    {d.title}
                    {d.subject && <code>{d.subject}</code>}
                    {it.kind === 'decision' && it.outcome && <ShortDecision value={it.outcome} />}
                    {it.kind === 'review' && it.outcome && (
                      <ShortVerdict value={it.outcome} fw={fw} />
                    )}
                  </span>
                  {d.note && <span className="flow-feed-note">{d.note}</span>}
                </span>
              </div>
            )
          })}
        </div>
      )}
    </section>
  )
}

function AssetStrip({ data, flow }: { data: Dataset; flow: FlowData }) {
  const fw = data.framework
  const o = flow.observations
  const items: { label: string; value: number; sub: string }[] = [
    {
      label: tierName(fw, 'state', '状态观测'),
      value: o.state_vars,
      sub: `覆盖 ${o.state_targets} 个目标`,
    },
    {
      label: '可证伪预测',
      value: o.predictions.total,
      sub: Object.entries(o.predictions.by_status)
        .filter(([, n]) => n > 0)
        .map(([k, n]) => `${label(fw, 'prediction_status', k)} ${n}`)
        .join(' · ') || '暂无',
    },
    {
      label: '承重假设',
      value: o.assumptions.total,
      sub: Object.entries(o.assumptions.by_status)
        .filter(([, n]) => n > 0)
        .map(([k, n]) => `${label(fw, 'assumption_status', k)} ${n}`)
        .join(' · ') || '暂无',
    },
    {
      label: '影子边',
      value: o.shadow.total,
      sub: `watch ${o.shadow.by_status.watch ?? 0} · refuted ${o.shadow.by_status.refuted ?? 0}`,
    },
    { label: '修订记录', value: o.amendments, sub: 'amendments' },
    { label: '状态日志', value: o.status_log, sub: 'status_log' },
    { label: '缓冲参数', value: o.buffers, sub: 'buffers' },
  ]
  return (
    <section className="flow-assets" aria-label="其他判断资产">
      {items.map((it) => (
        <div key={it.label} className="flow-asset">
          <span className="flow-asset-label">{it.label}</span>
          <span className="flow-asset-value">{it.value}</span>
          <span className="flow-asset-sub">{it.sub}</span>
        </div>
      ))}
    </section>
  )
}

export default function StatusBoard({ data, onNavigate }: { data: Dataset; onNavigate: Go }) {
  const flow = data.flow
  if (!flow) return <EmptyFlow />
  return (
    <div className="flow-page">
      <OverviewPipe data={data} flow={flow} onNavigate={onNavigate} />

      {flow.alerts.length > 0 ? (
        <section className="flow-alerts-section">
          <div className="flow-section-head">
            <h2>需要关注</h2>
            <span>缺口与异议按口径分列，不合并成一个“健康分”</span>
          </div>
          <div className="flow-alerts">
            {flow.alerts.map((a) => (
              <AlertCard key={a.id} alert={a} onNavigate={onNavigate} />
            ))}
          </div>
        </section>
      ) : (
        <div className="flow-all-clear">
          <span className="flow-dot ok" />
          当前没有触发缺口告警；队列待核、原文证据链、复核欠账与发布链最近执行均无异常。
        </div>
      )}

      <div className="flow-main-grid">
        <div className="flow-col">
          <TierMatrix data={data} flow={flow} onNavigate={onNavigate} />
          <TimelineCard flow={flow} />
          <RecentCard data={data} flow={flow} />
        </div>
        <div className="flow-col">
          <CompositionCard data={data} flow={flow} />
          <CollaborationCard data={data} flow={flow} />
          <PublishCard data={data} flow={flow} />
        </div>
      </div>

      <AssetStrip data={data} flow={flow} />

      <p className="flow-footnote">
        口径说明：「队列待核」只数 decision 为空的待办；「原文证据链缺口」按当前三张判断表与{' '}
        <code>evidence_links</code> 现算；「复核欠账」只数承重目标的 scope 覆盖；「复核异议」是
        verdict=challenge/insufficient 的追加记录（复核不覆盖原结论）。本页由{' '}
        <code>ic/flowboard.py</code> 经 <code>web.export</code> 导出，写回后自动重建，不在前端重算。
      </p>
    </div>
  )
}
