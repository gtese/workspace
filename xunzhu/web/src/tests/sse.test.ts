import { describe, expect, it } from 'vitest'
import { createSSEParser, parseSSEData } from '@/utils/sse'

describe('SSE 帧解析', () => {
  it('解析 meta/delta/done 事件，且允许跨 chunk 分割', () => {
    const parser = createSSEParser()
    const frames = []
    frames.push(...parser.push('event: meta\ndata: {"citations":[],"hits":3}\n\nevent: del'))
    frames.push(...parser.push('ta\ndata: {"text":"根据教材，"}\n\n'))
    frames.push(...parser.push('event: delta\ndata: {"text":"F=ma"}\n\n'))
    frames.push(...parser.push('event: done\ndata: {"text":"根据教材，F=ma","citations":[]}\n\n'))

    expect(frames.map((f) => f.event)).toEqual(['meta', 'delta', 'delta', 'done'])
    expect(parseSSEData(frames[0].data)).toEqual({ citations: [], hits: 3 })
    expect(parseSSEData(frames[1].data)).toEqual({ text: '根据教材，' })
    expect(parseSSEData(frames[3].data)).toEqual({
      text: '根据教材，F=ma',
      citations: []
    })
  })

  it('支持 CRLF、多行 data、注释与 error 事件', () => {
    const parser = createSSEParser()
    const frames = parser.push(
      ': heartbeat\r\nevent: error\r\ndata: {"message":"预算不足"}\r\ndata: {"code":"budget"}\r\n\r\n'
    )
    expect(frames).toHaveLength(1)
    expect(frames[0].event).toBe('error')
    expect(frames[0].data).toBe('{"message":"预算不足"}\n{"code":"budget"}')
    expect(parseSSEData(frames[0].data)).toBeNull()
  })

  it('末尾没有空行时 end() 也要 flush 最后一帧', () => {
    const parser = createSSEParser()
    expect(parser.push('event: done\ndata: {"text":"完"}')).toEqual([])
    const frames = parser.end()
    expect(frames).toHaveLength(1)
    expect(frames[0].event).toBe('done')
    expect(parseSSEData(frames[0].data)).toEqual({ text: '完' })
  })

  it('没有 data 的事件不派发', () => {
    const parser = createSSEParser()
    expect(parser.push('event: ping\n\n')).toEqual([])
  })
})
