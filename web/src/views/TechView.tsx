import { useMemo, useState } from 'react'
import { label, substMeaning } from '../types'
import type { Dataset, Framework } from '../types'
import {
  buildTechDependencies, sortTechDependencies, techDependencySearchText,
} from '../tech'
import type { TechDependency } from '../tech'

const LEVELS = [5, 4, 3, 2, 1]

const LEVEL_HINT: Record<number, string> = {
  5: '没有已登记的替代能力，断供即没有第二来源。',
  4: '可以做第二来源，但认证与扩产周期以年计。',
  3: '存在替代路线，但切换需要 6–24 个月。',
  2: '多供应商，切换约 3–6 个月。',
  1: '商品化供应。',
}

function DependencyCard({
  d, fw, onOpenCapability,
}: {
  d: TechDependency
  fw: Framework
  onOpenCapability: (id: string) => void
}) {
  const e = d.edge
  const isSub = e.relation !== 'requires'
  const subst = e.subst_level
  const lead = Number(e.lead_time_months || 0)
  const alt = (e.alt_capabilities || '').trim()
  return (
    <article className={`tech-card${e.bucket === 'provisional' ? ' provisional' : ''}${isSub ? ' alt' : ''}`}>
      <div className="tech-card-top">
        {isSub ? (
          <span className="tech-rel-alt">{label(fw, 'relation', e.relation) || e.relation}</span>
        ) : (
          <span className={`lv lv${subst}`} title={substMeaning(fw, subst)}>
            {subst} 级 · {substMeaning(fw, subst)}
          </span>
        )}
        {isSub && subst > 0 && <span className={`lv lv${subst}`}>{subst} 级</span>}
        <span className={`ev ev${e.evidence}`} title={label(fw, 'evidence', e.evidence)}>
          {e.evidence}
        </span>
        {e.bucket === 'core' ? (
          <span className="kn-verified">已核验 {e.last_verified}</span>
        ) : (
          <span className="tech-pending">待核验</span>
        )}
      </div>

      <h3 className="tech-card-title">{e.item}</h3>

      <div className="tech-chain">
        <button
          className="tech-cap-link"
          title={`${e.src} · 打开能力档案`}
          onClick={() => onOpenCapability(e.src)}
        >
          {d.srcName}
        </button>
        <span className="tech-chain-arrow">{isSub ? '可替代部分' : '→'}</span>
        <button
          className="tech-cap-link dst"
          title={`${e.dst} · 打开能力档案`}
          onClick={() => onOpenCapability(e.dst)}
        >
          {d.dstName}
        </button>
      </div>

      <div className="tech-specs">
        <div className="tech-spec">
          <span className="tech-spec-k">{d.srcName} · 规格</span>
          <p>{d.src?.spec || <span className="dim">未登记规格</span>}</p>
        </div>
        <div className="tech-spec">
          <span className="tech-spec-k">{d.dstName} · 规格</span>
          <p>{d.dst?.spec || <span className="dim">未登记规格</span>}</p>
        </div>
      </div>

      {d.note && (
        <p className="tech-note">
          <span>专家解读</span>
          {d.note}
        </p>
      )}

      <div className="tech-foot">
        {lead > 0 && (
          <span className="tech-metric">
            <b>{lead}</b> 个月 · 交付/扩产周期
          </span>
        )}
        {alt && <span className="tech-alt">已登记替代能力：{alt}</span>}
        {(!d.src || !d.dst) && <span className="dim">端点能力缺失</span>}
      </div>
    </article>
  )
}

