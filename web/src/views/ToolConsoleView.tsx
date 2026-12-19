import { useEffect, useMemo, useState } from 'react'
import { listStudioTools, seatName, studioCall, writableSeats } from '../studio'
import type { Identity, McpToolInfo, WriteMeta } from '../studio'
import WriteFeedback, { type WriteResultInfo } from './WriteFeedback'

function placeholderFor(prop: Record<string, unknown>): unknown {
  if ('default' in prop && prop.default !== undefined) return prop.default
  if (Array.isArray(prop.enum) && prop.enum.length > 0) return prop.enum[0]
  const type = prop.type
  if (type === 'integer' || type === 'number') {
    return typeof prop.minimum === 'number' ? prop.minimum : 0
  }
  if (type === 'boolean') return false
  if (type === 'array') return []
  if (type === 'object') return {}
  return ''
}

function buildTemplate(tool: McpToolInfo, mode: 'required' | 'all'): string {
  const props = tool.inputSchema?.properties ?? {}
  const required = tool.inputSchema?.required ?? []
  const keys = mode === 'required' ? required : Object.keys(props)
  const out: Record<string, unknown> = {}
  for (const key of keys) out[key] = placeholderFor(props[key] ?? {})
  return JSON.stringify(out, null, 2)
}

/**
 * MCP 工具台：绑定 Studio 凭证的人可以直接调用与 agent 完全相同的 `/mcp` 工具。
 * 常用动作已有专用表单（capture / verify / review）；工具台覆盖其余低频、批量或
 * 结构化动作（set / append / append_batch / add / amend / decide / publish /
 * verify_batch 等）以及只读诊断工具，参数模板由当前 `tools/list` 的 inputSchema 生成。
 */
