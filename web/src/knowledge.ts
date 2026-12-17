import type {
  Capability, CapabilityEdge, Dataset, Doc, Edge, EvidenceLink, Holder, RawCapture,
} from './types'

/**
 * 关键技术区「能力档案」的知识全部从**专家已经写回的资产**派生：
 *   - 能力：capabilities（规格/专家注释）
 *   - 谁具备：capability_holders（角色、份额、核验）
 *   - 能力之间的依赖：capability_edges（周期、替代性、核验）
 *   - 凭什么相信：evidence_links + evidence.json 里的 raw 原件与摘录
 *   - 深度文章：docs 里提到能力 id/名称的篇目（双向关联）
 *
 * 这里只做读取、关联和展示组织，不新增任何事实，也不把推测写成知识。
 */

export interface TopicEvidence {
  link: EvidenceLink
  raw?: RawCapture
}

export interface TopicHolder {
  holder: Holder
  nodeName: string
  links: TopicEvidence[]
}

export interface TopicEdge {
  edge: CapabilityEdge
  otherId: string
  otherName: string
  links: TopicEvidence[]
}

export interface CapabilityTopic {
  capability: Capability
  name: string
  layerKey: string
  layerLabel: string
  kindLabel: string
  holders: TopicHolder[]
  inputs: TopicEdge[]
  downstream: TopicEdge[]
  evidence: TopicEvidence[]
  raws: RawCapture[]
  docs: Doc[]
  verifiedPoints: number
  lastVerified: string
}

export interface RecentKnowledge {
  link: EvidenceLink
  raw?: RawCapture
  title: string
  subtitle: string
  topicIds: string[]
}

function lower(s: string | undefined | null): string {
  return (s ?? '').trim().toLowerCase()
}

/** 能力 id / 中文名 / 英文名都算作提及；至少 2 个字符，避免单字母误匹配。 */
export function capabilityTokens(c: Capability): string[] {
  return [c.id, c.name, c.name_zh]
    .map(lower)
    .filter((t) => t.length >= 2)
}

/** 专家写回 note 时，核验摘录行以 `[核验` 开头；结论摘要是它之前的部分。 */
export function expertSummary(note: string): string {
  const text = note ?? ''
  const i = text.indexOf('[核验')
  return (i >= 0 ? text.slice(0, i) : text).trim()
}

export function rawSourceLabel(raw?: RawCapture): string {
  if (!raw) return '原件缺失'
  const src = raw.final_url || raw.source
  if (raw.source_kind === 'url' || /^https?:\/\//.test(src)) {
    try {
      const u = new URL(src)
      const path = u.pathname === '/' ? '' : u.pathname
      return `${u.host}${path}`
    } catch {
      return src
    }
  }
  const parts = src.split(/[\\/]/)
  return parts[parts.length - 1] || src || raw.id
}

/**
 * 同一判断被 --revise 修订会追加多条 evidence_links；能力档案只展示最新的
 * 核验依据（旧摘录仍留在原始凭证页与 note 里供审计），避免同一结论重复刷屏。
 */
export function latestEvidenceLinks(links: EvidenceLink[]): EvidenceLink[] {
  const latest = new Map<string, EvidenceLink>()
  for (const l of links) latest.set(`${l.tier}:${l.ref_id}`, l)
  return [...latest.values()]
}

function byDateDesc(a: EvidenceLink, b: EvidenceLink): number {
  return b.verified_at.localeCompare(a.verified_at)
}

export function buildCapabilityTopics(data: Dataset): CapabilityTopic[] {
  const fw = data.framework
  const layerLabels = fw.enum_labels.layer ?? {}
  const kindLabels = fw.enum_labels.capability_kind ?? {}
  const caps = new Map(data.capabilities.map((c) => [c.id, c]))
  const nodes = new Map(data.nodes.map((n) => [n.id, n]))
  const raws = new Map(data.evidence.raws.map((r) => [r.id, r]))
  const latest = latestEvidenceLinks(data.evidence.links)
  const latestByTarget = new Map<string, EvidenceLink>()
  for (const l of latest) latestByTarget.set(`${l.tier}:${l.ref_id}`, l)

  const docsNorm = data.docs.map((d) => ({
    doc: d,
    text: lower([d.title, d.summary, d.category, d.body].join('\n')),
  }))

  const toEvidence = (l?: EvidenceLink): TopicEvidence[] =>
    l ? [{ link: l, raw: raws.get(l.raw_id) }] : []

  return data.capabilities.map((c) => {
    const name = c.name_zh || c.name || c.id
    const tokens = capabilityTokens(c)

    const holders: TopicHolder[] = data.holders
      .filter((h) => h.capability_id === c.id)
      .map((h) => ({
        holder: h,
        nodeName: nodes.get(h.node_id)?.name_zh || nodes.get(h.node_id)?.name || h.node_id,
        links: toEvidence(latestByTarget.get(`holder:${h.id}`)),
      }))

    const edges = data.capabilityEdges.filter((e) => e.src === c.id || e.dst === c.id)
    const inputs: TopicEdge[] = []
    const downstream: TopicEdge[] = []
    for (const e of edges) {
      const isInput = e.dst === c.id
      const otherId = isInput ? e.src : e.dst
      const other = caps.get(otherId)
      const item: TopicEdge = {
        edge: e,
        otherId,
        otherName: other?.name_zh || other?.name || otherId,
        links: toEvidence(latestByTarget.get(`capability:${e.id}`)),
      }
      if (isInput) inputs.push(item)
      else downstream.push(item)
    }
    inputs.sort((a, b) => Number(b.edge.subst_level || 0) - Number(a.edge.subst_level || 0))
    downstream.sort((a, b) => Number(b.edge.subst_level || 0) - Number(a.edge.subst_level || 0))

    const evidence = [
      ...holders.flatMap((h) => h.links),
      ...inputs.flatMap((e) => e.links),
      ...downstream.flatMap((e) => e.links),
    ].sort((a, b) => byDateDesc(a.link, b.link))
    const rawMap = new Map<string, RawCapture>()
    for (const ev of evidence) if (ev.raw) rawMap.set(ev.raw.id, ev.raw)

    // 相关文章按正文提及次数的相关性排序；同分按作者设定的阅读顺序。
    const docs = docsNorm
      .map(({ doc, text }) => {
        let score = 0
        for (const tok of tokens) score += text.split(tok).length - 1
        return { doc, score }
      })
      .filter((x) => x.score > 0)
      .sort((a, b) => b.score - a.score || a.doc.order - b.doc.order || a.doc.id.localeCompare(b.doc.id))
      .map((x) => x.doc)

    const lastVerified = evidence
      .map((ev) => ev.link.verified_at)
      .concat(holders.map((h) => h.holder.last_verified))
      .concat(edges.map((e) => e.last_verified))
      .filter(Boolean)
      .sort()
      .at(-1) ?? ''

    return {
      capability: c,
      name,
      layerKey: c.layer,
      layerLabel: layerLabels[c.layer] ?? c.layer ?? '未分层',
      kindLabel: kindLabels[c.kind] ?? c.kind ?? '',
      holders,
      inputs,
      downstream,
      evidence,
      raws: [...rawMap.values()],
      docs,
      verifiedPoints: evidence.length,
      lastVerified,
    }
  })
}

