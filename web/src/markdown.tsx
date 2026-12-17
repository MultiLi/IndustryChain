import type { ReactNode } from 'react'

/**
 * 极简 Markdown 渲染器。
 *
 * 为什么自己写：前端目前只有 react / react-dom 两个运行时依赖，装一个 markdown
 * 库会把「零依赖可复现」这个前提悄悄废掉——而且文档是**人写的原文**，渲染器
 * 只需要覆盖作者实际会用到的语法，不需要 CommonMark 全集。
 *
 * 支持：# 标题（1–4 级）、段落、无序/有序列表、``` 代码块、`行内代码`、
 * **粗体**、*斜体*、[链接](url)、> 引用、--- 分隔线、| 表格 |。
 * 不支持：HTML 内嵌、嵌套列表、任务列表、脚注。
 * 遇到不认识的语法原样输出文本——宁可显示成源码，也不要渲染错。
 *
 * 安全：全部走 React 元素，不使用 dangerouslySetInnerHTML，链接协议白名单，
 * 因此文档里的任何内容都无法注入脚本。
 */

const SAFE_PROTOCOLS = ['http://', 'https://', 'mailto:', '#', '/', './']

function safeHref(url: string): string {
  const u = url.trim()
  return SAFE_PROTOCOLS.some((p) => u.startsWith(p)) ? u : '#'
}

