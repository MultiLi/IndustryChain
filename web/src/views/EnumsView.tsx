import { useMemo, useState } from 'react'
import type { Framework } from '../types'

/**
 * 枚举字典：信息网络的取值域与中文标签（真源 schema/enums.json）。
 *
 * 它属于「信息网络」——数据的合法取值与含义；不是判断口径（那是「判断口径」页），
 * 也不是工作台能力。前端只渲染真源，不另抄一份标签。
 */
export default function EnumsView({ fw }: { fw: Framework }) {
  const [q, setQ] = useState('')

  const groups = useMemo(() => {
    const kw = q.trim().toLowerCase()
    return Object.entries(fw.enum_labels)
      .map(([group, mapping]) => {
        const items = Object.entries(mapping).filter(
          ([k, v]) =>
            !kw ||
            group.toLowerCase().includes(kw) ||
            k.toLowerCase().includes(kw) ||
            v.toLowerCase().includes(kw),
        )
        return { group, items, all: Object.keys(mapping).length }
      })
      .filter((g) => g.items.length > 0)
  }, [fw.enum_labels, q])

  const groupCount = Object.keys(fw.enum_labels).length
  const total = Object.values(fw.enum_labels).reduce((n, m) => n + Object.keys(m).length, 0)

  return (
    <>
      <div className="note-box">
        <strong>枚举是信息网络的取值域与中文标签</strong>
        <span>
          来自 <code>schema/enums.json</code>（随 <code>framework.json</code> 导出），
          共 {groupCount} 组 / {total} 个取值。改枚举等于改数据模型，须走架构侧；前端不另抄标签。
        </span>
      </div>

      <div className="toolbar">
        <input
          className="input"
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="搜组名、取值或中文标签…"
        />
        <span className="count">
          {groups.length} / {groupCount} 组
        </span>
      </div>

      {groups.length === 0 ? (
        <p className="hint">没有匹配的枚举组。</p>
      ) : (
        groups.map((g) => (
          <div key={g.group} className="enum-group">
            <h3>
              <code>{g.group}</code>{' '}
              <span className="dim">
                （{g.items.length} / {g.all}）
              </span>
            </h3>
            <div className="chips">
              {g.items.map(([k, v]) => (
                <span key={k} className="chip">
                  <code>{k}</code>
                  {v}
                </span>
              ))}
            </div>
          </div>
        ))
      )}
    </>
  )
}
