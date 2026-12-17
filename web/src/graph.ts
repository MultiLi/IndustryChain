/** src -> dst -> 该关系对中最高的 subst_level */
export type Adjacency = Map<string, Map<string, number>>

export function buildAdj(edges: { src: string; dst: string; subst_level: number }[]): Adjacency {
  const g: Adjacency = new Map()
  for (const e of edges) {
    let row = g.get(e.src)
    if (!row) {
      row = new Map()
      g.set(e.src, row)
    }
    const prev = row.get(e.dst) ?? 0
    if (e.subst_level > prev) row.set(e.dst, e.subst_level)
  }
  return g
}

export function buildReverse(g: Adjacency): Adjacency {
  const r: Adjacency = new Map()
  for (const [u, row] of g) {
    for (const [v, s] of row) {
      let rr = r.get(v)
      if (!rr) {
        rr = new Map()
        r.set(v, rr)
      }
      rr.set(u, s)
    }
  }
  return r
}

export function reach(g: Adjacency, start: string): Set<string> {
  const seen = new Set<string>()
  const q = [start]
  while (q.length) {
    const u = q.shift()!
    for (const v of g.get(u)?.keys() ?? []) {
      if (!seen.has(v) && v !== start) {
        seen.add(v)
        q.push(v)
      }
    }
  }
  return seen
}

/** 入度为 0 的节点 = 供给源头。断供推演以它们为可达性起点。 */
export function rootsOf(nodeIds: string[], edges: { src: string; dst: string }[]): string[] {
  const hasIn = new Set(edges.map((e) => e.dst))
  return nodeIds.filter((id) => !hasIn.has(id))
}

/**
 * 从若干起点出发能到达的节点集合（含起点）。
 * blocked 节点及其关联边被视作不存在——用于"某节点断供后"的推演。
 */
export function reachFrom(g: Adjacency, starts: string[], blocked?: string): Set<string> {
  const seen = new Set<string>()
  const q: string[] = []
  for (const s of starts) {
    if (s === blocked || seen.has(s)) continue
    seen.add(s)
    q.push(s)
  }
  while (q.length) {
    const u = q.shift()!
    for (const v of g.get(u)?.keys() ?? []) {
      if (v === blocked || seen.has(v)) continue
      seen.add(v)
      q.push(v)
    }
  }
  return seen
}

/** 从起点出发的跳数层级（用于传导动画分层）。不可达则不在结果中。 */
export function hopLevels(g: Adjacency, start: string): Map<string, number> {
  const lv = new Map<string, number>([[start, 0]])
  const q = [start]
  while (q.length) {
    const u = q.shift()!
    const d = lv.get(u)!
    for (const v of g.get(u)?.keys() ?? []) {
      if (lv.has(v)) continue
      lv.set(v, d + 1)
      q.push(v)
    }
  }
  return lv
}

/** 跳数最少的路径。返回 null 表示不可达。 */
export function shortestPath(g: Adjacency, s: string, t: string): string[] | null {
  if (s === t) return [s]
  const prev = new Map<string, string>()
  const seen = new Set([s])
  const q = [s]
  while (q.length) {
    const u = q.shift()!
    for (const v of g.get(u)?.keys() ?? []) {
      if (seen.has(v)) continue
      seen.add(v)
      prev.set(v, u)
      if (v === t) {
        const path = [t]
        let cur = t
        while (prev.has(cur)) {
          cur = prev.get(cur)!
          path.unshift(cur)
        }
        return path
      }
      q.push(v)
    }
  }
  return null
}

/** 路径不可替代度 = 路径上各边 subst_level 的最小值（木桶短板）。 */
export function pathBottleneck(g: Adjacency, path: string[]): number {
  let m = 99
  for (let i = 0; i < path.length - 1; i++) {
    m = Math.min(m, g.get(path[i])?.get(path[i + 1]) ?? 0)
  }
  return m === 99 ? 0 : m
}

/**
 * 每个下游节点的最大路径不可替代度（max-min 路径）。
 * 警告：该指标随链长单调偏高，不可用于关键性排序。
 */
export function bestBottleneck(g: Adjacency, start: string): Map<string, number> {
  const best = new Map<string, number>([[start, 99]])
  let changed = true
  while (changed) {
    changed = false
    for (const [u, bu] of [...best]) {
      for (const [v, s] of g.get(u) ?? []) {
        const cand = Math.min(bu, s)
        if (cand > (best.get(v) ?? -1)) {
          best.set(v, cand)
          changed = true
        }
      }
    }
  }
  best.delete(start)
  return best
}
