import { useEffect, useMemo, useState } from 'react'
import { fetchRawText } from '../data'
import type { Identity } from '../studio'
import { label } from '../types'
import type { Dataset, EvidenceLink, RawCapture } from '../types'
import CaptureForm from './CaptureForm'

interface Props {
  data: Dataset
  local: boolean
  mcpEnabled: boolean
  identity: Identity | null
  onNeedCredential: () => void
  onCaptured: (rawId: string) => Promise<void>
  selected: string
  onSelect: (rawId: string) => void
}

const SEAT_NAMES: Record<string, string> = {
  technical: '技术专家',
  research: '行研专家',
  macro: '宏观研究者',
}

function seatName(seat: string): string {
  return SEAT_NAMES[seat] ?? seat ?? '—'
}

function formatBytes(n: number): string {
  if (!Number.isFinite(n) || n <= 0) return '0 B'
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}

function sourceLabel(raw: RawCapture): string {
  const src = raw.final_url || raw.source
  if (raw.source_kind === 'url' || /^https?:\/\//.test(src)) {
    try {
      const u = new URL(src)
      const path = u.pathname === '/' ? '' : u.pathname
      return `${u.host}${path}`
    } catch {
      return src
    }
  }
  const parts = src.split(/[\\/]/)
  return parts[parts.length - 1] || src || raw.id
}

function isHttpUrl(value: string): boolean {
  return /^https?:\/\//i.test(value.trim())
}

