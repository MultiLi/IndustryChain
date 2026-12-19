import { useMemo, useState } from 'react'
import { label } from '../types'
import type { BoardSlice, Dataset } from '../types'

function Metric({
  name, value, hint, tone,
}: {
  name: string
  value: string | number
  hint?: string
  tone?: 'warn' | 'danger' | 'ok'
}) {
  return (
    <div className={`board-metric${tone ? ` ${tone}` : ''}`}>
      <span className="board-metric-name">{name}</span>
      <b className="board-metric-value">{value}</b>
      {hint && <span className="board-metric-hint">{hint}</span>}
    </div>
  )
}

/**
 * 协作看板：把运行期成员指派与 (领域, 专家类型, 专长) 切片的目标/质量放在同一页。
 * 数据来自后端 `board.json`（ic.workboard + desk.goals 现算），前端不复制权限或缺口口径。
 * 面向人先给「成员—方向—还缺什么」的卡片，运行期配置表折叠备查。
 */
export default function BoardView({ data }: { data: Dataset }) {
  const board = data.board
  const fw = data.framework
  const [expert, setExpert] = useState('all')
  const [openSlice, setOpenSlice] = useState('')

  const expertName = (id: string) => board.expert_types.find((x) => x.id === id)?.name ?? id
  const specLabel = (spec: string) => (spec ? label(fw, 'layer', spec) || spec : '全领域')
  const sliceKey = (s: BoardSlice) => `${s.expert_type}:${s.specialty}`
  const visibleSlices = useMemo(
    () => board.slices.filter((s) => expert === 'all' || s.expert_type === expert),
    [board.slices, expert],
  )
  const activeAssignments = board.actors.assignments.filter((a) => a.active)
  const activeActorIds = useMemo(
    () => [...new Set(activeAssignments.map((a) => a.actor_id))],
    [activeAssignments],
  )
  const unattributedTotal = Object.values(board.unattributed ?? {}).reduce(
    (sum, n) => sum + Number(n || 0),
    0,
  )
  const debtSlices = board.slices.filter((s) => s.quality.review_debt > 0).length
  const gapSlices = board.slices.filter((s) => s.quality.evidence_missing > 0).length

  return (
    <div className="board-page">
      <section className="board-intro card">
        <div>
          <h2>每个方向进展到哪，下一步还缺什么</h2>
          <p>
            按「专家类型 × 方向」看目标、核验结论、独立复核与原文证据。写入权限由凭证、成员指派与专家职责共同决定，
            <strong>复核人不能是原结论作者</strong>；这里展示当前状态，不替代任何内容专家判断。
          </p>
        </div>
        <div className="board-intro-nums">
          <span><b>{activeActorIds.length}</b> 位在岗成员</span>
          <span><b>{board.actors.active_assignments}</b> 项在岗指派</span>
          <span><b>{board.slices.length}</b> 个方向切片</span>
          <span><b>{debtSlices}</b> 个方向有复核欠账</span>
          <span><b>{gapSlices}</b> 个方向有原文证据缺口</span>
        </div>
      </section>

      <section className="board-section">
        <div className="board-section-head">
          <div>
            <h2>按方向看进展</h2>
            <p className="hint">点一名成员可筛选其方向；点开某个方向查看具体目标与完成判据。数字为当前发布快照。</p>
          </div>
          <div className="toolbar board-expert-filter">
            <button className={expert === 'all' ? 'seg-btn on' : 'seg-btn'} onClick={() => setExpert('all')}>
              全部专家类型 <em>{board.slices.length}</em>
            </button>
            {board.expert_types.map((et) => (
              <button
                key={et.id}
                className={expert === et.id ? 'seg-btn on' : 'seg-btn'}
                onClick={() => setExpert(et.id)}
              >
                {et.name} <em>{board.slices.filter((s) => s.expert_type === et.id).length}</em>
              </button>
            ))}
          </div>
        </div>

        {visibleSlices.length === 0 ? (
          <p className="hint">当前筛选下没有方向；请检查领域专长与成员指派。</p>
        ) : (
          <div className="board-slice-grid">
            {visibleSlices.map((s) => {
              const k = sliceKey(s)
              const q = s.quality
              const open = openSlice === k
              return (
                <article key={k} className={open ? 'board-slice card open' : 'board-slice card'}>
                  <header className="board-slice-head">
                    <span className="board-expert-tag">{expertName(s.expert_type)}</span>
                    <h3>{s.specialty ? specLabel(s.specialty) : '全领域'}</h3>
                    <span className="dim board-slice-id">{s.domain}</span>
                  </header>
                  <div className="board-slice-actors">
                    <span className="dim">在岗成员</span>
                    {s.actors.length > 0
                      ? s.actors.map((a) => <code key={a} className="actor-pill">{a}</code>)
                      : <span className="mini warn">暂未指派</span>}
                  </div>
                  <div className="board-metrics">
                    <Metric name="待核" value={q.pending} tone={q.pending > 0 ? 'warn' : undefined} hint="还没有结论" />
                    <Metric name="已结论" value={q.concluded} hint="已经有判断" />
                    <Metric
                      name="承重覆盖"
                      value={`${q.covered} / ${q.weight_bearing}`}
                      tone={q.weight_bearing > 0 && q.covered >= q.weight_bearing ? 'ok' : undefined}
                      hint="承重判断已覆盖"
                    />
                    <Metric name="复核欠账" value={q.review_debt} tone={q.review_debt > 0 ? 'danger' : undefined} hint="独立复核未齐" />
                    <Metric
                      name="原文证据"
                      value={`${q.evidence_covered} / ${q.evidence_total}`}
                      hint={q.evidence_missing > 0 ? `仍缺 ${q.evidence_missing} 条` : '已绑定原文'}
                      tone={q.evidence_missing > 0 ? 'warn' : q.evidence_total > 0 ? 'ok' : undefined}
                    />
                    <Metric name="实际产出" value={`${q.verifications} 核验 · ${q.reviews_submitted} 复核`} hint="历史已提交记录" />
                  </div>
                  {s.goals.length > 0 ? (
                    <>
                      <button
                        className="btn ghost sm board-goals-toggle"
                        aria-expanded={open}
                        onClick={() => setOpenSlice(open ? '' : k)}
                      >
                        {open ? '收起目标与判据' : `看这个方向的 ${s.goals.length} 个目标`} {open ? '▴' : '▾'}
                      </button>
                      {open && (
                        <div className="board-goals">
                          {s.goals.map((g) => (
                            <div key={`${k}:${g.goal_id}`} className="board-goal">
                              <div className="board-goal-head">
                                <code>{g.goal_id}</code>
                                <strong>{g.goal}</strong>
                              </div>
                              <div className="board-goal-meta">
                                <span>
                                  实时缺口：
                                  <b>{g.gap === null ? '未登记' : `${g.gap} ${g.gap_unit}`}</b>
                                </span>
                                {g.done_when && <span>完成判据：{g.done_when}</span>}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </>
                  ) : (
                    <p className="hint board-no-goals">此方向尚未配置目标。</p>
                  )}
                </article>
              )
            })}
          </div>
        )}
      </section>

      <section className="board-section">
        <details className="human-disclosure">
          <summary>
            <span>
              <b>成员与指派</b>
              <small>
                {activeActorIds.length} 位在岗成员 · {board.actors.active_assignments} 项在岗指派
                {board.actors.assignments.length > activeAssignments.length
                  ? ` · ${board.actors.assignments.length - activeAssignments.length} 项已停用` : ''}
              </small>
            </span>
            <span className="human-disclosure-action">展开查看</span>
          </summary>
          <div className="human-disclosure-body">
            {board.actors.assignments.length === 0 ? (
              <p className="hint">
                尚未登记成员。管理员为成员指派专家类型与方向后，凭证才获得对应写入范围；内容判断仍由对应内容专家完成。
              </p>
            ) : (
              <table className="table board-actor-table">
                <thead>
                  <tr>
                    <th>成员</th>
                    <th>角色</th>
                    <th>领域</th>
                    <th>专长</th>
                    <th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {board.actors.assignments.map((a) => (
                    <tr key={`${a.actor_id}:${a.expert_type}:${a.domain}`}>
                      <td><code>{a.actor_id}</code></td>
                      <td>{expertName(a.expert_type)} <span className="dim">· 画像 v{a.profile_version}</span></td>
                      <td>{a.domain}</td>
                      <td>
                        {a.specialties.length
                          ? a.specialties.map((s) => <span key={s} className="mini">{specLabel(s)}</span>)
                          : <span className="dim">—</span>}
                      </td>
                      <td>{a.active ? <span className="tag-ok">在岗</span> : <span className="dim">已停用</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <p className="hint">
              成员指派保存在当前数据环境，由管理员维护；每次成功写回都会在「协作动态 → 写入动作」留痕。
              控制文件：<code>{board.actors.control_file || 'work/actors.json'}</code>
            </p>
          </div>
        </details>
      </section>

      <div className="board-legend card">
        <h3>三个缺口分别是什么意思</h3>
        <div className="board-legend-grid">
          <div><b>待核</b><span>队列里已有对象、还没有结论。核验后再看是否绑定原文。</span></div>
          <div><b>复核欠账</b><span>承重判断还没覆盖要求的独立复核范围（至少两个不同范围，含结构自洽）。</span></div>
          <div><b>原文证据缺口</b><span>当前记录还没有绑定不可变的 raw 原件与逐字摘录。三者互不替代，任一为 0 都不代表全部已核对。</span></div>
        </div>
        {unattributedTotal > 0 && (
          <p className="hint">
            另有 {unattributedTotal} 条历史记录缺少成员或方向归属，未强行分到任何方向（多为早期无 actor 留痕或环节未映射）。
          </p>
        )}
      </div>
    </div>
  )
}
