import { describe, expect, it } from 'vitest'
import { renderMarkdownHtml, sanitizeHtml } from '@/utils/markdown'

describe('Markdown 消毒', () => {
  it('移除 <img onerror>、script 与 javascript: 链接', () => {
    const html = renderMarkdownHtml(
      [
        '<img src="x" onerror="window.__xss=1">',
        '<script>window.__xss=2</script>',
        '[点我](javascript:alert(1))',
        '**加粗内容**'
      ].join('\n\n')
    )

    expect(html).not.toContain('<img')
    expect(html).not.toContain('onerror')
    expect(html).not.toContain('<script')
    expect(html).not.toContain('javascript:')
    expect(html).toContain('<strong>加粗内容</strong>')
  })

  it('保留白名单标签与安全链接，并补 noopener', () => {
    const html = sanitizeHtml(
      '<h2>标题</h2><p><strong>重点</strong><em>强调</em></p>' +
        '<table><thead><tr><th>公式</th></tr></thead><tbody><tr><td>F=ma</td></tr></tbody></table>' +
        '<a href="https://example.com/a">安全链接</a>'
    )
    expect(html).toContain('<h2>标题</h2>')
    expect(html).toContain('<strong>重点</strong>')
    expect(html).toContain('<table>')
    expect(html).toContain('href="https://example.com/a"')
    expect(html).toContain('rel="noopener noreferrer nofollow"')
  })

  it('剥离 style、iframe 与事件属性', () => {
    const html = sanitizeHtml(
      '<div style="background:url(javascript:alert(1))" onclick="x()">正文</div>' +
        '<iframe src="https://evil.example"></iframe>'
    )
    expect(html).toContain('正文')
    expect(html).not.toContain('style=')
    expect(html).not.toContain('onclick')
    expect(html).not.toContain('<iframe')
    expect(html).not.toContain('javascript:')
  })
})
