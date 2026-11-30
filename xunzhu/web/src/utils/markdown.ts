/**
 * Markdown 统一渲染管线：
 *   marked → DOMPurify 白名单 → 引用角标替换 → KaTeX auto-render
 *
 * 安全约定：
 * - 禁止 img（避免外部图片/追踪像素），禁止 style/on* 属性；
 * - 链接只允许 http(s)/mailto/tel 等安全协议，javascript: 会被 DOMPurify 剥离；
 * - KaTeX trust:false，禁止 \href，maxExpand 限制 1000，出错不抛异常。
 */
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import renderMathInElement from 'katex/contrib/auto-render'
import { citationLabel, parseCitationTokens } from './citations'

export const CITATION_CHIP_CLASS = 'citation-chip'

export const ALLOWED_TAGS = [
  'a',
  'code',
  'pre',
  'strong',
  'em',
  'ul',
  'ol',
  'li',
  'p',
  'br',
  'blockquote',
  'table',
  'thead',
  'tbody',
  'tr',
  'td',
  'th',
  'h1',
  'h2',
  'h3',
  'h4',
  'hr',
  'del'
]

const ALLOWED_ATTR = [
  'href',
  'title',
  'target',
  'rel',
  'class',
  'colspan',
  'rowspan',
  'align',
  'start'
]

let linkHookInstalled = false
function installLinkHook(): void {
  if (linkHookInstalled) return
  linkHookInstalled = true
  DOMPurify.addHook('afterSanitizeAttributes', (node: Element) => {
    if (node.tagName === 'A') {
      node.setAttribute('target', '_blank')
      node.setAttribute('rel', 'noopener noreferrer nofollow')
    }
  })
}

export function sanitizeHtml(rawHtml: string): string {
  installLinkHook()
  return DOMPurify.sanitize(rawHtml, {
    ALLOWED_TAGS,
    ALLOWED_ATTR,
    ALLOW_DATA_ATTR: false,
    ALLOW_ARIA_ATTR: false,
    FORBID_TAGS: ['img', 'script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'svg', 'math'],
    FORBID_ATTR: ['style', 'src', 'srcset', 'onerror', 'onload', 'onclick'],
    KEEP_CONTENT: true
  }) as string
}

/** marked 解析 + 白名单消毒，返回可安全 v-html 的字符串（不含 KaTeX 渲染） */
export function renderMarkdownHtml(content: string): string {
  if (!content || !content.trim()) return ''
  const raw = marked.parse(content, {
    async: false,
    gfm: true,
    breaks: true
  }) as string
  return sanitizeHtml(raw)
}

/** 在已挂载的 DOM 内渲染公式（必须在 sanitize 之后执行） */
export function renderMathIn(container: HTMLElement): void {
  if (!container) return
  try {
    renderMathInElement(container, {
      delimiters: [
        { left: '$$', right: '$$', display: true },
        { left: '$', right: '$', display: false },
        { left: '\\(', right: '\\)', display: false },
        { left: '\\[', right: '\\]', display: true }
      ],
      ignoredTags: ['script', 'noscript', 'style', 'textarea', 'pre', 'code'],
      ignoredClasses: ['citation-chip', 'no-katex'],
      trust: false,
      maxExpand: 1000,
      throwOnError: false,
      strict: 'ignore'
    })
  } catch (err) {
    // 公式渲染失败不能影响正文展示
    console.warn('[markdown] KaTeX render failed', err)
  }
}

/**
 * 把纯文本节点中的 `[教材 P57 §2.3]` 替换为可点击角标（button）。
 * 必须在 v-html 注入之后、KaTeX 渲染之前调用；跳过 a/code/pre 与已有 katex 节点。
 */
export function replaceCitationTextNodes(root: HTMLElement): void {
  if (!root) return
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  const textNodes: Text[] = []
  let node = walker.nextNode()
  while (node) {
    const text = node.nodeValue || ''
    if (text.includes('教材') && text.includes('[教材')) {
      const parent = node.parentElement
      if (
        parent &&
        !parent.closest(
          'a, code, pre, .katex, .katex-display, .citation-chip, textarea, button, script, style'
        )
      ) {
        textNodes.push(node as Text)
      }
    }
    node = walker.nextNode()
  }

  for (const textNode of textNodes) {
    const value = textNode.nodeValue || ''
    const tokens = parseCitationTokens(value)
    if (tokens.length === 0) continue
    const frag = document.createDocumentFragment()
    let cursor = 0
    for (const token of tokens) {
      if (token.start > cursor) {
        frag.appendChild(document.createTextNode(value.slice(cursor, token.start)))
      }
      const chip = document.createElement('button')
      chip.type = 'button'
      chip.className = CITATION_CHIP_CLASS
      chip.textContent = citationLabel(token.pageNo, token.section)
      chip.dataset.page = String(token.pageNo)
      chip.dataset.raw = token.raw
      if (token.section) chip.dataset.section = token.section
      chip.setAttribute('aria-label', `查看引用：${token.raw}`)
      frag.appendChild(chip)
      cursor = token.end
    }
    if (cursor < value.length) {
      frag.appendChild(document.createTextNode(value.slice(cursor)))
    }
    textNode.parentNode?.replaceChild(frag, textNode)
  }
}
