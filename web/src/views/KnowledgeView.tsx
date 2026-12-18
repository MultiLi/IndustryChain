import { useEffect, useMemo, useState } from 'react'
import { label, substMeaning } from '../types'
import type { Dataset, RawCapture } from '../types'
import {
  buildCapabilityTopics, expertSummary, latestEvidenceLinks, rawSourceLabel, recentKnowledge,
  topicSearchText,
} from '../knowledge'
import type { CapabilityTopic, RecentKnowledge, TopicEvidence } from '../knowledge'
import { readingMinutes } from '../learning'
import {
  assumptionsForCapability, buildRefNames, predictionsForCapability, stateVarsForCapability,
} from '../tech'
import { AssumptionCard, PredictionCard, StateVarRow } from './TechCards'

interface Props {
  data: Dataset
  selected: string
  onSelect: (capabilityId: string) => void
  onOpenDoc: (docId: string) => void
  onOpenRaw: (rawId: string) => void
}

const SEAT_NAMES: Record<string, string> = {
  technical: '技术专家',
  llm_compute: '大模型+算力专家',
  research: '行研专家',
  macro: '宏观研究者',
}

function seatName(seat: string): string {
  return SEAT_NAMES[seat] ?? seat ?? '—'
}

function mediaShort(media: string): string {
  if (!media) return '文件'
  if (media === 'application/pdf') return 'PDF'
  if (media.includes('html')) return 'HTML'
  if (media.includes('json')) return 'JSON'
  if (media.startsWith('text/')) return media.split('/')[1].toUpperCase()
  return media.split('/').pop()?.toUpperCase() || '文件'
}

