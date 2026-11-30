import { describe, expect, it } from 'vitest'
import {
  citationLabel,
  findCitation,
  headingText,
  parseCitationTokens
} from '@/utils/citations'
import { replaceCitationTextNodes } from '@/utils/markdown'

describe('引用解析', () => {
  it('解析 [教材 P57 §2.3] 的页码与章节', () => {
    const text = '由公式可知 [教材 P57 §2.3]，另见 [教材 P12]。'
    const tokens = parseCitationTokens(text)
    expect(tokens).toHaveLength(2)
    expect(tokens[0]).toMatchObject({ pageNo: 57, section: '2.3', raw: '[教材 P57 §2.3]' })
    expect(tokens[1]).toMatchObject({ pageNo: 12, raw: '[教材 P12]' })
    expect(tokens[1].section).toBeUndefined()
    expect(tokens[0].start).toBe(text.indexOf('[教材'))
  })

  it('按页码 + 章节匹配 citations，找不到时退回同页第一条', () => {
    const citations = [
      { page_no: 57, heading_path: ['第二章', '2.1 匀变速直线运动'], quote: '甲' },
      { page_no: 57, heading_path: ['第二章', '2.3 牛顿第二定律'], quote: '乙' },
      { page_no: 58, heading_path: ['第二章', '2.4 摩擦力'], quote: '丙' }
    ]
    expect(findCitation(citations, 57, '2.3')?.quote).toBe('乙')
    expect(findCitation(citations, 57, '2.9')?.quote).toBe('甲')
    expect(findCitation(citations, 58)?.quote).toBe('丙')
    expect(findCitation(citations, 99)).toBeUndefined()
    expect(headingText(['第二章', '2.3 牛顿第二定律'])).toBe('第二章 / 2.3 牛顿第二定律')
    expect(citationLabel(57, '2.3')).toBe('教材 P57 §2.3')
  })

  it('把正文引用替换成带 data 属性的可点击角标', () => {
    const root = document.createElement('div')
    root.innerHTML = '<p>根据牛顿第二定律 [教材 P57 §2.3] 可知。</p>'
    replaceCitationTextNodes(root)

    const chip = root.querySelector('button.citation-chip') as HTMLButtonElement | null
    expect(chip).not.toBeNull()
    expect(chip?.dataset.page).toBe('57')
    expect(chip?.dataset.section).toBe('2.3')
    expect(chip?.textContent).toBe('教材 P57 §2.3')
    expect(root.textContent).toContain('根据牛顿第二定律')
  })

  it('代码块中的引用不替换', () => {
    const root = document.createElement('div')
    root.innerHTML = '<pre><code>[教材 P57 §2.3]</code></pre>'
    replaceCitationTextNodes(root)
    expect(root.querySelector('.citation-chip')).toBeNull()
  })
})
