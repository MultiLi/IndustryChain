import { useMemo, useState } from 'react'
import { saveReview } from '../data'
import type { Dataset, JudgmentTarget, ReviewScope, ReviewVerdict } from '../types'
import { label } from '../types'

interface Props {
  data: Dataset
  local: boolean
  onSaved: () => Promise<void>
}

/**
 * 复核覆盖：承重目标需 ≥2 个不同 scope 且含 structural。
 * 列表只展示对象、承重原因与 scope 缺口；原 verdict / 摘录不在任务行里展示，
 * 复核人应独立阅读原文后再提交。完整复核台账在页面底部。
 */
export default function ReviewView({ data, local, onSaved }: Props) {
  const fw = data.framework
  const sum = data.judgment.summary
  const [open, setOpen] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [draft, setDraft] = useState({
    seat: 'research',
    scope: 'evidence' as ReviewScope,
    verdict: 'uphold' as ReviewVerdict,
    reviewer: '',
    actor: '',
    specialty: '',
    reason: '',
  })

  const tasks = useMemo(
    () =>
      data.judgment.targets
        .filter((t) => t.missing_scopes.length > 0)
        .sort(
          (a, b) =>
            Number(b.weight_bearing) - Number(a.weight_bearing) ||
            b.weight_reasons.length - a.weight_reasons.length ||
            a.tier.localeCompare(b.tier) ||
            a.ref_id.localeCompare(b.ref_id),
        ),
    [data.judgment.targets],
  )
  const recent = useMemo(
    () => [...data.reviews].sort((a, b) => b.reviewed_at.localeCompare(a.reviewed_at)).slice(0, 30),
    [data.reviews],
  )

  const keyOf = (t: JudgmentTarget) => `${t.tier}:${t.ref_id}`
  const nameOf = useMemo(() => {
    const m = new Map<string, string>()
    for (const n of data.nodes) m.set(n.id, n.name_zh || n.name)
    for (const c of data.capabilities) m.set(c.id, c.name_zh || c.name)
    return m
  }, [data.nodes, data.capabilities])

  const toggle = (t: JudgmentTarget) => {
    const k = keyOf(t)
    if (open === k) {
      setOpen(null)
      return
    }
    setOpen(k)
    setMsg('')
    const needStructural = t.missing_scopes.includes('structural')
    setDraft({
      seat: needStructural ? 'macro' : 'research',
      scope: needStructural ? 'structural' : 'evidence',
      verdict: 'uphold',
      reviewer: '',
      actor: '',
      specialty: '',
      reason: '',
    })
  }

  const submit = async (t: JudgmentTarget) => {
    if (!draft.reviewer.trim() || !draft.reason.trim() || !draft.actor.trim()) {
      setMsg('复核人、运行期 actor_id 与理由必填。')
      return
    }
    if (draft.scope === 'technical' && !draft.specialty.trim()) {
      setMsg('technical scope 必须填写专长 specialty（例如 memory / foundry）。')
      return
    }
    setBusy(true)
    const res = await saveReview({
      ref_id: t.ref_id,
      tier: t.tier,
      seat: draft.seat,
      scope: draft.scope,
      verdict: draft.verdict,
      reviewer: draft.reviewer,
      actor: draft.actor,
      specialty: draft.specialty,
      reason: draft.reason,
    })
    setBusy(false)
    if (!res.ok) {
      setMsg(`复核写入失败：${res.error}`)
      return
    }
    setOpen(null)
    await onSaved()
  }

  return (
    <>
      <div className="note-box">
        <strong>复核不是独立席位，是带 scope 的盲态独立再取证</strong>
        <span>
          证据核对（evidence）由技术/行研/大模型+算力兼任；技术判断（technical）由技术类专家且需领域；
          结构自洽（structural）仅宏观研究者。复核 append-only，不改原核验结论；
          复核人不得是原结论作者（同 actor_id 或同 reviewer 标识都会被拒）。
          任务行不展示原 verdict / 摘录；请独立读原文后再提交。
          复核欠账为 0 只表示承重目标的 scope 覆盖齐全，不代表全部判断已绑定原文证据链；
          原文证据链缺口见总览「原文证据链覆盖」。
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
        <p className="hint">当前为只读模式：页面可查复核覆盖；写入需在本地运行 ic serve 并以可写环境启动。</p>
      )}

      <h2>待补复核缺口（{tasks.length}）</h2>
      {tasks.length === 0 ? (
        <p className="hint">当前没有缺失 scope 的目标。</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>优先级</th>
              <th>知识层</th>
              <th>对象</th>
              <th>承重原因</th>
              <th>已有 scope</th>
              <th>缺口</th>
            </tr>
          </thead>
          <tbody>
            {tasks.map((t) => {
              const k = keyOf(t)
              const srcName = nameOf.get(t.src) ?? t.src
              const dstName = nameOf.get(t.dst) ?? t.dst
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
                    </span>
                  </td>
                  <td>
                    <code>{t.ref_id}</code> {t.item || `${srcName} → ${dstName}`}
                    {t.item && (
                      <div className="dim">
                        {srcName} → {dstName}
                      </div>
                    )}
                  </td>
                  <td>{t.weight_reasons.join(' / ') || '—'}</td>
                  <td>{t.scopes.length ? t.scopes.join(' / ') : '无'}</td>
                  <td>{t.missing_scopes.join(' / ')}</td>
                </tr>,
                open === k && (
                  <tr key={`${k}-form`} className="detail-row">
                    <td colSpan={6}>
                      <div className="detail">
                        <div className="detail-head">
                          <code>
                            {t.tier} · {t.ref_id}
                          </code>
                          <span>盲态复核：不先看原 verdict / note / 摘录</span>
                        </div>
                        <div className="field-row">
                          <label className="field">
                            <span>席位</span>
                            <select
                              disabled={!local}
                              value={draft.seat}
                              onChange={(e) => setDraft({ ...draft, seat: e.target.value })}
                            >
                              <option value="technical">技术专家</option>
                              <option value="llm_compute">大模型+算力专家</option>
                              <option value="research">行研专家</option>
                              <option value="macro">宏观研究者</option>
                            </select>
                          </label>
                          <label className="field">
                            <span>Scope</span>
                            <select
                              disabled={!local}
                              value={draft.scope}
                              onChange={(e) =>
                                setDraft({ ...draft, scope: e.target.value as ReviewScope })
                              }
                            >
                              <option value="evidence">evidence · 一手核对</option>
                              <option value="technical">technical · 技术判断</option>
                              <option value="structural">structural · 结构自洽</option>
                            </select>
                          </label>
                          <label className="field">
                            <span>复核结论</span>
                            <select
                              disabled={!local}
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
                        </div>
                        <div className="field-row">
                          <label className="field">
                            <span>复核人</span>
                            <input
                              disabled={!local}
                              value={draft.reviewer}
                              onChange={(e) => setDraft({ ...draft, reviewer: e.target.value })}
                            />
                          </label>
                          <label className="field">
                            <span>运行期 actor_id（独立于作者；由管理员指派）</span>
                            <input
                              disabled={!local}
                              value={draft.actor}
                              placeholder="reviewer / research-2 …"
                              onChange={(e) => setDraft({ ...draft, actor: e.target.value })}
                            />
                          </label>
                          <label className="field">
                            <span>专长 specialty（technical scope 必填）</span>
                            <input
                              disabled={!local}
                              value={draft.specialty}
                              placeholder="memory / foundry / equipment …"
                              onChange={(e) => setDraft({ ...draft, specialty: e.target.value })}
                            />
                          </label>
                        </div>
                        <label className="field">
                          <span>复核理由与依据（必填）</span>
                          <textarea
                            rows={3}
                            disabled={!local}
                            value={draft.reason}
                            onChange={(e) => setDraft({ ...draft, reason: e.target.value })}
                          />
                        </label>
                        {msg && <p className="err">{msg}</p>}
                        <div className="actions">
                          <button
                            className="btn"
                            disabled={!local || busy}
                            onClick={() => submit(t)}
                          >
                            {busy ? '保存中…' : '提交复核'}
                          </button>
                          <button className="btn ghost" onClick={() => setOpen(null)}>
                            关闭
                          </button>
                          {!local && <span className="dim">只读模式不可保存</span>}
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

      <h2>复核台账（最近 {recent.length} 条）</h2>
      {recent.length === 0 ? (
        <p className="hint">尚无复核记录。</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>日期</th>
              <th>对象</th>
              <th>Scope</th>
              <th>结论</th>
              <th>复核人</th>
              <th>理由</th>
            </tr>
          </thead>
          <tbody>
            {recent.map((r) => (
              <tr key={r.id}>
                <td className="dim">{r.reviewed_at}</td>
                <td>
                  <code>{r.ref_id}</code>
                </td>
                <td>{r.scope}</td>
                <td>
                  <span className={`dec dec-${r.verdict}`}>{r.verdict}</span>
                </td>
                <td>
                  {r.reviewer}
                  {r.reviewer_domain ? ` · ${r.reviewer_domain}` : ''}
                </td>
                <td>{r.reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