export function relatedTopicsForDoc(
  data: Dataset,
  doc: Doc,
  topics?: CapabilityTopic[],
): CapabilityTopic[] {
  const all = topics ?? buildCapabilityTopics(data)
  const text = lower([doc.title, doc.summary, doc.category, doc.body].join('\n'))
  return all
    .filter((t) => capabilityTokens(t.capability).some((tok) => text.includes(tok)))
    .sort((a, b) => b.verifiedPoints - a.verifiedPoints || a.name.localeCompare(b.name))
}

export function topicSearchText(t: CapabilityTopic): string {
  return lower(
    [
      t.capability.id,
      t.capability.name,
      t.name,
      t.capability.spec,
      t.capability.note,
      t.layerLabel,
      t.kindLabel,
      ...t.holders.map((h) => h.nodeName),
      ...t.inputs.map((e) => `${e.otherName} ${e.edge.item}`),
      ...t.downstream.map((e) => `${e.otherName} ${e.edge.item}`),
      ...t.evidence.map((e) => e.link.excerpt),
      ...t.docs.map((d) => d.title),
    ].join('\n'),
  )
}

export function recentKnowledge(data: Dataset, limit = 6): RecentKnowledge[] {
  const fw = data.framework
  const nameOf = new Map<string, string>()
  for (const n of data.nodes) nameOf.set(n.id, n.name_zh || n.name)
  for (const c of data.capabilities) nameOf.set(c.id, c.name_zh || c.name)
  const edges = new Map(data.edges.map((e) => [e.id, e]))
  const capEdges = new Map(data.capabilityEdges.map((e) => [e.id, e]))
  const holders = new Map(data.holders.map((h) => [h.id, h]))
  const raws = new Map(data.evidence.raws.map((r) => [r.id, r]))
  const roleLabel = (role: string) => fw.enum_labels.holder_role?.[role] ?? role

  // 同一日期没有更细的时间戳时按写入顺序取最新；三类知识轮流取，避免首页清一色同一层。
  const latestMap = new Map<string, { link: EvidenceLink; idx: number }>()
  data.evidence.links.forEach((link, idx) => latestMap.set(`${link.tier}:${link.ref_id}`, { link, idx }))
  const ordered = [...latestMap.values()].sort(
    (a, b) => b.link.verified_at.localeCompare(a.link.verified_at) || b.idx - a.idx,
  )
  const buckets = new Map<string, EvidenceLink[]>()
  for (const { link } of ordered) {
    const arr = buckets.get(link.tier) ?? []
    arr.push(link)
    buckets.set(link.tier, arr)
  }
  const chosen: EvidenceLink[] = []
  while (chosen.length < limit) {
    let added = false
    for (const tier of ['company', 'capability', 'holder']) {
      const next = buckets.get(tier)?.shift()
      if (next) {
        chosen.push(next)
        added = true
        if (chosen.length >= limit) break
      }
    }
    if (!added) break
  }
  return chosen.map((link) => {
      const raw = raws.get(link.raw_id)
      if (link.tier === 'company') {
        const e: Edge | undefined = edges.get(link.ref_id)
        return {
          link,
          raw,
          title: e ? `${nameOf.get(e.src) ?? e.src} → ${nameOf.get(e.dst) ?? e.dst}` : link.ref_id,
          subtitle: e?.item || '',
          topicIds: [],
        }
      }
      if (link.tier === 'capability') {
        const e: CapabilityEdge | undefined = capEdges.get(link.ref_id)
        return {
          link,
          raw,
          title: e
            ? `${nameOf.get(e.src) ?? e.src} → ${nameOf.get(e.dst) ?? e.dst}`
            : link.ref_id,
          subtitle: e?.item || '',
          topicIds: e ? [e.src, e.dst] : [],
        }
      }
      const h: Holder | undefined = holders.get(link.ref_id)
      return {
        link,
        raw,
        title: h
          ? `${nameOf.get(h.node_id) ?? h.node_id} 持有 ${nameOf.get(h.capability_id) ?? h.capability_id}`
          : link.ref_id,
        subtitle: h ? [roleLabel(h.role), h.share].filter(Boolean).join(' · ') : '',
        topicIds: h ? [h.capability_id] : [],
      }
    })
}
