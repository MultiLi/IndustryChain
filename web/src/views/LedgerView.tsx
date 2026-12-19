import { useMemo, useState } from 'react'
import { seatName } from '../studio'
import type { Dataset, LedgerRow } from '../types'
import { label } from '../types'

type LedgerKey = 'actor_actions' | 'amendments' | 'status_log' | 'buffers' | 'fin_quarterly'

interface SectionDef {
  id: LedgerKey
  label: string
  desc: string
  timeKey: string
  order: string[]
}

const SECTIONS: SectionDef[] = [
  {
    id: 'actor_actions',
    label: '写入动作',
    desc: '每次成功写回追加的运行期 actor 审计（actor / 专家类型 / 领域 / 专长 / profile 版本）；不是当前覆盖率。',
    timeKey: 'recorded_at',
    order: [
      'recorded_at', 'action', 'actor_id', 'expert_type', 'specialty', 'tier', 'ref_id',
      'profile_version', 'domain', 'expert_registry_version',
    ],
  },
  {
    id: 'amendments',
    label: '修订记录',
    desc: '改已有判断值的完整留痕：旧值、新值、修改人、理由。append-only，不覆盖历史。',
    timeKey: 'amended_at',
    order: ['amended_at', 'table', 'row_id', 'column', 'old_value', 'new_value', 'amended_by', 'reason', 'id'],
  },
  {
    id: 'status_log',
    label: '状态日志',
    desc: '信息层状态变化的唯一追加入口（date / edge_id / status / trigger / source_url / note）。',
    timeKey: 'date',
    order: ['date', 'edge_id', 'status', 'trigger', 'note', 'source_url'],
  },
  {
    id: 'buffers',
    label: '缓冲参数',
    desc: '供给缓冲与合同覆盖等参数（归技术专家）；当前表为空时显示空态，不伪造数字。',
    timeKey: 'last_verified',
    order: [
      'id', 'edge_id', 'inventory_months', 'contract_cover_months', 'dual_source_ratio',
      'evidence', 'source_expect', 'last_verified', 'note',
    ],
  },
  {
    id: 'fin_quarterly',
    label: '季度财务',
    desc: '公司季度财务观测（收入、毛利率、capex、backlog 等）；尚未接入时显示空态。',
    timeKey: 'period',
    order: [
      'node_id', 'period', 'revenue_usd_m', 'rev_yoy', 'gross_margin', 'op_margin', 'rd_ratio',
      'capex_usd_m', 'backlog_usd_m', 'dio_days', 'cr5', 'ocf_to_ni', 'source', 'source_date',
    ],
  },
]

const MAX_ROWS = 300

/**
 * 协作台账：把 MCP `studio_records` 可读的工作表明细（写入动作 / 修订记录 / 状态日志 /
 * 缓冲参数 / 季度财务）同样展开给人读；数据来自发布链导出的 `ledger.json`（当前环境只读快照）。
 */
export default function LedgerView({ data }: { data: Dataset }) {
  const fw = data.framework
  const ledger = data.ledger
  const [section, setSection] = useState<LedgerKey>('actor_actions')
  const [q, setQ] = useState('')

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
    if (!kw) return ordered
    return ordered.filter((r) => columns.some((c) => String(r[c] ?? '').toLowerCase().includes(kw)))
  }, [ordered, columns, q])

  const shown = filtered.slice(0, MAX_ROWS)

  const valueText = (key: string, raw: string): string => {
    const v = String(raw ?? '')
    if (!v) return ''
    if (key === 'status') return label(fw, 'status', v) || v
    if (key === 'expert_type') return seatName(v)
    return v
  }

  return (
    <>
      <div className="note-box">
        <strong>协作台账 · 与 MCP studio_records 同源明细</strong>
        <span>
          这里展示当前环境发布快照里的工作台账明细（写入动作、修订、状态日志、缓冲参数、季度财务），
          不只是状态大盘的聚合数字；完整分页查询与任意表读取仍由 MCP <code>studio_records</code> / 工具台提供。
          台账与当前覆盖率、复核欠账是不同口径，不混算。
        </span>
      </div>

      <div className="seg seat-tabs">
        {SECTIONS.map((s) => (
          <button
            key={s.id}
            className={section === s.id ? 'seg-btn on' : 'seg-btn'}
            onClick={() => {
              setSection(s.id)
              setQ('')
            }}
          >
            {s.label} <em>{ledger?.[s.id]?.length ?? 0}</em>
          </button>
        ))}
      </div>

      <div className="toolbar">
        <input
          className="input"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={`搜索${def.label}（任意列子串，大小写不敏感）…`}
        />
        <span className="count">
          {filtered.length} / {rows.length} 条
          {filtered.length > MAX_ROWS ? ` · 仅显示最近 ${MAX_ROWS} 条` : ''}
        </span>
      </div>
      <p className="hint">{def.desc}</p>

      {rows.length === 0 ? (
        <p className="hint">当前环境这张台账为空；不补造历史，产生记录后会自动出现在这里。</p>
      ) : filtered.length === 0 ? (
        <p className="hint">没有匹配「{q}」的记录。</p>
      ) : (
        <div className="ledger-wrap">
          <table className="table ledger-table">
            <thead>
              <tr>
                {columns.map((c) => <th key={c}><code>{c}</code></th>)}
              </tr>
            </thead>
            <tbody>
              {shown.map((r, i) => (
                <tr key={`${def.id}-${i}`}>
                  {columns.map((c) => {
                    const text = valueText(c, r[c] ?? '')
                    return (
                      <td key={c} className={c === 'reason' || c === 'note' || c === 'trigger' ? 'ledger-cell wide' : 'ledger-cell'}>
                        {text || <span className="dim">—</span>}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
