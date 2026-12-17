import { useMemo } from 'react'
import type { Framework, TableInfo } from '../types'

/** 知识层徽标：只有真源里存在的层才上色。 */
function TierChip({ id, name }: { id: string; name?: string }) {
  return <span className={`layer layer-${id}`}>{name ?? id}</span>
}

/**
 * 待核对：判断列清单来自 schema/framework.json 的 field_notes（哪些列空了要说明），
 * 填充率来自实算。列补满即从清单消失——这是进度条，不是一封写死的待办。
 *
 * 它是「核验」区的工作清单之一：与核验队列（按条核验）互补，这里按**列**看缺口。
 */
export default function PendingView({ fw }: { fw: Framework }) {
  // 旧版导出没有 field_notes；少一个键不该让整页崩掉，退化成「没有待核对项」即可。
  const notes = fw.field_notes ?? {}
  const order = useMemo(() => fw.tiers.map((t) => t.id), [fw.tiers])
  const byTable = useMemo(() => {
    const m = new Map<string, TableInfo>()
    for (const t of fw.tiers) for (const tb of t.tables) m.set(tb.name, tb)
    return m
  }, [fw.tiers])
  const tierName = useMemo(() => new Map(fw.tiers.map((t) => [t.id, t.name])), [fw.tiers])

  const cols = useMemo(() => {
    const out: { key: string; tier: string; table: TableInfo; col: string; filled: number; note: string }[] = []
    for (const [key, note] of Object.entries(notes)) {
      if (!key.includes('.')) continue
      const [tn, cn] = key.split('.')
      const tb = byTable.get(tn)
      const col = tb?.cols.find((c) => c.name === cn)
      if (!tb || !col) continue
      if (tb.rows === 0 || col.filled >= tb.rows) continue
      out.push({ key, tier: tb.tier, table: tb, col: cn, filled: col.filled, note })
    }
    return out.sort(
      (a, b) =>
        order.indexOf(a.tier) - order.indexOf(b.tier) ||
        a.table.name.localeCompare(b.table.name) ||
        a.col.localeCompare(b.col),
    )
  }, [notes, byTable, order])

  const emptyTables = useMemo(
    () =>
      Object.entries(notes)
        .filter(([k]) => !k.includes('.'))
        .map(([k, note]) => ({ table: byTable.get(k), note }))
        .filter((x): x is { table: TableInfo; note: string } => !!x.table && x.table.rows === 0)
        .sort((a, b) => order.indexOf(a.table.tier) - order.indexOf(b.table.tier)),
    [notes, byTable, order],
  )

  const checkable = fw.tiers.filter((t) => t.checkable > 0)

  return (
    <>
      <div className="note-box">
        <strong>这一页只列事实，不排优先级</strong>
        <span>
          下面每一条都是「当前填充率为 0 或未满」的判断列与空表，数字由数据实算。
          补满即从清单消失。哪一条先核，看核验队列的顺位，不看这张表长得靠不靠前。
        </span>
      </div>

      <h2>核验进度</h2>
      <div className="chips">
        {checkable.map((t) => (
          <span key={t.id} className={t.verified === 0 ? 'chip warn' : 'chip'}>
            <code>{tierName.get(t.id) ?? t.id}</code>
            {t.verified} / {t.checkable}
          </span>
        ))}
        {fw.tiers
          .filter((t) => t.checkable === 0)
          .map((t) => (
            <span key={t.id} className="chip ghost">
              <code>{tierName.get(t.id) ?? t.id}</code>无核验列
            </span>
          ))}
      </div>

      <h2>未填满的判断列（{cols.length}）</h2>
      {cols.length === 0 ? (
        <p className="hint">没有待补判断列。</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>层</th>
              <th>列</th>
              <th>已填</th>
              <th>空着意味着什么</th>
            </tr>
          </thead>
          <tbody>
            {cols.map((c) => (
              <tr key={c.key}>
                <td className="nowrap">
                  <TierChip id={c.tier} name={tierName.get(c.tier)} />
                </td>
                <td className="nowrap">
                  <code>
                    {c.table.name}.{c.col}
                  </code>
                </td>
                <td className="num">
                  {c.filled} / {c.table.rows}
                </td>
                <td>{c.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      <h2>空表（{emptyTables.length}）</h2>
      {emptyTables.length === 0 ? (
        <p className="hint">没有空表。</p>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>层</th>
              <th>表</th>
              <th>空着意味着什么</th>
            </tr>
          </thead>
          <tbody>
            {emptyTables.map((e) => (
              <tr key={e.table.name}>
                <td className="nowrap">
                  <TierChip id={e.table.tier} name={tierName.get(e.table.tier)} />
                </td>
                <td className="nowrap">
                  <code>{e.table.name}</code>
                </td>
                <td>{e.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  )
}
