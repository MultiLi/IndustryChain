import type {
  Assumption, BoardData, Candidate, Capability, CapabilityEdge, Dataset, Doc, Edge, EvidenceData,
  FlowData, Framework, Holder, Judgment, LedgerData, Meta, Node, Prediction, QueueRow,
  ReviewableData, StateGroup,
  ShadowEdge, StateVar,
} from './types'

const base = import.meta.env.BASE_URL

async function getJson<T>(name: string): Promise<T> {
  const res = await fetch(`${base}data/${name}.json`, { cache: 'no-store' })
  if (!res.ok) throw new Error(`加载 ${name}.json 失败: ${res.status}`)
  return res.json() as Promise<T>
}

/** 文档库允许缺失：老产物里没有 docs.json，页面不该整体加载失败。 */
async function getJsonOr<T>(name: string, fallback: T): Promise<T> {
  try {
    return await getJson<T>(name)
  } catch {
    return fallback
  }
}

export async function loadDataset(): Promise<Dataset> {
  const [nodes, edges, shadow, queue, capabilities, capabilityEdges, holders, meta, framework,
    candidates, docs, judgment, reviewable, ledger, stateGroups, evidence, stateVars, predictions,
    assumptions, board, flow] =
  await Promise.all([
    getJson<Node[]>('nodes'),
    getJson<Edge[]>('edges'),
    getJson<ShadowEdge[]>('shadow'),
    getJson<QueueRow[]>('queue'),
    getJson<Capability[]>('capabilities'),
    getJson<CapabilityEdge[]>('capability_edges'),
    getJson<Holder[]>('holders'),
    getJson<Meta>('meta'),
    getJson<Framework>('framework'),
    getJson<Candidate[]>('candidates'),
    getJsonOr<Doc[]>('docs', []),
    getJson<Judgment>('judgment'),
    // 盲态复核任务允许缺失：旧产物会退化成空任务列表，由页面提示重建。
    getJsonOr<ReviewableData>('reviewable', { blind: true, by_seat: {} }),
    getJsonOr<LedgerData>('ledger', {
      actor_actions: [], amendments: [], status_log: [], buffers: [], fin_quarterly: [],
    }),
    getJsonOr<StateGroup[]>('state_groups', []),
    // 原始凭证快照允许缺失：尚未导出过 evidence.json 的旧产物不该让整页加载失败。
    getJsonOr<EvidenceData>('evidence', { raws: [], links: [] }),
    getJsonOr<StateVar[]>('state_vars', []),
    getJsonOr<Prediction[]>('predictions', []),
    getJsonOr<Assumption[]>('assumptions', []),
    getJsonOr<BoardData>('board', {
      domain: { id: '', name: '', description: '' },
      expert_types: [],
      actors: {
        control_file: '',
        fingerprint: '',
        total_assignments: 0,
        active_assignments: 0,
        assignments: [],
      },
      slices: [],
      evidence: {
        by_tier: {},
        total: {
          total: 0,
          covered: 0,
          missing: 0,
          missing_by_decision: { hold: 0, reject: 0, promote: 0, undecided: 0 },
        },
      },
      unattributed: {},
    }),
    // 状态大盘导出允许缺失：旧产物没有 flow.json 时页面给重建提示，不拖垮整页。
    getJsonOr<FlowData | null>('flow', null),
  ])
  return {
    nodes, edges, shadow, queue, capabilities, capabilityEdges, holders, meta, framework, candidates,
    docs, judgment, reviewable, ledger, stateGroups, evidence, stateVars, predictions, assumptions,
    board, flow,
  }
}

/** 本地模式按需读取 raw 全文（由服务端从原件抽取并校验哈希）；只读发布版没有该接口。 */
export async function fetchRawText(rawId: string): Promise<{ ok: boolean; text?: string; error?: string }> {
  try {
    const res = await fetch(`./api/raw/${encodeURIComponent(rawId)}/text`, { cache: 'no-store' })
    const body = (await res.json()) as { ok?: boolean; text?: string; error?: string }
    if (!res.ok || !body.ok) return { ok: false, error: body.error ?? `HTTP ${res.status}` }
    return { ok: true, text: body.text ?? '' }
  } catch (e) {
    return { ok: false, error: e instanceof Error ? e.message : String(e) }
  }
}

// 写入不再经 data.ts 的旧 `/api/*` 接口：统一走 `studio.ts` 的 `/mcp` 客户端
// （与 MCP agent 同一凭证、同一 StudioService、同一发布语义）。
