import { useMemo, useState } from 'react'
import { label, substMeaning } from '../types'
import type { Candidate, Dataset } from '../types'

/**
 * 候选能力：从公司关系边的 item 字段抽取的候选能力节点，机器只提议、不落库。
 * 能力节点是判断资产，必须由人确认后才写入 data/store.sqlite 的 capabilities 表。
 *
 * 它是「核验」区的工作清单之一：与核验队列（核已有关系）、待补判断列（补列）并列。
 */
export default function CandidatesView({ data }: { data: Dataset }) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('all')
  const [minSubst, setMinSubst] = useState(1)

  const kinds = useMemo(
    () => [...new Set(data.candidates.map((c) => c.kind_hint).filter(Boolean))].sort(),
    [data.candidates],
  )

  const rows = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return data.candidates.filter((c) => {
      if (kind !== 'all' && c.kind_hint !== kind) return false
      if (Number(c.max_subst) < minSubst) return false
      if (!kw) return true
      return (
        c.item.toLowerCase().includes(kw) ||
        c.proposed_cap_id.toLowerCase().includes(kw) ||
        c.suppliers.toLowerCase().includes(kw) ||
        c.consumers.toLowerCase().includes(kw)
      )
    })
  }, [data.candidates, q, kind, minSubst])

  const decided = data.candidates.filter((c) => c.decision).length
  const multi = data.candidates.filter((c) => c.suppliers.includes(';')).length

  const byDecision = useMemo(() => {
    const m = new Map<string, number>()
    for (const c of data.candidates) if (c.decision) m.set(c.decision, (m.get(c.decision) ?? 0) + 1)
    return m
  }, [data.candidates])

  const decisionKeys = Object.keys(fw.enum_labels.candidate_decision ?? {})

  return (
    <>
      <div className="note-box">
        <strong>机器只提议，不落库</strong>
        <span>
          从 {data.meta.counts.edges} 条公司关系边的 <code>item</code> 字段抽取，共{' '}
          {data.candidates.length} 项候选能力。能力节点是判断资产，必须由人确认后才写入{' '}
          <code>data/store.sqlite#capabilities</code>。已决策 {decided} 项，待判断{' '}
          {data.candidates.length - decided} 项。
        </span>
      </div>

      {byDecision.size > 0 && (
        <div className="chips">
          {decisionKeys
            .filter((k) => byDecision.has(k))
            .map((k) => (
              <span key={k} className="chip">
                {label(fw, 'candidate_decision', k)}
                <em>{byDecision.get(k)}</em>
              </span>
            ))}
          {[...byDecision.keys()]
            .filter((k) => !decisionKeys.includes(k))
            .map((k) => (
              <span key={k} className="chip warn">
                {k}
                <em>{byDecision.get(k)}</em>
              </span>
            ))}
        </div>
      )}

      <div className="note-box warn">
        <strong>归并口径</strong>
        <span>
          机器按规范化 item 文本精确分组，<b>不做模糊合并</b>；是否同一能力由人判断，
          落点写在 <code>capability_id</code>（接受）/ <code>merge_into</code>（并入）/ 拆分项的 note。
          代际差异进 <code>spec</code>、不另立节点：EUV 与 High-NA 合并为 <code>euv-litho</code>，
          分列会给同一上游制造两条一模一样的依赖。只有<b>传导边界不同</b>才拆——先进/成熟代工分列，
          否则「EUV 断供 → 海光失联」会被算出来。其中 {multi} 项有多个供给方（可能是真能力，
          也可能是需要拆分的复合项）。
        </span>
      </div>

      <div className="toolbar">
        <input
          className="input"
          placeholder="搜能力 / 供给方 / 使用方…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select className="select" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="all">全部类型</option>
          {kinds.map((k) => (
            <option key={k} value={k}>
              {label(fw, 'capability_kind', k)}
            </option>
          ))}
        </select>
        <select
          className="select"
          value={minSubst}
          onChange={(e) => setMinSubst(Number(e.target.value))}
        >
          {[1, 2, 3, 4, 5].map((l) => (
            <option key={l} value={l}>
              不可替代性 ≥ {l} 级
            </option>
          ))}
        </select>
        <span className="count">
          {rows.length} / {data.candidates.length}
        </span>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>候选 id</th>
            <th>能力（item）</th>
            <th>类型</th>
            <th>不可替代性</th>
            <th>边</th>
            <th>供给方</th>
            <th>使用方</th>
            <th>证据</th>
            <th>决策</th>
            <th>落点</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c: Candidate) => (
            <tr key={c.cand_id}>
              <td className="nowrap">
                <code>{c.proposed_cap_id}</code>
              </td>
              <td className="item-col">{c.item}</td>
              <td className="dim nowrap">
                {c.kind_hint ? label(fw, 'capability_kind', c.kind_hint) : '—'}
              </td>
              <td className="nowrap">
                <span className={`lv lv${c.max_subst}`}>{c.max_subst} 级</span>
                <span className="lv-meaning">{substMeaning(fw, c.max_subst)}</span>
              </td>
              <td className="num">{c.n_edges}</td>
              <td>
                {c.suppliers.split(';').filter(Boolean).map((s) => (
                  <span key={s} className="mini">
                    {s}
                  </span>
                ))}
              </td>
              <td>
                {c.consumers.split(';').filter(Boolean).map((s) => (
                  <span key={s} className="mini">
                    {s}
                  </span>
                ))}
              </td>
              <td className="nowrap">
                {c.evidence.split('').map((e) => (
                  <span key={e} className={`ev ev${e}`}>
                    {e}
                  </span>
                ))}
              </td>
              <td className="nowrap">
                {c.decision ? (
                  <span className="dec dec-promote">
                    {label(fw, 'candidate_decision', c.decision)}
                  </span>
                ) : (
                  <span className="dim">待判断</span>
                )}
              </td>
              <td className="nowrap">
                {c.capability_id ? (
                  <code>{c.capability_id}</code>
                ) : c.merge_into ? (
                  <code>{c.merge_into}</code>
                ) : c.decision === 'split' ? (
                  <span className="dim">拆项见 note</span>
                ) : (
                  <span className="dim">—</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}
