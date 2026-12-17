import type { Framework } from '../types'

/**
 * 判断口径：一条关系值多少、能不能进结论——这是知识体系的一部分（判读规则），
 * 不是信息网络的表结构，也不是工作台自身的能力。
 *
 * 旧版「口径与优先级」把三样东西混在一页：判断口径（本节）/ 核验优先级（工作台怎么排活，
 * 已移到「工作台」）/ 枚举字典（信息网络的取值域，已移到「体系 → 枚举字典」）。
 * 三者分开后才对得上「知识体系 / 信息网络 / 工作台自身」的分界。
 */
export default function CriteriaView({ fw }: { fw: Framework }) {
  const verifiability = Object.entries(fw.enum_labels.verifiability ?? {})
  const status = Object.entries(fw.enum_labels.status ?? {})

  return (
    <>
      <div className="note-box">
        <strong>判断口径是判读规则，不是数据</strong>
        <span>
          一条关系值多少（不可替代性）、凭什么信（证据等级与分桶）、能不能核（可核验性）、
          现在什么状态——这些规则决定了数据能不能进结论。表与列在「信息网络」，工具怎么排活在
          「工作台」。
        </span>
      </div>

      <h2>不可替代性（subst_level）</h2>
      <table className="table">
        <thead>
          <tr>
            <th>级别</th>
            <th>含义</th>
          </tr>
        </thead>
        <tbody>
          {Object.entries(fw.subst_meaning)
            .sort((a, b) => Number(b[0]) - Number(a[0]))
            .map(([k, v]) => (
              <tr key={k}>
                <td>
                  <span className={`lv lv${k}`}>{k} 级</span>
                </td>
                <td>{v}</td>
              </tr>
            ))}
        </tbody>
      </table>
      <p className="hint">
        断供推演按它分级（彻底失联 / 关键投入中断 / 一般冲击）；单点判据 = 不可替代性 ≥ 4 级且
        未登记替代来源。
      </p>

      <h2>证据等级与分桶</h2>
      <div className="chips">
        <span className="chip">
          core 证据<em>{fw.buckets.core_evidence.join(' / ')}</em>
        </span>
        <span className="chip">
          影子证据<em>{fw.buckets.shadow_evidence.join(' / ')}</em>
        </span>
        <span className="chip">
          不参与传导<em>{fw.buckets.non_flow_types.join(' / ')}</em>
        </span>
      </div>
      <p className="hint">
        core = 证据在 core 桶（{fw.buckets.core_evidence.join(' / ')}）且已核验；影子证据（
        {fw.buckets.shadow_evidence.join(' / ')}）只观察、不进任何推断。
        {fw.buckets.non_flow_types.join(' / ')}（适配 / 资本）不是物料或资金流动，混入会让
        「某国产 GPU 断供 → 模型公司失联」被算出来，而实际只是少一个可选平台。
      </p>
      <div className="chips">
        {Object.entries(fw.enum_labels.evidence ?? {}).map(([k, v]) => (
          <span key={k} className="chip">
            <code>{k}</code>
            {v}
          </span>
        ))}
      </div>

      <h2>可核验性（verifiability）</h2>
      <div className="chips">
        {verifiability.map(([k, v]) => (
          <span key={k} className="chip">
            <code>{k}</code>
            {v}
          </span>
        ))}
      </div>
      <p className="hint">
        它只决定「这条值不值得先去查」，不改变证据等级。权重在「工作台 → 核验优先级」。
      </p>

      <h2>状态（status）</h2>
      <div className="chips">
        {status.map(([k, v]) => (
          <span key={k} className="chip">
            <code>{k}</code>
            {v}
          </span>
        ))}
      </div>
      <p className="hint">
        状态变化只能经 <code>status_log</code> 追加（带 trigger 与 source_url），
        不得直接改 <code>edges.status</code>。
      </p>
    </>
  )
}
