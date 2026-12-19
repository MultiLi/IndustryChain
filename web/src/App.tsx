import { useEffect, useMemo, useState } from 'react'
import { detectLocal, loadDataset } from './data'
import { buildAdj, buildReverse } from './graph'
import { nonFlowTypes } from './types'
import type { Area, Dataset } from './types'
import Overview from './views/Overview'
import VerifyQueue from './views/VerifyQueue'
import SinglePoint from './views/SinglePoint'
import GraphView from './views/GraphView'
import CapabilityGraphView from './views/CapabilityGraphView'
import FrameworkView from './views/FrameworkView'
import type { SystemSection } from './views/FrameworkView'
import WorkbenchView from './views/WorkbenchView'
import type { WorkbenchSection } from './views/WorkbenchView'
import CandidatesView from './views/CandidatesView'
import PendingView from './views/PendingView'
import DocsView from './views/DocsView'
import ReviewView from './views/ReviewView'
import EvidenceView from './views/EvidenceView'
import KnowledgeView from './views/KnowledgeView'
import TechView from './views/TechView'
import ObservationsView from './views/ObservationsView'
import BoardView from './views/BoardView'
import StatusBoard from './views/StatusBoard'

/**
 * 一级导航按「用户要回答的问题」分区，不再按实现模块平铺：
 *   总览（读者入口）→ 关键技术（能力依赖里的技术与科技信息）→ 依赖网络（结构）
 *   → 核验（干活）→ 体系（承载什么）→ 工作台（自身会什么）。
 *
 * 「体系」与「工作台」是两件事，必须分开口：
 *   体系   = 工作台**承载**的知识体系（分层、判断口径、文档）+ 信息网络（表结构、枚举字典）
 *   工作台 = 工作台**自己**的能力清单与核验优先级规则
 */
const AREAS: { id: Area; label: string; title: string; desc: string }[] = [
  {
    id: 'overview',
    label: '总览',
    title: '总览',
    desc: '先看关键技术与瓶颈，再看到这张图现在可信到什么程度、缺什么、下一步去哪',
  },
  {
    id: 'flow',
    label: '状态大盘',
    title: '信息流转状态大盘',
    desc: '从原始凭证、证据链、核验结论到复核与发布：一眼看整条信息链流到哪、哪里堵、谁在动',
  },
  {
    id: 'tech',
    label: '关键技术',
    title: '关键技术 · 科技知识库',
    desc: '把能力依赖对应的关键技术、科技信息拎出来：规格、瓶颈、替代路线、周期与观测，再用能力档案和深度文章把链条读懂',
  },
  {
    id: 'network',
    label: '依赖网络',
    title: '依赖网络',
    desc: '链条长什么样：能力依赖图（默认）、公司关系图（探索 / 断供推演 / 路径查询）、单点清单',
  },
  {
    id: 'verify',
    label: '核验',
    title: '核验工作台',
    desc: '按优先级排队干活：核关系、补判断列、判候选能力',
  },
  {
    id: 'board',
    label: '协作看板',
    title: '协作看板',
    desc: '按领域 × 专家类型 × 专长看 actor 指派、目标缺口与质量指标；复核人与作者分离',
  },
  {
    id: 'system',
    label: '体系',
    title: '知识体系与信息网络',
    desc: '工作台承载什么：知识体系（怎么理解与判断）与信息网络（数据如何组织与存储）——不是工作台自身的能力',
  },
  {
    id: 'workbench',
    label: '工作台',
    title: '工作台自身',
    desc: '这个系统自己会什么（系统能力）与按什么规则排核验优先级——不是产业链的知识体系',
  },
]

interface SubDef {
  id: string
  label: string
  badge?: (d: Dataset) => number
}

/** 二级导航按组渲染：体系区分「知识体系 / 信息网络」，其余区只有一组。 */
interface SubGroup {
  label?: string
  items: SubDef[]
}

