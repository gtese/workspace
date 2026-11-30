/**
 * 用 fetch + ReadableStream 消费后端 SSE（POST + Authorization，不能用 EventSource）。
 * 帧解析在 utils/sse.ts，本文件负责鉴权、401 重试、错误归一与事件分发。
 */
import { apiUrl } from './base'
import { ApiError, ensureFreshToken } from './client'
import { getAccessToken } from '@/stores/auth'
import { createSSEParser, parseSSEData } from '@/utils/sse'

export interface StreamHandlers {
  onEvent: (event: string, data: any) => void
  signal?: AbortSignal
}

async function readErrorDetail(res: Response): Promise<{ message: string; code: string }> {
  let message = `请求失败（HTTP ${res.status}）`
  let code = ''
  try {
    const text = await res.text()
    if (text) {
      try {
        const json = JSON.parse(text)
        code = json.code || ''
        const detail = json.detail ?? json.message
        if (typeof detail === 'string') message = detail
        else if (detail) message = JSON.stringify(detail)
      } catch {
        message = text.slice(0, 200)
      }
    }
  } catch {
    // ignore
  }
  return { message, code }
}

export async function streamPost(
  path: string,
  payload: Record<string, any>,
  handlers: StreamHandlers
): Promise<void> {
  let retried = false
  // 401 时刷新一次 token 后重放
  for (;;) {
    const token = getAccessToken()
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'Cache-Control': 'no-cache'
    }
    if (token) headers.Authorization = `Bearer ${token}`

    let res: Response
    try {
      res = await fetch(apiUrl(path), {
        method: 'POST',
        headers,
        body: JSON.stringify(payload || {}),
        signal: handlers.signal
      })
    } catch (err: any) {
      if (err?.name === 'AbortError') throw err
      throw new ApiError(0, 'network_error', '网络连接中断，请检查网络后重试')
    }

    if (res.status === 401 && !retried) {
      retried = true
      const fresh = await ensureFreshToken()
      if (fresh) continue
      throw new ApiError(401, 'unauthorized', '登录已过期，请重新登录')
    }

    if (!res.ok) {
      const { message, code } = await readErrorDetail(res)
      throw new ApiError(res.status, code, message)
    }

    if (!res.body) {
      throw new ApiError(0, 'stream_unsupported', '当前浏览器不支持流式响应')
    }

    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    const parser = createSSEParser()

    const dispatch = (frames: ReturnType<typeof parser.push>): void => {
      for (const frame of frames) {
        const parsed = parseSSEData(frame.data)
        handlers.onEvent(frame.event, parsed === null ? frame.data : parsed)
      }
    }

    try {
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        dispatch(parser.push(decoder.decode(value, { stream: true })))
      }
      dispatch(parser.push(decoder.decode()))
      dispatch(parser.end())
    } catch (err: any) {
      if (err?.name === 'AbortError') throw err
      throw new ApiError(0, 'stream_error', '回答中断，请重试')
    }
    return
  }
}
