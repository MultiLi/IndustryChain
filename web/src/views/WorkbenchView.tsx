import { label } from '../types'
import type { Dataset, Framework } from '../types'

/**
 * 工作台自身：这个系统自己会什么（系统能力）、按什么规则排核验优先级。
 *
 * 与「体系」的分界：体系是工作台**承载**的知识体系与信息网络（产业链怎么理解、数据怎么存），
 * 这里讲的是工作台**自己**——capabilities.toml 声明的能力清单与队列排序规则。
 * 系统能力与产业链能力依赖图同名但不同层：后者在「依赖网络 → 能力依赖」。
 */

function PriorityView({ fw }: { fw: Framework }) {
  return (
    <>
      <div className="note-box">
        <strong>这是工作台的排活规则，不改判断口径</strong>
        <span>
          只决定「先核哪条」，不改变一条关系值多少、算不算 core——那在「体系 → 判断口径」。
          公式里的系数与 <code>ic/capabilities/verify_queue.py</code> 由 <code>graph.validate</code>{' '}
          交叉核对，不一致直接硬失败。
        </span>
      </div>

      <h2>核验优先级</h2>
      <div className="formula">{fw.priority.formula}</div>
      <table className="table">
        <thead>
          <tr>
            <th>项</th>
            <th>为什么这么定</th>
          </tr>
        </thead>
        <tbody>
          {fw.priority.terms.map((t) => (
            <tr key={t.term}>
              <td>
                <code>{t.term}</code>
              </td>
              <td>{t.why}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>可核验性权重</h3>
      <div className="chips">
        {Object.entries(fw.priority.verifiability_weight).map(([k, v]) => (
          <span key={k} className="chip">
            {k === '' ? '未登记' : label(fw, 'verifiability', k)}
            <em>+{v}</em>
          </span>
        ))}
        <span className="chip">
          下游可达封顶<em>{fw.priority.reach_cap}</em>
        </span>
      </div>
    </>
  )
}

function CapabilitiesView({ data }: { data: Dataset }) {
  const fw = data.framework
  const active = fw.capabilities.filter((c) => c.status === 'active')
  const planned = fw.capabilities.filter((c) => c.status !== 'active')
  const byId = new Map(fw.capabilities.map((c) => [c.id, c]))

  const Row = ({ c }: { c: Framework['capabilities'][number] }) => (
    <tr>
      <td>
        <code>{c.id}</code>
      </td>
      <td className="dim nowrap">{c.kind}</td>
      <td>{c.title}</td>
      <td>
        {c.depends_on.length === 0 ? (
          <span className="dim">—</span>
        ) : (
          c.depends_on.map((d) => (
            <span key={d} className={byId.has(d) ? 'mini' : 'mini bad'}>
              {d}
            </span>
          ))
        )}
      </td>
      <td>
        {c.inputs.map((i) => (
          <span key={i} className="mini">
            {i}
          </span>
        ))}
      </td>
      <td>
        {c.outputs.map((o) => (
          <span key={o} className="mini">
            {o}
          </span>
        ))}
      </td>
      <td className="dim nowrap">{c.schedule || '手动'}</td>
    </tr>
  )

  return (
    <>
      <div className="note-box">
        <strong>这是工作台自身的能力清单，不是产业链的能力依赖图</strong>
        <span>
          <code>capabilities.toml</code> 声明式登记，不允许在代码里藏隐式能力。active{' '}
          {active.length} 个参与 run-all，planned {planned.length} 个等数据源接入。
          产业链的能力节点在「依赖网络 → 能力依赖」——两者同名但不同层，别混读。
        </span>
      </div>

      <h3>已生效（{active.length}）</h3>
      <table className="table">
        <thead>
          <tr>
            <th>id</th>
            <th>类型</th>
            <th>作用</th>
            <th>依赖</th>
            <th>输入</th>
            <th>产出</th>
            <th>调度</th>
          </tr>
        </thead>
        <tbody>
          {active.map((c) => (
            <Row key={c.id} c={c} />
          ))}
        </tbody>
      </table>

      <h3>规划中（{planned.length}）</h3>
      <table className="table">
        <thead>
          <tr>
            <th>id</th>
            <th>类型</th>
            <th>作用</th>
            <th>依赖</th>
            <th>输入</th>
            <th>产出</th>
            <th>调度</th>
          </tr>
        </thead>
        <tbody>
          {planned.map((c) => (
            <Row key={c.id} c={c} />
          ))}
        </tbody>
      </table>
    </>
  )
}

export type WorkbenchSection = 'capabilities' | 'priority'

export default function WorkbenchView({
  data,
  section,
}: {
  data: Dataset
  section: WorkbenchSection
}) {
  const fw = data.framework
  return (
    <div>
      {section === 'capabilities' && <CapabilitiesView data={data} />}
      {section === 'priority' && <PriorityView fw={fw} />}
    </div>
  )
}
