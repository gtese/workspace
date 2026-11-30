/**
 * SSE 帧解析器（纯函数，便于单测）。
 * 只负责把字节流解码后的字符串切成 event/data 帧，网络与鉴权在 api/sse.ts。
 *
 * 支持：注释行(:)、多行 data、CRLF、event/id 字段、末尾无空行时 flush。
 */
export interface SSEFrame {
  event: string
  data: string
  id?: string
}

export interface SSEParser {
  push(chunk: string): SSEFrame[]
  end(): SSEFrame[]
}

export function createSSEParser(): SSEParser {
  let buffer = ''
  let eventName = ''
  let dataLines: string[] = []
  let lastId: string | undefined
  let frames: SSEFrame[] = []

  function dispatch(): void {
    if (dataLines.length === 0) {
      // 没有 data 的事件不派发（与浏览器 EventSource 行为一致）
      eventName = ''
      return
    }
    const frame: SSEFrame = {
      event: eventName || 'message',
      data: dataLines.join('\n')
    }
    if (lastId !== undefined) frame.id = lastId
    frames.push(frame)
    eventName = ''
    dataLines = []
  }

  function processLine(raw: string): void {
    if (raw === '') {
      dispatch()
      return
    }
    if (raw.startsWith(':')) return // 注释/心跳
    const colon = raw.indexOf(':')
    const field = colon === -1 ? raw : raw.slice(0, colon)
    let value = colon === -1 ? '' : raw.slice(colon + 1)
    if (value.startsWith(' ')) value = value.slice(1)
    if (field === 'event') {
      eventName = value
    } else if (field === 'data') {
      dataLines.push(value)
    } else if (field === 'id') {
      lastId = value
    }
    // retry 等字段忽略
  }

  return {
    push(chunk: string): SSEFrame[] {
      if (chunk) buffer += chunk
      let idx = buffer.indexOf('\n')
      while (idx !== -1) {
        let line = buffer.slice(0, idx)
        buffer = buffer.slice(idx + 1)
        if (line.endsWith('\r')) line = line.slice(0, -1)
        processLine(line)
        idx = buffer.indexOf('\n')
      }
      const out = frames
      frames = []
      return out
    },
    end(): SSEFrame[] {
      if (buffer.length > 0) {
        let line = buffer
        if (line.endsWith('\r')) line = line.slice(0, -1)
        buffer = ''
        processLine(line)
      }
      dispatch()
      const out = frames
      frames = []
      return out
    }
  }
}

/** 安全解析 JSON；失败时返回 null，不抛异常 */
export function parseSSEData<T = any>(data: string): T | null {
  if (data == null) return null
  const text = data.trim()
  if (!text) return null
  try {
    return JSON.parse(text) as T
  } catch {
    return null
  }
}
