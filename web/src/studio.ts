import type { ActorAssignment } from './types'

/**
 * 浏览器 → Studio 服务端 `/mcp` 的统一客户端。
 *
 * 人与 agent 平权的关键：前端写入不另开 REST 后门，而是绑定同一张 Studio MCP
 * 凭证（Bearer token → principal → 席位/专长/actor 指派），调用同一个 `/mcp`
 * 端点的 `studio_*` 工具。token 只保存在 sessionStorage（关闭标签页失效），
 * 不进入静态产物或构建数据。
 */

const base = import.meta.env.BASE_URL
const TOKEN_KEY = 'ic_studio_mcp_token'
let memoryToken = ''

export interface BackendInfo {
  /** 本机是否存在 ic.serve（提供 /api/raw 全文读取与 /mcp）。 */
  local: boolean
  /** /mcp 是否启用了凭证配置（否则页面只能读）。 */
  mcpEnabled: boolean
}

export interface Identity {
  principal: string
  /** 当前凭证被授予的写席位上限；只读凭证为空。 */
  allowedSeats: string[]
  /** 当前 principal 在当前环境的运行期 actor 指派。 */
  assignments: ActorAssignment[]
}

export interface WritableSeat {
  seat: string
  specialties: string[]
}

export interface StudioOk<T> {
  ok: true
  data: T
}

export interface StudioFail {
  ok: false
  code: string
  error: string
  status?: number
  /** 凭证缺失/无效：UI 可以引导重新绑定凭证。 */
  auth?: boolean
}

export type StudioResult<T> = StudioOk<T> | StudioFail

export interface WriteMeta {
  message?: string
  published?: boolean
  publish_error?: string
  rebuilt?: string[]
  preview_url?: string
  preview_up?: boolean
}

export interface McpToolInfo {
  name: string
  title?: string
  description?: string
  inputSchema?: {
    type?: string
    properties?: Record<string, Record<string, unknown>>
    required?: string[]
    additionalProperties?: boolean
  }
  annotations?: {
    readOnlyHint?: boolean
    destructiveHint?: boolean
    idempotentHint?: boolean
    openWorldHint?: boolean
  }
}

export function readToken(): string {
  try {
    const t = sessionStorage.getItem(TOKEN_KEY) ?? ''
    return t || memoryToken
  } catch {
    return memoryToken
  }
}

export function writeToken(token: string): void {
  const t = token.trim()
  memoryToken = t
  try {
    if (t) sessionStorage.setItem(TOKEN_KEY, t)
    else sessionStorage.removeItem(TOKEN_KEY)
  } catch {
    // 无 sessionStorage 时退化为当前页面内存中的 token；刷新后失效
  }
}

export async function detectBackend(): Promise<BackendInfo> {
  try {
    const res = await fetch(`${base}api/ping`, { cache: 'no-store' })
    if (!res.ok) return { local: false, mcpEnabled: false }
    const body = (await res.json()) as { mode?: string; mcp?: boolean }
    const local = body.mode === 'local'
    return { local, mcpEnabled: local && body.mcp === true }
  } catch {
    return { local: false, mcpEnabled: false }
  }
}

let nextRpcId = 1

export async function mcpRpc<T = unknown>(
  method: string,
  params: Record<string, unknown> = {},
): Promise<StudioResult<T>> {
  const token = readToken()
  if (!token) {
    return {
      ok: false,
      code: 'NO_TOKEN',
      error: '未绑定 Studio 凭证：请先点击右上角「绑定凭证」',
      auth: true,
    }
  }
  let res: Response
  try {
    res = await fetch(`${base}mcp`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        jsonrpc: '2.0',
        id: nextRpcId++,
        method,
        params,
      }),
      cache: 'no-store',
    })
  } catch (e) {
    return {
      ok: false,
      code: 'NETWORK',
      error: `无法连接 Studio 服务端：${e instanceof Error ? e.message : String(e)}`,
    }
  }
  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    body = null
  }
  const obj = (body && typeof body === 'object' ? body : {}) as Record<string, unknown>
  if (!res.ok) {
    const message = typeof obj.message === 'string'
      ? obj.message
      : typeof obj.error === 'string' ? obj.error : `HTTP ${res.status}`
    if (res.status === 401) {
      return {
        ok: false,
        code: 'UNAUTHORIZED',
        error: `凭证无效或已撤销：${message}`,
        status: res.status,
        auth: true,
      }
    }
    if (res.status === 403) {
      return { ok: false, code: String(obj.error ?? 'FORBIDDEN'), error: message, status: res.status }
    }
    return {
      ok: false,
      code: typeof obj.error === 'string' ? obj.error : `HTTP_${res.status}`,
      error: message,
      status: res.status,
    }
  }
  const rpcError = obj.error as Record<string, unknown> | undefined
  if (rpcError) {
    const data = (rpcError.data && typeof rpcError.data === 'object'
      ? rpcError.data : {}) as Record<string, unknown>
    return {
      ok: false,
      code: String(data.code ?? rpcError.code ?? 'RPC_ERROR'),
      error: String(rpcError.message ?? 'MCP 请求失败'),
    }
  }
  if (!('result' in obj)) return { ok: false, code: 'EMPTY_RESULT', error: 'MCP 返回为空' }
  return { ok: true, data: obj.result as T }
}

