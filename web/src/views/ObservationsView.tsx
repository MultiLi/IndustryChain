import { useMemo, useState } from 'react'
import { label } from '../types'
import type { Dataset, StateGroup, StateVar } from '../types'
import {
  assumptionSearchText, buildRefNames, predictionSearchText, stateVarSearchText,
} from '../tech'
import { AssumptionCard, PredictionCard, StateVarRow } from './TechCards'

interface ObsGroup {
  key: string
  type: 'capability' | 'node'
  id: string
  name: string
  layerLabel: string
  vars: StateVar[]
}

export default function ObservationsView({
  data, onOpenCapability,
}: {
  data: Dataset
  onOpenCapability: (id: string) => void
}) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [side, setSide] = useState<'all' | 'capability' | 'node'>('all')

  const capsById = useMemo(() => new Map(data.capabilities.map((c) => [c.id, c])), [data])
  const refNames = useMemo(() => buildRefNames(data, fw), [data, fw])

  const groups = useMemo<ObsGroup[]>(() => {
    const out: ObsGroup[] = []
    for (const c of data.capabilities) {
      const vars = data.stateVars.filter(
        (v) => v.target_type === 'capability' && v.target_id === c.id,
      )
      if (vars.length === 0) continue
      const layerLabel = label(fw, 'layer', c.layer) || c.layer
      const kindLabel = label(fw, 'capability_kind', c.kind) || c.kind
      out.push({
        key: `capability:${c.id}`,
        type: 'capability',
        id: c.id,
        name: c.name_zh || c.name || c.id,
        layerLabel: kindLabel && kindLabel !== layerLabel ? `${layerLabel} · ${kindLabel}` : layerLabel,
        vars,
      })
    }
    for (const n of data.nodes) {
      const vars = data.stateVars.filter(
        (v) => v.target_type === 'node' && v.target_id === n.id,
      )
      if (vars.length === 0) continue
      out.push({
        key: `node:${n.id}`,
        type: 'node',
        id: n.id,
        name: n.name_zh || n.name || n.id,
        layerLabel: label(fw, 'layer', n.layer) || n.layer,
        vars,
      })
    }
    return out
  }, [data, fw])

  const kw = q.trim().toLowerCase()
  const conflictsByTarget = useMemo(() => {
    const m = new Map<string, StateGroup[]>()
    for (const sg of data.stateGroups ?? []) {
      if (!sg.multi_valued) continue
      const arr = m.get(sg.target_id) ?? []
      arr.push(sg)
      m.set(sg.target_id, arr)
    }
    return m
  }, [data.stateGroups])
  const totalCapVars = data.stateVars.filter((v) => v.target_type === 'capability').length
  const totalNodeVars = data.stateVars.filter((v) => v.target_type === 'node').length

  const visibleGroups = useMemo(
    () =>
      groups
        .filter((g) => side === 'all' || g.type === side)
        .map((g) => ({
          ...g,
          vars: g.vars.filter((v) => !kw || stateVarSearchText(v, g.name).includes(kw)),
        }))
        .filter((g) => g.vars.length > 0),
    [groups, side, kw],
  )
  const visibleVarCount = visibleGroups.reduce((n, g) => n + g.vars.length, 0)

  const visibleAssumptions = useMemo(
    () => data.assumptions.filter((a) => !kw || assumptionSearchText(a).includes(kw)),
    [data.assumptions, kw],
  )
  const visiblePredictions = useMemo(
    () => data.predictions.filter((p) => !kw || predictionSearchText(p).includes(kw)),
    [data.predictions, kw],
  )

  return (
    <div className="learn-library obs-page">
      <section className="learn-hero card">
        <div className="learn-hero-copy">
          <div className="learn-kicker">OBSERVE · 状态观测</div>
          <h2>用观测更新判断：先看口径，再看变化与承重假设</h2>
          <p>状态观测记录能改变判断的指标与状态——不同口径分列保留、不合并、不取平均；承重假设写明它在什么情况下会被推翻，可证伪预测写明判定口径与证伪条件。这里只做原样呈现与归组，不改写专家结论。</p>
          <div className="learn-hero-stats">
            <span>
              <b>{data.stateVars.length}</b>条状态观测
            </span>
            <span>
              能力侧 <b>{totalCapVars}</b> · 公司侧 <b>{totalNodeVars}</b>
            </span>
            <span>
              <b>{data.assumptions.length}</b>条承重假设
            </span>
            <span>
              <b>{data.predictions.length}</b>条可证伪预测
            </span>
          </div>
        </div>
        <div className="learn-continue">
          <div className="learn-continue-label">口径提醒</div>
          <ul className="tech-howto-list">
            <li>同一目标的同一指标可能有多条观测：<strong>口径不同不能相加、也不能平均</strong>。</li>
            <li>占比类要看分母口径（投片 / 位元 / 收入）；每条原始备注保留来源与口径冲突。</li>
            <li>状态观测是<strong>信息层</strong>，只用于更新判断，不直接改能力依赖的结构。</li>
          </ul>
        </div>
      </section>

      <div className="learn-toolbar">
        <input
          className="input"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜一条观测或假设：目标、指标、口径或来源…"
        />
        <div className="chips">
          {(['all', 'capability', 'node'] as const).map((s) => (
            <button
              key={s}
              className={side === s ? 'chip learn-cat on' : 'chip learn-cat'}
              onClick={() => setSide(s)}
            >
              {s === 'all' ? '全部目标' : s === 'capability' ? '能力侧' : '公司侧'}
              <em>{s === 'all' ? data.stateVars.length : s === 'capability' ? totalCapVars : totalNodeVars}</em>
            </button>
          ))}
        </div>
      </div>

      <section className="obs-section">
        <div className="kn-section-head">
          <div>
            <h2>状态观测 · 指标与口径</h2>
            <p>按目标归组；每条都有日期、口径、证据等级与原始备注，底部署名指标编号便于反查。</p>
          </div>
          <span className="count">{visibleVarCount} / {data.stateVars.length} 条</span>
        </div>
        {visibleGroups.length === 0 ? (
          <p className="hint">没有匹配的状态观测。换成「良率」「产能」「交期」等指标名试试。</p>
        ) : (
          <div className="obs-groups">
            {visibleGroups.map((g) => (
              <article className="obs-group card" key={g.key}>
                <header className="obs-group-head">
                  <span className="kn-layer-tag">{g.layerLabel}</span>
                  <h3>{g.name}</h3>
                  <code className="dim">{g.id}</code>
                  <span className="count">{g.vars.length} 条</span>
                  {g.type === 'capability' && (
                    <button className="btn ghost sm" onClick={() => onOpenCapability(g.id)}>
                      能力档案 →
                    </button>
                  )}
                </header>
                {(() => {
                  const conflicts = (conflictsByTarget.get(g.id) ?? [])
                    .filter((sg) => sg.rows.some((r) => r.target_type === g.type))
                  if (conflicts.length === 0) return null
                  return (
                    <div className="note-box warn obs-conflict">
                      <strong>同口径多值冲突（{conflicts.length} 组，待判不自动合并）</strong>
                      {conflicts.map((sg) => (
                        <span key={`${sg.var}:${sg.basis}`} className="obs-conflict-item">
                          {label(fw, 'state_var', sg.var) || sg.var} · 口径{' '}
                          <code>{sg.basis || '（未登记）'}</code>：
                          {sg.rows.map((r) => `${r.value}${r.unit || ''}`).join(' / ')}
                          <em>（同口径多值，不能相加或平均，待所属席位判定或修订）</em>
                        </span>
                      ))}
                    </div>
                  )
                })()}
                <div className="obs-rows">
                  {g.vars.map((v) => (
                    <StateVarRow key={v.id} v={v} fw={fw} />
                  ))}
                </div>
              </article>
            ))}
          </div>
        )}
      </section>

      <section className="obs-section">
        <div className="kn-section-head">
          <div>
            <h2>承重假设 · 什么情况下会被推翻</h2>
            <p>技术路线切换是唯一能一次性作废积累的事件；每条假设都列出破除条件与值得盯住的信号。</p>
          </div>
          <span className="count">{visibleAssumptions.length} / {data.assumptions.length} 条</span>
        </div>
        {visibleAssumptions.length === 0 ? (
          <p className="hint">没有匹配的承重假设。</p>
        ) : (
          <div className="asm-grid">
            {visibleAssumptions.map((a) => (
              <AssumptionCard
                key={a.id}
                a={a}
                fw={fw}
                capsById={capsById}
                refNames={refNames}
                onOpenCapability={onOpenCapability}
              />
            ))}
          </div>
        )}
      </section>

      <section className="obs-section">
        <div className="kn-section-head">
          <div>
            <h2>可证伪预测 · 写明到期与证伪条件</h2>
            <p>没有证伪条件的预测不是预测，是立场。每条都可在到期日按同一口径判定对错。</p>
          </div>
          <span className="count">{visiblePredictions.length} / {data.predictions.length} 条</span>
        </div>
        {visiblePredictions.length === 0 ? (
          <p className="hint">没有匹配的预测。</p>
        ) : (
          <div className="asm-grid">
            {visiblePredictions.map((p) => (
              <PredictionCard
                key={p.id}
                p={p}
                fw={fw}
                capsById={capsById}
                refNames={refNames}
                onOpenCapability={onOpenCapability}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
