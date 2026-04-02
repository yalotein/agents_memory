import { apiFetch, apiJson } from './client'

export type RagflowDocumentInfo = {
  id: string
  kb_id?: string
  name?: string
  run?: string | number
  status?: string | number
  progress?: number
  progress_msg?: string
  chunk_num?: number
}

export type ChatDocument = {
  id: string
  name: string
  knowledgeBaseId: string
  knowledgeBaseName?: string
  // Status fields from backend `/v1/document/list` and `/v1/document/infos`
  run?: string | number
  status?: string | number
  chunk_num?: number
  progress?: number
  progress_msg?: string
}

/**
 * 标题: listAllDocuments - 拉取所有知识库下的文档列表（Vue 迁移版）
 *
 * Input:
 *  - keyword (string, optional): 模糊搜索
 *
 * Output:
 *  - return (ChatDocument[])
 *
 * Why:
 *  - RAGFlow `/document/list` 需要 kb_id；为了 multi-scope UI，需要聚合所有 kb 的文档。
 *
 * Calls:
 *  - POST /v1/kb/list
 *  - POST /v1/document/list?kb_id=...
 */
export async function listAllDocuments(params?: { keyword?: string }): Promise<ChatDocument[]> {
  const kbList = await apiJson<{ kbs: Array<{ id: string; name?: string }> }>(
    '/kb/list?page=1&page_size=1000',
    { method: 'POST', body: JSON.stringify({}) },
  )
  const kbs = (kbList as any)?.kbs ?? []
  const keyword = params?.keyword ?? ''
  const docs: ChatDocument[] = []
  for (const kb of kbs) {
    const kbId = String(kb?.id ?? '')
    if (!kbId) continue
    const kbName = String(kb?.name ?? '')
    const data = await apiJson<{ docs: any[] }>(
      `/document/list?kb_id=${encodeURIComponent(kbId)}&page=1&page_size=500&keywords=${encodeURIComponent(keyword)}`,
      { method: 'POST', body: JSON.stringify({ run_status: [], types: [], suffix: [] }) },
    )
    const items = ((data as any)?.docs ?? []).map((d: any) => ({
      id: String(d?.id ?? ''),
      name: String(d?.name ?? ''),
      knowledgeBaseId: String(d?.kb_id ?? kbId),
      knowledgeBaseName: kbName,
      run: d?.run,
      status: d?.status,
      chunk_num: typeof d?.chunk_num === 'number' ? d.chunk_num : Number(d?.chunk_num ?? 0),
      progress: typeof d?.progress === 'number' ? d.progress : Number(d?.progress ?? 0),
      progress_msg: typeof d?.progress_msg === 'string' ? d.progress_msg : String(d?.progress_msg ?? ''),
    }))
    docs.push(...items.filter((d: any) => d.id))
  }
  return docs
}

/**
 * 标题: listDocumentsByKb - 获取某知识库下的文档列表（Vue 迁移版）
 *
 * Input:
 *  - kbId (string, required)
 *  - keyword (string, optional)
 *
 * Output:
 *  - return (ChatDocument[])
 *
 * Calls:
 *  - POST /v1/document/list?kb_id=...&page=...&page_size=...&keywords=...
 */
export async function listDocumentsByKb(params: { kbId: string; keyword?: string }): Promise<ChatDocument[]> {
  const kbId = String(params.kbId || '').trim()
  if (!kbId) throw new Error('kbId is required')
  const keyword = params.keyword ?? ''
  const data = await apiJson<{ docs: any[] }>(
    `/document/list?kb_id=${encodeURIComponent(kbId)}&page=1&page_size=500&keywords=${encodeURIComponent(keyword)}`,
    { method: 'POST', body: JSON.stringify({ run_status: [], types: [], suffix: [] }) },
  )
  return ((data as any)?.docs ?? []).map((d: any) => ({
    id: String(d?.id ?? ''),
    name: String(d?.name ?? ''),
    knowledgeBaseId: String(d?.kb_id ?? kbId),
    knowledgeBaseName: '',
    run: d?.run,
    status: d?.status,
    chunk_num: typeof d?.chunk_num === 'number' ? d.chunk_num : Number(d?.chunk_num ?? 0),
    progress: typeof d?.progress === 'number' ? d.progress : Number(d?.progress ?? 0),
    progress_msg: typeof d?.progress_msg === 'string' ? d.progress_msg : String(d?.progress_msg ?? ''),
  }))
}

/**
 * 标题: getDocument - 获取单个文档基础信息（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/document/infos
 */
export async function getDocument(id: string): Promise<RagflowDocumentInfo | null> {
  const docId = String(id || '').trim()
  if (!docId) throw new Error('id is required')
  const infos = await getDocumentInfos([docId])
  return infos?.[0] ? (infos[0] as any) : null
}

/**
 * 标题: getDocumentInfos - 批量获取文档解析/建索引状态（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/document/infos {doc_ids:[]}
 */
export async function getDocumentInfos(docIds: string[]): Promise<RagflowDocumentInfo[]> {
  if (!docIds?.length) throw new Error('docIds is required')
  return apiJson<any[]>('/document/infos', {
    method: 'POST',
    body: JSON.stringify({ doc_ids: docIds }),
  }) as any
}

/**
 * 标题: triggerDocumentRun - 触发文档解析/切分/向量建索引（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/document/run
 */
