import { useMemo, useState } from 'react'
import { seatName } from '../studio'
import {
  actionLabel, columnLabel, enumText, friendlyTime, groupByDate, recordTitle, shortText, tableCopy,
} from '../humanize'
import type { Dataset, LedgerRow } from '../types'
import { label } from '../types'

type LedgerKey = 'actor_actions' | 'amendments' | 'status_log' | 'buffers' | 'fin_quarterly'

interface SectionDef {
  id: LedgerKey
  label: string
  desc: string
  timeKey: string
  order: string[]
  empty: string
}

const SECTIONS: SectionDef[] = [
  {
    id: 'actor_actions',
    label: '写入动作',
    desc: '谁在什么时候做了哪类写入。这是操作留痕，不代表当前覆盖率或质量判断。',
    timeKey: 'recorded_at',
    order: ['recorded_at', 'actor_id', 'action', 'ref_id', 'tier', 'expert_type', 'specialty', 'domain', 'profile_version'],
    empty: '还没有写入动作；产生第一次成功写回后，这里会按成员和日期出现记录。',
  },
  {
    id: 'amendments',
    label: '修订记录',
    desc: '已经写入的判断被改了什么：修订前后对照、理由与修订人。历史只追加，不覆盖。',
    timeKey: 'amended_at',
    order: ['amended_at', 'amended_by', 'table', 'row_id', 'column', 'old_value', 'new_value', 'reason', 'id'],
    empty: '还没有修订记录；第一次修订已有判断后会在这里留痕。',
  },
  {
    id: 'status_log',
    label: '状态变化',
    desc: '公司关系的状态信号（正常、偏紧、受限、中断）及其触发原因与来源。',
    timeKey: 'date',
    order: ['date', 'edge_id', 'status', 'trigger', 'note', 'source_url'],
    empty: '还没有状态变化记录；登记后这里会按日期显示触发原因与来源。',
  },
  {
    id: 'buffers',
    label: '缓冲参数',
    desc: '能吸收一轮断供的缓冲能力：库存、长协覆盖与双源比例。尚未登记时保持空态，不补造数字。',
    timeKey: 'last_verified',
    order: ['edge_id', 'inventory_months', 'contract_cover_months', 'dual_source_ratio', 'evidence', 'source_expect', 'last_verified', 'note', 'id'],
    empty: '尚未登记缓冲参数；没有数字时不估算断供冲击量级。',
  },
  {
    id: 'fin_quarterly',
    label: '季度财务',
    desc: '公司季度收入、毛利、资本开支与在手订单等观测；尚未接入时保持空态。',
    timeKey: 'period',
    order: ['node_id', 'period', 'revenue_usd_m', 'rev_yoy', 'gross_margin', 'op_margin', 'rd_ratio', 'capex_usd_m', 'backlog_usd_m', 'dio_days', 'cr5', 'ocf_to_ni', 'source', 'source_date'],
    empty: '尚未接入季度财务观测；接入后会按公司与季度展示。',
  },
]

const PAGE_SIZE = 20

function timePart(raw: string): string {
  const m = String(raw ?? '').match(/T(\d{2}:\d{2})/)
  return m ? m[1] : ''
}

function RawFields({ row }: { row: LedgerRow }) {
  const keys = Object.keys(row).filter((k) => String(row[k] ?? '') !== '')
  return (
    <details className="raw-details">
      <summary>查看原始字段</summary>
      <dl className="raw-grid">
        {keys.map((k) => (
          <div key={k}>
            <dt>{columnLabel(k)} <code>{k}</code></dt>
            <dd>{String(row[k])}</dd>
          </div>
        ))}
      </dl>
    </details>
  )
}

