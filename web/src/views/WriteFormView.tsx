import { useEffect, useMemo, useState } from 'react'
import {
  readStudioResource, seatName, studioCall, writableSeats,
} from '../studio'
import type { Identity, WriteMeta } from '../studio'
import { label } from '../types'
import type { Dataset, TableInfo } from '../types'
import WriteFeedback, { type WriteResultInfo } from './WriteFeedback'

type ActionId = 'set' | 'append' | 'add' | 'amend'

interface WritableField {
  field: string
  type?: string
  enum?: string[]
  requires_basis?: string
  guidance?: string
  owners?: string[]
}

interface Manifest {
  writable_fields: Record<string, WritableField[]>
  appendable_tables: Record<string, { required: string[]; columns: string[] }>
  structural_add_tables: Record<string, {
    required: string[]
    columns: string[]
    enums?: Record<string, string[]>
    refs?: Record<string, string>
  }>
  amendable_tables: Record<string, { key?: string; blocked_columns: string[] }>
}

interface FieldDef {
  name: string
  required: boolean
  options?: string[]
  enumName?: string
  guidance?: string
  requiresBasis?: string
  existing?: string
  disabled?: boolean
}

interface WriteOutcome extends WriteMeta {
  next?: string
}

const ACTIONS: { id: ActionId; label: string; desc: string }[] = [
  {
    id: 'set',
    label: '补空列 set',
    desc: '只补本席位负责的空列（已有值不可覆盖）；成对字段（如 strength + strength_basis）在同一次提交给齐。',
  },
  {
    id: 'append',
    label: '追加 append',
    desc: '向增量表追加一行（status_log / state_vars / predictions / assumptions / buffers）；追加即新记录，不改已有行。',
  },
  {
    id: 'add',
    label: '新增结构 add',
    desc: '新增结构数据行（节点 / 公司关系 / 影子边 / 能力 / 能力依赖 / 能力持有）；校验必填、枚举、引用与结构规则。',
  },
  {
    id: 'amend',
    label: '修订 amend',
    desc: '修订本席位负责的已写入值；必须填写理由，旧值 / 新值 / 修改人会写入 amendments 可追溯。',
  },
]

/**
 * 结构化写入表单：把 studio_set / studio_append / studio_add / studio_amend 做成
 * 由 MCP `studio://schema/manifest` 与 `framework.json` 表结构驱动的表单。
 * 选项与字段列表来自服务端真源，不在前端硬编码可写表/列；服务端仍做最终权限与校验。
 */
