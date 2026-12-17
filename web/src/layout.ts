/**
 * 分层 DAG 布局：行 = 产业链层级（上游在上，下游在下），列 = 层内次序。
 *
 * 为什么是纵向：14 个层级横排需要 2500px 以上宽度，在常规视口里必然被截断，
 * 而纵向只需 14 行、最宽 9 个节点，能完整落在一屏内。产业链"从上游流向下游"
 * 的直觉也更适合自上而下。
 *
 * 层内次序用重心法（barycenter）迭代降低连线交叉：每个节点取其邻居列号的均值，
 * 按均值重排。往返扫 6 轮即收敛，65 节点规模无需更重的算法。
 *
 * 布局只决定"看起来怎样"，不参与任何分析结论——分析一律走 graph.ts 的图算法。
 */
/** 公司节点与能力节点共用这套布局：只要 id / 名称 / 产业环节就能排。 */
export interface LayoutNode {
  id: string
  name: string
  name_zh: string
  layer: string
}

export const NODE_W = 128
export const NODE_H = 30
export const COL_GAP = 140
export const ROW_GAP = 52
export const GUTTER = 70
export const PAD_Y = 20

export interface Placed {
  x: number
  y: number
  row: number
  col: number
}

export interface Band {
  layer: string
  y: number
  count: number
}

export interface Layout {
  pos: Map<string, Placed>
  bands: Band[]
  width: number
  height: number
}

export function layoutGraph(
  nodes: LayoutNode[],
  edges: { src: string; dst: string }[],
  layerOrder: string[],
): Layout {
  const byLayer = new Map<string, LayoutNode[]>()
  for (const n of nodes) byLayer.set(n.layer, [...(byLayer.get(n.layer) ?? []), n])

  const layers = layerOrder.filter((l) => byLayer.has(l))
  const label = (n: LayoutNode) => n.name_zh || n.name
  const col = new Map<string, number>()
  for (const l of layers) {
    const list = byLayer.get(l)!.sort((a, b) => label(a).localeCompare(label(b), 'zh'))
    list.forEach((n, i) => col.set(n.id, i))
  }

  // 邻居表（不含同层，避免自己拉自己）
  const layerOf = new Map(nodes.map((n) => [n.id, n.layer]))
  const nbrs = new Map<string, string[]>()
  for (const e of edges) {
    if (layerOf.get(e.src) === layerOf.get(e.dst)) continue
    nbrs.set(e.src, [...(nbrs.get(e.src) ?? []), e.dst])
    nbrs.set(e.dst, [...(nbrs.get(e.dst) ?? []), e.src])
  }

  for (let sweep = 0; sweep < 6; sweep++) {
    const order = sweep % 2 === 0 ? layers : [...layers].reverse()
    for (const l of order) {
      const list = byLayer.get(l)!
      if (list.length < 2) continue
      const bary = new Map<string, number>()
      list.forEach((n, i) => {
        const ns = (nbrs.get(n.id) ?? []).filter((x) => col.has(x))
        bary.set(n.id, ns.length ? ns.reduce((a, b) => a + col.get(b)!, 0) / ns.length : i)
      })
      list.sort(
        (a, b) => bary.get(a.id)! - bary.get(b.id)! || label(a).localeCompare(label(b), 'zh'),
      )
      list.forEach((n, i) => col.set(n.id, i))
    }
  }

  const maxCols = Math.max(1, ...layers.map((l) => byLayer.get(l)!.length))
  const pos = new Map<string, Placed>()
  const bands: Band[] = []
  layers.forEach((l, ri) => {
    const list = byLayer.get(l)!
    const y = PAD_Y + ri * ROW_GAP
    bands.push({ layer: l, y, count: list.length })
    const offset = (maxCols - list.length) / 2
    list.forEach((n, ci) => {
      pos.set(n.id, { x: GUTTER + (ci + offset) * COL_GAP, y, row: ri, col: ci })
    })
  })

  return {
    pos,
    bands,
    width: GUTTER + maxCols * COL_GAP - (COL_GAP - NODE_W) + 20,
    height: PAD_Y + layers.length * ROW_GAP - (ROW_GAP - NODE_H) + 12,
  }
}

/** 边的走线。跨层正向边走竖向贝塞尔；同层或反向边走侧向弧线，避免与正向边混淆。 */
export function edgePath(a: Placed, b: Placed): string {
  if (b.row > a.row) {
    const x1 = a.x + NODE_W / 2
    const y1 = a.y + NODE_H
    const x2 = b.x + NODE_W / 2
    const y2 = b.y
    const dy = Math.max(16, (y2 - y1) / 2)
    return `M ${x1} ${y1} C ${x1} ${y1 + dy}, ${x2} ${y2 - dy}, ${x2} ${y2}`
  }
  const x1 = a.x + NODE_W
  const y1 = a.y + NODE_H / 2
  const x2 = b.x + NODE_W
  const y2 = b.y + NODE_H / 2
  const bulge = 22 + Math.min(34, Math.abs(a.row - b.row) * 9)
  return `M ${x1} ${y1} C ${x1 + bulge} ${y1}, ${x2 + bulge} ${y2}, ${x2} ${y2}`
}
