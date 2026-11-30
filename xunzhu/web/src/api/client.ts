import axios, { AxiosError, type AxiosRequestConfig } from 'axios'
import { apiUrl } from './base'
import {
  clearAuth,
  getAccessToken,
  getRefreshToken,
  setTokens
} from '@/stores/auth'

export class ApiError extends Error {
  status: number
  code: string
  detail: string

  constructor(status: number, code: string, message: string) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.code = code
    this.detail = message
  }
}

function extractDetail(err: AxiosError): { message: string; code: string } {
  const data: any = err.response?.data
  let code = ''
  let message = ''
  if (data && typeof data === 'object') {
    code = data.code || data.error_code || ''
    const detail = data.detail ?? data.message ?? data.error
    if (typeof detail === 'string') message = detail
    else if (Array.isArray(detail)) {
      message = detail
        .map((d: any) => (typeof d === 'string' ? d : d?.msg || JSON.stringify(d)))
        .join('；')
    } else if (detail && typeof detail === 'object') {
      message = detail.message || JSON.stringify(detail)
    }
  } else if (typeof data === 'string') {
    message = data
  }
  if (!message) {
    if (err.code === 'ECONNABORTED') message = '请求超时，请稍后重试'
    else if (err.response) message = `请求失败（HTTP ${err.response.status}）`
    else message = '网络不可用，请检查网络后重试'
  }
  return { message, code }
}

export function normalizeError(err: unknown): ApiError {
  if (err instanceof ApiError) return err
  if (axios.isAxiosError(err)) {
    const status = err.response?.status || 0
    const { message, code } = extractDetail(err)
    return new ApiError(status, code, message)
  }
  const anyErr = err as any
  return new ApiError(0, anyErr?.code || '', anyErr?.message || '发生未知错误')
}

export function errorText(err: unknown): string {
  const e = normalizeError(err)
  if (e.code === 'token_expired' || e.code === 'unauthorized' || e.status === 401) {
    return '登录已过期，请重新登录'
  }
  if (e.code === 'forbidden' || e.status === 403) return '没有权限执行此操作'
  if (e.code === 'not_found' || e.status === 404) return '内容不存在或无权查看'
  if (e.code === 'quota_exhausted') return '今日次数已用完，请明天再试'
  if (e.code === 'rate_limited' || e.status === 429) return '操作太频繁，请稍后再试'
  if (e.code === 'budget_exhausted' || e.status === 503) return '服务今日额度已用尽，请明天再试'
  return e.message || '加载失败，请稍后重试'
}

export const http = axios.create({
  baseURL: undefined,
  timeout: 45000,
  headers: { Accept: 'application/json' }
})

http.interceptors.request.use((config) => {
  const token = getAccessToken()
  if (token) {
    config.headers = config.headers || ({} as any)
    ;(config.headers as any).Authorization = `Bearer ${token}`
  }
  return config
})

let refreshPromise: Promise<string | null> | null = null

/** 用 refresh_token 换新的 access_token；并发调用共享同一个请求。失败即清空登录态。 */
export function ensureFreshToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise
  const refreshToken = getRefreshToken()
  if (!refreshToken) return Promise.resolve(null)
  refreshPromise = axios
    .post(
      apiUrl('/auth/refresh'),
      { refresh_token: refreshToken },
      { headers: { 'Content-Type': 'application/json' }, timeout: 20000 }
    )
    .then((res) => {
      const data = res.data || {}
      if (!data.access_token) {
        clearAuth()
        return null
      }
      setTokens(data.access_token, data.refresh_token || refreshToken)
      return data.access_token as string
    })
    .catch(() => {
      clearAuth()
      return null
    })
    .finally(() => {
      refreshPromise = null
    })
  return refreshPromise
}

function redirectToLogin(): void {
  try {
    if (!window.location.hash.startsWith('#/login')) {
      window.location.hash = '#/login'
    }
  } catch {
    // ignore
  }
}

http.interceptors.response.use(
  (res) => res,
  async (error: AxiosError) => {
    const config = error.config as (AxiosRequestConfig & { __retried?: boolean }) | undefined
    if (
      error.response?.status === 401 &&
      config &&
      !config.__retried &&
      !!getRefreshToken()
    ) {
      config.__retried = true
      const token = await ensureFreshToken()
      if (token) {
        config.headers = config.headers || ({} as any)
        ;(config.headers as any).Authorization = `Bearer ${token}`
        return http.request(config)
      }
      redirectToLogin()
    }
    throw normalizeError(error)
  }
)

/** 便捷 JSON 请求封装（统一走 /api 前缀与错误归一） */
export async function getJson<T = any>(path: string, params?: Record<string, any>): Promise<T> {
  const res = await http.get(apiUrl(path), { params })
  return res.data as T
}

export async function postJson<T = any>(path: string, body?: any): Promise<T> {
  const res = await http.post(apiUrl(path), body ?? {})
  return res.data as T
}

export async function patchJson<T = any>(path: string, body?: any): Promise<T> {
  const res = await http.patch(apiUrl(path), body ?? {})
  return res.data as T
}

export async function deleteJson<T = any>(path: string): Promise<T> {
  const res = await http.delete(apiUrl(path))
  return res.data as T
}