export default function WriteFormView({
  data, local, mcpEnabled, identity, onNeedCredential, onSaved,
}: {
  data: Dataset
  local: boolean
  mcpEnabled: boolean
  identity: Identity | null
  onNeedCredential: () => void
  onSaved: () => Promise<void>
}) {
  const fw = data.framework
  const [manifest, setManifest] = useState<Manifest | null>(null)
  const [manifestError, setManifestError] = useState('')
  const [action, setAction] = useState<ActionId>('set')
  const [table, setTable] = useState('')
  const [rowId, setRowId] = useState('')
  const [values, setValues] = useState<Record<string, string>>({})
  const [reason, setReason] = useState('')
  const [rows, setRows] = useState<Record<string, string>[]>([])
  const [rowsLoading, setRowsLoading] = useState(false)
  const [rowsError, setRowsError] = useState('')
  const [seatDraft, setSeatDraft] = useState('')
  const [specDraft, setSpecDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState<WriteResultInfo | null>(null)

  const tableMap = useMemo(() => {
    const m = new Map<string, TableInfo>()
    for (const t of fw.tiers) for (const tb of t.tables) m.set(tb.name, tb)
    return m
  }, [fw])

  useEffect(() => {
    if (!mcpEnabled || !identity) {
      setManifest(null)
      return
    }
    let cancelled = false
    setManifestError('')
    void readStudioResource<Manifest>('studio://schema/manifest').then((res) => {
      if (cancelled) return
      if (!res.ok) {
        if (res.auth) onNeedCredential()
        setManifestError(res.error)
        return
      }
      setManifest(res.data)
    })
    return () => {
      cancelled = true
    }
  }, [identity, mcpEnabled])

  const tableSets = useMemo(() => {
    if (!manifest) return { set: [], append: [], add: [], amend: [] } as Record<ActionId, string[]>
    return {
      set: Object.keys(manifest.writable_fields ?? {}).sort(),
      append: Object.keys(manifest.appendable_tables ?? {}).sort(),
      add: Object.keys(manifest.structural_add_tables ?? {}).sort(),
      amend: Object.keys(manifest.amendable_tables ?? {}).sort(),
    }
  }, [manifest])

  const tables = tableSets[action]

  useEffect(() => {
    if (!manifest) return
    setTable(tableSets[action][0] ?? '')
  }, [action, manifest, tableSets])

  // 切换表后加载行主键候选（只读 studio_records，与 MCP/工具台同一读权限）；并清空表单。
  useEffect(() => {
    setRowId('')
    setValues({})
    setReason('')
    setResult(null)
    if (!table || !manifest || !mcpEnabled || !identity) {
      setRows([])
      return
    }
    let cancelled = false
    setRowsLoading(true)
    setRowsError('')
    void studioCall<{ rows?: Record<string, string>[] }>('studio_records', {
      table, limit: 200,
    }).then((res) => {
      if (cancelled) return
      setRowsLoading(false)
      if (!res.ok) {
        if (res.auth) onNeedCredential()
        setRowsError(res.error)
        setRows([])
        return
      }
      setRows(Array.isArray(res.data.rows) ? res.data.rows : [])
    })
    return () => {
      cancelled = true
    }
  }, [table, manifest, mcpEnabled, identity])

  useEffect(() => {
    setValues({})
    setResult(null)
  }, [rowId])

  const tableSchema = tableMap.get(table)
  const idKey = tableSchema?.key || manifest?.amendable_tables?.[table]?.key || 'id'
  const selectedRow = useMemo(
    () => (rowId.trim() ? rows.find((r) => r[idKey] === rowId.trim()) ?? null : null),
    [rows, rowId, idKey],
  )

  const fieldNote = (name: string): string => {
    const col = tableSchema?.cols.find((c) => c.name === name)
    return fw.field_notes?.[`${table}.${name}`]
      ?? fw.field_notes?.[table]
      ?? (col?.ref ? `引用 ${col.ref}` : '')
  }

  const enumFor = (name: string): { options: string[]; enumName?: string } => {
    const col = tableSchema?.cols.find((c) => c.name === name)
    if (!col?.enum) return { options: [] }
    return { options: Object.keys(fw.enum_labels[col.enum] ?? {}), enumName: col.enum }
  }

  const fields = useMemo<FieldDef[]>(() => {
    if (!table || !manifest) return []
    if (action === 'set') {
      return (manifest.writable_fields[table] ?? []).map((f) => {
        const existing = selectedRow ? (selectedRow[f.field] ?? '').trim() : ''
        const en = enumFor(f.field)
        const options = f.enum && f.enum.length ? f.enum : en.options
        return {
          name: f.field,
          required: false,
          options: options.length ? options : undefined,
          enumName: en.enumName,
          guidance: existing
            ? `已有值「${existing}」——set 只填空白列，修改已有值请走修订 amend`
            : f.guidance,
          requiresBasis: f.requires_basis,
          existing: existing || undefined,
          disabled: !!existing,
        }
      })
    }
    if (action === 'append') {
      const meta = manifest.appendable_tables[table]
      const cols = meta?.columns ?? tableSchema?.cols.map((c) => c.name) ?? []
      const req = new Set(meta?.required ?? [])
      return cols.map((name) => {
        const en = enumFor(name)
        return {
          name,
          required: req.has(name) || !!tableSchema?.cols.find((c) => c.name === name)?.required,
          options: en.options.length ? en.options : undefined,
          enumName: en.enumName,
          guidance: fieldNote(name),
        }
      })
    }
    if (action === 'add') {
      const meta = manifest.structural_add_tables[table]
      const cols = meta?.columns ?? tableSchema?.cols.map((c) => c.name) ?? []
      const req = new Set(meta?.required ?? [])
      return cols.map((name) => {
        const en = enumFor(name)
        const options = meta?.enums?.[name] ?? en.options
        return {
          name,
          required: req.has(name) || !!tableSchema?.cols.find((c) => c.name === name)?.required,
          options: options.length ? options : undefined,
          enumName: en.enumName,
          guidance: meta?.refs?.[name] ? `引用 ${meta.refs[name]}` : fieldNote(name),
        }
      })
    }
    const meta = manifest.amendable_tables[table]
    const blocked = new Set(meta?.blocked_columns ?? [])
    const key = meta?.key || tableSchema?.key || 'id'
    const cols = tableSchema?.cols.map((c) => c.name) ?? []
    return cols
      .filter((name) => name !== key && !blocked.has(name))
      .map((name) => {
        const en = enumFor(name)
        return {
          name,
          required: false,
          options: en.options.length ? en.options : undefined,
          enumName: en.enumName,
          guidance: fieldNote(name),
          existing: selectedRow?.[name] || undefined,
        }
      })
  }, [action, table, manifest, tableSchema, selectedRow, fw])

  const writable = useMemo(() => writableSeats(identity), [identity])
  // 默认优先内容生产席位（research / technical）；宏观只做 structural 复核，不应成为默认写入人。
  const preferredSeat = writable.find((w) => w.seat === 'research')?.seat
    ?? writable.find((w) => w.seat === 'technical')?.seat
    ?? writable[0]?.seat
    ?? ''
  const seat = writable.some((w) => w.seat === seatDraft) ? seatDraft : preferredSeat
  const seatSpecs = writable.find((w) => w.seat === seat)?.specialties ?? []
  const specialty = seat === 'technical'
    ? (seatSpecs.length <= 1
        ? seatSpecs[0] ?? ''
        : (seatSpecs.includes(specDraft) ? specDraft : ''))
    : ''

  const canSubmit = mcpEnabled && !!identity && writable.length > 0 && !!manifest && !!table

  const submit = async () => {
    if (!canSubmit || !manifest) {
      if (!identity) onNeedCredential()
      setResult({ error: '当前不可提交：需要绑定 Studio MCP 凭证并具备对应写席位。', code: 'NO_TOKEN' })
      return
    }
    if (seat === 'technical' && seatSpecs.length > 1 && !specialty) {
      setResult({ error: '当前 actor 的 technical 指派有多个专长，请选择本次写入专长。' })
      return
    }
    const payload: Record<string, string> = {}
    for (const f of fields) {
      if (f.disabled) continue
      const v = values[f.name]
      if (v !== undefined && v !== '') payload[f.name] = v
    }
    if ((action === 'set' || action === 'amend') && !rowId.trim()) {
      setResult({ error: `必须填写行主键 ${idKey}（可从候选行选择或手动输入）。` })
      return
    }
    if (action === 'amend' && !reason.trim()) {
      setResult({ error: '修订必须填写理由 reason——旧值、新值与修改人都要可追溯。' })
      return
    }
    if (action === 'set' && Object.keys(payload).length === 0) {
      setResult({ error: '请至少填写一个当前为空且本席位负责的列。' })
      return
    }
    if (action === 'amend' && Object.keys(payload).length === 0) {
      setResult({ error: '请至少填写一个要修改的列的新值。' })
      return
    }
    if (action === 'append' || action === 'add') {
      const missing = fields
        .filter((f) => f.required && !String(values[f.name] ?? '').trim())
        .map((f) => f.name)
      if (missing.length > 0) {
        setResult({ error: `缺少必填列：${missing.join('、')}` })
        return
      }
    }

    let tool: string
    let args: Record<string, unknown>
    if (action === 'set') {
      tool = 'studio_set'
      args = { table, row_id: rowId.trim(), values: payload, seat, specialty, publish: true }
    } else if (action === 'append') {
      tool = 'studio_append'
      args = { table, values: payload, seat, specialty, publish: true }
    } else if (action === 'add') {
      tool = 'studio_add'
      args = { table, values: payload, seat, specialty, publish: true }
    } else {
      tool = 'studio_amend'
      args = {
        table, row_id: rowId.trim(), values: payload, reason: reason.trim(),
        seat, specialty, publish: true,
      }
    }
    setBusy(true)
    const res = await studioCall<WriteOutcome>(tool, args)
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setResult({ error: res.error, code: res.code })
      return
    }
    const d = res.data
    setResult({ message: d.message, published: d.published, publishError: d.publish_error })
    setValues({})
    setReason('')
    await onSaved()
  }

  const retryPublish = async () => {
    setBusy(true)
    const res = await studioCall<WriteMeta>('studio_publish', {})
    setBusy(false)
    if (!res.ok) {
      if (res.auth) onNeedCredential()
      setResult((prev) => ({ ...prev, error: res.error, code: res.code }))
      return
    }
    setResult((prev) => ({
      ...prev,
      published: true,
      publishError: undefined,
      message: prev?.message ? `${prev.message}（派生已发布）` : '派生产物已重建并发布。',
    }))
    await onSaved()
  }

  if (!local) {
    return (
      <div className="note-box warn">
        <strong>只读静态版本</strong>
        <span>结构化写入表单需要本地 Studio 服务端并在右上角绑定 MCP 凭证；静态发布版只读。</span>
      </div>
    )
  }
  if (!mcpEnabled) {
    return (
      <div className="note-box warn">
        <strong>写入通道未启用</strong>
        <span>当前服务端未配置 MCP 凭证（/mcp 返回 503），表单不可用。</span>
      </div>
    )
  }
  if (!identity) {
    return (
      <div className="note-box warn">
        <strong>绑定凭证后使用结构化写入表单</strong>
        <span>
          补空列（set）、追加（append）、新增结构（add）与修订（amend）均以绑定的 Studio MCP 凭证
          principal 写入，与 MCP 工具共用同一权限、写锁与发布语义。
        </span>
        <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
      </div>
    )
  }

  const activeMeta = ACTIONS.find((a) => a.id === action) ?? ACTIONS[0]
  const shortPreview = (r: Record<string, string>): string => {
    const cand = r.name_zh || r.item || r.name || r.edge_id || r.trigger || r.note || ''
    return cand ? String(cand).slice(0, 28) : ''
  }

  return (
    <>
      <div className="note-box">
        <strong>结构化写入表单 · 选项与字段来自服务端真源</strong>
        <span>
          可写表 / 可写列 / 修改禁区来自 MCP <code>studio://schema/manifest</code>，列类型与枚举来自
          <code>framework.json</code>；提交仍经同一 <code>/mcp</code> 与 <code>StudioService</code> 权限校验。
          批量或 JSON 参数可直接用「工作台 → MCP 工具台」的 <code>verify_batch</code> /
          <code>append_batch</code> / 其他工具。
        </span>
      </div>
      <div className="note-box identity-note">
        <strong>当前写身份</strong>
        <span>
          principal <code>{identity.principal}</code> · 可写席位{' '}
          {writable.length ? writable.map((w) => seatName(w.seat)).join(' / ') : '无'}
          {writable.length === 0 && '（当前凭证/actor 没有可写席位，仅可查看表单）'}
        </span>
      </div>

      <div className="seg seat-tabs">
        {ACTIONS.map((a) => (
          <button
            key={a.id}
            className={action === a.id ? 'seg-btn on' : 'seg-btn'}
            onClick={() => {
              setAction(a.id)
              setResult(null)
            }}
          >
            {a.label}
          </button>
        ))}
      </div>
      <p className="hint">{activeMeta.desc}</p>

      {manifestError && (
        <div className="note-box warn">
          <strong>读取可写清单失败</strong>
          <span>{manifestError}</span>
        </div>
      )}
      {!manifest && !manifestError && <p className="hint">正在读取可写清单…</p>}

      {manifest && (
        <div className="write-form">
          <div className="field-row">
            <label className="field grow">
              <span>表（{tables.length} 张可用）</span>
              <select
                value={table}
                disabled={busy || tables.length === 0}
                onChange={(e) => setTable(e.target.value)}
              >
                {tables.map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </label>
            {writable.length > 1 && (
              <label className="field">
                <span>写席位</span>
                <select
                  value={seat}
                  disabled={busy}
                  onChange={(e) => {
                    setSeatDraft(e.target.value)
                    setSpecDraft('')
                  }}
                >
                  {writable.map((w) => (
                    <option key={w.seat} value={w.seat}>{seatName(w.seat)}</option>
                  ))}
                </select>
              </label>
            )}
            {seat === 'technical' && seatSpecs.length > 1 && (
              <label className="field">
                <span>专长 specialty（多专长 actor 必填）</span>
                <select
                  value={specialty}
                  disabled={busy}
                  onChange={(e) => setSpecDraft(e.target.value)}
                >
                  <option value="">选择专长…</option>
                  {seatSpecs.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
            )}
          </div>

          {(action === 'set' || action === 'amend') && (
            <div className="field-row">
              <label className="field grow">
                <span>
                  行主键 {idKey}（{rowsLoading ? '加载候选行中…' : `可从此表前 ${rows.length} 行选择或手动输入`}）
                </span>
                <input
                  list="write-row-options"
                  value={rowId}
                  disabled={busy}
                  onChange={(e) => setRowId(e.target.value)}
                  placeholder={`输入或选择 ${idKey}`}
                />
                <datalist id="write-row-options">
                  {rows.map((r) => {
                    const k = r[idKey] ?? ''
                    return <option key={k} value={k}>{shortPreview(r)}</option>
                  })}
                </datalist>
              </label>
              {selectedRow && (
                <div className="field">
                  <span>当前行取值</span>
                  <div className="hint write-row-preview">
                    {Object.entries(selectedRow)
                      .filter(([, v]) => String(v ?? '').trim() !== '')
                      .slice(0, 6)
                      .map(([k, v]) => <span key={k}><code>{k}</code>={String(v).slice(0, 60)}</span>)}
                  </div>
                </div>
              )}
            </div>
          )}
          {rowsError && <p className="err">加载候选行失败（可手动输入主键）：{rowsError}</p>}
          {action === 'amend' && (
            <label className="field">
              <span>修订理由 reason（必填；旧值 / 新值 / 理由 / 修改人进入 amendments）</span>
              <textarea
                rows={2}
                value={reason}
                disabled={busy}
                onChange={(e) => setReason(e.target.value)}
              />
            </label>
          )}

          {fields.length === 0 ? (
            <p className="hint">当前表/动作没有可显示的列；请检查 manifest 与框架表结构。</p>
          ) : (
            <div className="write-grid">
              {fields.map((f) => (
                <label key={f.name} className={f.disabled ? 'field write-field disabled' : 'field write-field'}>
                  <span>
                    <code>{f.name}</code>
                    {f.required ? <b className="req-mark"> 必填</b> : null}
                    {f.requiresBasis ? <em> 需同次填写 {f.requiresBasis}</em> : null}
                  </span>
                  {f.disabled ? (
                    <input value={f.existing ?? ''} disabled readOnly />
                  ) : f.options && f.options.length > 0 ? (
                    <select
                      value={values[f.name] ?? ''}
                      disabled={busy}
                      onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
                    >
                      <option value="">{action === 'amend' ? '不修改' : '不填'}</option>
                      {f.options.map((o) => (
                        <option key={o} value={o}>
                          {f.enumName ? label(fw, f.enumName, o) : o} ({o})
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      value={values[f.name] ?? ''}
                      disabled={busy}
                      placeholder={action === 'amend' ? (f.existing ?? '新值') : ''}
                      onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
                    />
                  )}
                  {f.guidance && <small className="field-note">{f.guidance}</small>}
                </label>
              ))}
            </div>
          )}

          <WriteFeedback
            result={result}
            busy={busy}
            onRetryPublish={retryPublish}
            onNeedCredential={onNeedCredential}
          />
          <div className="actions">
            <button className="btn" disabled={!canSubmit || busy || fields.length === 0} onClick={() => void submit()}>
              {busy ? '保存中…' : `执行 ${action}`}
            </button>
            <span className="dim">
              写回成功后自动发布；失败可重试发布。表单只提交已填写的列，空值不写入。
            </span>
          </div>
        </div>
      )}
    </>
  )
}
