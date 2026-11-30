import { fileURLToPath, URL } from 'node:url'
import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

// 本地开发：Vite dev server 代理 /api -> 后端（默认 http://127.0.0.1:8001）
// 生产：同源 /api，由 nginx 反代；一般不需要 VITE_API_BASE。
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [vue()],
    base: env.VITE_BASE_PATH || '/',
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url))
      }
    },
    server: {
      host: '0.0.0.0',
      port: 5173,
      proxy: {
        '/api': {
          target: env.VITE_API_PROXY || 'http://127.0.0.1:8001',
          changeOrigin: true
        }
      }
    },
    build: {
      target: 'es2019',
      chunkSizeWarningLimit: 1500
    },
    test: {
      environment: 'jsdom',
      include: ['src/tests/**/*.test.ts'],
      globals: false
    }
  }
})
