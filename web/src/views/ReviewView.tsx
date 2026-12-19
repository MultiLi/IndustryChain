import { useEffect, useMemo, useState } from 'react'
import { seatName, studioCall, writableSeats } from '../studio'
import type { Identity, WriteMeta } from '../studio'
import { label } from '../types'
import type { Dataset, ReviewScope, ReviewVerdict, ReviewableTask } from '../types'
import WriteFeedback, { type WriteResultInfo } from './WriteFeedback'

interface Props {
  data: Dataset
  local: boolean
  mcpEnabled: boolean
  identity: Identity | null
  onNeedCredential: () => void
  onSaved: () => Promise<void>
}

interface ReviewData extends WriteMeta {
  next?: string
}

/** 每个席位按 scope 资格可提交的复核尺度。 */
const SEAT_SCOPES: Record<string, ReviewScope[]> = {
  technical: ['technical', 'evidence'],
  research: ['evidence'],
  macro: ['structural'],
}

/**
 * 把盲态投影的缺失 scope 描述（structural / evidence_or_technical / any_scope）
 * 转成当前席位实际有资格提交的 scope 选项。
 */
function scopeChoices(seat: string, missing: string[]): ReviewScope[] {
  const eligible = SEAT_SCOPES[seat] ?? []
  const out: ReviewScope[] = []
  const add = (s: ReviewScope) => {
    if (eligible.includes(s) && !out.includes(s)) out.push(s)
  }
  if (missing.includes('any_scope')) {
    for (const s of eligible) add(s)
  }
  if (missing.includes('structural')) add('structural')
  if (missing.includes('evidence_or_technical')) {
    if (seat === 'technical') {
      add('technical')
      add('evidence')
    } else if (seat === 'research') {
      add('evidence')
    }
  }
  for (const s of missing) {
    if (s === 'evidence' || s === 'technical' || s === 'structural') add(s)
  }
  return out
}

/**
 * 盲态复核工作区：任务来自 `web-public/data/reviewable.json`（与 MCP
 * `studio_reviewable` 同源，按席位过滤，只含对象/承重原因/已有与缺失 scope）。
 * 本页不加载原 verdict / note / 摘录，也不展示既往复核理由台账；提交后才由复核人
 * 自行对照原判断。凭服务端绑定 principal 追加 reviews，append-only。
 */
