/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<{}, {}, any>
  export default component
}

declare module 'katex/contrib/auto-render' {
  export interface AutoRenderOptions {
    delimiters?: Array<{ left: string; right: string; display?: boolean }>
    ignoredTags?: string[]
    ignoredClasses?: string[]
    trust?: boolean | ((context: any) => boolean)
    maxExpand?: number
    throwOnError?: boolean
    strict?: boolean | string | ((errorCode: string, errorMsg: string) => string)
    macros?: Record<string, string>
  }
  export default function renderMathInElement(
    elem: HTMLElement,
    options?: AutoRenderOptions
  ): void
}

interface ImportMetaEnv {
  readonly VITE_API_BASE?: string
  readonly VITE_API_PROXY?: string
  readonly VITE_FEISHU_APP_ID?: string
  readonly VITE_BASE_PATH?: string
}

interface ImportMeta {
  readonly env: ImportMetaEnv
}

interface Window {
  tt?: {
    requestAuthCode?: (opts: {
      appId?: string
      onSuccess?: (res: { code?: string; state?: string }) => void
      onFail?: (err: any) => void
    }) => void
    ready?: (cb: () => void) => void
    error?: (cb: (err: any) => void) => void
    [key: string]: any
  }
  h5sdk?: any
  lark?: any
}
