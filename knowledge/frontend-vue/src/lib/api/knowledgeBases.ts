import { apiJson } from './client'

export type KnowledgeBase = {
  id: string
  name: string
  description?: string
  documentCount?: number
}

function mapKb(kb: any): KnowledgeBase {
  return {
    id: String(kb?.id ?? kb?.kb_id ?? ''),
    name: String(kb?.name ?? ''),
    description: String(kb?.description ?? ''),
    documentCount: Number(kb?.doc_num ?? kb?.doc_count ?? 0),
  }
}

/**
 * 标题: getKnowledgeBases - 获取知识库列表（Vue 迁移版）
 *
 * Output:
 *  - return (KnowledgeBase[])
 *
 * Calls:
 *  - POST /v1/kb/list?page=1&page_size=1000
 */
export async function getKnowledgeBases(): Promise<KnowledgeBase[]> {
  const data = await apiJson<{ kbs: any[] }>('/kb/list?page=1&page_size=1000', {
    method: 'POST',
    body: JSON.stringify({}),
  })
  const kbs = (data as any)?.kbs ?? []
  return kbs.map(mapKb)
}

/**
 * 标题: getKnowledgeBase - 获取知识库详情（Vue 迁移版）
 *
 * Input:
 *  - id (string, required): kb_id
 *
 * Output:
 *  - return (KnowledgeBase)
 *
 * Calls:
 *  - GET /v1/kb/detail?kb_id=...
 */
export async function getKnowledgeBase(id: string): Promise<KnowledgeBase> {
  const data = await apiJson<any>(`/kb/detail?kb_id=${encodeURIComponent(String(id))}`)
  return mapKb(data)
}

/**
 * 标题: createKnowledgeBase - 创建知识库（Vue 迁移版）
 *
 * Input:
 *  - name (string, required)
 *  - description (string, optional)
 *
 * Output:
 *  - return (KnowledgeBase): 创建后的详情（通过 detail 拉取）
 *
 * Calls:
 *  - POST /v1/kb/create
 *  - GET /v1/kb/detail
 */
export async function createKnowledgeBase(params: { name: string; description?: string }): Promise<KnowledgeBase> {
  const out = await apiJson<{ kb_id: string }>('/kb/create', {
    method: 'POST',
    body: JSON.stringify({ name: params.name, description: params.description || '' }),
  })
  const kbId = String((out as any)?.kb_id ?? '')
  if (!kbId) throw new Error('Create knowledge base failed (missing kb_id)')
  return getKnowledgeBase(kbId)
}

/**
 * 标题: updateKnowledgeBase - 更新知识库（Vue 迁移版）
 *
 * Input:
 *  - id (string, required): kb_id
 *  - patch (partial): {name?, description?}
 *
 * Output:
 *  - return (KnowledgeBase): 更新后的详情
 *
 * Why:
 *  - /v1/kb/update 需要 parser_id；这里先通过 detail 获取现有 parser_id 以兼容后端校验。
 *
 * Calls:
 *  - GET /v1/kb/detail
 *  - POST /v1/kb/update
 */
export async function updateKnowledgeBase(id: string, patch: Partial<KnowledgeBase>): Promise<KnowledgeBase> {
  const current = await apiJson<any>(`/kb/detail?kb_id=${encodeURIComponent(String(id))}`)
  await apiJson<boolean>('/kb/update', {
    method: 'POST',
    body: JSON.stringify({
      kb_id: String(id),
      name: patch.name ?? String(current?.name ?? ''),
      description: patch.description ?? String(current?.description ?? ''),
      parser_id: String(current?.parser_id ?? 'naive'),
    }),
  })
  return getKnowledgeBase(id)
}

/**
 * 标题: deleteKnowledgeBase - 删除知识库（Vue 迁移版）
 *
 * Input:
 *  - id (string, required): kb_id
 *
 * Output:
 *  - return void
 *
 * Calls:
 *  - POST /v1/kb/rm
 */
export async function deleteKnowledgeBase(id: string): Promise<void> {
  await apiJson<boolean>('/kb/rm', { method: 'POST', body: JSON.stringify({ kb_id: String(id) }) })
}



