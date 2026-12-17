import { useMemo, useState } from 'react'
import CriteriaView from './CriteriaView'
import EnumsView from './EnumsView'
import type { Dataset, Framework, TableInfo, Tier } from '../types'

/**
 * 体系 = 工作台承载的内容，分两条线（由 App 的二级导航分组切换）：
 *   知识体系：四层体系（本节）/ 判断口径 / 文档 —— 怎么理解产业、怎么判断
 *   信息网络：表结构（本节）/ 枚举字典 —— 数据怎么组织与存储
 * 工作台自身的能力与核验优先级不在这里，在「工作台」区。
 *
 * 全部来自 framework.json（真源 domains/<domain>/framework.json + ic/tables.py），本文件不复制
 * 任何口径——复制一份就会漂移，漂移后页面会一本正经地展示不存在的规则。
 * 页面上的「还缺什么」一律由数据实算，不写死数字。
 */

/** 知识层徽标：只有真源里存在的层才上色，其余（如管道里的「holder/company」「输出」）用中性样式。 */
function TierChip({ id, known }: { id: string; known: boolean }) {
  return <span className={known ? `layer layer-${id}` : 'layer layer-plain'}>{id}</span>
}

function TierCard({ tier }: { tier: Tier }) {
  const empty = tier.rows === 0
  const pv = tier.checkable > 0 ? Math.round((tier.verified / tier.checkable) * 100) : 0

  return (
    <section className={empty ? 'card tier empty' : 'card tier'}>
      <div className="tier-head">
        <TierChip id={tier.id} known />
        <h2>{tier.name}</h2>
        {tier.queue_weight > 0 && (
          <span className="tier-weight" title="核验队列层权重">
            队列 +{tier.queue_weight}
          </span>
        )}
      </div>

      <dl className="kv">
        <dt>节点是</dt>
        <dd>{tier.node_semantics}</dd>
        <dt>边是</dt>
        <dd>{tier.edge_semantics}</dd>
        <dt>变化尺度</dt>
        <dd>{tier.stability}</dd>
        <dt>核验成本</dt>
        <dd>{tier.verify_cost}</dd>
        <dt>策略</dt>
        <dd>{tier.strategy}</dd>
      </dl>

      <div className="tier-foot">
        <div className="progress">
          <span className="progress-fill" style={{ width: `${pv}%` }} />
        </div>
        <span className={empty ? 'count warn' : 'count'}>
          {empty ? '尚无数据' : `${tier.rows} 行`} · {tier.tables.length} 张表
        </span>
      </div>

      <div className="chips">
        {tier.checkable > 0 && (
          <span className={tier.verified === 0 ? 'chip warn' : 'chip'}>
            已核验<em>
              {tier.verified} / {tier.checkable}
            </em>
          </span>
        )}
        {tier.tables.map((t) => (
          <span key={t.name} className={t.rows === 0 ? 'chip ghost' : 'chip'}>
            <code>{t.name}</code>
            <em>{t.rows}</em>
          </span>
        ))}
      </div>
    </section>
  )
}

