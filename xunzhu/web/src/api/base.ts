/** 解析后端根地址：空 → 同源 /api；http://host:8001 → http://host:8001/api */
export function resolveApiBase(raw?: string): string {
  const base = (raw || '').trim().replace(/\/+$/, '')
  if (!base) return '/api'
  if (/\/api$/i.test(base)) return base
  return `${base}/api`
}

export const API_BASE = resolveApiBase(import.meta.env.VITE_API_BASE)

export function apiUrl(path: string): string {
  const clean = path.startsWith('/') ? path : `/${path}`
  return `${API_BASE}${clean}`
}