function countBy<T>(list: T[], keyOf: (item: T) => string): [string, number][] {
  const m = new Map<string, number>()
  for (const item of list) {
    const k = keyOf(item)
    if (!k) continue
    m.set(k, (m.get(k) ?? 0) + 1)
  }
  return [...m.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
}

/**
 * 协作动态：面向人按「成员、日期、业务对象」归组，而不是把数据库工作表原样铺开。
 * 数据仍来自发布链导出的 ledger.json（与工作台台账明细同源）；前端只做组织与展示，不改口径。
 */
export default function LedgerView({ data }: { data: Dataset }) {
  const fw = data.framework
  const ledger = data.ledger
  const [section, setSection] = useState<LedgerKey>('actor_actions')
  const [q, setQ] = useState('')
  const [actorFilter, setActorFilter] = useState('all')
  const [actionFilter, setActionFilter] = useState('all')
  const [limit, setLimit] = useState(PAGE_SIZE)

  const def = SECTIONS.find((s) => s.id === section) ?? SECTIONS[0]
  const rows: LedgerRow[] = ledger?.[section] ?? []

  const ordered = useMemo(() => {
    const copy = [...rows]
    copy.sort((a, b) => {
      const av = String(a[def.timeKey] ?? a.id ?? '')
      const bv = String(b[def.timeKey] ?? b.id ?? '')
      return bv.localeCompare(av)
    })
    return copy
  }, [rows, def.timeKey])

  const columns = useMemo(() => {
    const seen = new Set<string>()
    const out: string[] = []
    for (const k of def.order) {
      if (rows.some((r) => k in r)) {
        seen.add(k)
        out.push(k)
      }
    }
    for (const r of rows) {
      for (const k of Object.keys(r)) {
        if (!seen.has(k)) {
          seen.add(k)
          out.push(k)
        }
      }
    }
    return out.length ? out : def.order
  }, [rows, def.order])

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return ordered.filter((r) => {
      if (section === 'actor_actions') {
        if (actorFilter !== 'all' && r.actor_id !== actorFilter) return false
        if (actionFilter !== 'all' && r.action !== actionFilter) return false
      }
      if (!kw) return true
      return columns.some((c) => String(r[c] ?? '').toLowerCase().includes(kw))
    })
  }, [ordered, columns, q, section, actorFilter, actionFilter])

  // 写入动作默认按天分组、每次只展开最近一小段；需要审计时再逐步加载。
  const shown = section === 'actor_actions' ? filtered.slice(0, limit) : filtered
  const actorStats = useMemo(() => {
    const actions = ledger?.actor_actions ?? []
    const m = new Map<string, { count: number; latest: string; actions: Map<string, number>; experts: Set<string> }>()
    for (const r of actions) {
      const id = r.actor_id || '未登记成员'
      const cur = m.get(id) ?? { count: 0, latest: '', actions: new Map(), experts: new Set() }
      cur.count += 1
      if (String(r.recorded_at ?? '') > cur.latest) cur.latest = String(r.recorded_at ?? '')
      cur.actions.set(r.action, (cur.actions.get(r.action) ?? 0) + 1)
      if (r.expert_type) cur.experts.add(r.expert_type)
      m.set(id, cur)
    }
    return [...m.entries()].sort((a, b) => b[1].count - a[1].count)
  }, [ledger])
  const actionStats = useMemo(() => countBy(ledger?.actor_actions ?? [], (r) => r.action), [ledger])

  const expertLabel = (id: string): string => {
    if (!id) return '未登记席位'
    return data.board.expert_types.find((x) => x.id === id)?.name ?? seatName(id)
  }

  const switchSection = (id: LedgerKey) => {
    setSection(id)
    setQ('')
    setLimit(PAGE_SIZE)
  }

  return (
    <div className="ledger-page">
      <section className="ledger-intro card">
        <div>
          <h2>协作动态</h2>
          <p>
            谁在推动判断、改过什么、依据是什么。这里按成员和日期归组，先看概要，再按需展开到
            <strong> 原始字段</strong>；它记录的是过程，不是对结论质量的评分。
          </p>
        </div>
        <div className="ledger-intro-nums">
          <span><b>{ledger?.actor_actions?.length ?? 0}</b> 次写入动作</span>
          <span><b>{actorStats.length}</b> 位成员参与</span>
          <span><b>{ledger?.amendments?.length ?? 0}</b> 条修订</span>
          <span><b>{ledger?.status_log?.length ?? 0}</b> 条状态变化</span>
        </div>
      </section>

      <div className="seg seat-tabs">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            className={section === s.id ? 'seg-btn on' : 'seg-btn'}
            onClick={() => switchSection(s.id)}
          >
            {s.label} <em>{ledger?.[s.id]?.length ?? 0}</em>
          </button>
        ))}
      </div>
      <p className="hint ledger-desc">{def.desc}</p>

      {section === 'actor_actions' && actorStats.length > 0 && (
        <section className="ledger-actors" aria-label="参与成员">
          <div className="ledger-section-head"><h3>参与成员</h3><span>点一位成员，只看此人的动作</span></div>
          <div className="ledger-actor-grid">
            {actorStats.map(([id, s]) => (
              <button
                key={id}
                className={actorFilter === id ? 'ledger-actor-card on' : 'ledger-actor-card'}
                onClick={() => { setActorFilter(actorFilter === id ? 'all' : id); setLimit(PAGE_SIZE) }}
              >
                <span className="ledger-actor-name">{id}</span>
                <span className="ledger-actor-sub">
                  {[...s.experts].map(expertLabel).join(' / ') || '未登记席位'} · 最近 {friendlyTime(s.latest)}
                </span>
                <span className="ledger-actor-nums">
                  <b>{s.count}</b> 次
                  {[...s.actions.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([a, n]) => (
                    <em key={a}>{actionLabel(a)} {n}</em>
                  ))}
                </span>
              </button>
            ))}
          </div>
        </section>
      )}

      {section === 'actor_actions' && actionStats.length > 0 && (
        <div className="ledger-action-filter" role="group" aria-label="按动作类型筛选">
          <button
            className={actionFilter === 'all' ? 'chip learn-cat on' : 'chip learn-cat'}
            onClick={() => { setActionFilter('all'); setLimit(PAGE_SIZE) }}
          >
            全部动作 <em>{ledger?.actor_actions?.length ?? 0}</em>
          </button>
          {actionStats.map(([a, n]) => (
            <button
              key={a}
              className={actionFilter === a ? 'chip learn-cat on' : 'chip learn-cat'}
              onClick={() => { setActionFilter(actionFilter === a ? 'all' : a); setLimit(PAGE_SIZE) }}
            >
              {actionLabel(a)} <em>{n}</em>
            </button>
          ))}
        </div>
      )}

      <div className="toolbar ledger-toolbar">
        <input
          className="input"
          value={q}
          onChange={(e) => { setQ(e.target.value); setLimit(PAGE_SIZE) }}
          placeholder={`在${def.label}里搜索：成员、对象、说明或数值…`}
        />
        <span className="count">
          {filtered.length} 条结果
          {section === 'actor_actions' && filtered.length > shown.length
            ? ` · 当前显示最近 ${shown.length} 条` : ''}
        </span>
        {(q || actorFilter !== 'all' || actionFilter !== 'all') && (
          <button
            className="btn ghost sm"
            onClick={() => { setQ(''); setActorFilter('all'); setActionFilter('all'); setLimit(PAGE_SIZE) }}
          >
            清空筛选
          </button>
        )}
      </div>

      {rows.length === 0 ? (
        <p className="hint ledger-empty">{def.empty}</p>
      ) : filtered.length === 0 ? (
        <p className="hint ledger-empty">没有符合当前筛选的记录。</p>
      ) : section === 'actor_actions' ? (
        <>
          <div className="ledger-days">
            {groupByDate(shown, (r) => r.recorded_at).map((day) => (
              <section key={day.day} className="ledger-day">
                <header className="ledger-day-head">
                  <h3>{friendlyTime(day.day)}</h3>
                  <span>
                    {shown.length < filtered.length ? '本页显示 ' : ''}{day.rows.length} 条动作
                  </span>
                </header>
                <ol className="ledger-events">
                  {day.rows.map((r, i) => (
                    <li key={`${r.recorded_at}-${r.ref_id ?? ''}-${i}`} className="ledger-event">
                      <div className="ledger-event-main">
                        <span className="ledger-event-time">{timePart(r.recorded_at) || '—'}</span>
                        <span className="ledger-event-actor">{r.actor_id || '未登记成员'}</span>
                        <span className="ledger-event-verb">{actionLabel(r.action)}</span>
                        {r.ref_id && <code className="ledger-event-ref">{r.ref_id}</code>}
                        {r.tier && <span className="mini">{label(fw, 'review_tier', r.tier) || r.tier}</span>}
                        <span className="ledger-event-meta">
                          {expertLabel(r.expert_type)}
                          {r.specialty ? ` · ${label(fw, 'layer', r.specialty) || r.specialty}` : ''}
                        </span>
                      </div>
                      <RawFields row={r} />
                    </li>
                  ))}
                </ol>
              </section>
            ))}
          </div>
          {shown.length < filtered.length && (
            <div className="ledger-more">
              <button className="btn ghost" onClick={() => setLimit((n) => n + PAGE_SIZE)}>
                再看 {Math.min(PAGE_SIZE, filtered.length - shown.length)} 条（还有 {filtered.length - shown.length} 条）
              </button>
            </div>
          )}
        </>
      ) : section === 'amendments' ? (
        <div className="human-card-list">
          {filtered.map((r, i) => (
            <article key={`${r.id ?? i}`} className="human-card amend-card">
              <header className="human-card-head">
                <span className="ledger-date">{friendlyTime(r.amended_at)}</span>
                <span className="actor-pill">{r.amended_by}</span>
                <span className="human-card-scope">
                  修订了 <b>{tableCopy(r.table).label}</b> <code>{r.row_id}</code>
                </span>
              </header>
              <h3 className="amend-field">
                {columnLabel(r.column)} <code>{r.column}</code>
              </h3>
              <div className="amend-diff">
                <div className="amend-side old">
                  <span className="amend-side-label">修订前</span>
                  <div className="amend-value">{r.old_value || <span className="dim">（原为空）</span>}</div>
                </div>
                <div className="amend-side new">
                  <span className="amend-side-label">修订后</span>
                  <div className="amend-value">{r.new_value || <span className="dim">（清空）</span>}</div>
                </div>
              </div>
              <p className="amend-reason"><b>为什么改</b>{r.reason}</p>
              <RawFields row={r} />
            </article>
          ))}
        </div>
      ) : section === 'status_log' ? (
        <div className="human-card-list">
          {filtered.map((r, i) => (
            <article key={`${r.date}-${r.edge_id}-${i}`} className="human-card status-card">
              <header className="human-card-head">
                <span className="ledger-date">{friendlyTime(r.date)}</span>
                <code>{r.edge_id}</code>
                <span className={`status-pill status-${r.status}`}>{label(fw, 'status', r.status) || r.status}</span>
              </header>
              <h3 className="status-trigger">{r.trigger || '未记录触发原因'}</h3>
              {r.note && <p className="status-note">{r.note}</p>}
              {r.source_url && (
                <a className="status-source" href={r.source_url} target="_blank" rel="noreferrer">
                  查看来源 ↗
                </a>
              )}
              <RawFields row={r} />
            </article>
          ))}
        </div>
      ) : (
        <div className="human-card-list">
          {filtered.map((r, i) => (
            <article key={`${r.id ?? r.node_id ?? i}`} className="human-card">
              <header className="human-card-head">
                <span className="ledger-date">{friendlyTime(String(r[def.timeKey] ?? ''))}</span>
                <h3>{recordTitle(r, 'id')}</h3>
              </header>
              <dl className="human-facts">
                {Object.entries(r)
                  .filter(([k, v]) => !['id', 'node_id', 'edge_id', 'last_verified', 'period'].includes(k) && String(v ?? '').trim() !== '')
                  .map(([k, v]) => (
                    <div key={k}>
                      <dt>{columnLabel(k)}</dt>
                      <dd>{k === 'evidence' ? enumText(fw, 'evidence', String(v)) : shortText(v, 160)}</dd>
                    </div>
                  ))}
              </dl>
              <RawFields row={r} />
            </article>
          ))}
        </div>
      )}
    </div>
  )
}