const SUBS: Record<Exclude<Area, 'overview' | 'flow'>, SubGroup[]> = {
  tech: [
    {
      items: [
        { id: 'key', label: '关键技术', badge: (d) => d.capabilityEdges.length },
        { id: 'observations', label: '状态观测', badge: (d) => d.stateVars.length },
        { id: 'knowledge', label: '能力档案', badge: (d) => d.capabilities.length },
        { id: 'articles', label: '深度文章', badge: (d) => d.docs.length },
      ],
    },
  ],
  network: [
    {
      items: [
        { id: 'capability', label: '能力依赖' },
        { id: 'company', label: '公司关系' },
        { id: 'single', label: '单点清单', badge: (d) => d.meta.counts.single_point_candidates },
      ],
    },
  ],
  verify: [
    {
      items: [
        { id: 'queue', label: '核验队列', badge: (d) => d.meta.counts.pending_verify },
        { id: 'evidence', label: '原始凭证', badge: (d) => d.evidence.raws.length },
        { id: 'pending', label: '待补判断列' },
        { id: 'candidates', label: '候选能力', badge: (d) => d.candidates.length },
        { id: 'review', label: '复核覆盖', badge: (d) => d.judgment.summary.debt },
      ],
    },
  ],
  board: [
    {
      items: [
        { id: 'slices', label: '切片目标与质量', badge: (d) => d.board.slices.length },
      ],
    },
  ],
  system: [
    {
      label: '知识体系',
      items: [
        { id: 'tiers', label: '四层体系' },
        { id: 'criteria', label: '判断口径' },
      ],
    },
    {
      label: '信息网络',
      items: [
        { id: 'schema', label: '表结构' },
        { id: 'enums', label: '枚举字典' },
      ],
    },
  ],
  workbench: [
    {
      items: [
        { id: 'capabilities', label: '系统能力' },
        { id: 'priority', label: '核验优先级' },
      ],
    },
  ],
}

