import { useEffect, useMemo, useRef, useState } from 'react'
import { extractHeadings, renderMarkdown } from '../markdown'
import {
  learningPath,
  loadReadingStates,
  readingLabel,
  readingMinutes,
  saveReadingStates,
  totalReadingMinutes,
} from '../learning'
import type { Dataset, Doc } from '../types'
import type { ReadingState } from '../learning'
import { buildCapabilityTopics, relatedTopicsForDoc } from '../knowledge'
import type { CapabilityTopic } from '../knowledge'

interface Props {
  data: Dataset
  selectedDoc: string | null
  onSelectDoc: (docId: string | null) => void
  onOpenCapability: (capabilityId: string) => void
}

/**
 * 关键技术区的「深度文章」：研究员写的人读原文，负责把一条链讲透。
 *
 * 文章不是孤立的课文：正文提到的能力 id/名称会实时关联到「能力档案」里的
 * 能力主题（规格、持有者、依赖、已核验摘录与 raw 原件）。文章本身仍是
 * 人写的原文，不参与核验口径，也不因关联而变成已核验结论；阅读进度只写
 * 本机 localStorage，不进入策展数据。
 */
export default function DocsView({ data, selectedDoc, onSelectDoc, onOpenCapability }: Props) {
  const docs = data.docs
  const path = useMemo(() => learningPath(docs), [docs])
  const [q, setQ] = useState('')
  const [category, setCategory] = useState('all')
  const [states, setStates] = useState<Record<string, ReadingState>>(() => loadReadingStates())
  const [progress, setProgress] = useState(0)
  const [activeHeading, setActiveHeading] = useState('')
  const articleRef = useRef<HTMLElement | null>(null)

  const topicList = useMemo(() => buildCapabilityTopics(data), [data])
  const relatedByDoc = useMemo(() => {
    const m = new Map<string, CapabilityTopic[]>()
    for (const d of docs) m.set(d.id, relatedTopicsForDoc(data, d, topicList))
    return m
  }, [data, docs, topicList])

  const categories = useMemo(() => [...new Set(path.map((d) => d.category))], [path])
  const current = path.find((d) => d.id === selectedDoc) ?? null
  const totalMinutes = useMemo(() => totalReadingMinutes(path), [path])
  const readCount = path.filter((d) => (states[d.id]?.percent ?? 0) >= 90).length

  const filtered = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return path.filter((d) => {
      if (category !== 'all' && d.category !== category) return false
      if (!kw) return true
      return [d.title, d.summary, d.category, d.body].some((f) => f.toLowerCase().includes(kw))
    })
  }, [path, q, category])

  const browsing = !q.trim() && category === 'all'

  const continueTarget = useMemo(() => {
    if (path.length === 0) return null
    const touched = path
      .map((d) => ({ doc: d, state: states[d.id] }))
      .filter((x): x is { doc: Doc; state: ReadingState } => !!x.state && x.state.updatedAt > 0)
      .sort((a, b) => b.state.updatedAt - a.state.updatedAt)[0]
    if (touched && touched.state.percent < 90) {
      return { doc: touched.doc, state: touched.state as ReadingState | undefined, kind: 'continue' as const }
    }
    const next = path.find((d) => (states[d.id]?.percent ?? 0) < 90)
    if (next) {
      return {
        doc: next,
        state: states[next.id],
        kind: states[next.id] ? ('continue' as const) : ('start' as const),
      }
    }
    if (touched) return { doc: touched.doc, state: touched.state, kind: 'review' as const }
    return { doc: path[0], state: undefined, kind: 'start' as const }
  }, [path, states])

  // 进度只存本机浏览器；关闭页面/刷新后仍可继续。
  useEffect(() => {
    saveReadingStates(states)
  }, [states])

  const toc = useMemo(
    () => (current ? extractHeadings(current.body).filter((h) => h.level <= 3) : []),
    [current],
  )
  const displayBody = useMemo(
    () => (current ? current.body.replace(/^\s*#\s+[^\n]*\n+/, '') : ''),
    [current],
  )

  const openDoc = (id: string) => {
    onSelectDoc(id)
    setActiveHeading('')
    setProgress(states[id]?.percent ?? 0)
    setStates((prev) => ({
      ...prev,
      [id]: { percent: prev[id]?.percent ?? 0, updatedAt: Date.now() },
    }))
    window.scrollTo({ top: 0, behavior: 'auto' })
  }

  const backToLibrary = () => {
    onSelectDoc(null)
    window.scrollTo({ top: 0, behavior: 'auto' })
  }

  // 阅读进度 + 目录高亮：滚到哪儿就记录文章被看到过的最大比例。
  useEffect(() => {
    if (!current) return
    const id = current.id
    const onScroll = () => {
      const el = articleRef.current
      if (!el) return
      const rect = el.getBoundingClientRect()
      const visible = Math.min(rect.height, Math.max(0, window.innerHeight - rect.top - 60))
      const pct = Math.min(100, Math.max(0, Math.round((visible / Math.max(1, rect.height)) * 100)))
      setProgress(pct)
      setStates((prev) => {
        const old = prev[id]
        const nextPct = Math.max(old?.percent ?? 0, pct)
        const now = Date.now()
        if (old && nextPct === old.percent && now - old.updatedAt < 1500) return prev
        return { ...prev, [id]: { percent: nextPct, updatedAt: now } }
      })
      const headings = Array.from(
        el.querySelectorAll<HTMLElement>('h3[id^="doc-h-"], h4[id^="doc-h-"]'),
      )
      let active = ''
      for (const h of headings) {
        if (h.getBoundingClientRect().top <= 150) active = h.id
      }
      setActiveHeading(active)
    }
    let raf = 0
    const schedule = () => {
      cancelAnimationFrame(raf)
      raf = requestAnimationFrame(onScroll)
    }
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    schedule()
    return () => {
      cancelAnimationFrame(raf)
      window.removeEventListener('scroll', schedule)
      window.removeEventListener('resize', schedule)
    }
  }, [current])

  const jumpTo = (id: string) => {
    document.getElementById(id)?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    setActiveHeading(id)
  }

  if (docs.length === 0) {
    return (
      <div className="note-box warn">
        <strong>知识库还是空的</strong>
        <span>
          文章放在数据根的 <code>docs/*.md</code>（与 <code>data/</code> 同属策展区，
          prod 下只读、进备份）。写好后跑 <code>make data</code> 或{' '}
          <code>python3 -m ic run docs.export</code> 即可出现在这里。
        </span>
      </div>
    )
  }

  if (current) {
    const idx = path.findIndex((d) => d.id === current.id)
    const prev = idx > 0 ? path[idx - 1] : null
    const next = idx < path.length - 1 ? path[idx + 1] : null
    const state = states[current.id]
    const relatedTopics = relatedByDoc.get(current.id) ?? []
    return (
      <div className="learn-reader">
        <div className="learn-reader-top">
          <button className="btn ghost sm" onClick={backToLibrary}>
            ← 返回知识库
          </button>
          <span className="dim">
            推荐路径 第 {idx + 1} / {path.length} 篇
          </span>
          <span className={state && state.percent >= 90 ? 'learn-read-state done' : 'learn-read-state'}>
            {readingLabel(state)}
          </span>
        </div>

        <div className="learn-reader-grid">
          <article className="learn-article card" ref={articleRef}>
            <div className="learn-progress-track" aria-hidden="true">
              <span style={{ width: `${progress}%` }} />
            </div>
            <header className="doc-head learn-doc-head">
              <div className="doc-tags">
                <span className="mini learn-cat-tag">{current.category}</span>
                <span className="mini">约 {readingMinutes(current)} 分钟</span>
                {current.updated && <span className="mini">更新 {current.updated}</span>}
              </div>
              <h2>{current.title}</h2>
              {current.summary && <p className="doc-lead">{current.summary}</p>}
              {current.source && (
                <p className="learn-source">
                  <b>参考与口径来源</b>
                  <span>{current.source}</span>
                </p>
              )}
              {relatedTopics.length > 0 && (
                <div className="doc-live-links">
                  <span className="doc-live-label">文中涉及的实时知识 · 来自专家正在核验的产出</span>
                  <div className="doc-live-chips">
                    {relatedTopics.slice(0, 8).map((t) => (
                      <button
                        key={t.capability.id}
                        className="doc-live-chip"
                        onClick={() => onOpenCapability(t.capability.id)}
                      >
                        <strong>{t.name}</strong>
                        <span>
                          {t.verifiedPoints > 0 ? `${t.verifiedPoints} 条已核验` : '查看主题'} · 去看 →
                        </span>
                      </button>
                    ))}
                    {relatedTopics.length > 8 && (
                      <span className="doc-live-more">另有 {relatedTopics.length - 8} 个相关主题，可在「能力档案」搜索</span>
                    )}
                  </div>
                </div>
              )}
            </header>
            <div className="md learn-md">{renderMarkdown(displayBody)}</div>

            <footer className="learn-pager">
              {prev ? (
                <button className="learn-page-btn prev" onClick={() => openDoc(prev.id)}>
                  <span className="dim">← 上一篇</span>
                  <span className="learn-page-title">{prev.title}</span>
                </button>
              ) : (
                <span />
              )}
              {next ? (
                <button className="learn-page-btn next" onClick={() => openDoc(next.id)}>
                  <span className="dim">下一篇 →</span>
                  <span className="learn-page-title">{next.title}</span>
                </button>
              ) : (
                <button className="learn-page-btn next" onClick={backToLibrary}>
                  <span className="dim">推荐路径读到这里</span>
                  <span className="learn-page-title">回到知识库，挑一篇想读的</span>
                </button>
              )}
            </footer>
          </article>

          <aside className="learn-toc">
            <h3>本文目录</h3>
            {toc.length === 0 ? (
              <p className="hint">这篇较短，直接读即可。</p>
            ) : (
              <nav>
                {toc.map((h) => (
                  <button
                    key={h.id}
                    className={[
                      'learn-toc-item',
                      h.level === 3 ? 'sub' : '',
                      activeHeading === h.id ? 'on' : '',
                    ]
                      .join(' ')
                      .trim()}
                    onClick={() => jumpTo(h.id)}
                  >
                    {h.text}
                  </button>
                ))}
              </nav>
            )}
            <p className="learn-toc-foot">阅读进度只保存在本机浏览器，不进任何数据文件。</p>
          </aside>
        </div>
      </div>
    )
  }

  return (
    <div className="learn-library">
      {browsing && continueTarget && (
        <section className="learn-hero card">
          <div className="learn-hero-copy">
            <div className="learn-kicker">LEARN · 延伸深读</div>
            <h2>把一条链讲透，再去读专家正在确认的事实</h2>
            <p>
              研究员写的长篇解读负责把物理约束和产业逻辑串起来；它们不是孤立的“课文”——
              文中提到的能力会实时连到「能力档案」里已核验的规格、关键依赖技术、持有者与 raw 原件。
            </p>
            <div className="learn-hero-stats">
              <span>
                <b>{path.length}</b> 篇文章
              </span>
              <span>
                推荐路径约 <b>{totalMinutes}</b> 分钟
              </span>
              <span>
                已读完 <b>{readCount}</b> / {path.length}
              </span>
            </div>
            <div className="learn-overall-track" aria-hidden="true">
              <span style={{ width: `${path.length ? Math.round((readCount / path.length) * 100) : 0}%` }} />
            </div>
          </div>
          <div className="learn-continue">
            <div className="learn-continue-label">
              {continueTarget.kind === 'continue'
                ? '继续上次阅读'
                : continueTarget.kind === 'review'
                  ? '都读完了，可以再翻一篇'
                  : '从这里开始'}
            </div>
            <h3>{continueTarget.doc.title}</h3>
            <p className="doc-sum">{continueTarget.doc.summary}</p>
            <div className="learn-continue-meta">
              <span>
                约 {readingMinutes(continueTarget.doc)} 分钟 · {readingLabel(continueTarget.state)}
              </span>
            </div>
            <div className="progress learn-continue-progress">
              <span
                className="progress-fill"
                style={{ width: `${continueTarget.state?.percent ?? 0}%` }}
              />
            </div>
            <button className="btn" onClick={() => openDoc(continueTarget.doc.id)}>
              {continueTarget.kind === 'continue'
                ? '继续阅读 →'
                : continueTarget.kind === 'review'
                  ? '再读一遍 →'
                  : '开始阅读 →'}
            </button>
          </div>
        </section>
      )}

      <div className="learn-toolbar">
        <input
          className="input"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜一个概念：EUV、CoWoS、HBM、良率、电力…"
        />
        <div className="chips">
          <button
            className={category === 'all' ? 'chip learn-cat on' : 'chip learn-cat'}
            onClick={() => setCategory('all')}
          >
            全部
          </button>
          {categories.map((cat) => (
            <button
              key={cat}
              className={category === cat ? 'chip learn-cat on' : 'chip learn-cat'}
              onClick={() => setCategory(cat)}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      <div className="learn-list-head">
        <h2>{browsing ? '推荐阅读路径' : '筛选结果'}</h2>
        <span className="count">
          {filtered.length} / {path.length} 篇 · 从最基础的一篇开始，也可以跳读
        </span>
      </div>

      {filtered.length === 0 ? (
        <div className="note-box">
          <strong>没有匹配的文章</strong>
          <span>换个关键词试试，例如 HBM、封装、电力、影子边。清空搜索可回到推荐路径。</span>
        </div>
      ) : (
        <div className="learn-list">
          {filtered.map((d) => {
            const idx = path.findIndex((x) => x.id === d.id)
            const state = states[d.id]
            const minutes = readingMinutes(d)
            const done = !!state && state.percent >= 90
            return (
              <button key={d.id} className="learn-card" onClick={() => openDoc(d.id)}>
                <span className="learn-card-index">{String(idx + 1).padStart(2, '0')}</span>
                <span className="learn-card-main">
                  <span className="learn-card-top">
                    <span className="mini learn-cat-tag">{d.category}</span>
                    <span className="dim">约 {minutes} 分钟</span>
                    <span className={done ? 'learn-status done' : state ? 'learn-status reading' : 'learn-status'}>
                      {readingLabel(state)}
                    </span>
                    {(relatedByDoc.get(d.id)?.length ?? 0) > 0 && (
                      <span className="learn-status linked">
                        关联 {relatedByDoc.get(d.id)?.length} 个实时主题
                      </span>
                    )}
                  </span>
                  <span className="learn-card-title">{d.title}</span>
                  {d.summary && <span className="learn-card-summary">{d.summary}</span>}
                  {state && state.percent > 0 && !done && (
                    <span className="progress learn-card-progress">
                      <span className="progress-fill" style={{ width: `${state.percent}%` }} />
                    </span>
                  )}
                </span>
                <span className="learn-card-arrow">→</span>
              </button>
            )
          })}
        </div>
      )}

      <p className="learn-footnote">
        文章是人写的延伸深读，不参与核验口径；实时结论与原件在
        <strong>「关键技术 → 能力档案」</strong>，想追到原始披露可点任意「看原件」。
      </p>
    </div>
  )
}
