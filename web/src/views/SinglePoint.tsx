import { useMemo, useState } from 'react'
import type { Dataset } from '../types'
import { nonFlowTypes, substMeaning } from '../types'

/**
 * 单点按「上游 + 依赖内容」归组，与后端 graphops.single_point_groups 同口径。
 *
 * 同一上游把同一样东西卖给 N 个客户，是 1 个断点、N 个受害者。按边计数会把
 * 客户多的上游排到最前——用客户数量冒充关键性，与"链长当关键性"是同一类错误。
 * 前端不能只改显示：计数、排序、meta 里的 single_point_candidates 必须同时改，
 * 否则导航上的数字和页面里的行数会对不上。
 *
 * 能力依赖与公司关系是两套节点（能力 / 公司），必须分层展示：
 * 能力依赖的替代来源登记在 alt_capabilities，公司关系在 alt_suppliers，混在一起会得出
 * 「某公司是某能力的替代」这种跨层结论。
 */
interface SpGroup {
  key: string
  tier: 'capability' | 'company'
  src: string
  item: string
  subst: number
  consumers: string[]
  alt: string[]
  verified: boolean
  edges: number
}

export default function SinglePoint({ data }: { data: Dataset }) {
  const fw = data.framework
  const [tier, setTier] = useState<'all' | 'capability' | 'company'>('all')

  const nameOf = useMemo(() => {
    const m = new Map<string, string>()
    for (const n of data.nodes) m.set(n.id, n.name_zh || n.name)
    for (const c of data.capabilities) m.set(c.id, c.name_zh || c.name)
    return m
  }, [data.nodes, data.capabilities])

  const holdersOf = useMemo(() => {
    const m = new Map<string, string[]>()
    for (const h of data.holders) {
      const arr = m.get(h.capability_id) ?? []
      arr.push(h.node_id)
      m.set(h.capability_id, arr)
    }
    return m
  }, [data.holders])

  const groups = useMemo(() => {
    const nf = new Set(nonFlowTypes(fw))
    const map = new Map<string, SpGroup>()

    const add = (
      l: 'capability' | 'company',
      src: string,
      dst: string,
      item: string,
      subst: number,
      alt: string,
      bucket: string,
    ) => {
      const key = `${l}\u0000${src}\u0000${item}`
      let g = map.get(key)
      if (!g) {
        g = { key, tier: l, src, item, subst: 0, consumers: [], alt: [], verified: false, edges: 0 }
        map.set(key, g)
      }
      g.subst = Math.max(g.subst, subst)
      if (!g.consumers.includes(dst)) g.consumers.push(dst)
      for (const a of (alt || '').split(';')) {
        if (a.trim() && !g.alt.includes(a.trim())) g.alt.push(a.trim())
      }
      g.verified = g.verified || bucket === 'core'
      g.edges += 1
    }

    for (const e of data.edges) {
      // compat（能用）与 capital（投钱）不是供给依赖，不进单点判定
      if (nf.has(e.type) || e.subst_level < 4) continue
      add('company', e.src, e.dst, e.item, e.subst_level, e.alt_suppliers, e.bucket)
    }
    for (const e of data.capabilityEdges) {
      // 只有 requires 构成硬依赖：enables 缺失不构成约束，substitutes 本身是替代关系
      if (e.relation !== 'requires' || e.subst_level < 4) continue
      add('capability', e.src, e.dst, e.item, e.subst_level, e.alt_capabilities, e.bucket)
    }

    return [...map.values()].sort(
      (a, b) =>
        b.subst - a.subst ||
        b.consumers.length - a.consumers.length ||
        a.key.localeCompare(b.key),
    )
  }, [data.edges, data.capabilityEdges, fw])

  const shown = groups.filter((g) => tier === 'all' || g.tier === tier)
  const cands = shown.filter((g) => g.alt.length === 0)
  const registered = shown.filter((g) => g.alt.length > 0)
  const capabilityCands = groups.filter((g) => g.tier === 'capability' && g.alt.length === 0).length
  const companyCands = groups.filter((g) => g.tier === 'company' && g.alt.length === 0).length

  return (
    <div>
      <div className="note-box">
        <strong>这是待补清单，不是结论。</strong>
        <span>
          判据 = 不可替代性 ≥ 4 级且未登记替代来源，<strong>按能力归组</strong>。
          同一上游卖给多个客户只算一个断点；未登记替代不等于不存在替代。
          公司关系排除适配（能用）与资本（投钱）；能力依赖只看 <code>requires</code> 硬依赖。
        </span>
      </div>

      <div className="toolbar">
        <select
          className="select"
          value={tier}
          onChange={(e) => setTier(e.target.value as 'all' | 'capability' | 'company')}
        >
          <option value="all">全部知识层（能力依赖 {capabilityCands} / 公司关系 {companyCands} 组待补）</option>
          <option value="capability">能力依赖（{capabilityCands} 组）</option>
          <option value="company">公司关系（{companyCands} 组）</option>
        </select>
        <span className="count">
          {cands.length} 组待补 / {registered.length} 组已定性
        </span>
      </div>

      <h2>单点候选（{cands.length} 组 / {cands.reduce((n, g) => n + g.edges, 0)} 条边）</h2>
      <table className="table">
        <thead>
          <tr>
            <th>知识层</th>
            <th>上游</th>
            <th>依赖内容</th>
            <th>不可替代性</th>
            <th>受影响下游</th>
            <th>核验</th>
          </tr>
        </thead>
        <tbody>
          {cands.map((g) => (
            <tr key={g.key}>
              <td>
                <span className={`layer layer-${g.tier}`}>
                  {g.tier === 'capability' ? '能力依赖' : '公司关系'}
                </span>
              </td>
              <td>{nameOf.get(g.src) ?? g.src}</td>
              <td>{g.item}</td>
              <td>
                <span className={`lv lv${g.subst}`}>{g.subst} 级</span>
                <span className="lv-meaning">{substMeaning(fw, g.subst)}</span>
              </td>
              <td>
                {g.consumers.map((c) => nameOf.get(c) ?? c).join('、')}
                <span className="lv-meaning">（{g.consumers.length} 个）</span>
                {g.tier === 'capability' && (
                  <div className="lv-meaning">
                    持有者：
                    {g.consumers
                      .flatMap((c) => holdersOf.get(c) ?? [])
                      .map((n) => nameOf.get(n) ?? n)
                      .join('、') || '（未登记）'}
                  </div>
                )}
              </td>
              <td>
                <span className={g.verified ? 'bucket core' : 'bucket prov'}>
                  {g.verified ? '已核验' : '未核验'}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      <h2>已登记替代（{registered.length} 组）</h2>
      {registered.length === 0 ? (
        <p className="hint">
          暂无。登记替代来源是当前最高杠杆的补数据动作：公司关系填 <code>alt_suppliers</code>，
          能力依赖填 <code>alt_capabilities</code>。
        </p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>知识层</th>
              <th>上游</th>
              <th>依赖内容</th>
              <th>受影响下游</th>
              <th>替代来源</th>
            </tr>
          </thead>
          <tbody>
            {registered.map((g) => (
              <tr key={g.key}>
                <td>
                  <span className={`layer layer-${g.tier}`}>
                    {g.tier === 'capability' ? '能力依赖' : '公司关系'}
                  </span>
                </td>
                <td>{nameOf.get(g.src) ?? g.src}</td>
                <td>{g.item}</td>
                <td>{g.consumers.map((c) => nameOf.get(c) ?? c).join('、')}</td>
                <td>{g.alt.map((a) => nameOf.get(a) ?? a).join('、')}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