function TiersView({ fw }: { fw: Framework }) {
  const emptyTiers = fw.tiers.filter((t) => t.rows === 0)
  const builtTiers = fw.tiers.filter((t) => t.rows > 0)
  const known = new Set(fw.tiers.map((t) => t.id))

  return (
    <>
      <div className="note-box">
        <strong>{fw.principle}</strong>
      </div>

      {emptyTiers.length > 0 && (
        <div className="note-box warn">
          <strong>以下层尚无数据</strong>
          <span>
            已建：{builtTiers.map((t) => `${t.id} ${t.rows} 行`).join(' / ')}。
            空着的层各自意味着什么——
            {emptyTiers.map((t) => `${t.id} ${t.name}：${t.strategy}`).join('。')}。
          </span>
        </div>
      )}

      <div className="grid-2">
        {fw.tiers.map((t) => (
          <TierCard key={t.id} tier={t} />
        ))}
      </div>

      <h2>推导管道</h2>
      <div className="pipeline">
        {fw.pipeline.map((p) => (
          <div key={p.step} className="pipe-step">
            <span className="pipe-idx">{p.step}</span>
            <TierChip id={p.from} known={known.has(p.from)} />
            <span className="arrow">→</span>
            <TierChip id={p.to} known={known.has(p.to)} />
            <span className="pipe-what">{p.what}</span>
          </div>
        ))}
      </div>
      <p className="hint">
        增量信息必须落到某个状态观测上，写清它改变的是哪条边的哪个参数——落不上来的就不收。
      </p>

      <h2>纪律</h2>
      <ul className="rules">
        {fw.rules.map((r) => (
          <li key={r}>{r}</li>
        ))}
      </ul>
    </>
  )
}

function SchemaView({ fw }: { fw: Framework }) {
  const all = useMemo(() => fw.tiers.flatMap((t) => t.tables), [fw.tiers])
  const [pick, setPick] = useState(all[0]?.name ?? '')
  const table: TableInfo | undefined = all.find((t) => t.name === pick) ?? all[0]

  if (!table) return <p className="hint">无表结构数据</p>

  return (
    <>
      <div className="note-box">
        <strong>信息网络的载体：{fw.tiers.length} 个分层下的 {all.length} 张策展表</strong>
        <span>
          每张表归属某个知识层或支撑分组（{fw.tiers.map((t) => t.name).join(' / ')}），
          列约束、枚举与引用由领域包 <code>domains/&lt;domain&gt;/</code> 与 <code>ic/tables.py</code>{' '}
          机械校验。这里看结构与填充率；取值的中文标签见「枚举字典」。
        </span>
      </div>

      <div className="toolbar">
        <select className="select" value={table.name} onChange={(e) => setPick(e.target.value)}>
          {fw.tiers.map((t) => (
            <optgroup key={t.id} label={`${t.id} · ${t.name}`}>
              {t.tables.map((tb) => (
                <option key={tb.name} value={tb.name}>
                  {tb.name}（{tb.rows} 行）
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <span className="count">
          <code>{table.path}</code> · 主键 <code>{table.key || '无'}</code> · {table.cols.length} 列
        </span>
      </div>

      <table className="table">
        <thead>
          <tr>
            <th>列</th>
            <th>类型</th>
            <th>必填</th>
            <th>已填</th>
            <th>枚举约束</th>
            <th>引用</th>
          </tr>
        </thead>
        <tbody>
          {table.cols.map((c) => (
            <tr key={c.name}>
              <td>
                <code>{c.name}</code>
                {c.name === table.key && <span className="pk">PK</span>}
              </td>
              <td className="dim">{c.kind}</td>
              <td>{c.required ? <span className="req">必填</span> : <span className="dim">—</span>}</td>
              <td className={c.filled === 0 && table.rows > 0 ? 'count warn' : 'num'}>
                {c.filled} / {table.rows}
              </td>
              <td>{c.enum ? <code>{c.enum}</code> : <span className="dim">—</span>}</td>
              <td>
                {c.ref ? (
                  <>
                    <code>{c.ref}</code>
                    {c.multi && <span className="dim">（多值）</span>}
                  </>
                ) : (
                  <span className="dim">—</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  )
}

export type SystemSection = 'tiers' | 'criteria' | 'schema' | 'enums'

export default function FrameworkView({
  data,
  section,
}: {
  data: Dataset
  section: SystemSection
}) {
  const fw = data.framework
  return (
    <div>
      {section === 'tiers' && <TiersView fw={fw} />}
      {section === 'criteria' && <CriteriaView fw={fw} />}
      {section === 'schema' && <SchemaView fw={fw} />}
      {section === 'enums' && <EnumsView fw={fw} />}
    </div>
  )
}
