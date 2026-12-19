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
 * 高级调用：保留与 agent 相同的 `/mcp` 工具入口，供研发、管理员排障和低频批量动作使用。
 * 它默认折叠、明确标为高级；面向人的日常写入仍由任务化页面承担，不把机器协议当主页。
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
        <span>高级调用需要本地 Studio 服务与绑定的写入凭证；只读发布版仅供阅读。</span>
      </div>
    )
  }
  if (!mcpEnabled) {
    return (
      <div className="note-box warn">
        <strong>写入通道未启用</strong>
        <span>当前服务端未启用写入凭证，高级调用不可用。</span>
      </div>
    )
  }
  if (!identity) {
    return (
      <div className="note-box warn">
        <strong>绑定凭证后使用高级调用</strong>
        <span>
          高级调用与 agent 使用同一写入通道、同一身份与权限模型；未绑定或只读凭证时只能查看页面。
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
    <div className="advanced-console">
      <details className="human-disclosure advanced-disclosure">
        <summary>
          <span>
            <b>高级工具调用（低频、批量与排障）</b>
            <small>
              默认不需要使用。日常核验、复核、写入请走页面的专用入口；这里直接暴露机器协议工具名与 JSON 参数，
              主要供研发、管理员排障或执行批量动作。
            </small>
          </span>
          <span className="human-disclosure-action">展开高级调用</span>
        </summary>
        <div className="human-disclosure-body">
          <div className="note-box identity-note">
            <strong>当前身份</strong>
            <span>
              <code>{identity.principal}</code> · 可写席位{' '}
              {writableSeats(identity).length
                ? writableSeats(identity).map((w) => seatName(w.seat)).join(' / ')
                : '无（只读凭证）'}
              {' '}· 与 agent 同一写锁、权限校验与发布语义
            </span>
          </div>
          <p className="hint">
            复核人处于盲态取证阶段时，不要用本页查看原判断或翻原结论；这与页面复核流程的盲态约束一致。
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
            <span>选择工具（服务端当前契约原样展示）</span>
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
              <details className="raw-details">
                <summary>查看原始返回数据（结构化信封）</summary>
                <pre className="tool-output">{payloadText}</pre>
              </details>
            )}
          </>
        )}
          </div>
        </div>
      </details>
    </div>
  )
}
