import axios from 'axios'
import { apiUrl } from './base'
import { deleteJson, getJson, http, patchJson, postJson } from './client'
import type { Attempt, Exercise, Invite, Job, Mistake, Textbook, TokenPair, User } from './types'
import {
  clearAuth,
  getRefreshToken,
  setMe as storeMe,
  setTokens
} from '@/stores/auth'

// ────────────────────────────── 公开配置 ──────────────────────────────

export const publicApi = {
  config(): Promise<{ app_name: string; feishu_app_id: string; public_base_url: string }> {
    return getJson('/public/config')
  }
}

// ────────────────────────────── 鉴权 ──────────────────────────────

export interface TokenResponse extends TokenPair {}

export const authApi = {
  async devLogin(payload: { open_id: string; name?: string; role?: string }): Promise<TokenResponse> {
    const data = await postJson<TokenResponse>('/auth/dev', payload)
    if (data?.access_token) setTokens(data.access_token, data.refresh_token)
    return data
  },
  async passwordLogin(payload: { username: string; password: string }): Promise<TokenResponse> {
    const data = await postJson<TokenResponse>('/auth/password', payload)
    if (data?.access_token) setTokens(data.access_token, data.refresh_token)
    return data
  },
  async feishuCallback(code: string, state?: string): Promise<TokenResponse> {
    const body: Record<string, any> = { code }
    if (state) body.state = state
    const data = await postJson<TokenResponse>('/auth/feishu/callback', body)
    if (data?.access_token) setTokens(data.access_token, data.refresh_token)
    return data
  },
  async feishuState(): Promise<{ state: string; expires_in: number }> {
    return getJson('/auth/feishu/state')
  },
  async refresh(refreshToken: string): Promise<TokenResponse> {
    const data = await postJson<TokenResponse>('/auth/refresh', { refresh_token: refreshToken })
    if (data?.access_token) setTokens(data.access_token, data.refresh_token)
    return data
  },
  async logout(): Promise<void> {
    const refreshToken = getRefreshToken()
    try {
      if (refreshToken) await postJson('/auth/logout', { refresh_token: refreshToken })
    } catch {
      // 后端不可达也要清本地登录态
    } finally {
      clearAuth()
    }
  },
  feishuLoginUrl(next = '/'): string {
    return apiUrl(`/auth/feishu/login?next=${encodeURIComponent(next)}`)
  }
}

// ────────────────────────────── 我 ──────────────────────────────

export const meApi = {
  async get(): Promise<any> {
    const data = await getJson('/me')
    storeMe(data)
    return data
  },
  update(body: { name?: string; grade?: string; edition?: string }): Promise<User> {
    return patchJson<User>('/me', body)
  }
}

// ────────────────────────────── 教材 / 任务 ──────────────────────────────

export const textbookApi = {
  list(params?: Record<string, any>): Promise<any> {
    return getJson('/textbooks', params)
  },
  get(id: number | string): Promise<Textbook> {
    return getJson<Textbook>(`/textbooks/${id}`)
  },
  uploadInit(body: {
    filename: string
    size: number
    sha256: string
    subject: string
    grade: string
    edition?: string
    volume?: string
    title: string
  }): Promise<{ upload_id: string; part_size?: number; parts?: any }> {
    return postJson('/textbooks/upload/init', body)
  },
  uploadPart(
    uploadId: string,
    part: number,
    chunk: Blob,
    onProgress?: (percent: number) => void
  ): Promise<any> {
    return http
      .put(apiUrl(`/textbooks/upload/${encodeURIComponent(uploadId)}/${part}`), chunk, {
        headers: { 'Content-Type': 'application/octet-stream' },
        timeout: 180000,
        onUploadProgress: (evt) => {
          if (evt.total) onProgress?.(Math.round((evt.loaded / evt.total) * 100))
        }
      })
      .then((res) => res.data)
  },
  uploadComplete(
    uploadId: string,
    parts: number,
    sha256?: string
  ): Promise<{ job_id: string | null; textbook?: Textbook }> {
    return postJson(`/textbooks/upload/${encodeURIComponent(uploadId)}/complete`, {
      parts,
      ...(sha256 ? { sha256 } : {})
    })
  },
  parse(id: number | string): Promise<any> {
    return postJson(`/textbooks/${id}/parse`)
  },
  retryPage(id: number | string, pageNo: number): Promise<any> {
    return postJson(`/textbooks/${id}/pages/${pageNo}/retry`)
  },
  remove(id: number | string): Promise<any> {
    return deleteJson(`/textbooks/${id}`)
  }
}

export const jobApi = {
  get(id: string): Promise<Job> {
    return getJson<Job>(`/jobs/${encodeURIComponent(id)}`)
  }
}

