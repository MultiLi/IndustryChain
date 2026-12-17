import { label } from '../types'
import type { Assumption, Capability, Framework, Prediction, StateVar } from '../types'
import { splitRefs } from '../tech'

function safeHttpUrl(url: string): string {
  return /^https?:\/\//i.test(url) ? url : ''
}

/** 一条状态观测：指标 + 数值 + 单位 + 口径 + 日期 + 证据等级 + 原始备注。 */
export function StateVarRow({ v, fw }: { v: StateVar; fw: Framework }) {
  const varLabel = label(fw, 'state_var', v.var) || v.var
  const basisLabel = v.basis ? label(fw, 'state_basis', v.basis) || v.basis : ''
  const url = safeHttpUrl(v.source_url)
  return (
    <div className="obs-row">
      <div className="obs-main">
        <span className="obs-var">{varLabel}</span>
        <span className="obs-value">{v.value}</span>
        {v.unit && <span className="obs-unit">{v.unit}</span>}
        {v.basis && (
          <span className="obs-basis" title="口径：这个数在数什么；不同口径的数字不能相加或取平均">
            口径 · {basisLabel}
          </span>
        )}
        <span className={`ev ev${v.evidence}`} title={label(fw, 'evidence', v.evidence)}>
          {v.evidence}
        </span>
        <span className="obs-date">{v.date}</span>
      </div>
      {v.note && <p className="obs-note">{v.note}</p>}
      <div className="obs-foot">
        <code>{v.id}</code>
        {url && (
          <a href={url} target="_blank" rel="noreferrer noopener" title={v.source_url}>
            来源原文 ↗
          </a>
        )}
      </div>
    </div>
  )
}

/** 引用 id 渲染成人读 chip；能力 id 可点击进入能力档案。 */
export function RefChips({
  refs, capsById, refNames, onOpenCapability,
}: {
  refs: string[]
  capsById: Map<string, Capability>
  refNames: Record<string, string>
  onOpenCapability: (id: string) => void
}) {
  if (refs.length === 0) return null
  return (
    <div className="tech-refs">
      {refs.map((r, i) => {
        const cap = capsById.get(r)
        const text = cap ? cap.name_zh || cap.name || r : refNames[r] ?? r
        return cap ? (
          <button
            key={`${r}-${i}`}
            className="tech-ref clickable"
            title={`${r} · 打开能力档案`}
            onClick={() => onOpenCapability(r)}
          >
            {text}
          </button>
        ) : (
          <span key={`${r}-${i}`} className="tech-ref" title={r}>
            {text}
          </span>
        )
      })}
    </div>
  )
}

export function AssumptionCard({
  a, fw, capsById, refNames, onOpenCapability,
}: {
  a: Assumption
  fw: Framework
  capsById: Map<string, Capability>
  refNames: Record<string, string>
  onOpenCapability: (id: string) => void
}) {
  const status = a.status || 'standing'
  const refs = splitRefs(a.depends_on_refs)
  return (
    <article className={`asm-card asm-${status}`}>
      <div className="asm-top">
        <code className="asm-id">{a.id}</code>
        <span className="mini">{label(fw, 'tier_basis', a.tier) || a.tier}</span>
        <span className={`asm-status ${status}`}>
          {label(fw, 'assumption_status', status) || status}
        </span>
        <span className="dim asm-date">
          {a.last_reviewed ? `复核 ${a.last_reviewed}` : '尚未复核'}
        </span>
      </div>
      <h4 className="asm-statement">{a.statement}</h4>
      <div className="asm-field">
        <span className="asm-label">什么情况下会被推翻</span>
        <p>{a.breaks_if}</p>
      </div>
      {a.watch_signals && (
        <div className="asm-field">
          <span className="asm-label">盯住这些信号</span>
          <p>{a.watch_signals}</p>
        </div>
      )}
      {a.note && <p className="asm-note">{a.note}</p>}
      {refs.length > 0 && (
        <div className="asm-deps">
          <span className="asm-label">依赖的观察 / 判断</span>
          <RefChips
            refs={refs}
            capsById={capsById}
            refNames={refNames}
            onOpenCapability={onOpenCapability}
          />
        </div>
      )}
    </article>
  )
}

export function PredictionCard({
  p, fw, capsById, refNames, onOpenCapability,
}: {
  p: Prediction
  fw: Framework
  capsById: Map<string, Capability>
  refNames: Record<string, string>
  onOpenCapability: (id: string) => void
}) {
  const status = p.status || 'open'
  const refs = splitRefs(p.basis_refs)
  return (
    <article className={`asm-card pred-${status}`}>
      <div className="asm-top">
        <code className="asm-id">{p.id}</code>
        <span className="mini">{label(fw, 'tier_basis', p.tier_basis) || p.tier_basis}</span>
        <span className={`pred-status ${status}`}>
          {label(fw, 'prediction_status', status) || status}
        </span>
        <span className="dim asm-date">到期 {p.horizon_date}</span>
        <span className="dim asm-date">
          置信 · {label(fw, 'confidence', p.confidence) || p.confidence}
        </span>
      </div>
      <h4 className="asm-statement">{p.claim}</h4>
      {p.trigger && (
        <div className="asm-field">
          <span className="asm-label">观察起点 / 触发条件</span>
          <p>{p.trigger}</p>
        </div>
      )}
      <div className="asm-field">
        <span className="asm-label">传导机制与判定口径</span>
        <p>{p.mechanism}</p>
      </div>
      <div className="asm-field asm-falsifier">
        <span className="asm-label">证伪条件</span>
        <p>{p.falsifier}</p>
      </div>
      {(p.resolved_at || p.outcome) && (
        <p className="asm-note">
          结果：{p.resolved_at || '—'} · {p.outcome || '—'}
          {p.postmortem ? ` · ${p.postmortem}` : ''}
        </p>
      )}
      {refs.length > 0 && (
        <div className="asm-deps">
          <span className="asm-label">依据的观察 / 判断</span>
          <RefChips
            refs={refs}
            capsById={capsById}
            refNames={refNames}
            onOpenCapability={onOpenCapability}
          />
        </div>
      )}
    </article>
  )
}
