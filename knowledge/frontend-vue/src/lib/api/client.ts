/**
 * 标题: apiFetch - 带鉴权与 baseURL 的 fetch 封装（Vue 迁移版）
 *
 * Input:
 *  - path (string, required): 以 `/...` 开头的 v1 path，例如 `/user/info`
 *  - init (RequestInit, optional): fetch init
 *  - Context:
 *      - localStorage.token (string, optional): Authorization 头（RAGFlow 使用 raw token）
 *      - Env:
 *          - VITE_API_URL (string, optional, default="/v1"): API base URL（建议保持为 `/v1` 以命中 Vite proxy）
 *
 * Output:
 *  - return (Response): fetch response
 *
 * Why:
 *  - 对齐现有 Next 前端：默认走相对路径 `/v1`，开发时通过代理避免 CORS。
 *
 * References:
 *  - Fetch API - https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API
 *
 * Example:
 *  - apiFetch('/kb/list') -> GET /v1/kb/list
 */
export async function apiFetch(path: string, init?: RequestInit): Promise<Response> {
  const baseUrl = (import.meta.env.VITE_API_URL || '/v1').toString().trim().replace(/\/+$/, '')
  const token = typeof window !== 'undefined' ? window.localStorage.getItem('token') || '' : ''

  const headers: Record<string, string> = {
    ...(init?.headers as any),
  }
  if (!headers['Content-Type'] && init?.body && !(init.body instanceof FormData)) {
    headers['Content-Type'] = 'application/json'
  }
  if (token && !headers.Authorization) headers.Authorization = token

  return fetch(`${baseUrl}${path.startsWith('/') ? path : `/${path}`}`, {
    ...init,
    headers,
  })
}

export async function apiJson<T>(path: string, init?: RequestInit): Promise<T> {
  /**
   * 标题: apiJson - 发送请求并解析 RAGFlow 标准 JSON 响应
   *
   * Input:
   *  - path/init: 同 apiFetch
   *
   * Output:
   *  - return (T): `data.data` 字段（RAGFlow 约定）
   *
   * Why:
   *  - RAGFlow 大多数接口格式为 `{ code, data, message }`，其中业务数据在 `data`。
   */
  const resp = await apiFetch(path, init)
  const raw = await resp.text().catch(() => '')
  if (!resp.ok) throw new Error(raw || `HTTP ${resp.status}`)
  const parsed = raw ? (JSON.parse(raw) as any) : null
  if (parsed?.code && parsed.code !== 0) throw new Error(parsed?.message || 'API error')
  return (parsed as any)?.data as T
}






