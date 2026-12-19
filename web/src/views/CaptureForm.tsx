import { useState } from 'react'
import { studioCall, writableSeats } from '../studio'
import type { Identity, WriteMeta } from '../studio'
import WriteFeedback, { type WriteResultInfo } from './WriteFeedback'

interface CaptureData extends WriteMeta {
  raw_id?: string
  id?: string
  media_type?: string
  source?: string
}

/**
 * 页面内捕获原始凭证：与 agent 的 `studio_capture` 是同一工具、同一凭证身份。
 * technical / research 写席位可用；macro 不可捕获。捕获成功自动发布并回传 raw_id。
 */
export default function CaptureForm({
  identity,
  mcpEnabled,
  onNeedCredential,
  onCaptured,
  preferredSeat,
  compact = false,
}: {
  identity: Identity | null
  mcpEnabled: boolean
  onNeedCredential: () => void
  onCaptured: (rawId: string) => void | Promise<void>
  preferredSeat?: string
  compact?: boolean
}) {
  const options = writableSeats(identity).filter(
    (w) => w.seat === 'technical' || w.seat === 'research',
  )
  const [seatDraft, setSeatDraft] = useState('')
  const [specDraft, setSpecDraft] = useState('')
  const [target, setTarget] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<WriteResultInfo | null>(null)

  const preferred = preferredSeat && options.some((o) => o.seat === preferredSeat)
    ? preferredSeat
    : options[0]?.seat ?? ''
  const seat = options.some((o) => o.seat === seatDraft) ? seatDraft : preferred
  const specs = options.find((o) => o.seat === seat)?.specialties ?? []
  const specialty = specs.length <= 1
    ? specs[0] ?? ''
    : specs.includes(specDraft) ? specDraft : ''

  if (!mcpEnabled) {
    return (
      <div className="note-box warn">
        <strong>写入通道未启用</strong>
        <span>当前 Studio 服务端未配置 MCP 凭证，页面仅可阅读；启用后可在本页捕获原始凭证。</span>
      </div>
    )
  }
  if (!identity) {
    return (
      <div className="note-box warn">
        <strong>绑定凭证后可在页面捕获原文</strong>
        <span>
          捕获、核验与复核共用同一 Studio MCP 凭证；绑定后以你的 principal 记入审计。
          也可以由 agent 经 MCP <code>studio_capture</code> 捕获。
        </span>
        <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
      </div>
    )
  }
  if (options.length === 0) {
    return (
      <div className="note-box warn">
        <strong>当前凭证没有捕获写权限</strong>
        <span>
          principal <code>{identity.principal}</code> 未被授予 technical / research 写席位，
          或运行期 actor 指派未激活对应专家类型。捕获原文需 technical 或 research 席位。
        </span>
      </div>
    )
  }

  const submit = async () => {
    if (!target.trim()) {
      setResult({ error: '请填写 http/https URL 或服务主机可读的本地文件路径' })
      return
    }
    if (seat === 'technical' && specs.length > 1 && !specialty) {
      setResult({ error: '当前 actor 的 technical 指派有多个专长，请选择本次捕获专长' })
      return
    }
    setBusy(true)
    const res = await studioCall<CaptureData>('studio_capture', {
      target: target.trim(),
      seat,
      specialty: seat === 'technical' ? specialty : '',
      publish: true,
    })
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setResult({ error: res.error, code: res.code })
      return
    }
    const d = res.data
    const rawId = d.raw_id || d.id || ''
    setResult({
      message: d.message || (rawId ? `已捕获原文原件 ${rawId}` : '已捕获原文原件'),
      published: d.published,
      publishError: d.publish_error,
    })
    setTarget('')
    if (rawId) await onCaptured(rawId)
  }

  const retryPublish = async () => {
    setBusy(true)
    const res = await studioCall<WriteMeta>('studio_publish', {})
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setResult((prev) => ({ ...prev, publishError: res.error, published: false }))
      return
    }
    setResult((prev) => ({ ...prev, published: true, publishError: undefined }))
    await onCaptured('')
  }

  return (
    <div className={compact ? 'capture-box compact' : 'capture-box'}>
      <div className="capture-fields">
        <label className="field grow">
          <span>原文地址（URL 或服务主机本地路径）</span>
          <input
            value={target}
            disabled={busy}
            onChange={(e) => setTarget(e.target.value)}
            placeholder="https://…/10-K.pdf 或 /Users/…/disclosure.html"
          />
        </label>
        {options.length > 1 && (
          <label className="field">
            <span>捕获席位</span>
            <select
              value={seat}
              disabled={busy}
              onChange={(e) => {
                setSeatDraft(e.target.value)
                setSpecDraft('')
              }}
            >
              {options.map((o) => (
                <option key={o.seat} value={o.seat}>
                  {o.seat === 'technical' ? '技术专家' : '行研专家'}
                </option>
              ))}
            </select>
          </label>
        )}
        {seat === 'technical' && specs.length > 1 && (
          <label className="field">
            <span>专长 specialty</span>
            <select
              value={specialty}
              disabled={busy}
              onChange={(e) => setSpecDraft(e.target.value)}
            >
              <option value="">选择专长…</option>
              {specs.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
          </label>
        )}
        <button className="btn" disabled={busy} onClick={() => void submit()}>
          {busy ? '捕获中…' : '捕获为 raw 原件'}
        </button>
      </div>
      <p className="hint capture-hint">
        捕获把原文原始字节存入不可变 <code>raw/&lt;raw_id&gt;/</code>（内容哈希寻址），
        同一内容重复捕获幂等；捕获不是判断，成功后自动发布供核验引用。
      </p>
      <WriteFeedback
        result={result}
        busy={busy}
        onRetryPublish={retryPublish}
        onNeedCredential={onNeedCredential}
      />
    </div>
  )
}