export async function triggerDocumentRun(params: { docIds: string[]; run?: 'running' | string }): Promise<boolean> {
  if (!params.docIds?.length) throw new Error('docIds is required')
  // RAGFlow backend expects numeric run status:
  // - "1" => RUNNING, "2" => CANCEL, "3" => DONE
  // Some legacy/frontends used text "running"; map it to "1" to avoid corrupting doc.run.
  const rawRun = String(params.run ?? '1').trim()
  const run =
    rawRun.toLowerCase() === 'running'
      ? '1'
      : rawRun.toLowerCase() === 'cancel'
        ? '2'
        : rawRun.toLowerCase() === 'done'
          ? '3'
          : rawRun || '1'
  const ok = await apiJson<boolean>('/document/run', {
    method: 'POST',
    body: JSON.stringify({ doc_ids: params.docIds, run }),
  })
  return Boolean(ok)
}

function isReady(info: RagflowDocumentInfo): boolean {
  // Ready means: run=="3" && status=="1" && chunk_num>0
  const run = String((info as any)?.run ?? '')
  const status = String((info as any)?.status ?? '')
  const chunkNum = Number((info as any)?.chunk_num ?? 0)
  return run === '3' && status === '1' && chunkNum > 0
}

/**
 * 标题: waitForDocumentsIndexed - 轮询等待文档完成建索引（Vue 迁移版）
 *
 * Input:
 *  - docIds (string[], required)
 *  - timeoutMs/intervalMs/onTick: 轮询配置
 *
 * Output:
 *  - return (RagflowDocumentInfo[]): 最终快照
 *
 * Errors:
 *  - Error: 超时仍未满足 ready 条件
 */
export async function waitForDocumentsIndexed(params: {
  docIds: string[]
  timeoutMs?: number
  intervalMs?: number
  onTick?: (snapshot: RagflowDocumentInfo[]) => void
}): Promise<RagflowDocumentInfo[]> {
  const timeoutMs = params.timeoutMs ?? 120000
  const intervalMs = params.intervalMs ?? 3000
  const start = Date.now()

  while (true) {
    const snap = await getDocumentInfos(params.docIds)
    params.onTick?.(snap)
    const byId: Record<string, RagflowDocumentInfo> = {}
    for (const s of snap) {
      const id = String((s as any)?.id ?? '')
      if (id) byId[id] = s
    }
    const allOk = params.docIds.every((id) => (byId[id] ? isReady(byId[id]) : false))
    if (allOk) return snap
    if (Date.now() - start > timeoutMs) {
      throw new Error('等待文档建索引超时（chunk 尚未就绪）')
    }
    await new Promise((r) => setTimeout(r, intervalMs))
  }
}

/**
 * 标题: uploadDocument - 上传文档到指定知识库（Vue 迁移版）
 *
 * Input:
 *  - kbId (string, required)
 *  - file (File, required)
 *
 * Output:
 *  - return (RagflowDocumentInfo): 后端返回的首个 doc 信息
 *
 * Calls:
 *  - POST /v1/document/upload (multipart/form-data)
 */
export async function uploadDocument(params: { kbId: string; file: File }): Promise<RagflowDocumentInfo> {
  const kbId = String(params.kbId || '').trim()
  if (!kbId) throw new Error('kbId is required')
  if (!params.file) throw new Error('file is required')
  const fd = new FormData()
  fd.append('kb_id', kbId)
  fd.append('file', params.file)
  const resp = await apiFetch('/document/upload', { method: 'POST', body: fd })
  const raw = await resp.text().catch(() => '')
  if (!resp.ok) throw new Error(raw || `HTTP ${resp.status}`)
  const parsed = raw ? (JSON.parse(raw) as any) : null
  if (parsed?.code && parsed.code !== 0) throw new Error(parsed?.message || 'Upload failed')
  const first = Array.isArray(parsed?.data) ? parsed.data[0] : null
  if (!first) throw new Error(parsed?.message || 'Upload failed (empty result)')
  return first as RagflowDocumentInfo
}

/**
 * 标题: renameDocument - 重命名文档（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/document/rename
 */
export async function renameDocument(params: { docId: string; name: string }): Promise<boolean> {
  const docId = String(params.docId || '').trim()
  const name = String(params.name || '').trim()
  if (!docId) throw new Error('docId is required')
  if (!name) throw new Error('name is required')
  await apiJson<boolean>('/document/rename', { method: 'POST', body: JSON.stringify({ doc_id: docId, name }) })
  return true
}

/**
 * 标题: deleteDocuments - 删除文档（Vue 迁移版）
 *
 * Calls:
 *  - POST /v1/document/rm
 *      - Body: { doc_id: string | string[] }
 *      - Note: 后端接口字段名为 `doc_id`（可为 list），不是 `doc_ids`
 */
export async function deleteDocuments(docIds: string[]): Promise<boolean> {
  const ids = (docIds || []).map((x) => String(x || '').trim()).filter(Boolean)
  if (!ids.length) return true
  // Backend `document_app.py#/rm` requires `doc_id` (string or list).
  // Some earlier clients mistakenly used `doc_ids`; keep a fallback for compatibility.
  try {
    await apiJson<boolean>('/document/rm', { method: 'POST', body: JSON.stringify({ doc_id: ids }) })
  } catch (e) {
    await apiJson<boolean>('/document/rm', { method: 'POST', body: JSON.stringify({ doc_ids: ids }) })
  }
  return true
}

/**
 * 标题: downloadDocument - 下载文档原始文件（Vue 迁移版）
 *
 * Calls:
 *  - GET /v1/document/get/:id
 */
export async function downloadDocument(docId: string): Promise<Blob> {
  const id = String(docId || '').trim()
  if (!id) throw new Error('docId is required')
  const resp = await apiFetch(`/document/get/${encodeURIComponent(id)}`, { method: 'GET' })
  if (!resp.ok) {
    const text = await resp.text().catch(() => '')
    throw new Error(text || `HTTP ${resp.status}`)
  }
  return resp.blob()
}



