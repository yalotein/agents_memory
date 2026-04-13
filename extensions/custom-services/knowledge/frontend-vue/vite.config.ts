import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

/**
 * 标题: Vite Dev Proxy - 转发 `/v1/*` 到 RAGFlow 后端（开发环境）
 *
 * Input:
 *  - Env:
 *      - VITE_BACKEND_ORIGIN (string, optional, default="http://127.0.0.1:9380")
 *      - VITE_API_URL (string, optional, default="/v1"): 前端请求的 API base（通常保持为 "/v1" 以命中代理）
 *
 * Output:
 *  - side effects:
 *      - dev server proxy: `/v1/*` -> `${VITE_BACKEND_ORIGIN}/v1/*`
 *
 * Why:
 *  - 对齐 Next.js 前端的 rewrites 行为：本地开发无需处理 CORS，前端统一用相对路径 `/v1/*` 调后端。
 *
 * References:
 *  - Vite server proxy - https://vite.dev/config/server-options#server-proxy
 */
export default defineConfig(() => {
  const backendOrigin = (process.env.VITE_BACKEND_ORIGIN || 'http://127.0.0.1:9380').trim()
  return {
    plugins: [vue()],
    server: {
      port: Number(process.env.VITE_PORT || 3001),
      proxy: {
        '/v1': {
          target: backendOrigin,
          changeOrigin: true,
        },
      },
    },
  }
})