/** 行内语法：代码 → 链接 → 粗体 → 斜体。顺序有讲究，先匹配长的。 */
function inline(text: string, keyBase: string): ReactNode[] {
  const out: ReactNode[] = []
  const re = /(`[^`]+`)|(\[[^\]]+\]\([^)\s]+\))|(\*\*[^*]+\*\*)|(\*[^*]+\*)/g
  let last = 0
  let m: RegExpExecArray | null
  let i = 0
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) out.push(text.slice(last, m.index))
    const key = `${keyBase}-${i++}`
    if (m[1]) {
      out.push(<code key={key}>{m[1].slice(1, -1)}</code>)
    } else if (m[2]) {
      const mm = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(m[2])
      if (mm) {
        out.push(
          <a key={key} href={safeHref(mm[2])} target="_blank" rel="noreferrer noopener">
            {mm[1]}
          </a>,
        )
      } else {
        out.push(m[2])
      }
    } else if (m[3]) {
      out.push(<strong key={key}>{m[3].slice(2, -2)}</strong>)
    } else if (m[4]) {
      out.push(<em key={key}>{m[4].slice(1, -1)}</em>)
    }
    last = re.lastIndex
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

function isTableSep(line: string): boolean {
  return /^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$/.test(line)
}

function splitRow(line: string): string[] {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((c) => c.trim())
}

export interface DocHeading {
  id: string
  level: number
  text: string
}

/**
 * 提取正文二级/三级标题作为阅读目录。与 renderMarkdown 共用同一套
 * 「跳过代码块、非 H1 标题按出现顺序编号」规则，id 一一对应。
 * 只做展示层导航，不改写正文，也不从 heading 猜内容。
 */
export function extractHeadings(src: string): DocHeading[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n')
  const out: DocHeading[] = []
  let inFence = false
  let hid = 0
  for (const line of lines) {
    if (line.trimStart().startsWith('```')) {
      inFence = !inFence
      continue
    }
    if (inFence) continue
    const h = /^(#{1,4})\s+(.*)$/.exec(line)
    if (!h) continue
    const level = h[1].length
    if (level === 1) continue
    const id = `doc-h-${hid++}`
    out.push({
      id,
      level,
      text: h[2]
        .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
        .replace(/[`*_]/g, '')
        .trim(),
    })
  }
  return out
}

export function renderMarkdown(src: string): ReactNode[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n')
  const out: ReactNode[] = []
  let i = 0
  let k = 0
  let hid = 0

  while (i < lines.length) {
    const line = lines[i]

    // 空行：跳过
    if (!line.trim()) {
      i += 1
      continue
    }

    // 代码块
    if (line.trimStart().startsWith('```')) {
      const buf: string[] = []
      i += 1
      while (i < lines.length && !lines[i].trimStart().startsWith('```')) {
        buf.push(lines[i])
        i += 1
      }
      i += 1 // 吃掉收尾的 ```
      out.push(
        <pre key={`k${k++}`} className="md-pre">
          <code>{buf.join('\n')}</code>
        </pre>,
      )
      continue
    }

    // 分隔线
    if (/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
      out.push(<hr key={`k${k++}`} />)
      i += 1
      continue
    }

    // 标题
    const h = /^(#{1,4})\s+(.*)$/.exec(line)
    if (h) {
      const level = h[1].length
      const content = inline(h[2], `h${k}`)
      const key = `k${k++}`
      if (level === 1) {
        out.push(<h2 key={key}>{content}</h2>)
      } else {
        // id 规则与 extractHeadings 同步：只给非 H1 标题按出现顺序编号。
        const id = `doc-h-${hid++}`
        if (level === 2) out.push(<h3 key={key} id={id}>{content}</h3>)
        else out.push(<h4 key={key} id={id}>{content}</h4>)
      }
      i += 1
      continue
    }

    // 表格：当前行含 | 且下一行是分隔行
    if (line.includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1])) {
      const head = splitRow(line)
      i += 2
      const rows: string[][] = []
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) {
        rows.push(splitRow(lines[i]))
        i += 1
      }
      out.push(
        <table key={`k${k++}`} className="table md-table">
          <thead>
            <tr>
              {head.map((c, ci) => (
                <th key={ci}>{inline(c, `th${ci}`)}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((r, ri) => (
              <tr key={ri}>
                {head.map((_, ci) => (
                  <td key={ci}>{inline(r[ci] ?? '', `td${ri}-${ci}`)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>,
      )
      continue
    }

    // 引用
    if (line.trimStart().startsWith('>')) {
      const buf: string[] = []
      while (i < lines.length && lines[i].trimStart().startsWith('>')) {
        buf.push(lines[i].trimStart().replace(/^>\s?/, ''))
        i += 1
      }
      out.push(
        <blockquote key={`k${k++}`} className="md-quote">
          {buf.map((b, bi) => (
            <p key={bi}>{inline(b, `q${bi}`)}</p>
          ))}
        </blockquote>,
      )
      continue
    }

    // 列表
    const li = /^\s*([-*+]|\d+\.)\s+(.*)$/.exec(line)
    if (li) {
      const ordered = /\d/.test(li[1])
      const items: string[] = []
      while (i < lines.length) {
        const m = /^\s*([-*+]|\d+\.)\s+(.*)$/.exec(lines[i])
        if (!m) break
        items.push(m[2])
        i += 1
      }
      const body = items.map((t, ii) => <li key={ii}>{inline(t, `li${ii}`)}</li>)
      out.push(ordered ? <ol key={`k${k++}`}>{body}</ol> : <ul key={`k${k++}`}>{body}</ul>)
      continue
    }

    // 段落：连续非空行合成一段。必须与上面所有块级分支的判据一致，
    // 否则分隔线、表格行会被吞进上一段——渲染出来是「文字后面粘着 ---」，
    // 而这种错只在特定排版下出现，页面上很难一眼看出是渲染器的锅。
    const para: string[] = []
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trimStart().startsWith('```') &&
      !/^(#{1,4})\s/.test(lines[i]) &&
      !/^\s*([-*+]|\d+\.)\s+/.test(lines[i]) &&
      !lines[i].trimStart().startsWith('>') &&
      !/^\s*(-{3,}|\*{3,}|_{3,})\s*$/.test(lines[i]) &&
      !(lines[i].includes('|') && i + 1 < lines.length && isTableSep(lines[i + 1]))
    ) {
      para.push(lines[i])
      i += 1
    }
    if (!para.length) {
      // 兜底：所有分支都没命中又没前进，会死循环。宁可原样输出一行也不要卡死页面。
      out.push(<p key={`k${k++}`}>{lines[i]}</p>)
      i += 1
      continue
    }
    out.push(<p key={`k${k++}`}>{inline(para.join(' '), `p${k}`)}</p>)
  }

  return out
}
