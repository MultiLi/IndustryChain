import { Fragment, useMemo, useState } from 'react'
import { seatName, studioCall, writableSeats } from '../studio'
import type { Identity, WriteMeta } from '../studio'
import { label, substMeaning } from '../types'
import type { Candidate, Dataset } from '../types'
import WriteFeedback, { type WriteResultInfo } from './WriteFeedback'

interface Props {
  data: Dataset
  local: boolean
  mcpEnabled: boolean
  identity: Identity | null
  onNeedCredential: () => void
  onSaved: () => Promise<void>
}

interface DecideData extends WriteMeta {
  next?: string
}

/**
 * 候选能力：从公司关系边的 item 字段抽取的候选能力节点，机器只提议、不落库。
 * 能力节点是判断资产，必须由人确认后才写入 data/store.sqlite 的 capabilities 表。
 *
 * 技术专家可在本页直接调用 `studio_decide` 记录判决（仍须另走 studio_add 落库）。
 */
export default function CandidatesView({
  data, local, mcpEnabled, identity, onNeedCredential, onSaved,
}: Props) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [kind, setKind] = useState('all')
  const [minSubst, setMinSubst] = useState(1)
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<WriteResultInfo | null>(null)
  const [draft, setDraft] = useState({
    decision: 'accept',
    capability_id: '',
    merge_into: '',
    spec: '',
    note: '',
    specialty: '',
  })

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
    for (const c of data.candidates) if (c.decision) m.set(c.decision, m.get(c.decision) ?? 0)
    return m
  }, [data.candidates])

  const decisionKeys = Object.keys(fw.enum_labels.candidate_decision ?? {})
  const tech = writableSeats(identity).find((w) => w.seat === 'technical')
  const specs = tech?.specialties ?? []
  const specialty = specs.length <= 1
    ? specs[0] ?? ''
    : (specs.includes(draft.specialty) ? draft.specialty : '')
  const canSubmit = mcpEnabled && !!identity && !!tech

  const toggle = (c: Candidate) => {
    if (open === c.cand_id) {
      setOpen(null)
      return
    }
    setOpen(c.cand_id)
    setResult(null)
    setDraft({
      decision: c.decision || 'accept',
      capability_id: c.capability_id || c.proposed_cap_id || '',
      merge_into: c.merge_into || '',
      spec: c.spec || '',
      note: c.note || '',
      specialty: specs.length === 1 ? specs[0] : '',
    })
  }

  const submit = async (c: Candidate) => {
    if (!mcpEnabled) {
      setResult({ error: '当前服务端未启用 MCP 凭证，无法记录判决。' })
      return
    }
    if (!identity) {
      onNeedCredential()
      setResult({ error: '未绑定 Studio MCP 凭证，请先绑定后再判决。', code: 'NO_TOKEN' })
      return
    }
    if (!tech) {
      setResult({
        error: `候选能力判决归技术专家；当前凭证/actor 没有可用的 technical 写席位（可写席位：${writableSeats(identity).map((w) => seatName(w.seat)).join(' / ') || '无'}）。`,
        code: 'FORBIDDEN_SEAT',
      })
      return
    }
    if (specs.length > 1 && !specialty) {
      setResult({ error: '当前 actor 的 technical 指派有多个专长，请选择本次判决专长。' })
      return
    }
    if (draft.decision === 'accept' && !draft.capability_id.trim()) {
      setResult({ error: 'accept 必须填写 capability_id——否则判决无法落库。' })
      return
    }
    if (draft.decision === 'merge' && !draft.merge_into.trim()) {
      setResult({ error: 'merge 必须填写 merge_into（并入哪个已有能力）。' })
      return
    }
    if (draft.decision === 'split' && !draft.note.trim()) {
      setResult({ error: 'split 必须在 note 写清拆成了哪几个能力。' })
      return
    }
    setBusy(true)
    const res = await studioCall<DecideData>('studio_decide', {
      cand_id: c.cand_id,
      decision: draft.decision,
      capability_id: draft.capability_id.trim(),
      merge_into: draft.merge_into.trim(),
      spec: draft.spec.trim(),
      note: draft.note.trim(),
      seat: 'technical',
      specialty,
      publish: true,
    })
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setResult({ error: res.error, code: res.code })
      return
    }
    const d = res.data
    setResult({ message: d.message, published: d.published, publishError: d.publish_error })
    setOpen(null)
    await onSaved()
  }

  const retryPublish = async () => {
    setBusy(true)
    const res = await studioCall<WriteMeta>('studio_publish', {})
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setResult((prev) => ({ ...prev, error: res.error, code: res.code }))
      return
    }
    setResult((prev) => ({
      ...prev,
      published: true,
      publishError: undefined,
      message: prev?.message ? `${prev.message}（派生已发布）` : '派生产物已重建并发布。',
    }))
    await onSaved()
  }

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

      {local && mcpEnabled && !identity && (
        <div className="note-box warn">
          <strong>只读查看候选能力</strong>
          <span>候选判决归技术专家；绑定 Studio MCP 凭证后可在本页直接调用 studio_decide。</span>
          <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
        </div>
      )}
      {identity && mcpEnabled && (
        <div className="note-box identity-note">
          <strong>当前判决身份</strong>
          <span>
            principal <code>{identity.principal}</code> ·{' '}
            {tech
              ? `technical 席位可用${specs.length > 1 ? '（多专长，提交时选择）' : specs.length === 1 ? `（${specs[0]}）` : ''}`
              : '当前凭证/actor 没有 technical 写席位；仅可查看，不能判决'}
            。判决后仍须用 studio_add 落库能力与持有行（可在「工作台 → MCP 工具台」执行）。
          </span>
        </div>
      )}

      {!open && (
        <WriteFeedback
          result={result}
          busy={busy}
          onRetryPublish={retryPublish}
          onNeedCredential={onNeedCredential}
        />
      )}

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
            <th>操作</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((c: Candidate) => (
            <Fragment key={c.cand_id}>
              <tr className={open === c.cand_id ? 'row open' : 'row'} onClick={() => toggle(c)}>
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
                <td className="nowrap">
                  <button
                    className="btn ghost sm"
                    onClick={(e) => {
                      e.stopPropagation()
                      toggle(c)
                    }}
                  >
                    {open === c.cand_id ? '收起' : c.decision ? '改判' : '判决'}
                  </button>
                </td>
              </tr>
              {open === c.cand_id && (
                <tr className="detail-row">
                  <td colSpan={11}>
                    <div className="detail">
                      <div className="detail-head">
                        <code>{c.cand_id} · {c.proposed_cap_id}</code>
                        <span>{c.item}</span>
                      </div>
                      {!canSubmit && (
                        <div className="note-box warn">
                          <strong>当前不可提交判决</strong>
                          <span>
                            {!mcpEnabled
                              ? '当前服务端未启用 MCP 凭证。'
                              : !identity
                                ? '请先绑定 Studio MCP 凭证（右上角）。'
                                : '当前凭证/actor 没有 technical 写席位，判决归技术专家。'}
                          </span>
                          {local && mcpEnabled && !identity && (
                            <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
                          )}
                        </div>
                      )}
                      <div className="field-row">
                        <label className="field">
                          <span>判决 decision</span>
                          <select
                            disabled={!canSubmit || busy}
                            value={draft.decision}
                            onChange={(e) => setDraft({ ...draft, decision: e.target.value })}
                          >
                            {(decisionKeys.length ? decisionKeys : ['accept', 'merge', 'split', 'reject']).map((k) => (
                              <option key={k} value={k}>{label(fw, 'candidate_decision', k)}</option>
                            ))}
                          </select>
                        </label>
                        <label className="field">
                          <span>接受落点 capability_id（accept 必填）</span>
                          <input
                            disabled={!canSubmit || busy}
                            value={draft.capability_id}
                            onChange={(e) => setDraft({ ...draft, capability_id: e.target.value })}
                            placeholder={c.proposed_cap_id}
                          />
                        </label>
                        <label className="field">
                          <span>并入的能力 merge_into（merge 必填）</span>
                          <input
                            disabled={!canSubmit || busy}
                            value={draft.merge_into}
                            onChange={(e) => setDraft({ ...draft, merge_into: e.target.value })}
                          />
                        </label>
                        {tech && specs.length > 1 && (
                          <label className="field">
                            <span>专长 specialty（多专长 actor 必填）</span>
                            <select
                              disabled={!canSubmit || busy}
                              value={specialty}
                              onChange={(e) => setDraft({ ...draft, specialty: e.target.value })}
                            >
                              <option value="">选择专长…</option>
                              {specs.map((s) => (
                                <option key={s} value={s}>{s}</option>
                              ))}
                            </select>
                          </label>
                        )}
                      </div>
                      <div className="field-row">
                        <label className="field">
                          <span>规格补充 spec（可选；代际差异写这里，不另立节点）</span>
                          <input
                            disabled={!canSubmit || busy}
                            value={draft.spec}
                            onChange={(e) => setDraft({ ...draft, spec: e.target.value })}
                          />
                        </label>
                      </div>
                      <label className="field">
                        <span>判决理由 / 拆分说明 note（split 必填；其余建议写清依据）</span>
                        <textarea
                          rows={3}
                          disabled={!canSubmit || busy}
                          value={draft.note}
                          onChange={(e) => setDraft({ ...draft, note: e.target.value })}
                        />
                      </label>
                      <WriteFeedback
                        result={result}
                        busy={busy}
                        onRetryPublish={retryPublish}
                        onNeedCredential={onNeedCredential}
                      />
                      <div className="actions">
                        <button
                          className="btn"
                          disabled={!canSubmit || busy}
                          onClick={() => void submit(c)}
                        >
                          {busy ? '保存中…' : '保存判决'}
                        </button>
                        <button className="btn ghost" onClick={() => setOpen(null)}>
                          关闭
                        </button>
                        {canSubmit && (
                          <span className="dim">
                            仅记录候选判决；落库能力/持有行仍走 studio_add（MCP 或工具台）
                          </span>
                        )}
                      </div>
                    </div>
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </>
  )
}
