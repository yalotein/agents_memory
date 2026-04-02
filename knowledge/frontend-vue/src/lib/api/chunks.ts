import { apiJson } from './client'

export type RagflowChunkListItem = {
  chunk_id: string
  doc_id: string
  docnm_kwd?: string
  content_with_weight?: string
  important_kwd?: string[]
  question_kwd?: string[]
  image_id?: string
  available_int?: number
  positions?: any[]
}

export type RagflowChunkListResult = {
  total: number
  chunks: RagflowChunkListItem[]
  doc?: any
}

/**
 * 标题: listChunks - 按文档列出 chunks（Vue 迁移版）
 *
 * Input:
 *  - docId (string, required)
 *  - page/size/keywords/availableInt: 过滤与分页
 *
 * Output:
 *  - return (RagflowChunkListResult): {total, chunks, doc}
 *
 * Calls:
 *  - POST /v1/chunk/list
 */
export async function listChunks(params: {
  docId: string
  page?: number
  size?: number
  keywords?: string
  availableInt?: 0 | 1
}): Promise<RagflowChunkListResult> {
  const docId = String(params.docId || '').trim()
  if (!docId) throw new Error('docId is required')
  const page = Math.max(1, Number(params.page ?? 1) || 1)
  const size = Math.min(200, Math.max(1, Number(params.size ?? 30) || 30))
  const payload: Record<string, any> = { doc_id: docId, page, size }
  if (typeof params.keywords === 'string' && params.keywords.trim()) payload.keywords = params.keywords.trim()
  if (typeof params.availableInt === 'number') payload.available_int = params.availableInt
  return apiJson<RagflowChunkListResult>('/chunk/list', { method: 'POST', body: JSON.stringify(payload) })
}

/**
 * 标题: updateChunk - 更新 chunk 内容（Vue 迁移版）
 *
 * Input:
 *  - docId/chunkId/contentWithWeight (required)
 *
 * Output:
 *  - return (boolean)
 *
 * Calls:
 *  - POST /v1/chunk/set
 */
export async function updateChunk(params: {
  docId: string
  chunkId: string
  contentWithWeight: string
  importantKwd?: string[]
  questionKwd?: string[]
}): Promise<boolean> {
  const docId = String(params.docId || '').trim()
  const chunkId = String(params.chunkId || '').trim()
  const content = String(params.contentWithWeight || '')
  if (!docId) throw new Error('docId is required')
  if (!chunkId) throw new Error('chunkId is required')
  if (!content.trim()) throw new Error('contentWithWeight is required')

  const payload: Record<string, any> = { doc_id: docId, chunk_id: chunkId, content_with_weight: content }
  if (Array.isArray(params.importantKwd)) payload.important_kwd = params.importantKwd
  if (Array.isArray(params.questionKwd)) payload.question_kwd = params.questionKwd
  const ok = await apiJson<any>('/chunk/set', { method: 'POST', body: JSON.stringify(payload) })
  return Boolean(ok)
}