export default function TechView({
  data,
  onOpenCapability,
  onOpenObservations,
}: {
  data: Dataset
  onOpenCapability: (id: string) => void
  onOpenObservations: () => void
}) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [level, setLevel] = useState<'all' | number | 'substitutes'>('all')

  const deps = useMemo(() => sortTechDependencies(buildTechDependencies(data)), [data])
  const search = useMemo(
    () => new Map(deps.map((d) => [d.edge.id, techDependencySearchText(d)])),
    [deps],
  )
  const requires = useMemo(() => deps.filter((d) => d.edge.relation === 'requires'), [deps])
  const substitutes = useMemo(() => deps.filter((d) => d.edge.relation !== 'requires'), [deps])
  const levelCount = useMemo(() => {
    const m = new Map<number, number>()
    for (const d of requires) m.set(d.edge.subst_level, (m.get(d.edge.subst_level) ?? 0) + 1)
    return m
  }, [requires])
  const highBarrier = requires.filter((d) => d.edge.subst_level >= 4).length
  const specCount = data.capabilities.filter((c) => !!c.spec).length

  const kw = q.trim().toLowerCase()
  const matched = useMemo(
    () =>
      deps.filter((d) => {
        if (level === 'substitutes' && d.edge.relation === 'requires') return false
        if (typeof level === 'number' && (d.edge.relation !== 'requires' || d.edge.subst_level !== level)) {
          return false
        }
        if (!kw) return true
        return search.get(d.edge.id)?.includes(kw) ?? false
      }),
    [deps, level, kw, search],
  )
  const groupOf = (l: number) =>
    matched.filter((d) => d.edge.relation === 'requires' && d.edge.subst_level === l)
  const matchedSubs = matched.filter((d) => d.edge.relation !== 'requires')
  const hasKeyword = kw.length > 0

  return (
    <div className="learn-library tech-page">
      <section className="learn-hero card">
        <div className="learn-hero-copy">
          <div className="learn-kicker">TECH · 关键技术</div>
          <h2>把能力依赖里的关键技术拎出来</h2>
          <p>
            能力依赖不是抽象的箭头：每条边都指向一项具体的关键技术——EUV 多层膜反射镜组、ABF 绝缘膜、2.5D 先进封装（CoWoS）、HBM 逻辑 base die、电力供应。这里按不可替代性把技术条目拎出来，和它两端的<b>能力规格</b>、<b>专家解读</b>、<b>交付/扩产周期</b>放在一起；产能、良率、交期等数值与承重假设在「科技观测」。
          </p>
          <div className="learn-hero-stats">
            <span>
              <b>{deps.length}</b>条能力依赖
            </span>
            <span>
              <b>{highBarrier}</b>条高壁垒（4–5 级）
            </span>
            <span>
              <b>{specCount}</b>项能力规格
            </span>
            <span>
              <b>{data.stateVars.length}</b>条状态观测
            </span>
            <span>
              <b>{data.assumptions.length}</b>条承重假设
            </span>
          </div>
        </div>
        <div className="learn-continue tech-howto">
          <div className="learn-continue-label">怎么读</div>
          <ul className="tech-howto-list">
            <li>每张卡是一项<strong>关键技术条目</strong>：左侧是提供它的上游能力，右侧是必需它的下游能力。</li>
            <li><strong>不可替代性</strong>由专家判定，5 级为全球唯一来源；未核验的条目标「待核验」，不能当作已逐字核对的事实。</li>
            <li><strong>交付/扩产周期</strong>只是时间量级估计，不是交期承诺。</li>
            <li>想看产能、良率、交期等数值 → <button className="linklike inline" onClick={onOpenObservations}>科技观测 →</button></li>
          </ul>
        </div>
      </section>

      <div className="learn-toolbar tech-toolbar">
        <input
          className="input"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜一项关键技术：EUV、HBM、CoWoS、ABF、TSV、测试机、电力、光刻胶…"
        />
      </div>
      <div className="chips tech-filter">
        <button
          className={level === 'all' ? 'chip learn-cat on' : 'chip learn-cat'}
          onClick={() => setLevel('all')}
        >
          全部 <em>{deps.length}</em>
        </button>
        {LEVELS.filter((l) => (levelCount.get(l) ?? 0) > 0).map((l) => (
          <button
            key={l}
            className={level === l ? 'chip learn-cat on' : 'chip learn-cat'}
            title={substMeaning(fw, l)}
            onClick={() => setLevel(l)}
          >
            {l} 级 · {substMeaning(fw, l)} <em>{levelCount.get(l)}</em>
          </button>
        ))}
        {substitutes.length > 0 && (
          <button
            className={level === 'substitutes' ? 'chip learn-cat on' : 'chip learn-cat'}
            onClick={() => setLevel('substitutes')}
          >
            替代路线 <em>{substitutes.length}</em>
          </button>
        )}
      </div>
      <p className="count kn-count">
        {matched.length} / {deps.length} 条能力依赖
        {hasKeyword ? ` · 搜索「${q.trim()}」` : ''}
      </p>

      {matched.length === 0 ? (
        <div className="note-box">
          <strong>没有匹配的关键技术</strong>
          <span>换个关键词试试，例如 EUV、封装、存储、测试、电力；或清空搜索、切回「全部」。</span>
        </div>
      ) : (
        <>
          {LEVELS.map((l) => {
            const items = groupOf(l)
            if (items.length === 0) return null
            return (
              <section key={l} className="tech-group">
                <div className="tech-group-head">
                  <span className={`lv lv${l}`}>{l} 级</span>
                  <h2>{substMeaning(fw, l)}</h2>
                  <span className="count">
                    {items.length} / {levelCount.get(l) ?? 0} 条
                  </span>
                </div>
                <p className="tech-group-desc">{LEVEL_HINT[l] ?? ''}</p>
                <div className="tech-card-grid">
                  {items.map((d) => (
                    <DependencyCard
                      key={d.edge.id}
                      d={d}
                      fw={fw}
                      onOpenCapability={onOpenCapability}
                    />
                  ))}
                </div>
              </section>
            )
          })}
          {matchedSubs.length > 0 && (
            <section className="tech-group tech-group-alt">
              <div className="tech-group-head">
                <span className="tech-rel-alt">替代关系</span>
                <h2>替代路线</h2>
                <span className="count">{matchedSubs.length} 条</span>
              </div>
              <p className="tech-group-desc">这里登记的是能力之间的替代关系，不是硬依赖（requires）；只覆盖专家写明的适用范围与条件。</p>
              <div className="tech-card-grid">
                {matchedSubs.map((d) => (
                  <DependencyCard
                    key={d.edge.id}
                    d={d}
                    fw={fw}
                    onOpenCapability={onOpenCapability}
                  />
                ))}
              </div>
            </section>
          )}
        </>
      )}

      <p className="tech-footnote">口径：不可替代性与证据等级来自专家核验字段，页面不改写；<code>substitutes</code> 表示替代关系，不计入硬依赖；所有条目的原始摘录可在对应能力档案中展开。</p>
    </div>
  )
}
