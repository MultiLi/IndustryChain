import { useEffect, useMemo, useState } from 'react'
import {
  readStudioResource, seatName, studioCall, writableSeats,
} from '../studio'
import type { Identity, WriteMeta } from '../studio'
import { columnLabel, recordTitle, shortText, tableCopy } from '../humanize'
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
  seat_matrix?: {
    table_owners: Record<string, string[]>
    public_fields: string[]
    public_field_owners: string[]
    field_overrides?: Record<string, string[]>
    conditional?: Record<string, { column: string; owners: Record<string, string[]> }>
  }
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

const ACTIONS: { id: ActionId; label: string; verb: string; desc: string }[] = [
  {
    id: 'set',
    label: '补充空白字段',
    verb: '保存补充',
    desc: '为已有记录补齐本席位负责的空列；已经写入的值不会被覆盖。',
  },
  {
    id: 'append',
    label: '追加一条记录',
    verb: '保存记录',
    desc: '新增状态观测、承重假设、可证伪预测或状态变化等增量记录。',
  },
  {
    id: 'add',
    label: '新增一条结构',
    verb: '新增记录',
    desc: '新增公司节点、关系、能力或能力依赖，需要填齐必填项。',
  },
  {
    id: 'amend',
    label: '修订已有值',
    verb: '保存修订',
    desc: '修改已经写入的判断；必须说明理由，旧值、新值与原因都会留痕。',
  },
]

const GROUP_ORDER = ['阅读结构', '核验与观测', '过程记录'] as const

