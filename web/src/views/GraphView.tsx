import { useEffect, useMemo, useRef, useState } from 'react'
import { hopLevels, pathBottleneck, reach, reachFrom, rootsOf, shortestPath } from '../graph'
import type { Adjacency } from '../graph'
import { NODE_H, NODE_W, ROW_GAP, edgePath, layoutGraph } from '../layout'
import { label, layerOrder, nonFlowTypes, substMeaning } from '../types'
import type { Dataset, Edge, Node } from '../types'

interface Props {
  data: Dataset
  adj: Adjacency
  rev: Adjacency
}

const STROKE: Record<number, string> = {
  5: '#f85149',
  4: '#f0883e',
  3: '#7d8590',
  2: '#6e7681',
  1: '#484f58',
}

/** 一对节点之间的多条关系合并成一条线，tooltip 里展开明细。 */
interface Pair {
  key: string
  src: string
  dst: string
  edges: Edge[]
  maxSubst: number
}

/** 三种模式同处一张图：探索 / 断供推演 / 路径查询（原「路径与传导」并入此处）。 */
type Mode = 'explore' | 'disrupt' | 'path'

export default function GraphView({ data, adj, rev }: Props) {
  const init = useMemo(() => {
    const h = new URLSearchParams(window.location.hash.replace(/^#/, ''))
    const s = h.get('sel')
    const m = h.get('mode')
    return {
      sel: s && data.nodes.some((n) => n.id === s) ? s : null,
      mode: (m === 'disrupt' || m === 'path' ? m : 'explore') as Mode,
      from: h.get('from'),
      to: h.get('to'),
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const [sel, setSel] = useState<string | null>(init.sel)
  const [mode, setMode] = useState<Mode>(init.mode)
  // 路径查询的两个端点：旧版「路径与传导」页并进来了——同一个问题不该有两个入口、两套口径
  const [pathSrc, setPathSrc] = useState(
    () => init.from ?? data.nodes.find((n) => n.id === 'asml')?.id ?? data.nodes[0]?.id ?? '',
  )
  const [pathDst, setPathDst] = useState(
    () => init.to ?? data.nodes.find((n) => n.id === 'openai')?.id ?? data.nodes[1]?.id ?? '',
  )
  const [minSubst, setMinSubst] = useState(1)
  const [evFilter, setEvFilter] = useState('all')
  const [typeFilter, setTypeFilter] = useState('all')
  const [onlySingle, setOnlySingle] = useState(false)
  const [hover, setHover] = useState<{ pair: Pair; x: number; y: number } | null>(null)
  const [tf, setTf] = useState({ k: 1, x: 0, y: 0 })
  const wrapRef = useRef<HTMLDivElement>(null)
  const drag = useRef<{ x: number; y: number; tx: number; ty: number } | null>(null)

  // 深链：把当前选中与模式写回 hash，便于把某个推演视图直接发给别人
  useEffect(() => {
    const p = new URLSearchParams()
    if (sel) p.set('sel', sel)
    if (mode !== 'explore') p.set('mode', mode)
    if (mode === 'path') {
      if (pathSrc) p.set('from', pathSrc)
      if (pathDst) p.set('to', pathDst)
    }
    const next = p.toString()
    window.history.replaceState(null, '', next ? `#${next}` : window.location.pathname)
  }, [sel, mode, pathSrc, pathDst])

  const nodeById = useMemo(() => new Map(data.nodes.map((n) => [n.id, n])), [data.nodes])
  const nameOf = (id: string) => {
    const n = nodeById.get(id)
    return n ? n.name_zh || n.name : id
  }

  const fw = data.framework
  const NON_FLOW = useMemo(() => nonFlowTypes(fw), [fw])

  const layout = useMemo(
    () => layoutGraph(data.nodes, data.edges, layerOrder(fw)),
    [data.nodes, data.edges, fw],
  )

  /** 参与拓扑推断的边：排除 compat。展示仍用全量边。 */
  const flowEdges = useMemo(
    () => data.edges.filter((e) => !NON_FLOW.includes(e.type)),
    [data.edges, NON_FLOW],
  )

  const pairs = useMemo(() => {
    const pathMode = mode === 'path'
    const m = new Map<string, Pair>()
    for (const e of data.edges) {
      // 路径查询按全量流动边算路径：筛选条件在路径模式下不生效，避免"路径经过的边被筛掉"
      if (!pathMode) {
        if (e.subst_level < minSubst) continue
        if (evFilter !== 'all' && e.evidence !== evFilter) continue
        if (typeFilter !== 'all' && e.type !== typeFilter) continue
        if (onlySingle && !(e.subst_level >= 4 && !e.alt_suppliers)) continue
      }
      const key = `${e.src}->${e.dst}`
      const p = m.get(key)
      if (p) {
        p.edges.push(e)
        p.maxSubst = Math.max(p.maxSubst, e.subst_level)
      } else {
        m.set(key, { key, src: e.src, dst: e.dst, edges: [e], maxSubst: e.subst_level })
      }
    }
    return [...m.values()]
  }, [data.edges, minSubst, evFilter, typeFilter, onlySingle, mode])

  const pathRes = useMemo(
    () => (mode === 'path' ? shortestPath(adj, pathSrc, pathDst) : null),
    [mode, adj, pathSrc, pathDst],
  )
  const pathNodes = useMemo(() => new Set(pathRes ?? []), [pathRes])
  const pathPairs = useMemo(
    () =>
      new Set((pathRes ?? []).slice(0, -1).map((u, i) => `${u}->${pathRes![i + 1]}`)),
    [pathRes],
  )
  const pathBottleneckLv = useMemo(
    () => (pathRes && pathRes.length > 1 ? pathBottleneck(adj, pathRes) : 0),
    [pathRes, adj],
  )

  const sortedNodes = useMemo(
    () =>
      [...data.nodes].sort((a, b) =>
        (a.name_zh || a.name).localeCompare(b.name_zh || b.name, 'zh'),
      ),
    [data.nodes],
  )

  /** 路径模式下侧栏要展开每一跳的关系内容。 */
  const edgeItems = useMemo(() => {
    const m = new Map<string, string[]>()
    for (const e of data.edges) {
      const k = `${e.src}->${e.dst}`
      m.set(k, [...(m.get(k) ?? []), `${e.item}（不可替代性 ${e.subst_level} 级·${e.evidence}）`])
    }
    return m
  }, [data.edges])

  /**
   * 断供推演。分三档，因为"从源头是否可达"太弱：
   * 台积电有 15 个供应商，几乎永远不会彻底失联，但它丢了 EUV 光刻机就是致命打击。
   *   lost     彻底失联：从任何供给源头都不可达
   *   critical 关键投入中断：仍可达，但失去了 4/5 级关键投入
   *   hit      一般冲击：只失去 3 级及以下投入
   */
  const disrupt = useMemo(() => {
    if (mode !== 'disrupt' || !sel) return null
    const ids = data.nodes.map((n) => n.id)
    const roots = rootsOf(ids, flowEdges)
    const before = reachFrom(adj, roots)
    const after = reachFrom(adj, roots, sel)
    const lost = new Set([...before].filter((x) => !after.has(x) && x !== sel))
    const cut = new Set([sel, ...lost])
    const sev = new Map<string, number>()
    for (const e of flowEdges) {
      if (!cut.has(e.src) || cut.has(e.dst)) continue
      sev.set(e.dst, Math.max(sev.get(e.dst) ?? 0, e.subst_level))
    }
    const critical = new Set([...sev].filter(([, s]) => s >= 4).map(([k]) => k))
    const hit = new Set([...sev].filter(([, s]) => s < 4).map(([k]) => k))
    const levels = hopLevels(adj, sel)
    return { lost, critical, hit, levels, roots: roots.length, downstream: levels.size - 1 }
  }, [mode, sel, adj, data.nodes, flowEdges])

  const highlight = useMemo(() => {
    if (!sel) return null
    return { down: reach(adj, sel), up: reach(rev, sel) }
  }, [sel, adj, rev])

  const nodeState = (id: string) => {
    if (mode === 'path') {
      if (!pathRes) return 'dim'
      return pathNodes.has(id) ? 'down' : 'dim'
    }
    if (!sel) return 'idle'
    if (id === sel) return 'sel'
    if (disrupt?.lost.has(id)) return 'lost'
    if (disrupt?.critical.has(id)) return 'critical'
    if (highlight!.down.has(id)) return 'down'
    if (highlight!.up.has(id)) return 'up'
    return 'dim'
  }

  const pairState = (p: Pair) => {
    if (mode === 'path') return pathPairs.has(p.key) ? 'on' : 'dim'
    if (!sel) return 'idle'
    const { down, up } = highlight!
    const sOn = p.src === sel || down.has(p.src) || up.has(p.src)
    const dOn = p.dst === sel || down.has(p.dst) || up.has(p.dst)
    if (!sOn || !dOn) return 'dim'
    if (disrupt?.lost.has(p.dst)) return 'lost'
    if (disrupt?.critical.has(p.dst)) return 'critical'
    return 'on'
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
  }, [])

  /** 按容器大小自适应缩放，保证整张图一屏可见。 */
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
    if (fitted.current) return
    fitted.current = true
    fitView()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [layout])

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

  const selNode: Node | undefined = sel ? nodeById.get(sel) : undefined
  const outEdges = useMemo(
    () => (sel ? data.edges.filter((e) => e.src === sel) : []),
    [sel, data.edges],
  )
  const inEdges = useMemo(
    () => (sel ? data.edges.filter((e) => e.dst === sel) : []),
    [sel, data.edges],
  )
  // 供给清单只算供给边；适配（能用）与资本（投钱）单独成节，
  // 避免与"下游 N"的拓扑口径打架——它们都不发生在物料流动上。
  const outFlow = outEdges.filter((e) => !NON_FLOW.includes(e.type))
  const outNonFlow = outEdges.filter((e) => NON_FLOW.includes(e.type))
  const inFlow = inEdges.filter((e) => !NON_FLOW.includes(e.type))
  const inNonFlow = inEdges.filter((e) => NON_FLOW.includes(e.type))

  // 影子观察：市场/媒体声称存在、但证据为 D/E 级的关系。refuted 必须刺眼——
  // 被公开否认的关系若与"尚未证实"同等展示，等于替传闻背书。
  const shadowOn = useMemo(
    () => (sel ? data.shadow.filter((s) => s.src === sel || s.dst === sel) : []),
    [sel, data.shadow],
  )

  const connected = useMemo(() => {
    const used = new Set<string>()
    for (const p of pairs) {
      used.add(p.src)
      used.add(p.dst)
    }
    return used
  }, [pairs])

  return (
    <div className="graph-page">
      <div className="graph-main">
        <div className="toolbar">
          <div className="seg">
            <button
              className={mode === 'explore' ? 'seg-btn on' : 'seg-btn'}
              onClick={() => setMode('explore')}
            >
              上下游探索
            </button>
            <button
              className={mode === 'disrupt' ? 'seg-btn on' : 'seg-btn'}
              onClick={() => setMode('disrupt')}
            >
              断供推演
            </button>
            <button
              className={mode === 'path' ? 'seg-btn on' : 'seg-btn'}
              onClick={() => setMode('path')}
            >
              路径查询
            </button>
          </div>
          {mode === 'path' ? (
            <>
              <select
                className="select"
                value={pathSrc}
                onChange={(e) => setPathSrc(e.target.value)}
              >
                {sortedNodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name_zh || n.name}
                  </option>
                ))}
              </select>
              <span className="arrow">→</span>
              <select
                className="select"
                value={pathDst}
                onChange={(e) => setPathDst(e.target.value)}
              >
                {sortedNodes.map((n) => (
                  <option key={n.id} value={n.id}>
                    {n.name_zh || n.name}
                  </option>
                ))}
              </select>
              <span className="count">
                {pathRes
                  ? `最短路径 ${pathRes.length - 1} 跳 · 不可替代度 L${pathBottleneckLv}`
                  : '不可达'}
              </span>
            </>
          ) : (
            <>
              <select
                className="select"
                value={minSubst}
                onChange={(e) => setMinSubst(Number(e.target.value))}
              >
                <option value={1}>全部不可替代性</option>
                <option value={3}>≥ 3 级</option>
                <option value={4}>≥ 4 级</option>
                <option value={5}>仅 5 级</option>
              </select>
              <select
                className="select"
                value={evFilter}
                onChange={(e) => setEvFilter(e.target.value)}
              >
                <option value="all">全部证据等级</option>
                <option value="A">A 强制披露</option>
                <option value="B">B 公告/法说会</option>
                <option value="C">C 第三方数据</option>
              </select>
              <select
                className="select"
                value={typeFilter}
                onChange={(e) => setTypeFilter(e.target.value)}
              >
                <option value="all">全部关系类型</option>
                <option value="tech">技术</option>
                <option value="supply">供给</option>
                <option value="infra">基建</option>
                <option value="capital">资本</option>
                <option value="compat">适配（不参与推演）</option>
              </select>
              <label className="check">
                <input
                  type="checkbox"
                  checked={onlySingle}
                  onChange={(e) => setOnlySingle(e.target.checked)}
                />
                只看单点候选
              </label>
              <span className="count">
                {pairs.length} 条关系线 / {data.nodes.length} 节点
                {connected.size < data.nodes.length &&
                  `（${data.nodes.length - connected.size} 个在当前筛选下无关系）`}
              </span>
            </>
          )}
          <span className="grow" />
          <button className="btn ghost sm" onClick={fitView}>
            适应窗口
          </button>
        </div>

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
            适配/资本（不构成供给依赖）
          </span>
          {mode !== 'path' && (
            <>
              <span className="lg-item">
                <i className="lg-dot up" />
                上游
              </span>
              <span className="lg-item">
                <i className="lg-dot down" />
                下游
              </span>
            </>
          )}
          {mode === 'disrupt' && (
            <>
              <span className="lg-item">
                <i className="lg-dot lost" />
                彻底失联
              </span>
              <span className="lg-item">
                <i className="lg-dot crit" />
                关键投入中断
              </span>
            </>
          )}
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

              {pairs.map((p) => {
                const a = layout.pos.get(p.src)
                const b = layout.pos.get(p.dst)
                if (!a || !b) return null
                const st = pairState(p)
                const verified = p.edges.some((e) => e.bucket === 'core')
                // 纯非供给关系（该关系对只有适配/资本边）用点线，与供给边区分
                const nonFlowOnly = p.edges.every((e) => NON_FLOW.includes(e.type))
                return (
                  <path
                    key={p.key}
                    d={edgePath(a, b)}
                    className={`edge ${st}${nonFlowOnly ? ' compat' : ''}`}
                    stroke={nonFlowOnly ? '#a371f7' : STROKE[p.maxSubst] ?? '#484f58'}
                    strokeDasharray={nonFlowOnly ? '2 4' : verified ? undefined : '5 4'}
                    onMouseEnter={(e) => {
                      const r = wrapRef.current!.getBoundingClientRect()
                      setHover({ pair: p, x: e.clientX - r.left, y: e.clientY - r.top })
                    }}
                    onMouseLeave={() => setHover(null)}
                  />
                )
              })}

              {data.nodes.map((n) => {
                const p = layout.pos.get(n.id)
                if (!p) return null
                const orphan = !connected.has(n.id)
                const st = nodeState(n.id)
                const label = n.name_zh || n.name
                return (
                  <g
                    key={n.id}
                    transform={`translate(${p.x},${p.y})`}
                    className={`node ${st}${orphan ? ' orphan' : ''}`}
                    onClick={() =>
                      mode === 'path'
                        ? setPathDst(n.id)
                        : setSel(sel === n.id ? null : n.id)
                    }
                  >
                    <rect width={NODE_W} height={NODE_H} rx={5} className="node-box" />
                    <rect width={3} height={NODE_H} rx={1.5} className="node-bar" />
                    <text x={10} y={NODE_H / 2 + 4} className="node-label">
                      {label.length > 9 ? `${label.slice(0, 8)}…` : label}
                    </text>
                    {orphan ? (
                      <text x={NODE_W - 8} y={NODE_H / 2 + 4} className="node-tag warn" textAnchor="end">
                        无边
                      </text>
                    ) : (
                      n.listed === 'N' && (
                        <text x={NODE_W - 8} y={NODE_H / 2 + 4} className="node-tag" textAnchor="end">
                          未上市
                        </text>
                      )
                    )}
                  </g>
                )
              })}
            </g>
          </svg>

          {hover && (
            <div
              className="tip"
              style={{
                left: Math.min(hover.x + 14, (wrapRef.current?.clientWidth ?? 900) - 300),
                top: hover.y + 14,
              }}
            >
              <div className="tip-head">
                {nameOf(hover.pair.src)} <span className="arrow">→</span> {nameOf(hover.pair.dst)}
              </div>
              {hover.pair.edges.map((e) => (
                <div key={e.id} className="tip-row">
                  <span className={`lv lv${e.subst_level}`}>{e.subst_level} 级</span>
                  <span className="tip-item">{e.item}</span>
                  <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                  <span className={e.bucket === 'core' ? 'bucket core' : 'bucket prov'}>
                    {e.bucket === 'core' ? '已核验' : '未核验'}
                  </span>
                </div>
              ))}
              <div className="tip-foot">
                {hover.pair.edges.length > 1 && `${hover.pair.edges.length} 条关系合并显示 · `}
                {hover.pair.edges.every((e) => NON_FLOW.includes(e.type))
                  ? '适配关系：不构成供给依赖，不参与断供推演'
                  : '悬停查看明细'}
              </div>
            </div>
          )}
        </div>
      </div>

      <aside className="graph-side">
        {mode === 'path' ? (
          <div className="side-empty">
            <h3>路径查询</h3>
            <p className="hint">
              在工具栏选上下游两端（或点图上的节点设为终点），图高亮最短路径。
              路径不可替代度 = 链上最弱一环的木桶短板，整条链能被替代的程度由它决定。
            </p>
            {pathRes ? (
              <>
                <div className="disrupt-nums">
                  <div>
                    <span className="stat-num">{pathRes.length - 1}</span>
                    <span className="stat-label">跳数</span>
                  </div>
                  <div>
                    <span className="stat-num">{pathBottleneckLv} 级</span>
                    <span className="stat-label">路径不可替代度</span>
                  </div>
                </div>
                <ol className="path">
                  {pathRes.map((id, i) => (
                    <li key={id}>
                      <span className="path-node">{nameOf(id)}</span>
                      {i < pathRes.length - 1 && (
                        <span className="path-edge">
                          {edgeItems.get(`${id}->${pathRes[i + 1]}`)?.map((t, k) => (
                            <span key={k} className="path-item">
                              {t}
                            </span>
                          ))}
                        </span>
                      )}
                    </li>
                  ))}
                </ol>
                <p className="hint">
                  路径不可替代性 {pathBottleneckLv} 级 = {substMeaning(fw, pathBottleneckLv)}
                  （链上最弱一环）。图上只看流动边，适配与资本不参与。
                </p>
              </>
            ) : (
              <div className="note-box warn">
                <strong>不可达</strong>
                <span>
                  图中不存在 {nameOf(pathSrc)} → {nameOf(pathDst)} 的路径。注意：图尚未建全
                  （替代供应商与第二梯队供应商缺失），不可达不代表产业上不存在依赖。
                </span>
              </div>
            )}
          </div>
        ) : !selNode ? (
          <div className="side-empty">
            <h3>点击任意节点</h3>
            <p className="hint">
              {mode === 'explore'
                ? '高亮它的全部上游与下游，看清它站在链条的哪个位置。'
                : '把它当作断供点，推演哪些下游会彻底失去供给来源。'}
            </p>
            <h3>为什么图看起来"到处是单点"</h3>
            <p className="hint">
              {data.meta.counts.provisional} 条关系尚未核验（共 {data.meta.counts.edges} 条），
              替代供应商尚未登记进图。断供推演里的"失联"是<strong>当前建模下</strong>
              的结论，图补全后会减少。
            </p>
            <h3>虚线框 +「无边」</h3>
            <p className="hint">
              该节点在当前筛选下没有任何核心关系。可能是真缺边（如长江存储只有 D 级影子边），
              也可能是披露不足（如智谱招股书未披露算力供应商名称）。
            </p>
          </div>
        ) : (
          <>
            <div className="side-head">
              <h2>{selNode.name_zh || selNode.name}</h2>
              <button className="btn ghost sm" onClick={() => setSel(null)}>
                清除
              </button>
            </div>
            <p className="side-sub">
              {label(fw, 'layer', selNode.layer)} · {selNode.region}
              {selNode.ticker ? ` · ${selNode.ticker}` : ' · 未上市'}
            </p>
            {selNode.role && <p className="side-role">{selNode.role}</p>}

            {disrupt && (
              <div className="disrupt-box">
                <div className="disrupt-nums">
                  <div>
                    <span className="stat-num">{disrupt.downstream}</span>
                    <span className="stat-label">下游可达</span>
                  </div>
                  <div>
                    <span className="stat-num danger">{disrupt.critical.size}</span>
                    <span className="stat-label">关键投入中断</span>
                  </div>
                  <div>
                    <span className="stat-num danger">{disrupt.lost.size}</span>
                    <span className="stat-label">彻底失联</span>
                  </div>
                </div>

                {disrupt.lost.size > 0 && (
                  <>
                    <h3>彻底失联（{disrupt.lost.size}）</h3>
                    <div className="chips">
                      {[...disrupt.lost].map((id) => (
                        <span key={id} className="chip lost" onClick={() => setSel(id)}>
                          {nameOf(id)}
                        </span>
                      ))}
                    </div>
                  </>
                )}

                {disrupt.critical.size > 0 && (
                  <>
                    <h3>失去 4/5 级关键投入（{disrupt.critical.size}）</h3>
                    <div className="chips">
                      {[...disrupt.critical].map((id) => (
                        <span key={id} className="chip crit" onClick={() => setSel(id)}>
                          {nameOf(id)}
                        </span>
                      ))}
                    </div>
                  </>
                )}

                {disrupt.hit.size > 0 && (
                  <p className="hint">另有 {disrupt.hit.size} 个下游仅失去 3 级及以下投入。</p>
                )}

                <p className="hint">
                  判据：从 {disrupt.roots} 个供给源头出发，去掉该节点后不可达即失联；
                  仍可达但丢了 4/5 级投入记为关键中断。
                  <strong>未登记的替代供应商不在图里，结论偏悲观</strong>——
                  「彻底失联」更可能是图缺边，而非产业事实。
                </p>
              </div>
            )}

            {highlight && !disrupt && (
              <div className="disrupt-nums">
                <div>
                  <span className="stat-num">{highlight.down.size}</span>
                  <span className="stat-label">下游</span>
                </div>
                <div>
                  <span className="stat-num">{highlight.up.size}</span>
                  <span className="stat-label">上游</span>
                </div>
              </div>
            )}

            <h3>它供给谁（{outFlow.length}）</h3>
            {outFlow.length === 0 && <p className="hint">无供给出边。</p>}
            {outFlow.map((e) => (
              <div key={e.id} className="rel" onClick={() => setSel(e.dst)}>
                <div className="rel-top">
                  <span className="rel-name">{nameOf(e.dst)}</span>
                  <span className={`lv lv${e.subst_level}`}>{e.subst_level} 级</span>
                  <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                </div>
                <div className="rel-item">
                  {label(fw, 'edge_type', e.type)} · {e.item}
                </div>
              </div>
            ))}

            {outNonFlow.length > 0 && (
              <>
                <h3>非供给关系（{outNonFlow.length}）</h3>
                <p className="hint">
                  适配是"能用"，资本是"投钱"，两者都不构成供给依赖，
                  不参与断供推演：某芯片被适配、或股东撤资，都不等于这条链断料。
                </p>
                {outNonFlow.map((e) => (
                  <div key={e.id} className="rel compat" onClick={() => setSel(e.dst)}>
                    <div className="rel-top">
                      <span className="rel-name">{nameOf(e.dst)}</span>
                      <span className="tag-compat">{label(fw, 'edge_type', e.type)}</span>
                      <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                    </div>
                    <div className="rel-item">{e.item}</div>
                  </div>
                ))}
              </>
            )}

            <h3>谁供给它（{inFlow.length}）</h3>
            {inFlow.length === 0 && <p className="hint">无供给入边：供给源头。</p>}
            {inFlow.map((e) => (
              <div key={e.id} className="rel" onClick={() => setSel(e.src)}>
                <div className="rel-top">
                  <span className="rel-name">{nameOf(e.src)}</span>
                  <span className={`lv lv${e.subst_level}`}>{e.subst_level} 级</span>
                  <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                </div>
                <div className="rel-item">
                  {label(fw, 'edge_type', e.type)} · {e.item}
                </div>
              </div>
            ))}

            {inNonFlow.length > 0 && (
              <>
                <h3>谁与它有非供给关系（{inNonFlow.length}）</h3>
                {inNonFlow.map((e) => (
                  <div key={e.id} className="rel compat" onClick={() => setSel(e.src)}>
                    <div className="rel-top">
                      <span className="rel-name">{nameOf(e.src)}</span>
                      <span className="tag-compat">{label(fw, 'edge_type', e.type)}</span>
                      <span className={`ev ev${e.evidence}`}>{e.evidence}</span>
                    </div>
                    <div className="rel-item">{e.item}</div>
                  </div>
                ))}
              </>
            )}

            {shadowOn.length > 0 && (
              <>
                <h3>影子观察（{shadowOn.length}）</h3>
                <p className="hint">
                  以下为 D/E 级证据，<strong>不参与任何推断与结论</strong>。
                  「已否认」表示有主体公开否认该关系——它与「尚未证实」不是一回事。
                </p>
                {shadowOn.map((s) => {
                  const other = s.src === sel ? s.dst : s.src
                  const arrow = s.src === sel ? '→' : '←'
                  return (
                    <div
                      key={s.id}
                      className={`rel shadow ${s.status === 'refuted' ? 'refuted' : ''}`}
                      onClick={() => setSel(other)}
                    >
                      <div className="rel-top">
                        <span className="rel-name">
                          {arrow} {nameOf(other)}
                        </span>
                        <span
                          className={`tag-shadow ${
                            s.status === 'refuted' ? 'refuted' : ''
                          }`}
                        >
                          {s.status === 'refuted'
                            ? '已否认'
                            : s.status === 'corroborated'
                              ? '已印证'
                              : '观察中'}
                        </span>
                        <span className={`ev ev${s.evidence}`}>{s.evidence}</span>
                      </div>
                      <div className="rel-item">
                        {s.item}
                        {s.claim_source ? ` · ${s.claim_source}` : ''}
                      </div>
                      {s.note && <div className="rel-note">{s.note}</div>}
                    </div>
                  )
                })}
              </>
            )}
          </>
        )}
      </aside>
    </div>
  )
}