export default function ToolConsoleView({
  local,
  mcpEnabled,
  identity,
  onNeedCredential,
  onSaved,
}: {
  local: boolean
  mcpEnabled: boolean
  identity: Identity | null
  onNeedCredential: () => void
  onSaved: () => Promise<void>
}) {
  const [tools, setTools] = useState<McpToolInfo[]>([])
  const [toolsError, setToolsError] = useState('')
  const [selected, setSelected] = useState('')
  const [argsText, setArgsText] = useState('{}')
  const [busy, setBusy] = useState(false)
  const [info, setInfo] = useState<WriteResultInfo | null>(null)
  const [payloadText, setPayloadText] = useState('')

  useEffect(() => {
    if (!mcpEnabled || !identity) {
      setTools([])
      setSelected('')
      return
    }
    let cancelled = false
    setToolsError('')
    void listStudioTools().then((res) => {
      if (cancelled) return
      if (!res.ok) {
        if (res.auth) onNeedCredential()
        setToolsError(res.error)
        return
      }
      setTools(res.data)
      setSelected((prev) => {
        if (prev && res.data.some((t) => t.name === prev)) return prev
        return res.data.find((t) => t.name === 'studio_status')?.name ?? res.data[0]?.name ?? ''
      })
    })
    return () => {
      cancelled = true
    }
  }, [identity, mcpEnabled])

  const active = useMemo(
    () => tools.find((t) => t.name === selected) ?? null,
    [tools, selected],
  )
  const activeIsReadOnly = active?.annotations?.readOnlyHint === true

  useEffect(() => {
    if (active) {
      setArgsText(buildTemplate(active, 'required'))
      setInfo(null)
      setPayloadText('')
    }
  }, [active])

  if (!local) {
    return (
      <div className="note-box warn">
        <strong>只读静态版本</strong>
        <span>MCP 工具台需要本地 Studio 服务端与绑定的 Studio MCP 凭证；静态发布版仅展示阅读页面。</span>
      </div>
    )
  }
  if (!mcpEnabled) {
    return (
      <div className="note-box warn">
        <strong>写入通道未启用</strong>
        <span>当前服务端未配置 MCP 凭证（/mcp 返回 503），工具台不可用。</span>
      </div>
    )
  }
  if (!identity) {
    return (
      <div className="note-box warn">
        <strong>绑定凭证后使用 MCP 工具台</strong>
        <span>
          工具台与 agent 共用同一 <code>/mcp</code> 端点、同一凭证 principal 与权限模型；
          未绑定、凭证无效或只读凭证时只能查看静态页面。
        </span>
        <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
      </div>
    )
  }

  const run = async () => {
    if (!active) return
    let parsed: unknown
    try {
      parsed = JSON.parse(argsText || '{}')
    } catch (e) {
      setInfo({ error: `参数不是合法 JSON：${e instanceof Error ? e.message : String(e)}`, code: 'BAD_JSON' })
      setPayloadText('')
      return
    }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      setInfo({ error: '参数必须是 JSON 对象（例如 {"ref_id":"CE01"}）', code: 'BAD_ARGS' })
      setPayloadText('')
      return
    }
    setBusy(true)
    const res = await studioCall<Record<string, unknown>>(active.name, parsed as Record<string, unknown>)
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setInfo({ error: res.error, code: res.code })
      setPayloadText('')
      return
    }
    const d = res.data
    const message = typeof d.message === 'string' ? d.message : undefined
    const published = typeof d.published === 'boolean' ? d.published : undefined
    const publishError = typeof d.publish_error === 'string' ? d.publish_error : undefined
    setInfo(message || published !== undefined || publishError
      ? { message, published, publishError }
      : null)
    setPayloadText(JSON.stringify(d, null, 2))
    if (!activeIsReadOnly) await onSaved()
  }

  const retryPublish = async () => {
    setBusy(true)
    const res = await studioCall<WriteMeta>('studio_publish', {})
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setInfo((prev) => ({ ...prev, error: res.error, code: res.code }))
      return
    }
    setInfo((prev) => ({
      ...prev,
      published: true,
      publishError: undefined,
      message: prev?.message ? `${prev.message}（派生已发布）` : '派生产物已重建并发布。',
    }))
    setPayloadText(JSON.stringify(res.data, null, 2))
    await onSaved()
  }

  const readTools = tools.filter((t) => t.annotations?.readOnlyHint === true)
  const writeTools = tools.filter((t) => t.annotations?.readOnlyHint !== true)

  return (
    <>
      <div className="note-box">
        <strong>MCP 工具台 · 人与 agent 同一协议</strong>
        <span>
          这里直接调用服务端 <code>tools/list</code> 暴露的全部 <code>studio_*</code> 工具：
          同一 <code>/mcp</code>、同一 Bearer principal、同一 <code>StudioService</code> 写锁与
          <code>published / publish_error</code> 语义。常用动作优先用页面专用表单；低频、批量或结构化动作
          （如 <code>studio_set</code> / <code>studio_append_batch</code> / <code>studio_add</code> /
          <code>studio_amend</code> / <code>studio_decide</code> / <code>studio_publish</code>）可在此调用。
        </span>
      </div>
      <div className="note-box identity-note">
        <strong>当前身份</strong>
        <span>
          principal <code>{identity.principal}</code> · 可写席位{' '}
          {writableSeats(identity).length
            ? writableSeats(identity).map((w) => seatName(w.seat)).join(' / ')
            : '无（只读凭证）'}
        </span>
      </div>
      <p className="hint">
        复核人处于盲态取证阶段时不要用工具台查看原判断（与 MCP 约束一致：不调用 show / records 翻原结论）。
      </p>

      {toolsError && (
        <div className="note-box warn">
          <strong>读取工具清单失败</strong>
          <span>{toolsError}</span>
        </div>
      )}

      <div className="tool-console">
        <div className="field-row tool-console-head">
          <label className="field grow">
            <span>工具（来自服务端 tools/list 当前契约）</span>
            <select
              value={selected}
              disabled={busy}
              onChange={(e) => setSelected(e.target.value)}
            >
              <optgroup label="写工具 / 产生副作用">
                {writeTools.map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}{t.title ? ` · ${t.title}` : ''}
                  </option>
                ))}
              </optgroup>
              <optgroup label="只读工具">
                {readTools.map((t) => (
                  <option key={t.name} value={t.name}>
                    {t.name}{t.title ? ` · ${t.title}` : ''}
                  </option>
                ))}
              </optgroup>
            </select>
          </label>
          {active && (
            <span className={activeIsReadOnly ? 'chip' : 'chip warn'}>
              {activeIsReadOnly ? '只读' : '写入'}
              {active.annotations?.destructiveHint ? ' · destructive' : ''}
            </span>
          )}
        </div>

        {active && (
          <>
            <p className="hint">{active.description}</p>
            {active.inputSchema?.required && active.inputSchema.required.length > 0 && (
              <p className="hint">
                必填参数：{active.inputSchema.required.map((k) => <code key={k}>{k} </code>)}
              </p>
            )}
            <div className="actions tool-template-actions">
              <button
                className="btn ghost sm"
                disabled={busy}
                onClick={() => setArgsText(buildTemplate(active, 'required'))}
              >
                必填模板
              </button>
              <button
                className="btn ghost sm"
                disabled={busy}
                onClick={() => setArgsText(buildTemplate(active, 'all'))}
              >
                全部字段模板
              </button>
              <button
                className="btn"
                disabled={busy}
                onClick={() => void run()}
              >
                {busy ? '调用中…' : `调用 ${active.name}`}
              </button>
            </div>
            <label className="field">
              <span>参数 JSON（arguments 对象；未知字段会被服务端严格拒绝）</span>
              <textarea
                className="tool-args"
                rows={12}
                spellCheck={false}
                disabled={busy}
                value={argsText}
                onChange={(e) => setArgsText(e.target.value)}
              />
            </label>
            <WriteFeedback
              result={info}
              busy={busy}
              onRetryPublish={retryPublish}
              onNeedCredential={onNeedCredential}
              onDismiss={() => setInfo(null)}
            />
            {payloadText && (
              <>
                <h3>返回 data（同一结构化信封）</h3>
                <pre className="tool-output">{payloadText}</pre>
              </>
            )}
          </>
        )}
      </div>
    </>
  )
}
