import { useMemo, useState } from 'react'
import { label } from '../types'
import type { BoardSlice, Dataset } from '../types'

/**
 * 协作看板：把运行期 actor 指派与 (domain, expert_type, specialty) 切片的目标/质量
 * 放在同一页。数据来自后端 `board.json`（ic.workboard + desk.goals 现算），
 * 前端不自己复制权限或缺口口径。
 */
export default function BoardView({ data }: { data: Dataset }) {
  const board = data.board
  const fw = data.framework
  const [expert, setExpert] = useState('all')
  const [openSlice, setOpenSlice] = useState('')

  const expertName = (id: string) => board.expert_types.find((x) => x.id === id)?.name ?? id
  const specLabel = (spec: string) =>
    spec ? label(fw, 'layer', spec) || spec : '全领域'
  const sliceKey = (s: BoardSlice) => `${s.expert_type}:${s.specialty}`
  const visibleSlices = useMemo(
    () =>
      board.slices.filter((s) =>
        expert === 'all' || s.expert_type === expert,
      ),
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

  return (
    <>
      <div className="note-box">
        <strong>有效写权限 = MCP 凭证席位 ∩ 运行期 actor 指派 ∩ 专家 profile × 领域职责矩阵</strong>
        <span>
          指派保存在当前数据根的 <code>{board.actors.control_file || 'work/actors.json'}</code>
          （随环境隔离、不入 git）。actor 以 <code>(actor_id, expert_type, domain, specialties[], active)</code>{' '}
          管理；每次成功写回把 actor 与 profile 版本追加进 <code>actor_actions</code>。
          复核人不得是原结论作者。
        </span>
      </div>

      <div className="stat-row">
        <div className="stat">
          <span className="stat-num">{board.actors.active_assignments}</span>
          <span className="stat-label">active actor 指派</span>
        </div>
        <div className="stat">
          <span className="stat-num">{activeActorIds.length}</span>
          <span className="stat-label">在岗 actor 数</span>
        </div>
        <div className="stat">
          <span className="stat-num">{board.slices.length}</span>
          <span className="stat-label">领域 × 专家类型 × 专长切片</span>
        </div>
        <div className="stat">
          <span className="stat-num">{unattributedTotal}</span>
          <span className="stat-label">未归位指标（历史/未映射）</span>
        </div>
        <div className="stat">
          <span className="stat-num">{board.evidence?.total?.missing ?? 0}</span>
          <span className="stat-label">原文证据链缺口（当前全知识层）</span>
        </div>
      </div>

      <h2>actor 指派（{board.actors.assignments.length} 条）</h2>
      {board.actors.assignments.length === 0 ? (
        <p className="hint">
          尚未登记 actor。管理员可在数据根执行 <code>python3 -m ic.desk actors set &lt;id&gt; --expert technical --specialty &lt;专长&gt;</code>，
          或首次迁移用 <code>actors bootstrap --from-ledger</code>；之后 MCP 凭证的 principal 才会获得对应指派。
        </p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Actor</th>
              <th>专家类型</th>
              <th>领域</th>
              <th>专长</th>
              <th>Profile 版本</th>
              <th>状态</th>
            </tr>
          </thead>
          <tbody>
            {board.actors.assignments.map((a) => (
              <tr key={`${a.actor_id}:${a.expert_type}:${a.domain}`}>
                <td><code>{a.actor_id}</code></td>
                <td>{expertName(a.expert_type)} <span className="dim">({a.expert_type})</span></td>
                <td>{a.domain}</td>
                <td>
                  {a.specialties.length
                    ? a.specialties.map((s) => <span key={s} className="mini">{specLabel(s)}</span>)
                    : <span className="dim">—</span>}
                </td>
                <td className="dim">v{a.profile_version}</td>
                <td>{a.active ? <span className="tag-ok">active</span> : <span className="dim">inactive</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>切片目标与质量</h2>
      <div className="toolbar">
        <button className={expert === 'all' ? 'seg-btn on' : 'seg-btn'} onClick={() => setExpert('all')}>
          全部专家类型
        </button>
        {board.expert_types.map((et) => (
          <button
            key={et.id}
            className={expert === et.id ? 'seg-btn on' : 'seg-btn'}
            onClick={() => setExpert(et.id)}
          >
            {et.name}
          </button>
        ))}
      </div>
      {visibleSlices.length === 0 ? (
        <p className="hint">当前筛选下没有切片；请检查领域包 specialties 与 actor 指派。</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>专家类型</th>
              <th>专长</th>
              <th>在岗 actor</th>
              <th>目标数</th>
              <th>待核</th>
              <th>已结论</th>
              <th>承重覆盖</th>
              <th>复核欠账</th>
              <th>复核</th>
              <th>核验动作</th>
              <th>原文证据覆盖</th>
              <th>原文缺口</th>
              <th>历史证据链动作</th>
            </tr>
          </thead>
          <tbody>
            {visibleSlices.map((s) => {
              const k = sliceKey(s)
              const q = s.quality
              return [
                <tr
                  key={k}
                  className={openSlice === k ? 'row open' : 'row'}
                  onClick={() => setOpenSlice(openSlice === k ? '' : k)}
                >
                  <td>{expertName(s.expert_type)}</td>
                  <td>
                    {s.specialty ? specLabel(s.specialty) : <span className="dim">全领域</span>}
                  </td>
                  <td>{s.actors.length ? s.actors.map((a) => <code key={a} className="mini">{a}</code>) : <span className="dim">未指派</span>}</td>
                  <td>{s.goal_count}</td>
                  <td>{q.pending}</td>
                  <td>{q.concluded}</td>
                  <td>{q.covered} / {q.weight_bearing}</td>
                  <td>{q.review_debt}</td>
                  <td>{q.reviews_submitted}</td>
                  <td>{q.verifications}</td>
                  <td>{q.evidence_covered} / {q.evidence_total}</td>
                  <td>{q.evidence_missing}</td>
                  <td>{q.evidence_links}</td>
                </tr>,
                openSlice === k && (
                  <tr key={`${k}:detail`} className="detail-row">
                    <td colSpan={13}>
                      <div className="detail">
                        <div className="detail-head">
                          <code>{s.domain}</code> · {s.expert_type} · {s.specialty || '全域'}
                          <span>
                            原文证据覆盖 {q.evidence_covered}/{q.evidence_total} · 缺{' '}
                            {q.evidence_missing} · 历史证据链动作 {q.evidence_links} · actor 动作{' '}
                            {q.actions}
                          </span>
                        </div>
                        {s.goals.length === 0 ? (
                          <p className="hint">此切片没有席位目标。</p>
                        ) : (
                          <table className="table">
                            <thead>
                              <tr>
                                <th>目标</th>
                                <th>实时缺口</th>
                                <th>完成判据</th>
                              </tr>
                            </thead>
                            <tbody>
                              {s.goals.map((g) => (
                                <tr key={`${k}:${g.goal_id}`}>
                                  <td><code>{g.goal_id}</code> {g.goal}</td>
                                  <td>{g.gap === null ? '—' : `${g.gap} ${g.gap_unit}`}</td>
                                  <td className="dim">{g.done_when}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        )}
                      </div>
                    </td>
                  </tr>
                ),
              ]
            })}
          </tbody>
        </table>
      )}
      <p className="hint">
        「待核」= 队列 decision 为空；「复核欠账」= 承重目标 scope 覆盖；「原文证据覆盖」=
        当前记录是否绑定 raw 证据链（evidence_links）。三者口径不同：待核=0 或复核欠账=0
        都不等于全部判断已核对原文；「历史证据链动作」只是历史写回条数，不是当前覆盖率。
      </p>
      {unattributedTotal > 0 && (
        <p className="hint">
          未归位指标：{Object.entries(board.unattributed).filter(([, n]) => n > 0).map(([k, n]) => `${k}=${n}`).join('，')}。
          多为历史无 actor 记录或领域 layer 未映射；不会丢账，也不伪造专长。
        </p>
      )}
    </>
  )
}
