import { computed, reactive } from 'vue'

export interface AuthUser {
  id?: number | string
  name?: string
  role?: 'student' | 'parent' | 'admin' | string
  grade?: string
  edition?: string
  [key: string]: any
}

interface AuthState {
  accessToken: string
  refreshToken: string
  user: AuthUser | null
  children: AuthUser[]
  unreadMistakes: number
  loaded: boolean
}

const STORAGE_KEY = 'xz.auth.v1'

function readStorage(): Partial<AuthState> {
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return {}
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' ? parsed : {}
  } catch {
    return {}
  }
}

const saved = readStorage()

export const authState = reactive<AuthState>({
  accessToken: typeof saved.accessToken === 'string' ? saved.accessToken : '',
  refreshToken: typeof saved.refreshToken === 'string' ? saved.refreshToken : '',
  user: saved.user || null,
  children: Array.isArray(saved.children) ? saved.children : [],
  unreadMistakes: Number(saved.unreadMistakes || 0),
  loaded: !!saved.user
})

export const isAuthed = computed(() => !!authState.accessToken)
export const currentRole = computed(() => (authState.user?.role as string) || '')
export const isStudent = computed(() => currentRole.value === 'student')
export const isParent = computed(() => currentRole.value === 'parent')
export const isAdmin = computed(() => currentRole.value === 'admin')

function persist(): void {
  try {
    localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        accessToken: authState.accessToken,
        refreshToken: authState.refreshToken,
        user: authState.user,
        children: authState.children,
        unreadMistakes: authState.unreadMistakes
      })
    )
  } catch {
    // 隐私模式/配额满时忽略，仅影响刷新后的免登体验
  }
}

export function getAccessToken(): string {
  return authState.accessToken
}

export function getRefreshToken(): string {
  return authState.refreshToken
}

export function setTokens(accessToken: string, refreshToken: string): void {
  authState.accessToken = accessToken || ''
  if (refreshToken) authState.refreshToken = refreshToken
  persist()
}

/** /me 返回 { user, children, unread_mistakes } */
export function setMe(payload: any): void {
  if (!payload) return
  const user = payload.user || payload
  authState.user = user && typeof user === 'object' ? user : null
  authState.children = Array.isArray(payload.children) ? payload.children : []
  const unread =
    payload.unread_mistakes ??
    payload.unreadMistakes ??
    (user && (user.unread_mistakes ?? user.unreadMistakes))
  if (unread !== undefined && unread !== null) authState.unreadMistakes = Number(unread) || 0
  authState.loaded = true
  persist()
}

export function setUnreadMistakes(count: number): void {
  authState.unreadMistakes = Number(count) || 0
  persist()
}

export function clearAuth(): void {
  authState.accessToken = ''
  authState.refreshToken = ''
  authState.user = null
  authState.children = []
  authState.unreadMistakes = 0
  authState.loaded = false
  try {
    localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}

export function roleHome(role?: string | null): string {
  if (role === 'parent') return '/parent'
  if (role === 'admin') return '/admin'
  return '/'
}

export function displayName(user?: AuthUser | null): string {
  if (!user) return '同学'
  return user.name || user.nickname || user.real_name || '同学'
}

export function roleLabel(role?: string | null): string {
  if (role === 'parent') return '家长'
  if (role === 'admin') return '管理员'
  return '学生'
}

/** 飞书 WebView 判断（不保证 JS-SDK 一定可用，仍需探测 window.tt） */
export function isFeishuWebView(): boolean {
  try {
    return /feishu|lark/i.test(navigator.userAgent || '')
  } catch {
    return false
  }
}
