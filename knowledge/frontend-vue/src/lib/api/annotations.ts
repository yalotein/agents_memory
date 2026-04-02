import { apiFetch, apiJson } from './client'

export type RagflowAnnotationType = 'highlight' | 'comment'

export type RagflowAnnotation = {
  id: string
  type: RagflowAnnotationType
  color?: string
  text?: string
  content?: string
  page?: number
  positions?: any[]
  user_id?: string
}

export type RagflowAnnotationListResult = {
  total: number
  annotations: RagflowAnnotation[]
}

/**
 * 标题: createAnnotation - 创建文档批注（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/document/annotations
 */
export async function createAnnotation(params: {
  docId: string
  type: RagflowAnnotationType
  color?: string
  text?: string
  content?: string
  page?: number
  positions?: any[]
}): Promise<{ id: string }> {
  const docId = String(params.docId || '').trim()
  if (!docId) throw new Error('docId is required')
  const type = String(params.type || '').trim() as RagflowAnnotationType
  if (type !== 'highlight' && type !== 'comment') throw new Error('type must be "highlight" or "comment"')
  const out = await apiJson<{ id: string }>('/document/annotations', {
    method: 'POST',
    body: JSON.stringify({
      doc_id: docId,
      type,
      ...(params.color ? { color: params.color } : {}),
      ...(params.text ? { text: params.text } : {}),
      ...(params.content ? { content: params.content } : {}),
      ...(typeof params.page === 'number' ? { page: params.page } : {}),
      ...(Array.isArray(params.positions) ? { positions: params.positions } : {}),
    }),
  })
  const id = String((out as any)?.id ?? '')
  if (!id) throw new Error('Create annotation failed (missing id)')
  return { id }
}

/**
 * 标题: listAnnotations - 列出某文档批注（Vue 迁移版）
 *
 * Calls:
 *  - GET /v1/document/annotations?doc_id=...&page=...&page_size=...
 */
export async function listAnnotations(params: {
  docId: string
  page?: number
  pageSize?: number
}): Promise<RagflowAnnotationListResult> {
  const docId = String(params.docId || '').trim()
  if (!docId) throw new Error('docId is required')
  const page = Math.max(1, Number(params.page ?? 1) || 1)
  const pageSize = Math.min(1000, Math.max(1, Number(params.pageSize ?? 100) || 100))
  return apiJson<RagflowAnnotationListResult>(
    `/document/annotations?doc_id=${encodeURIComponent(docId)}&page=${page}&page_size=${pageSize}`,
  )
}

/**
 * 标题: updateAnnotation - 更新批注（Vue 迁移版）
 *
 * Calls:
 *  - PUT /v1/document/annotations/:annotation_id
 */
export async function updateAnnotation(params: {
  annotationId: string
  docId: string
  type?: RagflowAnnotationType
  color?: string
  text?: string
  content?: string
  page?: number
  positions?: any[]
}): Promise<boolean> {
  const annotationId = String(params.annotationId || '').trim()
  const docId = String(params.docId || '').trim()
  if (!annotationId) throw new Error('annotationId is required')
  if (!docId) throw new Error('docId is required')
  const payload: Record<string, any> = { doc_id: docId }
  if (params.type) payload.type = params.type
  if (typeof params.color === 'string') payload.color = params.color
  if (typeof params.text === 'string') payload.text = params.text
  if (typeof params.content === 'string') payload.content = params.content
  if (typeof params.page === 'number') payload.page = params.page
  if (Array.isArray(params.positions)) payload.positions = params.positions
  const ok = await apiJson<any>(`/document/annotations/${encodeURIComponent(annotationId)}`, {
    method: 'PUT',
    body: JSON.stringify(payload),
  })
  return Boolean(ok)
}

/**
 * 标题: deleteAnnotation - 删除批注（Vue 迁移版）
 *
 * Calls:
 *  - DELETE /v1/document/annotations/:annotation_id
 */
export async function deleteAnnotation(params: { annotationId: string; docId: string }): Promise<boolean> {
  const annotationId = String(params.annotationId || '').trim()
  const docId = String(params.docId || '').trim()
  if (!annotationId) throw new Error('annotationId is required')
  if (!docId) throw new Error('docId is required')
  const resp = await apiFetch(`/document/annotations/${encodeURIComponent(annotationId)}`, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ doc_id: docId }),
  })
  const raw = await resp.text().catch(() => '')
  if (!resp.ok) throw new Error(raw || `HTTP ${resp.status}`)
  const parsed = raw ? (JSON.parse(raw) as any) : null
  if (parsed?.code && parsed.code !== 0) throw new Error(parsed?.message || 'Delete annotation failed')
  return Boolean(parsed?.data)
}