export default function EvidenceView({
  data, local, mcpEnabled, identity, onNeedCredential, onCaptured, selected, onSelect,
}: Props) {
  const fw = data.framework
  const [q, setQ] = useState('')
  const [scope, setScope] = useState<'all' | 'linked' | 'unlinked' | 'broken'>('all')
  const [fullText, setFullText] = useState<{ id: string; text: string } | null>(null)
  const [textState, setTextState] = useState<'idle' | 'loading' | 'error'>('idle')
  const [textError, setTextError] = useState('')

  const linksByRaw = useMemo(() => {
    const m = new Map<string, EvidenceLink[]>()
    for (const l of data.evidence.links) {
      const arr = m.get(l.raw_id) ?? []
      arr.push(l)
      m.set(l.raw_id, arr)
    }
    return m
  }, [data.evidence.links])

  const nameOf = useMemo(() => {
    const m = new Map<string, string>()
    for (const n of data.nodes) m.set(n.id, n.name_zh || n.name)
    for (const c of data.capabilities) m.set(c.id, c.name_zh || c.name)
    return m
  }, [data.nodes, data.capabilities])

  const ordered = useMemo(
    () =>
      [...data.evidence.raws].sort(
        (a, b) => (b.captured_at || '').localeCompare(a.captured_at || '') || a.id.localeCompare(b.id),
      ),
    [data.evidence.raws],
  )

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return ordered.filter((raw) => {
      const links = linksByRaw.get(raw.id) ?? []
      if (scope === 'linked' && links.length === 0) return false
      if (scope === 'unlinked' && links.length > 0) return false
      if (scope === 'broken' && raw.integrity === 'ok') return false
      if (!kw) return true
      const hay = [
        raw.id,
        raw.source,
        raw.final_url,
        raw.media_type,
        raw.captured_by,
        raw.captured_at,
        raw.text_preview,
        ...links.flatMap((l) => [l.ref_id, l.reviewer, l.seat, l.tier, l.excerpt]),
      ]
        .join('\n')
        .toLowerCase()
      return hay.includes(kw)
    })
  }, [ordered, q, scope, linksByRaw])

  const rawIds = useMemo(() => new Set(data.evidence.raws.map((r) => r.id)), [data.evidence.raws])
  const orphanLinks = useMemo(
    () => data.evidence.links.filter((l) => !rawIds.has(l.raw_id)),
    [data.evidence.links, rawIds],
  )
  const linkedCount = useMemo(
    () => data.evidence.raws.filter((r) => (linksByRaw.get(r.id)?.length ?? 0) > 0).length,
    [data.evidence.raws, linksByRaw],
  )
  const brokenCount = data.evidence.raws.filter((r) => r.integrity !== 'ok').length

  const requested = data.evidence.raws.find((r) => r.id === selected)
  const current = requested ?? filtered[0] ?? null
  const currentLinks = current ? (linksByRaw.get(current.id) ?? []) : []

  // 页面快照只带 4000 字符预览；本地模式按需向 ic serve 读取完整抽取文本。
  useEffect(() => {
    setTextError('')
    if (
      !local ||
      !current ||
      current.integrity !== 'ok' ||
      !current.text_extractable ||
      !current.text_truncated
    ) {
      setFullText(null)
      setTextState('idle')
      return
    }
    let cancelled = false
    setTextState('loading')
    setFullText(null)
    void fetchRawText(current.id).then((res) => {
      if (cancelled) return
      if (res.ok && typeof res.text === 'string') {
        setFullText({ id: current.id, text: res.text })
        setTextState('idle')
      } else {
        setTextError(res.error ?? '读取失败')
        setTextState('error')
      }
    })
    return () => {
      cancelled = true
    }
  }, [local, current])

  const targetOf = (link: EvidenceLink): { main: string; sub: string } => {
    if (link.tier === 'company') {
      const e = data.edges.find((x) => x.id === link.ref_id)
      if (e) {
        return {
          main: e.item || link.ref_id,
          sub: `${nameOf.get(e.src) ?? e.src} → ${nameOf.get(e.dst) ?? e.dst}`,
        }
      }
    }
    if (link.tier === 'capability') {
      const e = data.capabilityEdges.find((x) => x.id === link.ref_id)
      if (e) {
        return {
          main: e.item || link.ref_id,
          sub: `${nameOf.get(e.src) ?? e.src} → ${nameOf.get(e.dst) ?? e.dst}`,
        }
      }
    }
    if (link.tier === 'holder') {
      const h = data.holders.find((x) => x.id === link.ref_id)
      if (h) {
        const role = label(fw, 'holder_role', h.role) || h.role
        return {
          main: `${nameOf.get(h.capability_id) ?? h.capability_id} · ${nameOf.get(h.node_id) ?? h.node_id}`,
          sub: h.share ? `${role} · ${h.share}` : role,
        }
      }
    }
    return { main: link.ref_id, sub: '' }
  }

  if (data.evidence.raws.length === 0) {
    return (
      <>
        <CaptureForm
          identity={identity}
          mcpEnabled={mcpEnabled}
          onNeedCredential={onNeedCredential}
          onCaptured={onCaptured}
        />
        <div className="note-box warn">
          <strong>还没有原始凭证</strong>
          <span>
            <code>raw/</code> 目前是空的。在上方绑定 Studio MCP 凭证后填入原文 URL 或服务主机
            本地路径即可捕获为不可变原件；也可由 agent 经 MCP <code>studio_capture</code> 捕获。
            核验时引用返回的 <code>raw_id</code> 提交 promote。
          </span>
        </div>
        {orphanLinks.length > 0 && (
          <div className="note-box warn">
            <strong>证据链指向的原件缺失</strong>
            <span>
              有 {orphanLinks.length} 条 <code>evidence_links</code> 引用的 raw 不在当前环境的{' '}
              <code>raw/</code> 中（{orphanLinks.map((l) => l.raw_id).join('、')}）。
            </span>
          </div>
        )}
      </>
    )
  }

  return (
    <>
      <CaptureForm
        identity={identity}
        mcpEnabled={mcpEnabled}
        onNeedCredential={onNeedCredential}
        onCaptured={onCaptured}
      />
      <div className="note-box">
        <strong>原始凭证库 · 原件不可变</strong>
        <span>
          每条 raw 是 <code>capture</code> 落地的不可变原件（内容哈希寻址）；页面展示元信息、原件抽取的纯文本，
          以及哪些判断的 promote 引用了它。原件只读：被改动会在这里标红失效。新增凭证可直接用上方
          「捕获为 raw 原件」（与 MCP <code>studio_capture</code> 同一工具与凭证身份），本页不编辑已捕获原件。
        </span>
      </div>

      <div className="stat-row">
        <div className="stat">
          <span className="stat-num">{data.evidence.raws.length}</span>
          <span className="stat-label">原始凭证</span>
        </div>
        <div className="stat">
          <span className="stat-num">{linkedCount}</span>
          <span className="stat-label">已支撑 promote</span>
        </div>
        <div className="stat">
          <span className="stat-num">{data.evidence.raws.length - linkedCount}</span>
          <span className="stat-label">尚未绑定判断</span>
        </div>
        <div className="stat">
          <span className="stat-num">{data.evidence.links.length}</span>
          <span className="stat-label">证据链引用</span>
        </div>
        {brokenCount > 0 && (
          <div className="stat">
            <span className="stat-num danger">{brokenCount}</span>
            <span className="stat-label">完整性校验失败</span>
          </div>
        )}
      </div>

      {brokenCount > 0 && (
        <div className="note-box warn">
          <strong>有原件校验失败</strong>
          <span>
            {brokenCount} 条 raw 的原件缺失、被改动或元信息损坏，不能作为核验凭证；请重新捕获原文并检查对应证据链。
          </span>
        </div>
      )}
      {orphanLinks.length > 0 && (
        <div className="note-box warn">
          <strong>证据链指向的原件缺失</strong>
          <span>
            {orphanLinks.length} 条 <code>evidence_links</code> 引用的 raw 不在当前环境中（
            {[...new Set(orphanLinks.map((l) => l.raw_id))].join('、')}）。请确认是否跨环境拷了判断数据却没带{' '}
            <code>raw/</code>。
          </span>
        </div>
      )}

      <div className="evidence-page">
        <aside className="evidence-side">
          <input
            className="input"
            value={q}
            onChange={(e) => setQ(e.target.value)}
            placeholder="搜索 raw id、来源、原文、摘录、判断编号…"
          />
          <select
            className="select evidence-filter"
            value={scope}
            onChange={(e) => setScope(e.target.value as typeof scope)}
          >
            <option value="all">全部凭证</option>
            <option value="linked">已绑定判断</option>
            <option value="unlinked">尚未绑定判断</option>
            <option value="broken">仅校验失败</option>
          </select>
          <p className="count">
            {filtered.length} / {ordered.length} 条
          </p>
          {filtered.length === 0 && <p className="hint">没有匹配的原始凭证。</p>}
          {filtered.map((raw) => {
            const links = linksByRaw.get(raw.id) ?? []
            const active = current?.id === raw.id
            return (
              <button
                key={raw.id}
                className={active ? 'raw-item on' : 'raw-item'}
                onClick={() => onSelect(raw.id)}
              >
                <span className="raw-item-top">
                  <code>{raw.id}</code>
                  {raw.integrity !== 'ok' && <span className="tag-danger">校验失败</span>}
                  {links.length > 0 && <span className="raw-ref-count">{links.length} 条引用</span>}
                </span>
                <span className="raw-source">{sourceLabel(raw)}</span>
                <span className="raw-item-meta">
                  {raw.captured_at.replace('T', ' ').slice(0, 16)} · {seatName(raw.captured_by)} ·{' '}
                  {raw.media_type || '未知类型'}
                </span>
              </button>
            )
          })}
        </aside>

        <article className="evidence-main card">
          {current ? (
            <>
              <header className="raw-head">
                <div>
                  <h2>原始凭证</h2>
                  <code className="raw-head-id">{current.id}</code>
                </div>
                <div className="doc-tags raw-badges">
                  {current.integrity === 'ok' ? (
                    <span className="chip up">原件校验通过</span>
                  ) : (
                    <span className="chip warn">原件校验失败</span>
                  )}
                  <span className="mini">{current.media_type || '未知类型'}</span>
                  <span className="mini">{seatName(current.captured_by)} 捕获</span>
                  {current.text_extractable && <span className="mini">可检索文本</span>}
                </div>
              </header>

              {current.integrity !== 'ok' && (
                <div className="note-box warn">
                  <strong>不能作为核验凭证</strong>
                  <span>{current.error || '原件缺失或与 meta.json 的哈希不一致。'}</span>
                </div>
              )}

              <dl className="kv raw-meta">
                <dt>来源</dt>
                <dd>
                  {isHttpUrl(current.source) && current.source_kind === 'url' ? (
                    <a href={current.source} target="_blank" rel="noreferrer">
                      {current.source}
                    </a>
                  ) : (
                    <code className="raw-path">{current.source || '—'}</code>
                  )}
                </dd>
                {current.final_url && current.final_url !== current.source && (
                  <>
                    <dt>重定向后</dt>
                    <dd>
                      {isHttpUrl(current.final_url) ? (
                        <a href={current.final_url} target="_blank" rel="noreferrer">
                          {current.final_url}
                        </a>
                      ) : (
                        <code className="raw-path">{current.final_url}</code>
                      )}
                    </dd>
                  </>
                )}
                <dt>抓取时间</dt>
                <dd>{current.captured_at || '—'}</dd>
                <dt>捕获席位</dt>
                <dd>{seatName(current.captured_by)}</dd>
                <dt>媒体类型</dt>
                <dd>
                  <code>{current.media_type || '—'}</code>
                  {current.charset && <span className="dim"> · 编码 {current.charset}</span>}
                </dd>
                <dt>大小</dt>
                <dd>
                  {formatBytes(current.size)} <span className="dim">（{current.size} 字节）</span>
                </dd>
                <dt>SHA-256</dt>
                <dd className="raw-hash">{current.sha256 || '—'}</dd>
                <dt>归档位置</dt>
                <dd>
                  <code className="raw-path">
                    raw/{current.id}/{current.original_file || '—'}
                  </code>
                </dd>
              </dl>

              <h3 className="raw-section-title">
                原件文本 · 归一化纯文本
                {current.text_extractable && current.text_length > 0 && (
                  <span className="dim">
                    {' '}
                    {current.text_length.toLocaleString()} 字符
                    {current.text_truncated
                      ? fullText?.id === current.id
                        ? ' · 已按需读取全文'
                        : ' · 页面快照仅含预览'
                      : ' · 全文'}
                  </span>
                )}
              </h3>
              {current.integrity !== 'ok' ? (
                <p className="hint">原件校验失败，页面不展示可能已被改动的内容。请重新 capture 原文。</p>
              ) : current.text_extractable ? (
                <>
                  <p className="hint">
                    {current.media_type === 'application/pdf'
                      ? '由 PDF 文本层抽取的纯文本：不含页面图像与版式，空白与不可见字符做了归一化。'
                      : '由原件抽取的纯文本：HTML 仅保留可见正文（剔除 script / style），空白与不可见字符做了归一化。'}
                    它用于页面检索与摘录核对，<b>不是原件本身</b>；原件字节与哈希见上。
                    {current.text_truncated && local && textState === 'loading' && ' 正在按需读取全文…'}
                  </p>
                  {current.text_truncated && textState === 'error' && (
                    <div className="note-box warn">
                      <strong>完整文本读取失败</strong>
                      <span>
                        {textError}。当前仅显示前 {current.text_preview.length} 字符预览；确认本机
                        <code>ic serve</code> 已用当前代码重启，或重新打开原件重试。
                      </span>
                    </div>
                  )}
                  <pre className="raw-text">
                    {(fullText?.id === current.id ? fullText.text : current.text_preview) ||
                      '（原件未抽取到可见文本）'}
                  </pre>
                  {current.text_truncated && fullText?.id !== current.id && textState === 'loading' && (
                    <p className="hint">
                      当前先显示预览；完整文本返回后会自动替换。原件较大时抽取需要一点时间。
                    </p>
                  )}
                  {current.text_truncated &&
                    fullText?.id !== current.id &&
                    textState !== 'loading' &&
                    !local && (
                      <p className="hint">
                        只读发布版仅内嵌前 {current.text_preview.length.toLocaleString()}{' '}
                        字符预览；完整原件在本机 <code>raw/{current.id}/</code>。以本地模式（
                        <code>python3 -m ic.serve</code>）打开可按需读取并校验全文。
                      </p>
                    )}
                  {current.text_truncated && fullText?.id === current.id && (
                    <p className="hint">
                      已按需从本机原件读取全文（{fullText.text.length.toLocaleString()}{' '}
                      字符，读取时重新校验了原件哈希）。
                    </p>
                  )}
                </>
              ) : (
                <div className="note-box">
                  <strong>无文本预览</strong>
                  <span>
                    {current.error
                      ? current.error
                      : `${current.media_type || '该类型'} 是二进制或不可机读原件：字节已完整存档，但当前不能抽取文本，也不能作为 promote 的摘录比对凭证。需要用它作为凭证时，请另行捕获同一披露的文字版（HTML/TXT/MD）。`}
                  </span>
                </div>
              )}

              <h3 className="raw-section-title">
                证据链 · 引用这条原件的判断
                <span className="dim"> {currentLinks.length} 条</span>
              </h3>
              {currentLinks.length === 0 ? (
                <p className="hint">
                  这条原件尚未绑定任何 promote。capture 只是把原文落盘；只有{' '}
                  <code>studio_verify</code>（网页核验表单或 MCP）以 <code>decision=promote</code> 引用{' '}
                  <code>{current.id}</code> 成功写回后，才会在这里出现引用它的判断与摘录。
                </p>
              ) : (
                <div className="evidence-links">
                  {currentLinks.map((l, i) => {
                    const target = targetOf(l)
                    return (
                      <div className="evidence-link-card" key={`${l.raw_id}-${l.verified_at}-${i}`}>
                        <div className="evidence-link-head">
                          <span className={`layer layer-${l.tier}`}>
                            {label(fw, 'review_tier', l.tier) || l.tier}
                          </span>
                          <code>{l.ref_id}</code>
                          <span className="evidence-target">
                            {target.main}
                            {target.sub && <span className="dim"> · {target.sub}</span>}
                          </span>
                        </div>
                        <blockquote className="raw-excerpt">{l.excerpt}</blockquote>
                        <div className="evidence-link-foot">
                          核验 {l.verified_at} · {l.reviewer || '未记名'} · {seatName(l.seat)} ·{' '}
                          <code>{l.raw_id}</code>
                        </div>
                      </div>
                    )
                  })}
                </div>
              )}
            </>
          ) : (
            <p className="hint">从左侧选择一条原始凭证。</p>
          )}
        </article>
      </div>
    </>
  )
}