export default function App() {
  const [data, setData] = useState<Dataset | null>(null)
  const [error, setError] = useState<string>('')
  const [local, setLocal] = useState(false)
  const [area, setArea] = useState<Area>('overview')
  const [rawSelected, setRawSelected] = useState('')
  const [learnCapability, setLearnCapability] = useState('')
  const [learnDoc, setLearnDoc] = useState<string | null>(null)
  const [sub, setSub] = useState<Record<string, string>>({
    tech: 'key',
    network: 'capability',
    verify: 'queue',
    board: 'slices',
    system: 'tiers',
    workbench: 'capabilities',
  })

  const reload = async () => {
    try {
      setData(await loadDataset())
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  useEffect(() => {
    void reload()
    void detectLocal().then(setLocal)
  }, [])

  const graph = useMemo(() => {
    if (!data) return null
    // 拓扑推断只用流动边；领域包声明的非流边保留在数据里供展示，但不进邻接表
    const flow = data.edges.filter((e) => !nonFlowTypes(data.framework).includes(e.type))
    const adj = buildAdj(flow)
    return { adj, rev: buildReverse(adj) }
  }, [data])

  if (error) return <div className="fatal">加载失败：{error}</div>
  if (!data || !graph) return <div className="loading">加载中…</div>

  const { counts } = data.meta
  // 原文证据链缺口按全知识层显示（含能力持有），与「队列待核」「复核欠账」分开；
  // 队列/复核为 0 不代表全部判断已核对原文。
  const ev = data.judgment.evidence
  const evTier = ev.by_tier
  const evMiss = ev.total.missing_by_decision
  const unverified = counts.evidence_missing > 0
  const curArea = AREAS.find((a) => a.id === area)!
  const curSub = area === 'overview' || area === 'flow' ? '' : sub[area]

  const go = (a: Area, s?: string) => {
    setArea(a)
    if (s) setSub((prev) => ({ ...prev, [a]: s }))
  }

  const openRaw = (rawId: string) => {
    setRawSelected(rawId)
    go('verify', 'evidence')
  }

  const openCapability = (capabilityId: string) => {
    setLearnCapability(capabilityId)
    go('tech', 'knowledge')
  }

  const openDoc = (docId: string) => {
    setLearnDoc(docId)
    go('tech', 'articles')
  }

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <h1>IndustryChain</h1>
          <span className="sub">{data.framework.domain?.name ?? '分层结构知识引擎'}</span>
        </div>
        <div className="meta">
          <span className={local ? 'mode local' : 'mode readonly'}>
            {local ? '本地模式 · 可写回' : '只读模式 · 已发布版本'}
          </span>
          <span className="built">构建 {data.meta.built_at.replace('T', ' ').slice(0, 16)}</span>
          <span className="fp" title="派生库指纹">数据指纹 {data.meta.db_fingerprint}</span>
        </div>
      </header>

      {unverified && (
        <div className="banner">
          <strong>原文证据链缺口 {counts.evidence_missing} 条</strong>
          <span>
            能力依赖 {evTier.capability.missing} / {evTier.capability.total} 条、能力持有{' '}
            {evTier.holder.missing} / {evTier.holder.total} 条、公司关系{' '}
            {evTier.company.missing} / {evTier.company.total} 条尚未绑定 raw 原文证据链
            （hold {evMiss.hold ?? 0} / reject {evMiss.reject ?? 0} / promote 无链{' '}
            {evMiss.promote ?? 0} / 未结论 {evMiss.undecided ?? 0}）。
            队列待核与复核欠账是另外两个口径，不等于原文已全部核对；未绑定证据链的关系不参与定量结论。
          </span>
        </div>
      )}

      <nav className="tabs">
        {AREAS.map((a) => (
          <button
            key={a.id}
            className={area === a.id ? 'tab active' : 'tab'}
            onClick={() => go(a.id)}
          >
            {a.label}
            {a.id === 'verify' && counts.pending_verify > 0 && <em>{counts.pending_verify}</em>}
            {a.id === 'tech' && data.capabilityEdges.length > 0 && <em>{data.capabilityEdges.length}</em>}
          </button>
        ))}
      </nav>

      <main className="content">
        <div className="page-head">
          <h1>{curArea.title}</h1>
          <p>{curArea.desc}</p>
        </div>

        {area !== 'overview' && area !== 'flow' && (
          <div className="subtabs">
            {SUBS[area].map((g, gi) => (
              <div key={gi} className="subgroup">
                {g.label && <span className="subgroup-label">{g.label}</span>}
                <div className="seg">
                  {g.items.map((s) => (
                    <button
                      key={s.id}
                      className={curSub === s.id ? 'seg-btn on' : 'seg-btn'}
                      onClick={() => setSub((prev) => ({ ...prev, [area]: s.id }))}
                    >
                      {s.label}
                      {s.badge && <em>{s.badge(data)}</em>}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}

        {area === 'overview' && (
          <Overview data={data} onNavigate={go} onOpenCapability={openCapability} />
        )}
        {area === 'flow' && <StatusBoard data={data} onNavigate={go} />}
        {area === 'tech' && curSub === 'key' && (
          <TechView
            data={data}
            onOpenCapability={openCapability}
            onOpenObservations={() => go('tech', 'observations')}
          />
        )}
        {area === 'tech' && curSub === 'observations' && (
          <ObservationsView data={data} onOpenCapability={openCapability} />
        )}
        {area === 'tech' && curSub === 'knowledge' && (
          <KnowledgeView
            data={data}
            selected={learnCapability}
            onSelect={setLearnCapability}
            onOpenDoc={openDoc}
            onOpenRaw={openRaw}
          />
        )}
        {area === 'tech' && curSub === 'articles' && (
          <DocsView
            data={data}
            selectedDoc={learnDoc}
            onSelectDoc={setLearnDoc}
            onOpenCapability={openCapability}
          />
        )}

        {area === 'network' && curSub === 'company' && (
          <GraphView data={data} adj={graph.adj} rev={graph.rev} />
        )}
        {area === 'network' && curSub === 'capability' && <CapabilityGraphView data={data} />}
        {area === 'network' && curSub === 'single' && <SinglePoint data={data} />}

        {area === 'verify' && curSub === 'queue' && (
          <VerifyQueue
            data={data}
            local={local}
            onSaved={reload}
            onOpenPriority={() => go('workbench', 'priority')}
            onOpenRaw={openRaw}
          />
        )}
        {area === 'verify' && curSub === 'evidence' && (
          <EvidenceView data={data} local={local} selected={rawSelected} onSelect={setRawSelected} />
        )}
        {area === 'verify' && curSub === 'pending' && <PendingView fw={data.framework} />}
        {area === 'verify' && curSub === 'candidates' && <CandidatesView data={data} />}
        {area === 'verify' && curSub === 'review' && (
          <ReviewView data={data} local={local} onSaved={reload} />
        )}

        {area === 'board' && <BoardView data={data} />}

        {area === 'system' && <FrameworkView data={data} section={curSub as SystemSection} />}

        {area === 'workbench' && (
          <WorkbenchView data={data} section={curSub as WorkbenchSection} />
        )}
      </main>
    </div>
  )
}
