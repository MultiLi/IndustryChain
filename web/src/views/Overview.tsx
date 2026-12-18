import { enumKeys, label, layerOrder, substMeaning, tierName } from '../types'
import type { Area, Dataset } from '../types'
import { buildTechDependencies, sortTechDependencies } from '../tech'
import type { TechDependency } from '../tech'

function Bar({ label: name, value, max }: { label: string; value: number; max: number }) {
  const pct = max > 0 ? Math.round((value / max) * 100) : 0
  return (
    <div className="bar-row">
      <span className="bar-label">{name}</span>
      <span className="bar-track">
        <span className="bar-fill" style={{ width: `${pct}%` }} />
      </span>
      <span className="bar-value">{value}</span>
    </div>
  )
}

export default function Overview({
  data,
  onNavigate,
  onOpenCapability,
}: {
  data: Dataset
  onNavigate: (area: Exclude<Area, 'overview'>, sub?: string) => void
  onOpenCapability: (id: string) => void
}) {
  const fw = data.framework
  const capabilityName = tierName(fw, 'capability', '能力依赖')
  const stateName = tierName(fw, 'state', '状态观测')
  const substThreshold = fw.buckets.single_point_threshold ?? 4
  const highBarrierSubst = Math.min(5, Math.max(1, Number(substThreshold) || 4))
  const hardRelations = new Set(fw.buckets.hard_relations ?? [])
  const { counts } = data.meta
  const byLayer = new Map<string, number>()
  for (const n of data.nodes) byLayer.set(n.layer, (byLayer.get(n.layer) ?? 0) + 1)
  const maxLayer = Math.max(1, ...byLayer.values())

  const byEvidence = new Map<string, number>()
  for (const e of data.edges) byEvidence.set(e.evidence, (byEvidence.get(e.evidence) ?? 0) + 1)

  const bySubst = new Map<number, number>()
  for (const e of data.edges) bySubst.set(e.subst_level, (bySubst.get(e.subst_level) ?? 0) + 1)

  const byStatus = new Map<string, number>()
  for (const e of data.edges) byStatus.set(e.status, (byStatus.get(e.status) ?? 0) + 1)

  // 关键瓶颈技术：硬依赖里按不可替代性 → 交付/扩产周期排序，取不重复的技术条目。
  const allDeps = sortTechDependencies(buildTechDependencies(data))
  const requires = allDeps.filter((d) =>
    hardRelations.size > 0
      ? hardRelations.has(d.edge.relation)
      : d.edge.relation === 'requires',
  )
  const highBarrier = requires.filter((d) => d.edge.subst_level >= highBarrierSubst)
  const featured: TechDependency[] = []
  const seenItems = new Set<string>()
  for (const d of requires) {
    if (seenItems.has(d.edge.item)) continue
    seenItems.add(d.edge.item)
    featured.push(d)
    if (featured.length >= 6) break
  }

  // 按知识层分开算：公司关系/能力依赖/能力持有语义不同，混成一个百分比没有可解释性；
  // 覆盖口径是当前记录是否绑定 raw 证据链（evidence_links），不是队列待核或复核欠账。
  const pct = (core: number, total: number) => (total > 0 ? Math.round((core / total) * 100) : 0)
  const ev = data.judgment.evidence
  const coverageTiers = [
    { id: 'company', badge: '公司', name: '公司关系', layer: 'company' },
    { id: 'capability', badge: '能力', name: '能力依赖', layer: 'capability' },
    { id: 'holder', badge: '持有', name: '能力持有', layer: 'holder' },
  ] as const
  const tables = fw.tiers.reduce((n, t) => n + t.tables.length, 0)
  const coreLayers = fw.tiers.filter((t) => ['capability', 'holder', 'company', 'state'].includes(t.id)).length
  const sysActive = fw.capabilities.filter((c) => c.status === 'active').length
  const sysPlanned = fw.capabilities.length - sysActive

  return (
    <>
      <section className="reader-hero card">
        <div className="learn-kicker">{fw.domain?.name ?? '领域知识'} · 依赖网络</div>
        <h2>从{capabilityName}，读懂领域结构</h2>
        <p className="reader-hero-lead">
          {capabilityName}是慢变量：把技术、工艺与供需之间的底层依赖先做硬，再看规格、瓶颈、
          替代路线与周期。能力档案、{stateName}和原文证据都来自实际写回的判断，帮助把整条链读懂。
        </p>
        <div className="learn-hero-stats">
          <span>
            <b>{data.capabilities.length}</b>项能力
          </span>
          <span>
            <b>{data.capabilityEdges.length}</b>条能力依赖
          </span>
          <span>
            <b>{highBarrier.length}</b>条高壁垒（≥{highBarrierSubst} 级）
          </span>
          <span>
            <b>{data.stateVars.length}</b>条{stateName}
          </span>
          <span>
            <b>{data.docs.length}</b>篇深度文章
          </span>
        </div>
        <div className="reader-hero-actions">
          <button className="btn" onClick={() => onNavigate('tech', 'key')}>
            看关键技术 →
          </button>
          <button className="btn ghost" onClick={() => onNavigate('tech', 'observations')}>
            看{stateName}
          </button>
          <button className="btn ghost" onClick={() => onNavigate('tech', 'knowledge')}>
            能力档案
          </button>
          <button className="btn ghost" onClick={() => onNavigate('network', 'capability')}>
            能力依赖图
          </button>
        </div>
      </section>

      <section className="overview-section">
        <div className="kn-section-head">
          <div>
            <h2>关键瓶颈技术 · 先看这些</h2>
            <p>按不可替代性与交付/扩产周期排序，取不重复的关键条目；点开进入档案，看完整依赖与观测。</p>
          </div>
          <button className="linklike" onClick={() => onNavigate('tech', 'key')}>
            全部 {requires.length} 条硬依赖 →
          </button>
        </div>
        <div className="bottleneck-grid">
          {featured.map((d) => {
            const spec =
              d.src?.spec && d.src.spec !== d.edge.item ? d.src.spec : d.dst?.spec || d.src?.spec || ''
            const lead = Number(d.edge.lead_time_months || 0)
            return (
              <button
                key={d.edge.id}
                className={`bottleneck-card${d.edge.bucket === 'provisional' ? ' provisional' : ''}`}
                title={`${d.edge.id} · 打开「${d.srcName}」能力档案`}
                onClick={() => onOpenCapability(d.edge.src)}
              >
                <span className="bottleneck-top">
                  <span className={`lv lv${d.edge.subst_level}`}>
                    {d.edge.subst_level} 级 · {substMeaning(fw, d.edge.subst_level)}
                  </span>
                  {d.edge.bucket === 'core' ? (
                    <span className="kn-verified">已核验</span>
                  ) : (
                    <span className="tech-pending">待核验</span>
                  )}
                </span>
                <span className="bottleneck-title">{d.edge.item}</span>
                <span className="bottleneck-chain">
                  {d.srcName}
                  <span className="dim"> → 用于 </span>
                  {d.dstName}
                </span>
                {spec && <span className="bottleneck-spec">{spec}</span>}
                <span className="bottleneck-foot">
                  {lead > 0 ? (
                    <span>
                      <b>{lead}</b> 个月 · 交付/扩产周期
                    </span>
                  ) : (
                    <span className="dim">周期未登记</span>
                  )}
                  <span className={`ev ev${d.edge.evidence}`} title={label(fw, 'evidence', d.edge.evidence)}>
                    {d.edge.evidence}
                  </span>
                </span>
              </button>
            )
          })}
        </div>
      </section>

      <h2>从哪进去</h2>
      <div className="entry-grid">
        <section className="card entry">
          <h2>关键技术</h2>
          <p className="hint">
            能力依赖对应的技术条目与规格 · 产能/良率/交期观测 · 能力档案 · 深度文章
          </p>
          <div className="entry-nums">
            <span>
              <b>{data.capabilityEdges.length}</b>能力依赖
            </span>
            <span>
              <b>{data.stateVars.length}</b>{stateName}
            </span>
            <span>
              <b>{data.capabilities.length}</b>能力档案
            </span>
            <span>
              <b>{data.docs.length}</b>深度文章
            </span>
          </div>
          <button className="btn ghost sm" onClick={() => onNavigate('tech')}>
            去读关键技术
          </button>
        </section>

        <section className="card entry">
          <h2>依赖网络</h2>
          <p className="hint">
            能力依赖图（默认）· 公司关系图（上下游探索 / 断供推演 / 路径查询）· 单点清单
          </p>
          <div className="entry-nums">
            <span>
              <b>{counts.capability_edges}</b>能力依赖
            </span>
            <span>
              <b>{counts.edges}</b>公司关系
            </span>
            <span>
              <b>{counts.single_point_candidates}</b>单点候选
            </span>
          </div>
          <button className="btn ghost sm" onClick={() => onNavigate('network')}>
            看依赖网络
          </button>
        </section>

        <section className="card entry">
          <h2>核验</h2>
          <p className="hint">
            核验队列按优先级排待核条目；待补判断列按列看缺口；候选能力等人工落点
          </p>
          <div className="entry-nums">
            <span>
              <b>{counts.pending_verify}</b>队列待核
            </span>
            <span>
              <b>{data.candidates.length}</b>候选能力
            </span>
            <span>
              <b>{counts.evidence_missing}</b>缺原文链
            </span>
            <span>
              <b>{data.judgment.summary.debt}</b>复核欠账
            </span>
            <span>
              <b>{data.evidence.raws.length}</b>原始凭证
            </span>
          </div>
          <button className="btn ghost sm" onClick={() => onNavigate('verify')}>
            去核验
          </button>
        </section>

        <section className="card entry">
          <h2>体系</h2>
          <p className="hint">
            工作台承载的参考框架：知识体系（四层体系 / 判断口径）与信息网络（表结构 / 枚举字典）
          </p>
          <div className="entry-nums">
            <span>
              <b>{coreLayers}</b>核心层
            </span>
            <span>
              <b>{tables}</b>张表
            </span>
          </div>
          <button className="btn ghost sm" onClick={() => onNavigate('system')}>
            看知识体系与信息网络
          </button>
        </section>

        <section className="card entry">
          <h2>工作台（自身）</h2>
          <p className="hint">
            这个系统自己会什么：capabilities.toml 声明的系统能力，与核验队列的排序规则
          </p>
          <div className="entry-nums">
            <span>
              <b>{sysActive}</b>已生效能力
            </span>
            <span>
              <b>{sysPlanned}</b>规划中
            </span>
          </div>
          <button className="btn ghost sm" onClick={() => onNavigate('workbench')}>
            看工作台自身
          </button>
        </section>
      </div>

      <div className="grid-2">
        <section className="card">
          <h2>原文证据链覆盖（evidence_links → raw 原件）</h2>
          <div className="verify-rows">
            {coverageTiers.map((t) => {
              const v = ev.by_tier[t.id]
              const p = pct(v.covered, v.total)
              const miss = v.missing_by_decision
              return (
                <div className="verify-row" key={t.id}>
                  <div className="verify-head">
                    <span className={`layer layer-${t.layer}`}>{t.badge}</span>
                    <span className="verify-name">{t.name}</span>
                    <span className="big sm">{p}%</span>
                  </div>
                  <div className="progress">
                    <span className="progress-fill" style={{ width: `${p}%` }} />
                  </div>
                  <p className="hint">
                    已有原文链 {v.covered} / {v.total} 条 · 缺 {v.missing}（hold{' '}
                    {miss.hold ?? 0} / reject {miss.reject ?? 0} / promote 无链{' '}
                    {miss.promote ?? 0} / 未结论 {miss.undecided ?? 0}）
                  </p>
                </div>
              )
            })}
          </div>
          <p className="hint">
            影子边 {counts.shadow} 条（D/E 级，不参与任何结论）。单点候选{' '}
            {counts.single_point_candidates} 条。
          </p>
          <p className="hint">
            「队列待核」只数 decision 为空的待办；「复核欠账」只数承重目标的 scope 覆盖；
            两者为 0 都不等于全部判断已核对原文。原文证据链覆盖按当前表全部行与{' '}
            <code>evidence_links</code> 现算。
          </p>
        </section>

        <section className="card">
          <h2>状态分布（信息层写入）</h2>
          {[...byStatus.entries()].map(([k, v]) => (
            <Bar key={k} label={label(fw, 'status', k)} value={v} max={counts.edges} />
          ))}
          <p className="hint">
            状态由 <code>status</code> / status_log 驱动：偏紧、受限、中断意味着该环节已出现约束信号。
          </p>
        </section>

        <section className="card">
          <h2>产业环节分布（公司 / 实体）</h2>
          {layerOrder(fw)
            .filter((l) => byLayer.has(l))
            .map((l) => (
              <Bar key={l} label={label(fw, 'layer', l)} value={byLayer.get(l) ?? 0} max={maxLayer} />
            ))}
        </section>

        <section className="card">
          <h2>公司关系证据等级与不可替代性</h2>
          <h3>证据等级</h3>
          {enumKeys(fw, 'evidence')
            .filter((k) => byEvidence.has(k))
            .map((k) => (
              <Bar key={k} label={`${k} 级`} value={byEvidence.get(k) ?? 0} max={counts.edges} />
            ))}
          <h3>不可替代性</h3>
          {Object.keys(fw.subst_meaning)
            .map(Number)
            .filter((k) => Number.isFinite(k))
            .sort((a, b) => b - a)
            .filter((k) => bySubst.has(k))
            .map((k) => (
              <Bar key={k} label={`L${k}`} value={bySubst.get(k) ?? 0} max={counts.edges} />
            ))}
        </section>
      </div>
    </>
  )
}
