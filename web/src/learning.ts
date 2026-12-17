import type { Doc } from './types'

/** 单篇阅读进度：percent 0–100，updatedAt 毫秒时间戳。 */
export interface ReadingState {
  percent: number
  updatedAt: number
}

export const LEARN_PROGRESS_KEY = 'ic:learn:progress:v1'

/** 阅读时长估算：只按正文可见字符粗估，宁可在页面上写「约」也不装作精确。 */
export function readingMinutes(doc: Doc): number {
  const text = doc.body
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/[#>*`|_~\-[\]()]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return Math.max(1, Math.ceil(text.length / 420))
}

export function totalReadingMinutes(docs: Doc[]): number {
  return docs.reduce((sum, d) => sum + readingMinutes(d), 0)
}

/** 推荐阅读顺序：作者写在 frontmatter 的 order；同序按 id 稳定排。 */
export function learningPath(docs: Doc[]): Doc[] {
  return [...docs].sort((a, b) => a.order - b.order || a.id.localeCompare(b.id))
}

export function loadReadingStates(): Record<string, ReadingState> {
  try {
    const raw = localStorage.getItem(LEARN_PROGRESS_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw) as Record<string, ReadingState>
    if (!parsed || typeof parsed !== 'object') return {}
    const out: Record<string, ReadingState> = {}
    for (const [id, v] of Object.entries(parsed)) {
      if (v && typeof v.percent === 'number' && Number.isFinite(v.percent)) {
        out[id] = {
          percent: Math.min(100, Math.max(0, v.percent)),
          updatedAt: typeof v.updatedAt === 'number' ? v.updatedAt : 0,
        }
      }
    }
    return out
  } catch {
    return {}
  }
}

export function saveReadingStates(states: Record<string, ReadingState>): void {
  try {
    localStorage.setItem(LEARN_PROGRESS_KEY, JSON.stringify(states))
  } catch {
    // 无痕/禁用存储时只是不记进度，不影响阅读。
  }
}

export function readingLabel(state?: ReadingState): string {
  if (!state || state.updatedAt === 0) return '未读'
  if (state.percent >= 90) return '已读完'
  if (state.percent <= 2) return '刚开始'
  return `读到 ${Math.round(state.percent)}%`
}