function EvidenceExcerpts({
  links, onOpenRaw,
}: {
  links: TopicEvidence[]
  onOpenRaw: (rawId: string) => void
}) {
  if (links.length === 0) return null
  return (
    <div className="kn-evidence">
      {links.map(({ link, raw }, i) => (
        <div className="kn-evidence-item" key={`${link.raw_id}-${i}`}>
          <blockquote className="raw-excerpt kn-quote">{link.excerpt}</blockquote>
          <div className="kn-quote-foot">
            <span className="kn-quote-source">
              {raw ? (
                <>
                  <span className="kn-media-tag">{mediaShort(raw.media_type)}</span>
                  {rawSourceLabel(raw)}
                </>
              ) : (
                <span className="tag-danger">当前环境缺少原件</span>
              )}
            </span>
            <span className="dim">
              {link.verified_at} · {link.reviewer || '未记名'} · {seatName(link.seat)}
            </span>
            {raw && (
              <button className="btn ghost sm" onClick={() => onOpenRaw(link.raw_id)}>
                看原件
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}

/**
 * 原文摘录默认折叠：能力档案先展示技术规格、关键依赖与专家解读，
 * 需要核对证据链时再展开逐字摘录与原件入口——不是隐藏证据，而是不让人读技术时先被英文原文淹没。
 */
function EvidenceFold({
  links, onOpenRaw,
}: {
  links: TopicEvidence[]
  onOpenRaw: (rawId: string) => void
}) {
  if (links.length === 0) return null
  return (
    <details className="kn-evidence-fold">
      <summary>
        已核验原文摘录 · {links.length} 条 <span className="dim">展开核对 raw 原件</span>
      </summary>
      <EvidenceExcerpts links={links} onOpenRaw={onOpenRaw} />
    </details>
  )
}

function RecentCard({
  item, data, topicNameOf, onSelect, onOpenRaw,
}: {
  item: RecentKnowledge
  data: Dataset
  topicNameOf: Map<string, string>
  onSelect: (id: string) => void
  onOpenRaw: (id: string) => void
}) {
  const fw = data.framework
  const { link, raw } = item
  return (
    <article className="kn-recent-card">
      <div className="kn-recent-top">
        <span className={`layer layer-${link.tier}`}>{label(fw, 'review_tier', link.tier) || link.tier}</span>
        <span className="dim">{link.verified_at} 核验</span>
        <span className="kn-recent-reviewer">{link.reviewer}</span>
      </div>
      <h3>{item.title}</h3>
      {item.subtitle && <div className="kn-recent-sub">{item.subtitle}</div>}
      <blockquote className="raw-excerpt kn-recent-quote">{link.excerpt}</blockquote>
      <div className="kn-recent-foot">
        <span className="kn-recent-source">
          {raw && <span className="kn-media-tag">{mediaShort(raw.media_type)}</span>}
          {rawSourceLabel(raw)} · <code>{link.raw_id}</code>
        </span>
        <div className="kn-recent-actions">
          {[...new Set(item.topicIds)].filter((id) => topicNameOf.has(id)).map((id) => (
            <button key={id} className="chip kn-topic-link" onClick={() => onSelect(id)}>
              {topicNameOf.get(id)}
            </button>
          ))}
          <button className="btn ghost sm" onClick={() => onOpenRaw(link.raw_id)}>
            看原件
          </button>
        </div>
      </div>
    </article>
  )
}

/** 能力档案里的依赖行：把边上的「关键技术条目 + 规格 + 不可替代性 + 周期 + 专家解读」拎到最前。 */
function DependencyRows({
  items, kind, fw, data, onOpenRaw,
}: {
  items: CapabilityTopic['inputs']
  kind: 'input' | 'downstream'
  fw: Dataset['framework']
  data: Dataset
  onOpenRaw: (rawId: string) => void
}) {
  const capsById = useMemo(() => new Map(data.capabilities.map((c) => [c.id, c])), [data.capabilities])
  return (
    <div className="kn-rows">
      {items.map((e) => {
        const summary = expertSummary(e.edge.note)
        const otherSpec = capsById.get(e.otherId)?.spec || ''
        const lead = Number(e.edge.lead_time_months || 0)
        const alt = (e.edge.alt_capabilities || '').trim()
        return (
          <div className={`kn-row kn-dep${e.edge.bucket === 'provisional' ? ' provisional' : ''}`} key={e.edge.id}>
            <div className="kn-row-head">
              <span className={`kn-arrow ${kind === 'input' ? 'in' : 'downstream'}`}>
                {kind === 'input' ? '←' : '→'}
              </span>
              <strong className="kn-row-title">{e.otherName}</strong>
              <span className="kn-rel">{label(fw, 'relation', e.edge.relation) || e.edge.relation}</span>
            </div>
            <div className="kn-dep-tech">
              <span className="kn-dep-tech-label">关键技术</span>
              <span className="kn-dep-tech-item">{e.edge.item}</span>
            </div>
            <div className="kn-row-meta">
              {e.edge.subst_level > 0 && (
                <span>
                  <span className={`lv lv${e.edge.subst_level}`}>{e.edge.subst_level} 级</span>{' '}
                  {substMeaning(fw, e.edge.subst_level)}
                </span>
              )}
              {lead > 0 && <span>周期约 {lead} 个月</span>}
              {alt && <span>替代能力：{alt}</span>}
              <span className={`ev ev${e.edge.evidence}`} title={label(fw, 'evidence', e.edge.evidence)}>
                {e.edge.evidence}
              </span>
              {e.edge.last_verified ? (
                <span className="kn-verified">已核验 {e.edge.last_verified}</span>
              ) : (
                <span className="dim">待核验</span>
              )}
            </div>
            {otherSpec && (
              <div className="kn-dep-spec">
                <span>{kind === 'input' ? '供给方规格' : '使用方规格'}</span>
                {otherSpec}
              </div>
            )}
            {summary && <p className="kn-expert-note">{summary}</p>}
            <EvidenceFold links={e.links} onOpenRaw={onOpenRaw} />
          </div>
        )
      })}
    </div>
  )
}

function TopicProfile({
  topic, data, totalTopics, onBack, onSelect, onOpenDoc, onOpenRaw,
}: {
  topic: CapabilityTopic
  data: Dataset
  totalTopics: number
  onBack: () => void
  onSelect: (capabilityId: string) => void
  onOpenDoc: (id: string) => void
  onOpenRaw: (id: string) => void
}) {
  const fw = data.framework
  const c = topic.capability
  const roleLabel = (role: string) => fw.enum_labels.holder_role?.[role] ?? role
  const spec = c.spec || ''
  const capNote = expertSummary(c.note)
  const incidentCount = topic.inputs.length + topic.downstream.length
  const capsById = useMemo(() => new Map(data.capabilities.map((cap) => [cap.id, cap])), [data.capabilities])
  const refNames = useMemo(() => buildRefNames(data, fw), [data, fw])
  const stateVars = useMemo(() => stateVarsForCapability(data, c.id), [data, c.id])
  const assumptions = useMemo(() => assumptionsForCapability(data, c.id), [data, c.id])
  const predictions = useMemo(() => predictionsForCapability(data, c.id), [data, c.id])
  const hasTechData = stateVars.length > 0 || assumptions.length > 0 || predictions.length > 0

  return (
    <div className="topic-page">
      <div className="topic-topbar">
        <button className="btn ghost sm" onClick={onBack}>
          ← 全部能力档案
        </button>
        <span className="dim">共 {totalTopics} 个能力档案</span>
      </div>

      <header className="topic-hero card">
        <div className="topic-badges">
          <span className="mini learn-cat-tag">{topic.layerLabel}</span>
          {topic.kindLabel && topic.kindLabel !== topic.layerLabel && (
            <span className="mini">{topic.kindLabel}</span>
          )}
          <code className="topic-id">{c.id}</code>
          {topic.lastVerified && <span className="kn-verified">最新核验 {topic.lastVerified}</span>}
        </div>
        <h2>{topic.name}</h2>
        {spec && (
          <p className="topic-spec">
            <span>关键技术规格</span>
            {spec}
          </p>
        )}
        {capNote && (
          <p className="topic-expert-note">
            <span>专家解读</span>
            {capNote}
          </p>
        )}
        <div className="topic-stats">
          <span>
            <b>{topic.verifiedPoints}</b> 条已核验要点
          </span>
          <span>
            <b>{topic.holders.length}</b> 家持有者
          </span>
          <span>
            <b>{incidentCount}</b> 条能力依赖
          </span>
          {stateVars.length > 0 && (
            <span>
              <b>{stateVars.length}</b> 条科技观测
            </span>
          )}
          {assumptions.length > 0 && (
            <span>
              <b>{assumptions.length}</b> 项承重假设
            </span>
          )}
          <span>
            <b>{topic.evidence.length}</b> 份证据引用
          </span>
          {topic.docs.length > 0 && (
            <span>
              <b>{topic.docs.length}</b> 篇延伸深读
            </span>
          )}
        </div>
      </header>

      <section className="topic-section card">
        <div className="kn-section-head">
          <div>
            <h3>关键技术依赖</h3>
            <p>做这项能力需要哪些上游输入、它又支撑哪些下游能力；每条依赖就是一项关键技术条目，附供给/使用方规格、不可替代性、周期与专家解读。箭头从上游指向下游。</p>
          </div>
        </div>
        {topic.inputs.length > 0 && (
          <>
            <h4 className="kn-subhead">要做出「{topic.name}」，专家确认的关键输入</h4>
            <DependencyRows items={topic.inputs} kind="input" fw={fw} data={data} onOpenRaw={onOpenRaw} />
          </>
        )}
        {topic.downstream.length > 0 && (
          <>
            <h4 className="kn-subhead">「{topic.name}」是哪些能力的基础</h4>
            <DependencyRows items={topic.downstream} kind="downstream" fw={fw} data={data} onOpenRaw={onOpenRaw} />
          </>
        )}
        {incidentCount === 0 && <p className="hint">还没有专家确认的能力依赖。可先阅读规格与持有者，或通过搜索查看相关主题。</p>}
      </section>

      {hasTechData && (
        <section className="topic-section card">
          <div className="kn-section-head">
            <div>
              <h3>科技观测与承重假设</h3>
              <p>挂在这个能力上的指标口径、承重假设与可证伪预测；口径不同不合并、不取平均。</p>
            </div>
            {stateVars.length > 0 && <span className="count">{stateVars.length} 条观测</span>}
          </div>
          {stateVars.length > 0 && (
            <div className="topic-obs-list">
              {stateVars.map((v) => (
                <StateVarRow key={v.id} v={v} fw={fw} />
              ))}
            </div>
          )}
          {assumptions.length > 0 && (
            <>
              <h4 className="kn-subhead">承重假设（{assumptions.length}）</h4>
              <div className="asm-grid">
                {assumptions.map((a) => (
                  <AssumptionCard
                    key={a.id}
                    a={a}
                    fw={fw}
                    capsById={capsById}
                    refNames={refNames}
                    onOpenCapability={onSelect}
                  />
                ))}
              </div>
            </>
          )}
          {predictions.length > 0 && (
            <>
              <h4 className="kn-subhead">可证伪预测（{predictions.length}）</h4>
              <div className="asm-grid">
                {predictions.map((p) => (
                  <PredictionCard
                    key={p.id}
                    p={p}
                    fw={fw}
                    capsById={capsById}
                    refNames={refNames}
                    onOpenCapability={onSelect}
                  />
                ))}
              </div>
            </>
          )}
        </section>
      )}

      <section className="topic-section card">
        <div className="kn-section-head">
          <div>
            <h3>谁具备这个能力</h3>
            <p>专家登记的持有者、角色与核验结论；原文摘录来自不可变 raw 原件</p>
          </div>
          <span className="count">{topic.holders.length} 家</span>
        </div>
        {topic.holders.length === 0 ? (
          <p className="hint">还没有专家登记的持有者。可以先看这里的规格与依赖，或到原始凭证库查找相关披露。</p>
        ) : (
          <div className="kn-rows">
            {topic.holders.map(({ holder, nodeName, links }) => {
              const summary = expertSummary(holder.note)
              return (
                <div className="kn-row" key={holder.id}>
                  <div className="kn-row-head">
                    <strong className="kn-row-title">{nodeName}</strong>
                    <span className="kn-role">{roleLabel(holder.role)}</span>
                    {holder.share && (
                      <span className="kn-share">
                        份额 {holder.share}
                        {holder.share_basis ? `（${holder.share_basis}）` : ''}
                      </span>
                    )}
                    {holder.last_verified ? (
                      <span className="kn-verified">已核验 {holder.last_verified}</span>
                    ) : (
                      <span className="dim">待核验</span>
                    )}
                  </div>
                  {summary && <p className="kn-expert-note">{summary}</p>}
                  <EvidenceFold links={links} onOpenRaw={onOpenRaw} />
                </div>
              )
            })}
          </div>
        )}
      </section>

      {topic.docs.length > 0 && (
        <section className="topic-section">
          <div className="kn-section-head">
            <div>
              <h3>延伸深读</h3>
              <p>把这些已核验的要点放回整条产业链里理解</p>
            </div>
          </div>
          <div className="topic-doc-grid">
            {topic.docs.map((d) => (
              <button key={d.id} className="topic-doc-card" onClick={() => onOpenDoc(d.id)}>
                <span className="mini learn-cat-tag">{d.category}</span>
                <strong>{d.title}</strong>
                {d.summary && <span className="topic-doc-sum">{d.summary}</span>}
                <span className="dim">约 {readingMinutes(d)} 分钟 · 打开文章 →</span>
              </button>
            ))}
          </div>
        </section>
      )}

      <section className="topic-section card">
        <div className="kn-section-head">
          <div>
            <h3>证据来源</h3>
            <p>以上结论引用的原始凭证；点开可阅读归一化文本并核对原件哈希</p>
          </div>
          <span className="count">{topic.raws.length} 份</span>
        </div>
        {topic.raws.length === 0 ? (
          <p className="hint">还没有绑定 raw 原件的证据。该主题下的规格与专家注释仍可学习，但不宜当作已逐字核对原文的事实。</p>
        ) : (
          <div className="kn-raw-list">
            {topic.raws.map((raw: RawCapture) => (
              <button key={raw.id} className="kn-raw-item" onClick={() => onOpenRaw(raw.id)}>
                <span className="kn-media-tag">{mediaShort(raw.media_type)}</span>
                <span className="kn-raw-source">{rawSourceLabel(raw)}</span>
                <span className="dim">
                  {raw.captured_at.slice(0, 10)} · {seatName(raw.captured_by)}
                </span>
                <code>{raw.id}</code>
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  )
}

export default function KnowledgeView({ data, selected, onSelect, onOpenDoc, onOpenRaw }: Props) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [layer, setLayer] = useState('all')

  const topics = useMemo(() => buildCapabilityTopics(data), [data])
  const recent = useMemo(() => recentKnowledge(data, 6), [data])
  const verifiedCount = useMemo(() => latestEvidenceLinks(data.evidence.links).length, [data.evidence.links])
  const topicById = useMemo(() => new Map(topics.map((t) => [t.capability.id, t])), [topics])
  const topicNameOf = useMemo(
    () => new Map(topics.map((t) => [t.capability.id, t.name])),
    [topics],
  )
  const searchText = useMemo(
    () => new Map(topics.map((t) => [t.capability.id, topicSearchText(t)])),
    [topics],
  )
  const obsCount = useMemo(() => {
    const m = new Map<string, number>()
    for (const v of data.stateVars) {
      if (v.target_type !== 'capability') continue
      m.set(v.target_id, (m.get(v.target_id) ?? 0) + 1)
    }
    return m
  }, [data.stateVars])
  const layerOrder = useMemo(() => Object.keys(fw.enum_labels.layer ?? {}), [fw])
  const current = topicById.get(selected) ?? null

  useEffect(() => {
    window.scrollTo({ top: 0, behavior: 'auto' })
  }, [selected])

  const presentLayers = useMemo(
    () =>
      layerOrder
        .map((key) => ({ key, label: fw.enum_labels.layer?.[key] ?? key }))
        .filter((l) => topics.some((t) => t.layerKey === l.key)),
    [layerOrder, topics, fw],
  )

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase()
    const order = new Map(layerOrder.map((k, i) => [k, i]))
    return topics
      .filter((t) => {
        if (layer !== 'all' && t.layerKey !== layer) return false
        if (!kw) return true
        return searchText.get(t.capability.id)?.includes(kw) ?? false
      })
      .slice()
      .sort(
        (a, b) =>
          (order.get(a.layerKey) ?? 999) - (order.get(b.layerKey) ?? 999) ||
          b.verifiedPoints - a.verifiedPoints ||
          a.name.localeCompare(b.name),
      )
  }, [topics, layer, q, searchText, layerOrder])

  if (current) {
    return (
      <TopicProfile
        topic={current}
        data={data}
        totalTopics={topics.length}
        onBack={() => onSelect('')}
        onSelect={onSelect}
        onOpenDoc={onOpenDoc}
        onOpenRaw={onOpenRaw}
      />
    )
  }

  return (
    <div className="knowledge-home">
      <div className="note-box kn-intro">
        <strong>每个能力档案都从能力依赖出发</strong>
        <span>档案里的规格、关键依赖技术、持有关系、科技观测与原文摘录都来自研究员实际写回的资产；页面不另写一套“科普”，也不把推测伪装成结论。点开任意能力可先读关键技术与规格，再按需展开原文核对。</span>
      </div>

      <div className="stat-row kn-stats">
        <div className="stat">
          <span className="stat-num">{topics.length}</span>
          <span className="stat-label">能力档案</span>
        </div>
        <div className="stat">
          <span className="stat-num">{verifiedCount}</span>
          <span className="stat-label">已被核验的判断</span>
        </div>
        <div className="stat">
          <span className="stat-num">{data.stateVars.length}</span>
          <span className="stat-label">科技观测</span>
        </div>
        <div className="stat">
          <span className="stat-num">{data.evidence.raws.length}</span>
          <span className="stat-label">可回查的 raw 原件</span>
        </div>
        <div className="stat">
          <span className="stat-num">{data.docs.length}</span>
          <span className="stat-label">延伸深读文章</span>
        </div>
      </div>

      {recent.length > 0 && (
        <section className="kn-recent">
          <div className="kn-section-head">
            <div>
              <h2>最近被专家确认的知识</h2>
              <p>来自最新的核验证据链；每条都带原文摘录，可点开 raw 原件核对</p>
            </div>
          </div>
          <div className="kn-recent-grid">
            {recent.map((item, i) => (
              <RecentCard
                key={`${item.link.raw_id}-${item.link.ref_id}-${i}`}
                item={item}
                data={data}
                topicNameOf={topicNameOf}
                onSelect={onSelect}
                onOpenRaw={onOpenRaw}
              />
            ))}
          </div>
        </section>
      )}

      <section className="kn-topics-section">
        <div className="kn-section-head">
          <div>
            <h2>能力档案 · 按产业环节查阅</h2>
            <p>搜索技术、公司或原文关键词；每个能力档案把规格、关键技术依赖、科技观测、谁在做和原始证据放在一起</p>
          </div>
        </div>
        <div className="learn-toolbar kn-toolbar">
          <input
            className="input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜一个能力：EUV、HBM、CoWoS、台积电、良率、光刻胶…"
          />
          <div className="chips">
            <button
              className={layer === 'all' ? 'chip learn-cat on' : 'chip learn-cat'}
              onClick={() => setLayer('all')}
            >
              全部
            </button>
            {presentLayers.map((l) => (
              <button
                key={l.key}
                className={layer === l.key ? 'chip learn-cat on' : 'chip learn-cat'}
                onClick={() => setLayer(l.key)}
              >
                {l.label}
              </button>
            ))}
          </div>
        </div>
        <p className="count kn-count">
          {filtered.length} / {topics.length} 个能力档案
          {q.trim() ? ` · 搜索「${q.trim()}」` : ''}
        </p>
        {filtered.length === 0 ? (
          <div className="note-box">
            <strong>没有匹配的能力档案</strong>
            <span>换个关键词试试，例如 HBM、EUV、封装、光刻胶、电力；或切换到「全部」。</span>
          </div>
        ) : (
          <div className="kn-topic-grid">
            {filtered.map((t) => {
              const obs = obsCount.get(t.capability.id) ?? 0
              const keyTech = t.inputs.slice(0, 2).map((e) => e.edge.item)
              return (
                <button
                  key={t.capability.id}
                  className={t.verifiedPoints > 0 ? 'kn-topic-card has-evidence' : 'kn-topic-card'}
                  onClick={() => onSelect(t.capability.id)}
                >
                  <span className="kn-topic-top">
                    <span className="kn-layer-tag">{t.layerLabel}</span>
                    {t.kindLabel && t.kindLabel !== t.layerLabel && <span className="dim">{t.kindLabel}</span>}
                    {t.verifiedPoints > 0 ? (
                      <span className="kn-verified">{t.verifiedPoints} 条已核验</span>
                    ) : (
                      <span className="dim kn-no-evidence">待补充核验</span>
                    )}
                  </span>
                  <span className="kn-topic-name">{t.name}</span>
                  <code className="kn-topic-id">{t.capability.id}</code>
                  <span className="kn-topic-spec">
                    {t.capability.spec || t.capability.note || '暂无规格描述'}
                  </span>
                  <span className="kn-topic-tech">
                    <span>关键依赖</span>
                    {keyTech.length > 0
                      ? `${keyTech.join(' · ')}${t.inputs.length > 2 ? ` 等 ${t.inputs.length} 项` : ''}`
                      : '供给源头 · 暂无上游能力依赖'}
                  </span>
                  <span className="kn-topic-foot">
                    <span>{t.holders.length} 家持有</span>
                    <span>{t.inputs.length + t.downstream.length} 条依赖</span>
                    {obs > 0 && <span className="kn-topic-obs">{obs} 条观测</span>}
                    <span>{t.evidence.length} 条证据</span>
                    {t.docs.length > 0 && <span>{t.docs.length} 篇深读</span>}
                  </span>
                </button>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