/**
 * 写入表单：先选「要做什么」，再按业务名选对象、看当前值、只填本次要写的字段。
 * 选项、可写列与权限仍由服务端 manifest 和校验决定；前端只做面向人的分步与渐进披露。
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
  const [amendField, setAmendField] = useState('')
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
    const empty = { set: [], append: [], add: [], amend: [] } as Record<ActionId, string[]>
    if (!manifest || !seat || !manifest.seat_matrix) return empty
    const m = manifest.seat_matrix
    const anyRowOwners = (t: string): string[] => {
      const cond = m.conditional?.[t]
      if (cond) return [...new Set(Object.values(cond.owners).flat())]
      return m.table_owners[t] ?? []
    }
    const potentialFieldOwners = (t: string, name: string): string[] => {
      if (m.public_fields.includes(name)) return m.public_field_owners
      const override = m.field_overrides?.[`${t}.${name}`]
      if (override) return override
      return anyRowOwners(t)
    }
    const setFieldAllowed = (t: string, f: WritableField): boolean => {
      const owners = f.owners ?? []
      if (owners.includes('any')) return m.public_field_owners.includes(seat)
      if (owners.includes('row_owner')) return (m.table_owners[t] ?? []).includes(seat)
      return owners.includes(seat)
    }
    // 只列出当前席位真正可能写入的表/字段，保留 manifest 的声明顺序（常用表在前）。
    // 最终仍由服务端按完整行（含条件归属）校验，页面过滤只是不拿注定被拒的字段打扰人。
    return {
      set: Object.keys(manifest.writable_fields ?? {})
        .filter((t) => (manifest.writable_fields[t] ?? []).some((f) => setFieldAllowed(t, f))),
      append: Object.keys(manifest.appendable_tables ?? {})
        .filter((t) => anyRowOwners(t).includes(seat)),
      add: Object.keys(manifest.structural_add_tables ?? {})
        .filter((t) => (m.table_owners[t] ?? []).includes(seat)),
      amend: Object.keys(manifest.amendable_tables ?? {}).filter((t) => {
        const meta = manifest.amendable_tables[t]
        const key = meta?.key || tableMap.get(t)?.key || 'id'
        const blocked = new Set(meta?.blocked_columns ?? [])
        return (tableMap.get(t)?.cols ?? []).some((c) =>
          c.name !== key && !blocked.has(c.name) && potentialFieldOwners(t, c.name).includes(seat))
      }),
    }
  }, [manifest, seat, tableMap])

  const tables = tableSets[action]

  useEffect(() => {
    if (!manifest) return
    setTable(tableSets[action][0] ?? '')
  }, [action, manifest, tableSets])

  // 切换表后加载现有记录（只读），用于按业务名称选择而不是手工输入主键。
  useEffect(() => {
    setRowId('')
    setValues({})
    setReason('')
    setAmendField('')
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
    setAmendField('')
  }, [rowId])

  const tableSchema = tableMap.get(table)
  const idKey = tableSchema?.key || manifest?.amendable_tables?.[table]?.key || 'id'
  const selectedRow = useMemo(
    () => (rowId.trim() ? rows.find((r) => r[idKey] === rowId.trim()) ?? null : null),
    [rows, rowId, idKey],
  )

  // 列的业务说明优先取「表.列」的精准口径；表级说明只在选表后展示一次，不重复铺在每个字段下。
  const fieldNote = (name: string): string => {
    const col = tableSchema?.cols.find((c) => c.name === name)
    return fw.field_notes?.[`${table}.${name}`] ?? (col?.ref ? `引用 ${col.ref}` : '')
  }
  const tableNote = tableSchema ? (fw.field_notes?.[table] ?? '') : ''

  const enumFor = (name: string): { options: string[]; enumName?: string } => {
    const col = tableSchema?.cols.find((c) => c.name === name)
    if (!col?.enum) return { options: [] }
    return { options: Object.keys(fw.enum_labels[col.enum] ?? {}), enumName: col.enum }
  }

  const matrix = manifest?.seat_matrix
  const conditional = matrix?.conditional?.[table]
  const conditionalValue = conditional ? (values[conditional.column] ?? '') : ''

  const fields = useMemo<FieldDef[]>(() => {
    if (!table || !manifest || !matrix || !seat) return []
    const rowOwners = (row: Record<string, string>): string[] => {
      if (conditional) return conditional.owners[String(row[conditional.column] ?? '').trim()] ?? []
      return matrix.table_owners[table] ?? []
    }
    const fieldAllowed = (name: string, row: Record<string, string>): boolean => {
      if (matrix.public_fields.includes(name)) return matrix.public_field_owners.includes(seat)
      const override = matrix.field_overrides?.[`${table}.${name}`]
      if (override) return override.includes(seat)
      return rowOwners(row).includes(seat)
    }
    // 条件归属字段（如状态观测的 var）决定整行归谁写；只展示当前席位能写的取值，避免填完才被拒。
    const optionsFor = (name: string, options: string[]): string[] => {
      if (!conditional || name !== conditional.column) return options
      return options.filter((o) => (conditional.owners[o] ?? []).includes(seat))
    }
    const draftRow: Record<string, string> = conditional ? { [conditional.column]: conditionalValue } : {}

    if (action === 'set') {
      return (manifest.writable_fields[table] ?? [])
        .filter((f) => {
          const owners = f.owners ?? []
          if (owners.includes('any')) return matrix.public_field_owners.includes(seat)
          if (owners.includes('row_owner')) {
            return selectedRow
              ? rowOwners(selectedRow).includes(seat)
              : (matrix.table_owners[table] ?? []).includes(seat)
          }
          return owners.includes(seat)
        })
        .map((f) => {
          const existing = selectedRow ? (selectedRow[f.field] ?? '').trim() : ''
          const en = enumFor(f.field)
          const options = f.enum && f.enum.length ? f.enum : en.options
          return {
            name: f.field,
            required: false,
            options: options.length ? options : undefined,
            enumName: en.enumName,
            guidance: existing
              ? '已有值，不可用「补充」覆盖；如需修改请切换到「修订已有值」。'
              : (f.guidance || fieldNote(f.field)),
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
      return cols
        .map((name) => {
          const en = enumFor(name)
          return {
            name,
            required: req.has(name) || !!tableSchema?.cols.find((c) => c.name === name)?.required,
            options: en.options.length ? en.options : undefined,
            enumName: en.enumName,
            guidance: fieldNote(name),
          }
        })
        .filter((f) =>
          (f.name === conditional?.column) || fieldAllowed(f.name, draftRow))
        .map((f) => ({
          ...f,
          options: f.options ? optionsFor(f.name, f.options) : undefined,
        }))
    }
    if (action === 'add') {
      const meta = manifest.structural_add_tables[table]
      const cols = meta?.columns ?? tableSchema?.cols.map((c) => c.name) ?? []
      const req = new Set(meta?.required ?? [])
      return cols
        .map((name) => {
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
        .filter((f) =>
          (f.name === conditional?.column) || fieldAllowed(f.name, draftRow))
        .map((f) => ({
          ...f,
          options: f.options ? optionsFor(f.name, f.options) : undefined,
        }))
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
      .filter((f) => {
        if (!selectedRow) return true
        if (f.name === conditional?.column) return true
        return fieldAllowed(f.name, selectedRow)
      })
      .map((f) => ({
        ...f,
        options: f.options ? optionsFor(f.name, f.options) : undefined,
      }))
  }, [action, table, manifest, matrix, conditional, conditionalValue, tableSchema, selectedRow, fw, seat])

  const canSubmit = mcpEnabled && !!identity && writable.length > 0 && !!manifest && !!table
  const activeMeta = ACTIONS.find((a) => a.id === action) ?? ACTIONS[0]

  const tableGroups = useMemo(
    () => GROUP_ORDER
      .map((group) => ({ group, names: tables.filter((t) => tableCopy(t).group === group) }))
      .filter((g) => g.names.length > 0),
    [tables],
  )

  const submit = async () => {
    if (!canSubmit || !manifest) {
      if (!identity) onNeedCredential()
      setResult({ error: '当前不可提交：需要先绑定写入凭证。', code: 'NO_TOKEN' })
      return
    }
    if (seat === 'technical' && seatSpecs.length > 1 && !specialty) {
      setResult({ error: '当前成员有多个技术专长，请先选择本次写入的专长。' })
      return
    }
    const payload: Record<string, string> = {}
    if (action === 'amend') {
      if (!amendField) {
        setResult({ error: '请选择要修订的字段。' })
        return
      }
      const v = values[amendField]
      if (v === undefined || v === '') {
        setResult({ error: '请填写修订后的新值。' })
        return
      }
      payload[amendField] = v
    } else {
      for (const f of fields) {
        if (f.disabled) continue
        const v = values[f.name]
        if (v !== undefined && v !== '') payload[f.name] = v
      }
    }
    if ((action === 'set' || action === 'amend') && !rowId.trim()) {
      setResult({ error: '请先选择要处理的现有记录。' })
      return
    }
    if (action === 'amend' && !reason.trim()) {
      setResult({ error: '修订必须填写理由，说明为什么改。' })
      return
    }
    if (action === 'set' && Object.keys(payload).length === 0) {
      setResult({ error: '请至少填写一个当前为空、且由你负责的字段。' })
      return
    }
    if (action === 'append' || action === 'add') {
      const missing = fields
        .filter((f) => f.required && !String(values[f.name] ?? '').trim())
        .map((f) => columnLabel(f.name))
      if (missing.length > 0) {
        setResult({ error: `还缺必填项：${missing.join('、')}` })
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
        <strong>当前是只读快照</strong>
        <span>结构化写入需要本地 Studio 服务；只读发布版仅供阅读与检索。</span>
      </div>
    )
  }
  if (!mcpEnabled) {
    return (
      <div className="note-box warn">
        <strong>写入通道未启用</strong>
        <span>当前服务端未启用写入凭证，页面保持只读。</span>
      </div>
    )
  }
  if (!identity) {
    return (
      <div className="note-box warn">
        <strong>先绑定写入凭证，再用表单保存</strong>
        <span>绑定后会以你的身份写入，并显示当前可写的席位。权限、写锁与发布规则和 agent 完全一致。</span>
        <button className="btn sm" onClick={onNeedCredential}>绑定凭证</button>
      </div>
    )
  }

  const renderControl = (f: FieldDef) => {
    if (f.options && f.options.length > 0) {
      return (
        <select
          value={values[f.name] ?? ''}
          disabled={busy}
          onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
        >
          <option value="">{action === 'amend' ? '请选择新的值' : '不填'}</option>
          {f.options.map((o) => (
            <option key={o} value={o}>
              {f.enumName ? label(fw, f.enumName, o) : o}
            </option>
          ))}
        </select>
      )
    }
    return (
      <input
        value={values[f.name] ?? ''}
        disabled={busy}
        placeholder={action === 'amend' ? '填写修订后的新值' : ''}
        onChange={(e) => setValues({ ...values, [f.name]: e.target.value })}
      />
    )
  }

  const renderField = (f: FieldDef) => (
    <label key={f.name} className="field write-field">
      <span>
        <b className="field-label">{columnLabel(f.name)}</b>
        <code className="field-code">{f.name}</code>
        {f.required ? <b className="req-mark">必填</b> : null}
        {f.requiresBasis ? <em>需同次填写 {columnLabel(f.requiresBasis)}</em> : null}
      </span>
      {renderControl(f)}
      {f.guidance && <small className="field-note">{f.guidance}</small>}
    </label>
  )

  const editableFields = fields.filter((f) => !f.disabled)
  const lockedFields = fields.filter((f) => f.disabled)
  const requiredFields = fields.filter((f) => f.required)
  const optionalFields = fields.filter((f) => !f.required)
  const amendTarget = action === 'amend' ? fields.find((f) => f.name === amendField) : undefined

  const fieldStepTitle = action === 'set'
    ? '补充空白字段'
    : action === 'append'
      ? '填写这条新记录'
      : action === 'add'
        ? '填写新结构'
        : '选择要修订的字段并写新值'
  const fieldStepHint = action === 'set'
    ? '这里只列出当前还空着的可写字段。已有值的字段已折叠在下方；要改已有值请切换到「修订已有值」。'
    : action === 'append'
      ? '先填必填项，选填内容按需展开。留空不会写入。'
      : action === 'add'
        ? '先填必填项，选填内容按需展开；引用类字段需要填写真实存在的业务编号。'
        : '一次修订一个字段。提交前请确认上方当前值，并写清修订理由。'

  return (
    <div className="write-page">
      <section className="write-intro card">
        <div>
          <h2>这次想做什么？</h2>
          <p>先选任务，再选要处理的记录或表。页面只展示本次会用到的字段；已有值不会在「补充」里被覆盖。</p>
        </div>
        <div className="task-cards" role="tablist" aria-label="写入任务">
          {ACTIONS.map((a) => (
            <button
              key={a.id}
              role="tab"
              aria-selected={action === a.id}
              className={action === a.id ? 'task-card on' : 'task-card'}
              onClick={() => {
                setAction(a.id)
                setValues({})
                setReason('')
                setAmendField('')
                setResult(null)
              }}
            >
              <strong>{a.label}</strong>
              <span>{a.desc}</span>
            </button>
          ))}
        </div>
        <div className="write-identity">
          <span>当前身份 <code>{identity.principal}</code></span>
          <span>
            可写席位：
            {writable.length ? writable.map((w) => seatName(w.seat)).join(' / ') : '无（只读）'}
          </span>
        </div>
      </section>

      {manifestError && (
        <div className="note-box warn">
          <strong>读取可写范围失败</strong>
          <span>{manifestError}</span>
        </div>
      )}
      {!manifest && !manifestError && <p className="hint">正在读取可写范围…</p>}

      {manifest && (
        <div className="write-form">
          <section className="write-step card">
            <div className="write-step-head">
              <span className="step-num">1</span>
              <div>
                <h3>{action === 'set' || action === 'amend' ? '选择要处理的记录' : '选择要写入的类型'}</h3>
                <p>按业务名称选择；括号里的编号用于与服务端记录对照。</p>
              </div>
            </div>
            <div className="field-row write-object-row">
              <label className="field grow">
                <span>写入类型（{tables.length} 项可用）</span>
                <select
                  value={table}
                  disabled={busy || tables.length === 0}
                  onChange={(e) => setTable(e.target.value)}
                >
                  {tableGroups.map((g) => (
                    <optgroup key={g.group} label={g.group}>
                      {g.names.map((t) => (
                        <option key={t} value={t}>{tableCopy(t).label}（{t}）</option>
                      ))}
                    </optgroup>
                  ))}
                </select>
                <small className={tables.length === 0 ? 'field-note err' : 'field-note'}>
                  {tables.length === 0
                    ? '当前身份在这个任务下没有可写入的类型，请切换写席位或改用其他任务。'
                    : tableCopy(table).task}
                </small>
              </label>
              {writable.length > 1 && (
                <label className="field">
                  <span>以哪个席位写入</span>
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
                  <span>技术专长（多专长时必选）</span>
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
            {tableNote && (
              <details className="raw-details table-note">
                <summary>关于「{tableCopy(table).label}」的口径说明</summary>
                <p>{tableNote}</p>
              </details>
            )}

            {(action === 'set' || action === 'amend') && (
              <div className="write-row-picker">
                <div className="field grow">
                  <span>
                    现有记录
                    {rowsLoading
                      ? '（加载中…）'
                      : rows.length === 0
                        ? '（当前没有已登记记录）'
                        : `（可从此处前 ${rows.length} 条中选择）`}
                  </span>
                  {rowsError || rows.length === 0 ? (
                    <input
                      aria-label="现有记录编号"
                      value={rowId}
                      disabled={busy || rowsLoading || (!rowsError && rows.length === 0)}
                      onChange={(e) => setRowId(e.target.value)}
                      placeholder={rowsError ? `输入记录编号 ${idKey}` : '没有记录可选择；新增请用「追加一条记录」或「新增一条结构」'}
                    />
                  ) : (
                    <>
                      <select
                        aria-label="选择现有记录"
                        value={rowId}
                        disabled={busy || rowsLoading}
                        onChange={(e) => setRowId(e.target.value)}
                      >
                        <option value="">请选择要处理的记录…</option>
                        {rows.map((r) => {
                          const k = r[idKey] ?? ''
                          return <option key={k} value={k}>{recordTitle(r, idKey)}</option>
                        })}
                      </select>
                      <details className="raw-details write-manual-row">
                        <summary>列表里找不到？手动输入记录编号</summary>
                        <input
                          aria-label="手动输入记录编号"
                          value={rowId}
                          disabled={busy}
                          onChange={(e) => setRowId(e.target.value)}
                          placeholder={`输入 ${idKey}`}
                        />
                      </details>
                    </>
                  )}
                  {rowsError && (
                    <small className="field-note err">
                      无法读取现有记录列表，可直接输入编号：{rowsError}
                    </small>
                  )}
                </div>
              </div>
            )}

            {selectedRow && (action === 'set' || action === 'amend') && (
              <div className="write-current card">
                <div className="write-current-head">
                  <span className="dim">当前记录</span>
                  <strong>{recordTitle(selectedRow, idKey)}</strong>
                </div>
                <dl className="human-facts write-current-facts">
                  {Object.entries(selectedRow)
                    .filter(([k, v]) => k !== idKey && String(v ?? '').trim() !== '')
                    .slice(0, 8)
                    .map(([k, v]) => (
                      <div key={k}>
                        <dt>{columnLabel(k)}</dt>
                        <dd>{shortText(v, 100)}</dd>
                      </div>
                    ))}
                </dl>
              </div>
            )}
          </section>

          <section className="write-step card">
            <div className="write-step-head">
              <span className="step-num">2</span>
              <div>
                <h3>{fieldStepTitle}</h3>
                <p>{fieldStepHint}</p>
              </div>
            </div>

            {action === 'set' && (
              <>
                {!rowId.trim() ? (
                  <p className="hint">先在第一步选择一条记录，这里会列出该记录仍为空的字段。</p>
                ) : editableFields.length === 0 ? (
                  <p className="hint">这条记录的可写字段都已有值，没有空列可补。如需修改已有值，请切换到「修订已有值」。</p>
                ) : (
                  <div className="write-grid">{editableFields.map(renderField)}</div>
                )}
                {lockedFields.length > 0 && (
                  <details className="raw-details write-locked">
                    <summary>已有值、不会被覆盖的字段（{lockedFields.length} 项）</summary>
                    <dl className="human-facts">
                      {lockedFields.map((f) => (
                        <div key={f.name}>
                          <dt>{columnLabel(f.name)} <code>{f.name}</code></dt>
                          <dd>{f.existing}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                )}
              </>
            )}

            {(action === 'append' || action === 'add') && (
              <>
                {requiredFields.length > 0 && (
                  <div className="write-required">
                    <h4>必填项</h4>
                    <div className="write-grid">{requiredFields.map(renderField)}</div>
                  </div>
                )}
                {optionalFields.length > 0 && (
                  <details className="raw-details write-optional" open={requiredFields.length === 0}>
                    <summary>
                      选填字段（{optionalFields.length} 项）— 有依据或需要说明时再展开填写
                    </summary>
                    <div className="write-grid write-grid-optional">
                      {optionalFields.map(renderField)}
                    </div>
                  </details>
                )}
              </>
            )}

            {action === 'amend' && (
              <>
                {!selectedRow ? (
                  <p className="hint">先在第一步选择一条现有记录，再选择要修订的字段。</p>
                ) : (
                  <>
                    <label className="field amend-field-pick">
                      <span>要修订哪一项</span>
                      <select
                        value={amendField}
                        disabled={busy}
                        onChange={(e) => {
                          setAmendField(e.target.value)
                          setValues({})
                        }}
                      >
                        <option value="">请选择字段…</option>
                        {fields.map((f) => (
                          <option key={f.name} value={f.name}>
                            {columnLabel(f.name)}（{f.name}）{f.existing ? ' · 已有值' : ' · 当前为空'}
                          </option>
                        ))}
                      </select>
                    </label>
                    {amendTarget && (
                      <div className="amend-editor">
                        <div className="write-old-value">
                          <span>当前值（修订前）</span>
                          <div>{amendTarget.existing || <span className="dim">（当前为空）</span>}</div>
                        </div>
                        {renderField(amendTarget)}
                      </div>
                    )}
                    <label className="field amend-reason-field">
                      <span>修订理由（必填）</span>
                      <textarea
                        rows={2}
                        value={reason}
                        disabled={busy}
                        placeholder="为什么改？依据是什么？例如：原证据等级高标，按公司公告口径应为 B…"
                        onChange={(e) => setReason(e.target.value)}
                      />
                    </label>
                  </>
                )}
              </>
            )}

            <WriteFeedback
              result={result}
              busy={busy}
              onRetryPublish={retryPublish}
              onNeedCredential={onNeedCredential}
            />
            <div className="actions write-submit-row">
              <button className="btn" disabled={!canSubmit || busy} onClick={() => void submit()}>
                {busy ? '保存中…' : activeMeta.verb}
              </button>
              <span className="dim">
                保存成功后自动更新页面并重建派生产物；若发布失败可重试发布，不要重复提交同一写入。
              </span>
            </div>
          </section>
        </div>
      )}
    </div>
  )
}
