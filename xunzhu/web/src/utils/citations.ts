/**
 * 引用解析：后端约定的引用文本形如 `[教材 P57 §2.3]`。
 * 既用于把 Markdown 正文中的引用渲染成可点击角标，也用于和 SSE 返回的 citations 对齐。
 */

export interface CitationLike {
  chunk_id?: number | string
  textbook_id?: number | string
  textbook_title?: string
  subject?: string
  quote?: string
  page_no?: number | string
  heading_path?: string[] | string
  [key: string]: any
}

export interface CitationToken {
  raw: string
  pageNo: number
  section?: string
  /** 在原文中的字符区间 [start, end) */
  start: number
  end: number
}

/** 注意：每次使用前请 new RegExp(...) 或重置 lastIndex，避免全局正则状态串扰 */
export function createCitationRegex(): RegExp {
  return /\[教材\s*P\s*(\d+)(?:\s*§\s*([^\]\n]+?))?\]/g
}

export function headingText(heading?: string[] | string): string {
  if (!heading) return ''
  if (Array.isArray(heading)) return heading.filter(Boolean).join(' / ')
  return String(heading)
}

/** 从 Markdown 纯文本中解析全部引用角标 */
export function parseCitationTokens(text: string): CitationToken[] {
  if (!text || text.indexOf('教材') === -1) return []
  const regex = createCitationRegex()
  const tokens: CitationToken[] = []
  let match: RegExpExecArray | null
  while ((match = regex.exec(text)) !== null) {
    const section = match[2] ? match[2].trim() : undefined
    tokens.push({
      raw: match[0],
      pageNo: Number(match[1]),
      section,
      start: match.index,
      end: match.index + match[0].length
    })
    if (match[0].length === 0) regex.lastIndex++
  }
  return tokens
}

/** 引用角标上的短标签 */
export function citationLabel(pageNo: number | string, section?: string): string {
  const page = pageNo === undefined || pageNo === null || pageNo === '' ? '' : `P${pageNo}`
  const sec = section ? ` §${section}` : ''
  return `教材 ${page}${sec}`.trim()
}

/** 从一次回答/讲解的 citations 中找到与角标对应的那一条 */
export function findCitation(
  citations: CitationLike[] | undefined | null,
  pageNo: number,
  section?: string
): CitationLike | undefined {
  if (!citations || citations.length === 0) return undefined
  const page = Number(pageNo)
  const byPage = citations.filter((c) => Number(c.page_no) === page)
  if (byPage.length === 0) return undefined
  if (!section) return byPage[0]
  const sec = section.trim()
  const exact = byPage.find((c) => {
    const h = headingText(c.heading_path)
    return h.includes(sec) || (typeof c.heading_path === 'string' && c.heading_path.includes(sec))
  })
  return exact || byPage[0]
}

/** 角标弹层里的来源描述 */
export function citationSourceText(citation?: CitationLike | null): string {
  if (!citation) return '教材原文'
  const parts: string[] = []
  if (citation.subject) parts.push(String(citation.subject))
  if (citation.textbook_title) parts.push(String(citation.textbook_title))
  const heading = headingText(citation.heading_path)
  if (heading) parts.push(heading)
  if (citation.page_no !== undefined && citation.page_no !== null) {
    parts.push(`第 ${citation.page_no} 页`)
  }
  return parts.length ? parts.join(' · ') : '教材原文'
}
