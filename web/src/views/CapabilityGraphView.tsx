import { useEffect, useMemo, useRef, useState } from 'react'
import { buildAdj, buildReverse, reach } from '../graph'
import { NODE_H, NODE_W, ROW_GAP, edgePath, layoutGraph } from '../layout'
import { label, layerOrder, substMeaning } from '../types'
import type { Capability, Dataset } from '../types'
import { expertSummary } from '../knowledge'

/**
 * 能力依赖图：节点是能力（不是公司），边是物理依赖（做 X 必须有 Y）。
 *
 * 这里与公司关系图共用交互（分层布局 / 选中高亮上下游 / 侧栏明细 / 表图切换），
 * 但**不做断供推演**：能力层的替代口径与单点判定在「单点清单」里按 capability 归组处理。
 */

const STROKE: Record<number, string> = {
  5: '#f85149',
  4: '#f0883e',
  3: '#7d8590',
  2: '#6e7681',
  1: '#484f58',
}

function CapabilityTable({ data }: { data: Dataset }) {
  const fw = data.framework
  const { capabilities, capabilityEdges, holders, nodes } = data
  const nodeName = useMemo(
    () => new Map(nodes.map((n) => [n.id, n.name_zh || n.name])),
    [nodes],
  )
  const holdersBy = useMemo(() => {
    const m = new Map<string, typeof holders>()
    for (const h of holders) {
      const arr = m.get(h.capability_id) ?? []
      arr.push(h)
      m.set(h.capability_id, arr)
    }
    return m
  }, [holders])

  return (
    <>
      <table className="table">
        <thead>
          <tr>
            <th>能力</th>
            <th>类型</th>
            <th>关键技术规格 / 代际</th>
            <th>持有者</th>
            <th>关键上游技术</th>
            <th>上游</th>
            <th>下游</th>
            <th>上游最长交付</th>
          </tr>
        </thead>
        <tbody>
          {capabilities.map((c) => {
            const out = capabilityEdges.filter((e) => e.src === c.id)
            const inn = capabilityEdges.filter((e) => e.dst === c.id)
            const lead = inn.length ? Math.max(...inn.map((e) => e.lead_time_months || 0)) : 0
            const hs = holdersBy.get(c.id) ?? []
            return (
              <tr key={c.id}>
                <td>
                  <div>{c.name_zh || c.name}</div>
                  <code className="dim">{c.id}</code>
                </td>
                <td className="dim nowrap">{label(fw, 'capability_kind', c.kind)}</td>
                <td className="item-col">{c.spec || <span className="dim">—</span>}</td>
                <td>
                  {hs.length === 0 ? (
                    <span className="dim">无持有者</span>
                  ) : (
                    hs.map((h) => (
                      <span
                        key={h.id}
                        className={h.role === 'sole' ? 'mini sole' : 'mini'}
                        title={h.note || h.source_expect}
                      >
                        {nodeName.get(h.node_id) ?? h.node_id} · {label(fw, 'holder_role', h.role)}
                      </span>
                    ))
                  )}
                </td>
                <td className="item-col">
                  {inn.length === 0 ? (
                    <span className="dim">供给源头</span>
                  ) : (
                    inn.map((e) => (
                      <div key={e.id} className="cap-tech-item">
                        {e.item}
                        <span className={`lv lv${e.subst_level}`}>{e.subst_level} 级</span>
                      </div>
                    ))
                  )}
                </td>
                <td className="num">{inn.length}</td>
                <td className="num">{out.length}</td>
                <td className="num">{lead > 0 ? `${lead} 月` : <span className="dim">—</span>}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="hint">
        上游 = 实现该能力所必需的前提能力数（入边），下游 = 依赖该能力的能力数（出边）。
        「上游最长交付」只是扩产周期的量级估计，不是交期承诺——时间窗推导只能用它的量级。
      </p>
    </>
  )
}

export default function CapabilityGraphView({ data }: { data: Dataset }) {
  const fw = data.framework
  const { capabilities, capabilityEdges, holders, nodes } = data
  const [view, setView] = useState<'graph' | 'table'>('graph')
  const [sel, setSel] = useState<string | null>(null)
  const [tf, setTf] = useState({ k: 1, x: 0, y: 0 })
  const wrapRef = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; tx: number; ty: number } | null>(null)

  const capById = useMemo(() => new Map(capabilities.map((c) => [c.id, c])), [capabilities])
  const nodeName = useMemo(() => new Map(nodes.map((n) => [n.id, n.name_zh || n.name])), [nodes])
  const holdersBy = useMemo(() => {
    const m = new Map<string, typeof holders>()
    for (const h of holders) {
      const arr = m.get(h.capability_id) ?? []
      arr.push(h)
      m.set(h.capability_id, arr)
    }
    return m
  }, [holders])

  /** 只有 requires 构成依赖：substitutes 是替代关系，不进可达性高亮。 */
  const requiresEdges = useMemo(
    () => capabilityEdges.filter((e) => e.relation === 'requires'),
    [capabilityEdges],
  )

  const adj = useMemo(() => buildAdj(requiresEdges), [requiresEdges])
  const rev = useMemo(() => buildReverse(adj), [adj])

  const layout = useMemo(
    () => layoutGraph(capabilities, capabilityEdges, layerOrder(fw)),
    [capabilities, capabilityEdges, fw],
  )

  const highlight = useMemo(() => {
    if (!sel) return null
    return { down: reach(adj, sel), up: reach(rev, sel) }
  }, [sel, adj, rev])

  const nodeState = (id: string) => {
    if (!sel) return 'idle'
    if (id === sel) return 'sel'
    if (highlight!.down.has(id)) return 'down'
    if (highlight!.up.has(id)) return 'up'
    return 'dim'
  }

  const edgeState = (e: { src: string; dst: string }) => {
    if (!sel) return ''
    const { down, up } = highlight!
    const sOn = e.src === sel || down.has(e.src) || up.has(e.src)
    const dOn = e.dst === sel || down.has(e.dst) || up.has(e.dst)
    return sOn && dOn ? '' : 'dim'
  }

  useEffect(() => {
    const el = wrapRef.current
    if (!el) return
    const onWheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      const px = e.clientX - r.left
      const py = e.clientY - r.top
      setTf((t) => {
        const k = Math.min(2.4, Math.max(0.35, t.k * (e.deltaY < 0 ? 1.1 : 1 / 1.1)))
        const r2 = k / t.k
        return { k, x: px - (px - t.x) * r2, y: py - (py - t.y) * r2 }
      })
    }
    el.addEventListener('wheel', onWheel, { passive: false })
    return () => el.removeEventListener('wheel', onWheel)
  }, [view])

  const fitView = () => {
    const el = wrapRef.current
    if (!el) return
    const k = Math.min(1, (el.clientWidth - 8) / layout.width, (el.clientHeight - 8) / layout.height)
    if (k <= 0) return
    setTf({
      k,
      x: (el.clientWidth - layout.width * k) / 2,
      y: Math.max(0, (el.clientHeight - layout.height * k) / 2),
    })
  }
  const fitted = useRef(false)
  useEffect(() => {
    if (view !== 'graph' || fitted.current) return
    fitted.current = true
    fitView()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout, view])

  const onDown = (e: React.PointerEvent) => {
    if ((e.target as Element).closest('.node')) return
    drag.current = { x: e.clientX, y: e.clientY, tx: tf.x, ty: tf.y }
    ;(e.currentTarget as Element).setPointerCapture(e.pointerId)
  }
  const onMove = (e: React.PointerEvent) => {
    const d = drag.current
    if (!d) return
    setTf((t) => ({ ...t, x: d.tx + e.clientX - d.x, y: d.ty + e.clientY - d.y }))
  }
  const onUp = () => {
    drag.current = null
  }

  const selCap: Capability | undefined = sel ? capById.get(sel) : undefined
  const upEdges = useMemo(
    () => (sel ? capabilityEdges.filter((e) => e.dst === sel) : []),
    [sel, capabilityEdges],
  )
  const downEdges = useMemo(
    () => (sel ? capabilityEdges.filter((e) => e.src === sel) : []),
    [sel, capabilityEdges],
  )
  const selHolders = sel ? (holdersBy.get(sel) ?? []) : []
  const selNote = selCap ? expertSummary(selCap.note) : ''

  const verifiedCount = capabilityEdges.filter((e) => e.bucket === 'core').length

  return (
    <div className={view === 'graph' ? 'graph-page' : 'graph-page solo'}>
      <div className="graph-main">
        <div className="toolbar">
          <div className="seg">
            <button
              className={view === 'graph' ? 'seg-btn on' : 'seg-btn'}
              onClick={() => setView('graph')}
            >
              能力依赖图
            </button>
            <button
              className={view === 'table' ? 'seg-btn on' : 'seg-btn'}
              onClick={() => setView('table')}
            >
              能力表格
            </button>
          </div>
          <span className="count">
            {capabilities.length} 个能力 / {capabilityEdges.length} 条依赖（已核验 {verifiedCount}）
            / {holders.length} 条持有关系
          </span>
          {view === 'graph' && (
            <>
              <span className="grow" />
              <button className="btn ghost sm" onClick={fitView}>
                适应窗口
              </button>
            </>
          )}
        </div>

        {view === 'table' ? (
          <CapabilityTable data={data} />
        ) : (
          <>
            <div className="legend">
              <span className="lg-title">不可替代性</span>
              {[5, 4, 3].map((l) => (
                <span key={l} className="lg-item">
                  <i className="lg-line" style={{ background: STROKE[l] }} />
                  不可替代性 {l} 级 · {substMeaning(fw, l)}
                </span>
              ))}
              <span className="lg-item">
                <i className="lg-line dash" />
                未核验
              </span>
              <span className="lg-item">
                <i className="lg-line compat" />
                substitutes 替代
              </span>
              <span className="lg-item">
                <i className="lg-dot up" />
                上游（它依赖的能力）
              </span>
              <span className="lg-item">
                <i className="lg-dot down" />
                下游（依赖它的能力）
              </span>
              <span className="lg-sep" />
              <span className="lg-hint">滚轮缩放 · 拖拽平移 · 点击节点</span>
            </div>

            <div
              className="graph-wrap"
              ref={wrapRef}
              onPointerDown={onDown}
              onPointerMove={onMove}
              onPointerUp={onUp}
              onPointerLeave={onUp}
            >
              <svg width="100%" height="100%" className="graph">
                <g transform={`translate(${tf.x},${tf.y}) scale(${tf.k})`}>
                  {layout.bands.map((b) => (
                    <g key={b.layer}>
                      <text x={4} y={b.y + NODE_H / 2 + 4} className="col-label">
                        {label(fw, 'layer', b.layer)}
                      </text>
                      <line
                        x1={0}
                        y1={b.y + NODE_H + (ROW_GAP - NODE_H) / 2}
                        x2={layout.width}
                        y2={b.y + NODE_H + (ROW_GAP - NODE_H) / 2}
                        className="col-line"
                      />
                    </g>
                  ))}

                  {capabilityEdges.map((e) => {
                    const a = layout.pos.get(e.src)
                    const b = layout.pos.get(e.dst)
                    if (!a || !b) return null
                    const subst = e.relation === 'substitutes'
                    return (
                      <path
                        key={e.id}
                        d={edgePath(a, b)}
                        className={`edge ${edgeState(e)}${subst ? ' compat' : ''}`}
                        stroke={subst ? '#a371f7' : STROKE[e.subst_level] ?? '#484f58'}
                        strokeDasharray={subst ? '2 4' : e.bucket === 'core' ? undefined : '5 4'}
                      />
                    )
                  })}

                  {capabilities.map((c) => {
                    const p = layout.pos.get(c.id)
                    if (!p) return null
                    const st = nodeState(c.id)
                    const text = c.name_zh || c.name
                    return (
                      <g
                        key={c.id}
                        transform={`translate(${p.x},${p.y})`}
                        className={`node ${st}`}
                        onClick={() => setSel(sel === c.id ? null : c.id)}
                      >
                        <rect width={NODE_W} height={NODE_H} rx={5} className="node-box" />
                        <rect width={3} height={NODE_H} rx={1.5} className="node-bar" />
                        <text x={10} y={NODE_H / 2 + 4} className="node-label">
                          {text.length > 9 ? `${text.slice(0, 8)}…` : text}
                        </text>
                      </g>
                    )
                  })}
                </g>
              </svg>
            </div>
          </>
        )}
      </div>

      {view === 'graph' && (
        <aside className="graph-side">
        {!selCap ? (
          <div className="side-empty">
            <h3>点击任意能力</h3>
            <p className="hint">高亮它的上下游能力，并查看关键技术规格、关键依赖技术、持有者与科技观测入口。节点是能力（不是公司），边是物理依赖「做 X 必须有 Y」。</p>
            <h3>能力依赖与公司关系别混读</h3>
            <p className="hint">
              能力依赖说「做 EUV 光刻机必须有 EUV 光学系统」——主体是能力与工艺，变化尺度 5–10 年；
              公司关系说「ASML 控股/供货给谁」——主体是公司，按季度变化。
              公司只是能力的<strong>持有者</strong>，持有关系在能力详情里列。
            </p>
            <h3>这张图缺什么</h3>
            <p className="hint">
              已核验 {verifiedCount} / {capabilityEdges.length} 条依赖；
              未核验的边画成虚线，不能当作事实引用。替代来源登记在{' '}
              <code>alt_capabilities</code>，单点判定看「单点清单」。
            </p>
          </div>
        ) : (
          <>
            <div className="side-head">
              <h2>{selCap.name_zh || selCap.name}</h2>
              <button className="btn ghost sm" onClick={() => setSel(null)}>
                清除
              </button>
            </div>
            <p className="side-sub">
              <code>{selCap.id}</code> ·{' '}
              {label(fw, 'capability_kind', selCap.kind) === label(fw, 'layer', selCap.layer)
                ? label(fw, 'layer', selCap.layer)
                : `${label(fw, 'capability_kind', selCap.kind)} · ${label(fw, 'layer', selCap.layer)}`}
            </p>
            <h3>关键技术规格</h3>
            {selCap.spec ? (
              <p className="side-role">{selCap.spec}</p>
            ) : (
              <p className="hint">未登记规格。</p>
            )}
            {selNote && (
              <>
                <h3>专家解读</h3>
                <p className="side-role">{selNote}</p>
              </>
            )}

            <h3>持有者（{selHolders.length}）</h3>
            {selHolders.length === 0 ? (
              <p className="hint">未登记持有者。</p>
            ) : (
              selHolders.map((h) => (
                <div key={h.id} className="rel">
                  <div className="rel-top">
                    <span className="rel-name">{nodeName.get(h.node_id) ?? h.node_id}</span>
                    <span className={h.role === 'sole' ? 'tag-compat' : 'mini'}>
                      {label(fw, 'holder_role', h.role)}
                    </span>
                  </div>
                  <div className="rel-item">
                    {h.share ? `份额 ${h.share}${h.share_basis ? ` · ${h.share_basis}` : ''}` : '份额未登记'}
                    {expertSummary(h.note) ? ` · ${expertSummary(h.note)}` : ''}
                  </div>
                </div>
              ))
            )}

            <h3>它依赖谁（{upEdges.length}）</h3>
            {upEdges.length === 0 && <p className="hint">无入边：它是供给源头。</p>}
            {upEdges.map((e) => (
              <div key={e.id} className="rel" onClick={() => setSel(e.src)}>
                <div className="rel-top">
                  <span className="rel-name">{capById.get(e.src)?.name_zh || e.src}</span>
                  <span className={`lv lv${e.subst_level}`}>{e.subst_level} 级</span>
                  <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                </div>
                <div className="side-dep-tech">
                  <span>关键技术</span>
                  {e.item}
                </div>
                <div className="rel-item">
                  {label(fw, 'relation', e.relation)}
                  {e.lead_time_months ? ` · 周期约 ${e.lead_time_months} 个月` : ''}
                  {' · '}
                  {e.bucket === 'core' ? `已核验 ${e.last_verified}` : '待核验'}
                </div>
                {expertSummary(e.note) && (
                  <div className="rel-item side-dep-note">{expertSummary(e.note)}</div>
                )}
              </div>
            ))}

            <h3>谁依赖它（{downEdges.length}）</h3>
            {downEdges.length === 0 && <p className="hint">无出边：没有其他能力依赖它。</p>}
            {downEdges.map((e) => (
              <div key={e.id} className="rel" onClick={() => setSel(e.dst)}>
                <div className="rel-top">
                  <span className="rel-name">{capById.get(e.dst)?.name_zh || e.dst}</span>
                  <span className={`lv lv${e.subst_level}`}>{e.subst_level} 级</span>
                  <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                </div>
                <div className="side-dep-tech">
                  <span>关键技术</span>
                  {e.item}
                </div>
                <div className="rel-item">
                  {label(fw, 'relation', e.relation)}
                  {e.lead_time_months ? ` · 周期约 ${e.lead_time_months} 个月` : ''}
                  {' · '}
                  {e.bucket === 'core' ? `已核验 ${e.last_verified}` : '待核验'}
                </div>
                {expertSummary(e.note) && (
                  <div className="rel-item side-dep-note">{expertSummary(e.note)}</div>
                )}
              </div>
            ))}

            <p className="hint side-obs-link">
              想看产能、良率、交期等数值？到「关键技术 → 科技观测」或打开该能力的档案。
            </p>
          </>
        )}
        </aside>
      )}
    </div>
  )
}
