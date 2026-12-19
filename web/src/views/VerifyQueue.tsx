import { Fragment, useMemo, useState } from 'react'
import { studioCall, writableSeats } from '../studio'
import type { Identity, WriteMeta } from '../studio'
import type { Dataset, EvidenceLink, QueueRow, RawCapture } from '../types'
import { label, substMeaning } from '../types'
import CaptureForm from './CaptureForm'
import WriteFeedback, { type WriteResultInfo } from './WriteFeedback'

interface Props {
  data: Dataset
  local: boolean
  mcpEnabled: boolean
  identity: Identity | null
  onNeedCredential: () => void
  onSaved: () => Promise<void>
  onOpenPriority?: () => void
  onOpenRaw?: (rawId: string) => void
}

interface VerifyData extends WriteMeta {
  next?: string
}

export default function VerifyQueue({
  data, local, mcpEnabled, identity, onNeedCredential, onSaved, onOpenPriority, onOpenRaw,
}: Props) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [ev, setEv] = useState('all')
  const [tier, setTier] = useState('all')
  const [minSubst, setMinSubst] = useState(1)
  const [open, setOpen] = useState<string | null>(null)
  const [draft, setDraft] = useState({
    raw: '',
    evidence_excerpt: '',
    decision: 'hold',
    seat: '',
    specialty: '',
    revise: false,
  })
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<WriteResultInfo | null>(null)

  // 公司关系行的两端是公司，能力依赖行的两端是能力——同一张表里必须能各自解析出名字
  const nameOf = useMemo(() => {
    const m = new Map<string, string>()
    for (const c of data.capabilities) m.set(c.id, c.name_zh || c.name)
    for (const n of data.nodes) m.set(n.id, n.name_zh || n.name)
    return m
  }, [data.nodes, data.capabilities])

  const rows = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return data.queue.filter((r) => {
      if (ev !== 'all' && r.evidence !== ev) return false
      if (tier !== 'all' && r.tier !== tier) return false
      // 能力持有关系没有 subst_level（它不是供给依赖），不能按不可替代性过滤——
      // 否则整层会被静默滤掉，队列看起来像"没有能力持有"。
      if (r.subst_level && Number(r.subst_level) < minSubst) return false
      if (!kw) return true
      const hay = `${r.ref_id} ${r.src} ${r.dst} ${r.item} ${r.source_expect}`.toLowerCase()
      return hay.includes(kw)
    })
  }, [data.queue, q, ev, tier, minSubst])

  const keyOf = (r: QueueRow) => `${r.tier}:${r.ref_id}`
  const openRow = rows.find((r) => keyOf(r) === open) ?? null

  const rawById = useMemo(() => {
    const m = new Map<string, RawCapture>()
    for (const raw of data.evidence.raws) m.set(raw.id, raw)
    return m
  }, [data.evidence.raws])

  const evidenceByJudgment = useMemo(() => {
    const m = new Map<string, EvidenceLink[]>()
    for (const l of data.evidence.links) {
      const k = `${l.tier}:${l.ref_id}`
      const arr = m.get(k) ?? []
      arr.push(l)
      m.set(k, arr)
    }
    return m
  }, [data.evidence.links])

  // 核验层归属：能力依赖归 technical，能力持有/公司关系归 research；只列当前凭证实
  // 际可写的席位（凭证席位上限 ∩ active actor 指派），服务端仍会再次校验。
  const seatOptionsFor = (t: string) => {
    const wanted = t === 'capability' ? 'technical' : 'research'
    return writableSeats(identity).filter((w) => w.seat === wanted)
  }
  const activeSeat = openRow
    ? (() => {
        const opts = seatOptionsFor(openRow.tier)
        return opts.find((o) => o.seat === draft.seat) ?? opts[0]
      })()
    : undefined
  const seatSpecs = activeSeat?.specialties ?? []
  const activeSpecialty = activeSeat?.seat === 'technical'
    ? (seatSpecs.length <= 1
        ? seatSpecs[0] ?? ''
        : seatSpecs.includes(draft.specialty) ? draft.specialty : '')
    : ''

  const toggle = (r: QueueRow) => {
    const k = keyOf(r)
    if (open === k) {
      setOpen(null)
      return
    }
    setOpen(k)
    const opts = seatOptionsFor(r.tier)
    const firstSpecs = opts[0]?.specialties ?? []
    setDraft({
      raw: '',
      evidence_excerpt: r.evidence_excerpt,
      decision: r.decision || 'hold',
      seat: opts[0]?.seat ?? '',
      // 多专长 actor 不默认挑第一个；必须由使用者显式选择本次专长。
      specialty: firstSpecs.length === 1 ? firstSpecs[0] : '',
      revise: false,
    })
    setResult(null)
  }

  const submit = async (r: QueueRow) => {
    if (!mcpEnabled) {
      setResult({ error: '当前服务端未启用 MCP 凭证，无法写入。' })
      return
    }
    if (!identity) {
      onNeedCredential()
      setResult({ error: '未绑定 Studio MCP 凭证，请先绑定后再提交。', code: 'NO_TOKEN' })
      return
    }
    const opts = seatOptionsFor(r.tier)
    const seat = opts.find((o) => o.seat === draft.seat) ?? opts[0]
    if (!seat) {
      setResult({
        error: r.tier === 'capability'
          ? `当前凭证/actor 没有可用的 technical 写席位，无法核验${label(fw, 'review_tier', r.tier) || r.tier}。`
          : `当前凭证/actor 没有可用的 research 写席位，无法核验${label(fw, 'review_tier', r.tier) || r.tier}。`,
        code: 'FORBIDDEN_SEAT',
      })
      return
    }
    const specs = seat.specialties ?? []
    const specialty = seat.seat === 'technical'
      ? (specs.length <= 1 ? specs[0] ?? '' : (specs.includes(draft.specialty) ? draft.specialty : ''))
      : ''
    if (seat.seat === 'technical' && specs.length > 1 && !specialty) {
      setResult({ error: '当前 actor 的 technical 指派有多个专长，请选择本次核验专长。' })
      return
    }
    if (draft.decision === 'promote' && !draft.evidence_excerpt.trim()) {
      setResult({ error: '升级为 core 必须填写证据原文摘录。' })
      return
    }
    if (draft.decision === 'promote' && !draft.raw.trim()) {
      setResult({ error: '升级为 core 必须引用 raw 原件：可在下方直接捕获原文，或填写已有 raw_id。' })
      return
    }
    if (r.decision === 'promote' && draft.decision === 'promote' && !draft.revise) {
      setResult({ error: '该条已有 promote 核验结论；覆盖原结论必须勾选「修订（revise）」并附新 raw 与摘录。' })
      return
    }
    setBusy(true)
    const res = await studioCall<VerifyData>('studio_verify', {
      ref_id: r.ref_id,
      tier: r.tier,
      decision: draft.decision,
      raw: draft.raw.trim(),
      excerpt: draft.evidence_excerpt,
      seat: seat.seat,
      specialty,
      revise: draft.revise,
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

  const capabilityCount = data.queue.filter((r) => r.tier === 'capability').length
  const pendingCount = data.queue.filter((r) => !(r.decision || '').trim()).length
  const decidedCount = data.queue.length - pendingCount

  return (
    <div>
      <div className="toolbar">
        <input
          className="input"
          placeholder="搜索公司、能力、依赖内容、应查出处…"
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <select className="select" value={tier} onChange={(e) => setTier(e.target.value)}>
          <option value="all">全部知识层</option>
          <option value="capability">能力依赖</option>
          <option value="holder">能力持有</option>
          <option value="company">公司关系</option>
        </select>
        <select className="select" value={ev} onChange={(e) => setEv(e.target.value)}>
          <option value="all">全部证据等级</option>
          <option value="A">A 强制披露</option>
          <option value="B">B 公告/法说会</option>
          <option value="C">C 第三方数据</option>
        </select>
        <select
          className="select"
          value={minSubst}
          onChange={(e) => setMinSubst(Number(e.target.value))}
        >
          <option value={1}>不可替代性 ≥ 1 级</option>
          <option value={3}>≥ 3 级</option>
          <option value={4}>≥ 4 级</option>
          <option value={5}>仅 5 级</option>
        </select>
        <span className="count">
          {rows.length} / {data.queue.length} 条
        </span>
      </div>

      <div className="hint">
        按核验优先级排序：层权重 + 不可替代性 + 可核验性 + 下游可达封顶。
        <span>
          {' '}队列待核 {pendingCount} 条 / 已结论保留 {decidedCount} 条；已结论行的
          <code>reason</code> 为生成队列时的入队原因（发布快照已清空），不是实时欠账。
          原文证据链缺口请以总览「原文证据链覆盖」为准。
        </span>
        <details className="more">
          <summary>为什么这么排（公式与口径）</summary>
          <p>
            优先级 = 分层权重（能力依赖 +1000 / 能力持有 +500 / 公司关系 +0）+ 不可替代性 × 100 +
            可核验性（有强制披露 +60 / 需交叉推断 +30 / 无公开披露 +0）+ min(下游可达, 20)。
            <b>预算按稳定性分配</b>：能力依赖一次核验管多年，公司关系按季度变化且最易被公开信息覆盖；
            能力持有决定「某能力断供后谁能补位」，错一条传导就错一片，故排在能力依赖之后、公司关系之前。
            能力持有关系没有 subst_level，改用 role 折算——sole 错一条，
            该能力的单点判定整个翻转。下游可达封顶 20 只做同分排序——旧公式让链长当关键性，
            把无公开披露的私有公司顶到了最前面。
            {capabilityCount === 0 && ' 当前能力依赖为空，队列里只有公司关系。'}
          </p>
          {onOpenPriority && (
            <button className="linklike" onClick={onOpenPriority}>
              在「工作台 → 核验优先级」查看完整口径
            </button>
          )}
        </details>
        {!local && (
          <span> 当前为只读静态版本：核验录入需在本地 Studio 服务并绑定 MCP 凭证。</span>
        )}
        {local && !mcpEnabled && (
          <span> 本地服务未启用 MCP 凭证（mcp/auth.json），当前只读。</span>
        )}
        {local && mcpEnabled && !identity && (
          <span> 当前未绑定凭证：读页面保留；写入请点击右上角「绑定凭证」。</span>
        )}
      </div>

      {identity && mcpEnabled && (
        <div className="note-box identity-note">
          <strong>当前写身份</strong>
          <span>
            principal <code>{identity.principal}</code> · 可写席位{' '}
            {writableSeats(identity).length
              ? writableSeats(identity).map((w) => (w.seat === 'technical' ? '技术专家' : w.seat === 'research' ? '行研专家' : '宏观研究者')).join(' / ')
              : '无'}。核验人与复核人由服务端绑定已认证 principal，不再自填 actor / reviewer。
          </span>
        </div>
      )}

      {!openRow && (
        <WriteFeedback
          result={result}
          busy={busy}
          onRetryPublish={retryPublish}
          onNeedCredential={onNeedCredential}
        />
      )}

      <table className="table">
        <thead>
          <tr>
            <th>优先级</th>
            <th>知识层</th>
            <th>上游 → 下游</th>
            <th>依赖内容</th>
            <th>不可替代性</th>
            <th>可核验性</th>
            <th>证据</th>
            <th>应查出处</th>
            <th>结论</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const links = evidenceByJudgment.get(keyOf(r)) ?? []
            return (
            <Fragment key={keyOf(r)}>
              <tr
                className={open === keyOf(r) ? 'row open' : 'row'}
                onClick={() => toggle(r)}
              >
                <td className="num">{r.priority}</td>
                <td>
                  <span className={`layer layer-${r.tier}`}>
                    {label(fw, 'review_tier', r.tier) || r.tier}
                  </span>
                  {r.reason === 'expired' && !(r.decision || '').trim() && (
                    <span className="expired">{label(fw, 'queue_reason', 'expired')}</span>
                  )}
                </td>
                <td>
                  {nameOf.get(r.src) ?? r.src} <span className="arrow">→</span>{' '}
                  {nameOf.get(r.dst) ?? r.dst}
                </td>
                <td>{r.item}</td>
                <td>
                  {r.subst_level ? (
                    <>
                      <span className={`lv lv${r.subst_level}`}>{r.subst_level} 级</span>
                      <span className="lv-meaning">{substMeaning(fw, r.subst_level)}</span>
                    </>
                  ) : (
                    <span className="lv-meaning">按 role 计分</span>
                  )}
                </td>
                <td className={r.verifiability ? '' : 'dim'}>
                  {r.verifiability ? label(fw, 'verifiability', r.verifiability) : '未登记'}
                </td>
                <td>
                  <span className={`ev ev${r.evidence}`}>{r.evidence}</span>
                </td>
                <td className="dim">{r.source_expect || '（未写）'}</td>
                <td>
                  {r.decision ? (
                    <>
                      <span className={`dec dec-${r.decision}`}>{r.decision}</span>
                      {links.length > 0 ? (
                        <span className="dim"> · 原文链 {links.length}</span>
                      ) : (
                        <span className="expired"> · 缺原文链</span>
                      )}
                    </>
                  ) : (
                    <span className="dim">待核</span>
                  )}
                </td>
              </tr>
              {open === keyOf(r) && (
                <tr key={`${keyOf(r)}-detail`} className="detail-row">
                  <td colSpan={9}>
                    <div className="detail">
                      <div className="detail-head">
                        <code>
                          {label(fw, 'review_tier', r.tier)} · {r.ref_id}
                        </code>
                        <span>
                          {nameOf.get(r.src) ?? r.src} → {nameOf.get(r.dst) ?? r.dst}：{r.item}
                        </span>
                      </div>
                      {(() => {
                        if (links.length === 0) return null
                        return (
                          <div className="evidence-inline">
                            <div className="evidence-inline-title">
                              已登记证据链（{links.length} 条 raw 原件）
                            </div>
                            {links.map((l, i) => {
                              const raw = rawById.get(l.raw_id)
                              return (
                                <div className="evidence-inline-row" key={`${l.raw_id}-${i}`}>
                                  <div className="evidence-inline-head">
                                    <code>{l.raw_id}</code>
                                    {raw?.integrity === 'ok' ? (
                                      <span className="tag-ok">原件校验通过</span>
                                    ) : raw ? (
                                      <span className="tag-danger">原件校验失败</span>
                                    ) : (
                                      <span className="tag-danger">当前环境缺少原件</span>
                                    )}
                                    <span className="dim">
                                      {l.verified_at} · {l.reviewer} · {l.seat}
                                    </span>
                                    <button
                                      type="button"
                                      className="btn ghost sm"
                                      onClick={() => onOpenRaw?.(l.raw_id)}
                                    >
                                      查看原件
                                    </button>
                                  </div>
                                  <blockquote className="raw-excerpt">{l.excerpt}</blockquote>
                                </div>
                              )
                            })}
                          </div>
                        )
                      })()}

                      {!identity && mcpEnabled && (
                        <div className="note-box warn">
                          <strong>只读查看</strong>
                          <span>
                            核验、修订与原文捕获需要绑定 Studio MCP 凭证；凭证决定 principal 与可写席位，
                            服务端再按运行期 actor 指派和席位职责矩阵校验。
                          </span>
                          <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
                        </div>
                      )}

                      <CaptureForm
                        identity={identity}
                        mcpEnabled={mcpEnabled}
                        onNeedCredential={onNeedCredential}
                        preferredSeat={r.tier === 'capability' ? 'technical' : 'research'}
                        onCaptured={(rawId) => {
                          if (rawId) setDraft((prev) => ({ ...prev, raw: rawId }))
                          void onSaved()
                        }}
                        compact
                      />

                      <label className="field">
                        <span>raw 原件编号（promote / revise 必填；可先在上方捕获，摘录须能在原件中找到）</span>
                        <input
                          disabled={!identity || !mcpEnabled || busy}
                          value={draft.raw}
                          onChange={(e) => setDraft({ ...draft, raw: e.target.value })}
                          placeholder="R-0123456789abcdef"
                          list="raw-id-options"
                        />
                        <datalist id="raw-id-options">
                          {data.evidence.raws.map((raw) => (
                            <option key={raw.id} value={raw.id}>
                              {raw.captured_by} · {raw.captured_at.replace('T', ' ').slice(0, 16)} ·{' '}
                              {raw.source}
                            </option>
                          ))}
                        </datalist>
                      </label>
                      <label className="field">
                        <span>证据原文摘录（升级为 core / 修订必填）</span>
                        <textarea
                          rows={3}
                          disabled={!identity || !mcpEnabled || busy}
                          value={draft.evidence_excerpt}
                          onChange={(e) =>
                            setDraft({ ...draft, evidence_excerpt: e.target.value })
                          }
                          placeholder="粘贴披露原文，例如：NVIDIA 10-K FY2025：'TSMC manufactures substantially all of our wafers…'"
                        />
                      </label>
                      <div className="field-row">
                        <label className="field">
                          <span>席位（受凭证席位 ∩ actor 指派约束）</span>
                          <select
                            disabled={!identity || !mcpEnabled || busy || seatOptionsFor(r.tier).length <= 1}
                            value={activeSeat?.seat ?? ''}
                            onChange={(e) => {
                              const next = seatOptionsFor(r.tier).find((o) => o.seat === e.target.value)
                              setDraft({
                                ...draft,
                                seat: e.target.value,
                                specialty: next?.specialties?.[0] ?? '',
                              })
                            }}
                          >
                            {seatOptionsFor(r.tier).length === 0 && <option value="">无可用席位</option>}
                            {seatOptionsFor(r.tier).map((o) => (
                              <option key={o.seat} value={o.seat}>
                                {o.seat === 'technical' ? '技术专家' : '行研专家'}
                              </option>
                            ))}
                          </select>
                        </label>
                        {activeSeat?.seat === 'technical' && seatSpecs.length > 1 && (
                          <label className="field">
                            <span>专长 specialty（多专长 actor 必填）</span>
                            <select
                              disabled={!identity || !mcpEnabled || busy}
                              value={activeSpecialty}
                              onChange={(e) => setDraft({ ...draft, specialty: e.target.value })}
                            >
                              <option value="">选择专长…</option>
                              {seatSpecs.map((s) => (
                                <option key={s} value={s}>{s}</option>
                              ))}
                            </select>
                          </label>
                        )}
                        <label className="field">
                          <span>结论</span>
                          <select
                            disabled={!identity || !mcpEnabled || busy}
                            value={draft.decision}
                            onChange={(e) => setDraft({ ...draft, decision: e.target.value })}
                          >
                            <option value="hold">hold 暂缓</option>
                            <option value="promote">promote 升级为 core</option>
                            <option value="reject">reject 证据不成立</option>
                          </select>
                        </label>
                      </div>
                      {r.decision === 'promote' && (
                        <label className="check">
                          <input
                            type="checkbox"
                            checked={draft.revise}
                            disabled={!identity || !mcpEnabled || busy}
                            onChange={(e) => setDraft({ ...draft, revise: e.target.checked })}
                          />
                          修订已有 promote 结论（revise=true；保留旧摘录并追加新 raw 证据链，须附新摘录）
                        </label>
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
                          disabled={!identity || !mcpEnabled || busy || seatOptionsFor(r.tier).length === 0}
                          onClick={() => void submit(r)}
                        >
                          {busy ? '保存中…' : '保存'}
                        </button>
                        <button className="btn ghost" onClick={() => setOpen(null)}>
                          关闭
                        </button>
                        {(!identity || !mcpEnabled) && (
                          <span className="dim">绑定凭证并可写后保存；当前只读</span>
                        )}
                      </div>
                    </div>
                  </td>
                </tr>
              )}
            </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
