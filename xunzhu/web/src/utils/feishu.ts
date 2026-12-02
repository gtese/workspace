/**
 * 飞书 JS-SDK 免登工具。
 * - 动态加载官方 H5 JS-SDK（不把 SDK 打进产物）；
 * - 探测 window.tt；不可用时由调用方降级到 /login 手动登录，禁止自动循环；
 * - requestAuthCode 回调式 API 包成 Promise 并带超时。
 */

// 官方当前地址（旧地址 goofy/lark/op/h5-js-sdk-1.5.4.js 已 404）
const SDK_URL = 'https://lf-scm-cn.feishucdn.com/lark/op/h5-js-sdk-1.5.48.js'
const SDK_ATTR = 'data-feishu-sdk'

let loadPromise: Promise<void> | null = null

function sdkScriptExists(): HTMLScriptElement | null {
  return document.querySelector(`script[${SDK_ATTR}]`) as HTMLScriptElement | null
}

/** 动态加载 SDK；已存在 window.tt 时直接返回 */
export function loadFeishuSdk(timeout = 8000): Promise<void> {
  if (typeof window === 'undefined') return Promise.reject(new Error('非浏览器环境'))
  if (window.tt) return Promise.resolve()
  if (loadPromise) return loadPromise

  loadPromise = new Promise<void>((resolve, reject) => {
    const existing = sdkScriptExists()
    const script = existing || document.createElement('script')
    let settled = false
    const finish = (err?: Error) => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      if (err) {
        loadPromise = null
        reject(err)
      } else {
        resolve()
      }
    }
    const timer = window.setTimeout(() => finish(new Error('飞书 SDK 加载超时')), timeout)

    if (existing) {
      // 脚本可能已在加载中，用轮询兜底
      const start = Date.now()
      const poll = window.setInterval(() => {
        if (window.tt || window.h5sdk) {
          window.clearInterval(poll)
          finish()
        } else if (Date.now() - start > timeout) {
          window.clearInterval(poll)
          finish(new Error('飞书 SDK 不可用'))
        }
      }, 100)
      return
    }

    script.setAttribute(SDK_ATTR, '1')
    script.src = SDK_URL
    script.async = true
    script.onload = () => finish()
    script.onerror = () => finish(new Error('飞书 SDK 加载失败'))
    document.head.appendChild(script)
  })
  return loadPromise
}

/** 等待 h5sdk.ready 或 window.tt 出现（SDK 加载完成不等于 tt 已注入） */
export function waitForTt(timeout = 8000): Promise<any> {
  if (window.tt) return Promise.resolve(window.tt)
  return new Promise((resolve, reject) => {
    const start = Date.now()
    const h5sdk = window.h5sdk
    if (h5sdk && typeof h5sdk.ready === 'function') {
      try {
        h5sdk.ready(() => {
          if (window.tt) resolve(window.tt)
        })
      } catch {
        // 继续轮询
      }
    }
    const poll = window.setInterval(() => {
      if (window.tt) {
        window.clearInterval(poll)
        resolve(window.tt)
      } else if (Date.now() - start > timeout) {
        window.clearInterval(poll)
        reject(new Error('当前环境不可用飞书免登'))
      }
    }, 100)
  })
}

/** 调飞书授权拿一次性 code */
export function requestAuthCode(
  appId: string,
  timeout = 15000
): Promise<{ code: string; state?: string }> {
  return new Promise((resolve, reject) => {
    const tt = window.tt || (window.h5sdk && window.h5sdk.tt)
    if (!tt || typeof tt.requestAuthCode !== 'function') {
      reject(new Error('飞书 JS-SDK 未就绪'))
      return
    }
    let settled = false
    const timer = window.setTimeout(() => {
      if (!settled) {
        settled = true
        reject(new Error('飞书授权超时，请重试'))
      }
    }, timeout)
    try {
      tt.requestAuthCode({
        appId,
        onSuccess: (res: any) => {
          if (settled) return
          settled = true
          window.clearTimeout(timer)
          if (res && res.code) resolve({ code: res.code, state: res.state })
          else reject(new Error('未拿到飞书授权码'))
        },
        onFail: (err: any) => {
          if (settled) return
          settled = true
          window.clearTimeout(timer)
          const message =
            typeof err === 'string' ? err : err?.errMsg || err?.message || '飞书授权失败'
          reject(new Error(message))
        }
      })
    } catch (err: any) {
      settled = true
      window.clearTimeout(timer)
      reject(new Error(err?.message || '飞书授权调用失败'))
    }
  })
}

let runtimeAppId = ''

/** 运行时注入 appId（从 /api/public/config 读取），优先于构建期变量。 */
export function setFeishuAppId(appId: string): void {
  runtimeAppId = (appId || '').trim()
}

export function getFeishuAppId(): string {
  return (runtimeAppId || import.meta.env.VITE_FEISHU_APP_ID || '').trim()
}

/** 是否值得自动尝试飞书免登（在飞书 WebView 内且配置了 appId） */
export function canAttemptFeishuLogin(): boolean {
  return !!getFeishuAppId()
}

/** 仅用于登录页：每个浏览器会话最多自动尝试一次，避免死循环 */
const AUTO_KEY = 'xz.feishu.autoTried'

export function shouldAutoTryFeishu(): boolean {
  if (!canAttemptFeishuLogin()) return false
  try {
    if (sessionStorage.getItem(AUTO_KEY)) return false
    sessionStorage.setItem(AUTO_KEY, '1')
    return true
  } catch {
    return false
  }
}

export function resetFeishuAutoTry(): void {
  try {
    sessionStorage.removeItem(AUTO_KEY)
  } catch {
    // ignore
  }
}

export async function getFeishuCodeWithSdk(): Promise<{ code: string; state?: string }> {
  const appId = getFeishuAppId()
  if (!appId) throw new Error('未配置飞书应用 appId')
  await loadFeishuSdk()
  await waitForTt()
  return requestAuthCode(appId)
}

/** OAuth 跳转登录：不依赖 JS-SDK，SDK 不可用时的兜底。 */
export function startFeishuOAuth(next = '/'): void {
  window.location.href = `/api/auth/feishu/login?next=${encodeURIComponent(next)}`
}