/** 调用一个 MCP `studio_*` 工具并解包统一信封 `{ok, tool, data|error}`。 */
export async function studioCall<T = Record<string, unknown>>(
  name: string,
  args: Record<string, unknown> = {},
): Promise<StudioResult<T>> {
  const rpc = await mcpRpc<Record<string, unknown>>('tools/call', { name, arguments: args })
  if (!rpc.ok) return rpc
  const result = rpc.data
  let payload: Record<string, unknown> | null = null
  if (result.structuredContent && typeof result.structuredContent === 'object') {
    payload = result.structuredContent as Record<string, unknown>
  } else {
    const content = result.content as Array<{ text?: string }> | undefined
    const text = content?.[0]?.text
    if (typeof text === 'string') {
      try {
        payload = JSON.parse(text) as Record<string, unknown>
      } catch {
        payload = null
      }
    }
  }
  const isError = result.isError === true || payload?.ok === false
  if (isError) {
    const err = (payload?.error && typeof payload.error === 'object'
      ? payload.error : {}) as Record<string, unknown>
    return {
      ok: false,
      code: String(err.code ?? 'TOOL_ERROR'),
      error: String(err.message ?? '工具调用失败'),
    }
  }
  if (!payload) return { ok: false, code: 'EMPTY_RESULT', error: 'MCP 工具返回无法解析' }
  return { ok: true, data: (payload.data ?? payload) as T }
}

/** 读取服务端 tools/list：工具台据此展示工具描述、只读标记与参数模板。 */
export async function listStudioTools(): Promise<StudioResult<McpToolInfo[]>> {
  const rpc = await mcpRpc<{ tools?: McpToolInfo[] }>('tools/list', {})
  if (!rpc.ok) return rpc
  const tools = rpc.data?.tools
  if (!Array.isArray(tools)) return { ok: false, code: 'EMPTY_RESULT', error: 'MCP 工具清单格式异常' }
  return { ok: true, data: tools }
}

/** 读取 MCP 资源（studio://schema/manifest、studio://schema/enums 等）并解析 JSON。 */
export async function readStudioResource<T = unknown>(uri: string): Promise<StudioResult<T>> {
  const rpc = await mcpRpc<{ contents?: Array<{ text?: string }> }>('resources/read', { uri })
  if (!rpc.ok) return rpc
  const text = rpc.data?.contents?.[0]?.text
  if (typeof text !== 'string') {
    return { ok: false, code: 'EMPTY_RESULT', error: `MCP 资源 ${uri} 没有文本内容` }
  }
  try {
    return { ok: true, data: JSON.parse(text) as T }
  } catch {
    return { ok: false, code: 'BAD_RESOURCE', error: `MCP 资源 ${uri} 不是合法 JSON` }
  }
}

export async function loadIdentity(): Promise<{
  ok: boolean
  identity?: Identity
  code?: string
  error?: string
}> {
  const res = await studioCall<{
    actor_id?: string
    allowed_seats?: string[]
    assignments?: ActorAssignment[]
  }>('studio_goals', { seat: 'all' })
  if (!res.ok) return { ok: false, code: res.code, error: res.error }
  const d = res.data
  return {
    ok: true,
    identity: {
      principal: String(d.actor_id ?? ''),
      allowedSeats: Array.isArray(d.allowed_seats) ? d.allowed_seats : [],
      assignments: Array.isArray(d.assignments) ? d.assignments : [],
    },
  }
}

/** 当前凭证 ∩ 运行期 actor 指派给出的可写席位（仅供 UI 呈现；服务端仍做最终校验）。 */
export function writableSeats(identity: Identity | null): WritableSeat[] {
  if (!identity) return []
  const allowed = new Set(identity.allowedSeats)
  const out: WritableSeat[] = []
  for (const a of identity.assignments) {
    if (!a.active || !allowed.has(a.expert_type)) continue
    if (out.some((x) => x.seat === a.expert_type)) continue
    out.push({ seat: a.expert_type, specialties: a.specialties ?? [] })
  }
  return out
}

export function seatName(seat: string): string {
  if (seat === 'technical') return '技术专家'
  if (seat === 'research') return '行研专家'
  if (seat === 'macro') return '宏观研究者'
  return seat || '—'
}