// ────────────────────────────── 作业 ──────────────────────────────

import type { Question } from './types'

export interface UploadProgress {
  loaded: number
  total: number
  percent: number
}

export const exerciseApi = {
  list(params?: { limit?: number; offset?: number }): Promise<any> {
    return getJson('/exercises', params)
  },
  get(id: number | string): Promise<Exercise> {
    return getJson<Exercise>(`/exercises/${id}`)
  },
  create(files: File[], onProgress?: (p: UploadProgress) => void): Promise<Exercise> {
    const form = new FormData()
    files.forEach((file) => form.append('files', file, file.name))
    return http
      .post(apiUrl('/exercises'), form, {
        timeout: 180000,
        onUploadProgress: (evt) => {
          const total = evt.total || 0
          onProgress?.({
            loaded: evt.loaded,
            total,
            percent: total ? Math.round((evt.loaded / total) * 100) : 0
          })
        }
      })
      .then((res) => res.data as Exercise)
  },
  ocr(id: number | string): Promise<{ ocr_text?: string; questions?: Question[]; [key: string]: any }> {
    return postJson(`/exercises/${id}/ocr`)
  },
  confirm(id: number | string, questions: Question[]): Promise<Exercise> {
    return postJson(`/exercises/${id}/confirm`, { questions })
  }
}

export const attemptApi = {
  get(id: number | string): Promise<Attempt> {
    return getJson<Attempt>(`/attempts/${id}`)
  },
  tts(id: number | string): Promise<{ audio_url?: string | null; text?: string }> {
    return postJson(`/attempts/${id}/tts`)
  }
}

// ────────────────────────────── 错题 / 学情 ──────────────────────────────

export const mistakeApi = {
  list(params?: { mastered?: boolean; kp_id?: number | string; limit?: number; offset?: number }): Promise<any> {
    return getJson('/mistakes', params)
  },
  reviewPlan(): Promise<any> {
    return getJson('/mistakes/review-plan')
  },
  review(id: number | string, result: 'again' | 'hard' | 'good' | 'easy'): Promise<any> {
    return postJson(`/mistakes/${id}/review`, { result })
  }
}

export const statsApi = {
  overview(): Promise<any> {
    return getJson('/stats/overview')
  },
  mastery(): Promise<any> {
    return getJson('/stats/mastery')
  }
}

// ────────────────────────────── 家长 ──────────────────────────────

export const parentApi = {
  children(): Promise<any> {
    return getJson('/parent/children')
  },
  bind(code: string): Promise<any> {
    return postJson('/parent/bind', { code })
  },
  childExercises(sid: number | string, params?: Record<string, any>): Promise<any> {
    return getJson(`/parent/children/${sid}/exercises`, params)
  },
  childMistakes(sid: number | string, params?: Record<string, any>): Promise<any> {
    return getJson(`/parent/children/${sid}/mistakes`, params)
  },
  childMastery(sid: number | string): Promise<any> {
    return getJson(`/parent/children/${sid}/mastery`)
  },
  childAttempt(sid: number | string, aid: number | string): Promise<any> {
    return getJson(`/parent/children/${sid}/attempts/${aid}`)
  },
  childWeekly(sid: number | string): Promise<any> {
    return getJson(`/parent/children/${sid}/weekly-report`)
  }
}

// ────────────────────────────── 邀请码 ──────────────────────────────

export const inviteApi = {
  create(body?: { student_id?: number | string }): Promise<Invite> {
    return postJson('/invites', body || {})
  },
  list(): Promise<any> {
    return getJson('/invites')
  }
}

// ────────────────────────────── 管理端 ──────────────────────────────

export const adminApi = {
  users(params?: { role?: string; q?: string; limit?: number; offset?: number }): Promise<any> {
    return getJson('/admin/users', params)
  },
  updateUser(id: number | string, body: Record<string, any>): Promise<User> {
    return patchJson(`/admin/users/${id}`, body)
  },
  createUser(body: {
    username: string
    password: string
    name?: string
    role: 'student' | 'parent' | 'admin'
    grade?: string | null
    edition?: string | null
    relation?: string | null
  }): Promise<User> {
    return postJson('/admin/users', body)
  },
  resetPassword(
    id: number | string,
    body: { password: string; username?: string }
  ): Promise<User> {
    return postJson(`/admin/users/${id}/password`, body)
  },
  stats(): Promise<any> {
    return getJson('/admin/stats')
  },
  usage(days = 30): Promise<any> {
    return getJson('/admin/usage', { days })
  },
  audit(limit = 50): Promise<any> {
    return getJson('/admin/audit', { limit })
  }
}

export { axios }
export type { Attempt, Exercise, Invite, Job, Mistake, Question, Textbook, TokenPair, User }
