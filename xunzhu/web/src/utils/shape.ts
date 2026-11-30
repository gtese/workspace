/** 兼容后端常见包装：数组 / {items} / {results} / {data} */

export function asArray<T = any>(payload: any, keys: string[] = ['items', 'results', 'list', 'data']): T[] {
  if (Array.isArray(payload)) return payload as T[]
  if (payload && typeof payload === 'object') {
    for (const key of keys) {
      if (Array.isArray(payload[key])) return payload[key] as T[]
    }
  }
  return []
}

export function unwrapEntity<T = any>(payload: any, keys: string[] = ['item', 'data', 'result']): T {
  if (payload && typeof payload === 'object') {
    for (const key of keys) {
      const value = payload[key]
      if (value && typeof value === 'object' && !Array.isArray(value)) return value as T
    }
  }
  return payload as T
}

export function toNumber(value: any, fallback = 0): number {
  const n = Number(value)
  return Number.isFinite(n) ? n : fallback
}

export function percent(value: any, digits = 0): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  const normalized = n <= 1 ? n * 100 : n
  return `${normalized.toFixed(digits)}%`
}

/** 后端 SQLite 返回的是无时区的 UTC ISO 串，前端按 UTC 解析，避免“8 小时前”类偏差 */
export function parseDate(value: string | number | Date): Date {
  if (value instanceof Date) return value
  if (typeof value === 'string') {
    const text = value.trim()
    if (/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(text) && !/(Z|[+-]\d{2}:?\d{2})$/.test(text)) {
      return new Date(`${text}Z`)
    }
    return new Date(text)
  }
  return new Date(value)
}

export function formatDateTime(value?: string | number | Date | null): string {
  if (!value) return '—'
  const date = parseDate(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(
    date.getHours()
  )}:${pad(date.getMinutes())}`
}

export function formatDate(value?: string | number | Date | null): string {
  if (!value) return '—'
  const date = parseDate(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

export function relativeTime(value?: string | number | Date | null): string {
  if (!value) return ''
  const date = parseDate(value)
  if (Number.isNaN(date.getTime())) return ''
  const diff = Date.now() - date.getTime()
  const abs = Math.abs(diff)
  const minute = 60 * 1000
  const hour = 60 * minute
  const day = 24 * hour
  if (abs < minute) return '刚刚'
  if (abs < hour) return `${Math.floor(abs / minute)} 分钟${diff >= 0 ? '前' : '后'}`
  if (abs < day) return `${Math.floor(abs / hour)} 小时${diff >= 0 ? '前' : '后'}`
  if (abs < 30 * day) return `${Math.floor(abs / day)} 天${diff >= 0 ? '前' : '后'}`
  return formatDate(date)
}

export function truncate(text?: string, max = 80): string {
  if (!text) return ''
  const clean = text.replace(/\s+/g, ' ').trim()
  return clean.length > max ? `${clean.slice(0, max)}…` : clean
}

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value))
}

export function pctWidth(value: any): string {
  const n = Number(value)
  if (!Number.isFinite(n)) return '0%'
  const normalized = n <= 1 ? n * 100 : n
  return `${Math.min(100, Math.max(0, normalized))}%`
}