export default function ReviewView({
  data, local, mcpEnabled, identity, onNeedCredential, onSaved,
}: Props) {
  const fw = data.framework
  const sum = data.judgment.summary
  const [seat, setSeat] = useState('research')
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<WriteResultInfo | null>(null)
  const [draft, setDraft] = useState({
    scope: 'evidence' as ReviewScope,
    verdict: 'uphold' as ReviewVerdict,
    reason: '',
    note: '',
    specialty: '',
  })

  const writable = useMemo(() => writableSeats(identity), [identity])
  useEffect(() => {
    if (writable.length && !writable.some((w) => w.seat === seat)) {
      setSeat(writable[0].seat)
    }
  }, [seat, writable])

  const bySeat = data.reviewable?.by_seat ?? {}
  const seatTasks = useMemo(() => {
    const raw = bySeat[seat] ?? []
    return raw.filter((t) => scopeChoices(seat, t.missing_scopes).length > 0)
  }, [bySeat, seat])

  const activeAssignment = writable.find((w) => w.seat === seat)
  const seatSpecs = activeAssignment?.specialties ?? []
  const specialty = seat === 'technical'
    ? (seatSpecs.length <= 1
        ? seatSpecs[0] ?? ''
        : (seatSpecs.includes(draft.specialty) ? draft.specialty : ''))
    : ''
  const canSubmit = mcpEnabled && !!identity && !!activeAssignment

  const nameOf = useMemo(() => {
    const m = new Map<string, string>()
    for (const n of data.nodes) m.set(n.id, n.name_zh || n.name)
    for (const c of data.capabilities) m.set(c.id, c.name_zh || c.name)
    return m
  }, [data.nodes, data.capabilities])

  const keyOf = (t: ReviewableTask) => `${t.tier}:${t.ref_id}`

  const switchSeat = (next: string) => {
    setSeat(next)
    setOpen(null)
    setResult(null)
  }

  const toggle = (t: ReviewableTask) => {
    const k = keyOf(t)
    if (open === k) {
      setOpen(null)
      return
    }
    const choices = scopeChoices(seat, t.missing_scopes)
    const specs = activeAssignment?.specialties ?? []
    setOpen(k)
    setResult(null)
    setDraft({
      scope: choices[0] ?? 'evidence',
      verdict: 'uphold',
      reason: '',
      note: '',
      // 多专长 actor 不默认挑第一个；必须显式选择本次复核专长。
      specialty: specs.length === 1 ? specs[0] : '',
    })
  }

  const submit = async (t: ReviewableTask) => {
    if (!mcpEnabled) {
      setResult({ error: '当前服务端未启用 MCP 凭证，无法提交复核。' })
      return
    }
    if (!identity) {
      onNeedCredential()
      setResult({ error: '未绑定 Studio MCP 凭证，请先绑定后再提交复核。', code: 'NO_TOKEN' })
      return
    }
    if (!activeAssignment) {
      setResult({
        error: `当前凭证/actor 没有 ${seatName(seat)} 的有效写席位（凭证席位上限 ∩ active actor 指派），不能提交 ${seat} 复核。`,
        code: 'FORBIDDEN_SEAT',
      })
      return
    }
    if (!draft.reason.trim()) {
      setResult({ error: '复核理由与依据必填——尤其是 challenge，请写清原核验人该重新查什么。' })
      return
    }
    const choices = scopeChoices(seat, t.missing_scopes)
    if (!choices.includes(draft.scope)) {
      setResult({ error: `当前席位 ${seatName(seat)} 不能补 ${draft.scope} 这个 scope 缺口。` })
      return
    }
    if (seat === 'technical' && seatSpecs.length > 1 && !specialty) {
      setResult({ error: '当前 actor 的 technical 指派有多个专长，请选择本次复核专长。' })
      return
    }
    setBusy(true)
    const res = await studioCall<ReviewData>('studio_review', {
      ref_id: t.ref_id,
      tier: t.tier,
      scope: draft.scope,
      verdict: draft.verdict,
      reason: draft.reason.trim(),
      note: draft.note.trim(),
      seat,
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

  const noReviewable = Object.keys(bySeat).length === 0

  return (
    <>
      <div className="note-box">
        <strong>复核不是独立席位，是带 scope 的盲态独立再取证</strong>
        <span>
          证据核对（evidence）由技术/行研兼任；技术判断（technical）仅技术专家且需领域专长；
          结构自洽（structural）仅宏观研究者。复核 append-only，不改原核验结论；
          复核人不得是原结论作者（服务端绑定已认证 principal 与 reviewer 标识校验）。
          本页按席位读取盲态任务投影（不含原 verdict / 摘录 / 既往复核理由），也不展示复核理由台账；
          请独立读原文后再提交。
          复核欠账为 0 只表示承重目标的 scope 覆盖齐全，不代表全部判断已绑定原文证据链。
        </span>
      </div>

      <div className="stat-row">
        <div className="stat">
          <span className="stat-num">{sum.weight_bearing}</span>
          <span className="stat-label">承重目标（core ∪ 单点候选 ∪ sole）</span>
        </div>
        <div className="stat">
          <span className="stat-num">{sum.covered}</span>
          <span className="stat-label">已覆盖（≥2 scope 且含 structural）</span>
        </div>
        <div className="stat">
          <span className="stat-num">{sum.debt}</span>
          <span className="stat-label">复核欠账（仅 scope 覆盖，不拦写；≠原文核对）</span>
        </div>
        <div className="stat">
          <span className="stat-num">{sum.concluded}</span>
          <span className="stat-label">统一投影已结论</span>
        </div>
      </div>

      {!local && (
        <p className="hint">当前为只读静态版本：可查盲态任务；提交复核需在本地 Studio 服务并绑定 MCP 凭证。</p>
      )}
      {local && !mcpEnabled && (
        <p className="hint">本地服务未启用 MCP 凭证（mcp/auth.json），当前只读，不能提交复核。</p>
      )}
      {local && mcpEnabled && !identity && (
        <div className="note-box warn">
          <strong>只读查看盲态任务</strong>
          <span>
            提交复核需要绑定 Studio MCP 凭证（右上角「绑定凭证」）。凭证决定 principal 与可写席位，
            服务端再校验运行期 actor 指派与 scope 资格；不再由表单自报 actor / reviewer。
          </span>
          <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
        </div>
      )}
      {identity && mcpEnabled && (
        <div className="note-box identity-note">
          <strong>当前复核身份</strong>
          <span>
            principal <code>{identity.principal}</code> · 可写席位{' '}
            {writable.length
              ? writable.map((w) => seatName(w.seat)).join(' / ')
              : '无'}。当前选择「{seatName(seat)}」
            {activeAssignment
              ? `（可提交：${(SEAT_SCOPES[seat] ?? []).join(' / ')}）`
              : '：当前凭证/actor 无该席位写权限，仅可查看任务。'}
          </span>
        </div>
      )}

      <h2>盲态复核任务</h2>
      {noReviewable ? (
        <p className="hint">当前发布产物缺少 reviewable.json（盲态任务投影），请重新运行发布链生成。</p>
      ) : (
        <>
          <div className="seg seat-tabs">
            {['technical', 'research', 'macro'].map((s) => {
              const n = (bySeat[s] ?? []).filter(
                (t) => scopeChoices(s, t.missing_scopes).length > 0,
              ).length
              return (
                <button
                  key={s}
                  className={seat === s ? 'seg-btn on' : 'seg-btn'}
                  onClick={() => switchSeat(s)}
                >
                  {seatName(s)} <em>{n}</em>
                </button>
              )
            })}
          </div>
          <p className="hint">
            席位任务按资格与 scope 缺口分开投影；切换席位只改变盲态任务列表与提交资格，不改变数据口径。
            当前席位可处理 {seatTasks.length} 条待复核缺口。
          </p>

          {!open && (
            <WriteFeedback
              result={result}
              busy={busy}
              onRetryPublish={retryPublish}
              onNeedCredential={onNeedCredential}
            />
          )}

          {seatTasks.length === 0 ? (
            <p className="hint">当前席位没有可补的复核缺口。</p>
          ) : (
            <table className="table">
              <thead>
                <tr>
                  <th>优先级</th>
                  <th>对象</th>
                  <th>承重原因</th>
                  <th>已有 scope</th>
                  <th>缺口</th>
                </tr>
              </thead>
              <tbody>
                {seatTasks.map((t) => {
                  const k = keyOf(t)
                  const srcName = nameOf.get(t.src) ?? t.src
                  const dstName = nameOf.get(t.dst) ?? t.dst
                  const choices = scopeChoices(seat, t.missing_scopes)
                  return [
                    <tr
                      key={k}
                      className={open === k ? 'row open' : 'row'}
                      onClick={() => toggle(t)}
                    >
                      <td>
                        {t.weight_bearing ? (
                          <span className="chip">承重</span>
                        ) : (
                          <span className="chip ghost">非承重</span>
                        )}
                      </td>
                      <td>
                        <span className={`layer layer-${t.tier}`}>
                          {label(fw, 'review_tier', t.tier) || t.tier}
                        </span>{' '}
                        <code>{t.ref_id}</code> {t.item || `${srcName} → ${dstName}`}
                        {t.item && (
                          <div className="dim">
                            {srcName} → {dstName}
                            {t.concluded ? '' : ' · 尚无显式结论（承重派生候选）'}
                          </div>
                        )}
                      </td>
                      <td>{t.weight_reasons.join(' / ') || '—'}</td>
                      <td>{t.scopes.length ? t.scopes.join(' / ') : '无'}</td>
                      <td>
                        {t.missing_scopes.join(' / ') || '—'}
                        <div className="dim">可补：{choices.join(' / ')}</div>
                      </td>
                    </tr>,
                    open === k && (
                      <tr key={`${k}-form`} className="detail-row">
                        <td colSpan={5}>
                          <div className="detail">
                            <div className="detail-head">
                              <code>
                                {t.tier} · {t.ref_id}
                              </code>
                              <span>
                                盲态复核：不加载原 verdict / note / 摘录；按 scope 封闭清单独立取证后提交
                              </span>
                            </div>
                            <div className="field-row">
                              <label className="field">
                                <span>复核席位（当前席位页签：{seatName(seat)}）</span>
                                <input value={seatName(seat)} disabled readOnly />
                              </label>
                              <label className="field">
                                <span>Scope（仅列出当前席位有资格且任务缺失的尺度）</span>
                                <select
                                  disabled={!canSubmit || busy || choices.length <= 1}
                                  value={draft.scope}
                                  onChange={(e) =>
                                    setDraft({ ...draft, scope: e.target.value as ReviewScope })
                                  }
                                >
                                  {choices.map((s) => (
                                    <option key={s} value={s}>
                                      {s === 'evidence' ? 'evidence · 一手核对' : s === 'technical' ? 'technical · 技术判断' : 'structural · 结构自洽'}
                                    </option>
                                  ))}
                                </select>
                              </label>
                              <label className="field">
                                <span>复核结论</span>
                                <select
                                  disabled={!canSubmit || busy}
                                  value={draft.verdict}
                                  onChange={(e) =>
                                    setDraft({ ...draft, verdict: e.target.value as ReviewVerdict })
                                  }
                                >
                                  <option value="uphold">uphold 维持</option>
                                  <option value="challenge">challenge 质疑</option>
                                  <option value="insufficient">insufficient 证据不足</option>
                                </select>
                              </label>
                              {seat === 'technical' && seatSpecs.length > 1 && (
                                <label className="field">
                                  <span>专长 specialty（多专长 actor 必填）</span>
                                  <select
                                    disabled={!canSubmit || busy}
                                    value={specialty}
                                    onChange={(e) => setDraft({ ...draft, specialty: e.target.value })}
                                  >
                                    <option value="">选择专长…</option>
                                    {seatSpecs.map((s) => (
                                      <option key={s} value={s}>{s}</option>
                                    ))}
                                  </select>
                                </label>
                              )}
                            </div>
                            <label className="field">
                              <span>复核理由与依据（必填；challenge 写清原核验人该重新查什么）</span>
                              <textarea
                                rows={3}
                                disabled={!canSubmit || busy}
                                value={draft.reason}
                                onChange={(e) => setDraft({ ...draft, reason: e.target.value })}
                              />
                            </label>
                            <label className="field">
                              <span>补充说明 note（可选）</span>
                              <textarea
                                rows={2}
                                disabled={!canSubmit || busy}
                                value={draft.note}
                                onChange={(e) => setDraft({ ...draft, note: e.target.value })}
                              />
                            </label>
                            {!canSubmit && (
                              <div className="note-box warn">
                                <strong>当前不可提交</strong>
                                <span>
                                  {!mcpEnabled
                                    ? '服务端未启用 MCP 凭证，页面只读。'
                                    : !identity
                                      ? '请先绑定 Studio MCP 凭证。'
                                      : `当前凭证/actor 没有 ${seatName(seat)} 的 active 写指派；请切换到你有资格的席位，或绑定对应凭证。`}
                                </span>
                                {local && mcpEnabled && !identity && (
                                  <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
                                )}
                              </div>
                            )}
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
                                onClick={() => void submit(t)}
                              >
                                {busy ? '提交中…' : '提交复核'}
                              </button>
                              <button className="btn ghost" onClick={() => setOpen(null)}>
                                关闭
                              </button>
                              {!canSubmit && <span className="dim">只读查看；绑定对应凭证后可提交</span>}
                            </div>
                          </div>
                        </td>
                      </tr>
                    ),
                  ]
                })}
              </tbody>
            </table>
          )}
        </>
      )}
    </>
  )
}
