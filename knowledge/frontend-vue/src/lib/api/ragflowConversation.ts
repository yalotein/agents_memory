import { apiJson } from './client'

export type RagflowChatMessage = {
  id: string
  role: 'system' | 'user' | 'assistant'
  content: string
}

export type RagflowConversation = {
  id: string
  dialog_id: string
  name: string
  message: Array<{ role: string; content: string; id?: string }>
  update_time?: number | string
  create_time?: number | string
}

export type RagflowDialog = {
  id: string
  name: string
  kb_ids?: string[]
  prompt_config?: Record<string, unknown>
}

export type RagflowReference = {
  chunks?: Array<Record<string, any>>
  doc_aggs?: Array<Record<string, any>>
}

const DIRECT_DIALOG_ID_KEY = 'knowledge:direct:dialog_id'
const MULTI_DIALOG_ID_KEY = 'knowledge:multi:dialog_id'
const kbDialogPromises: Record<string, Promise<string> | null> = {}
const dialogUpgraded: Record<string, boolean> = {}

function buildPromptConfig(params: { prologue: string; includeKnowledge: boolean }) {
  /**
   * 标题: buildPromptConfig - 构造 dialog.prompt_config（显式注入 {knowledge}，且避免 0 召回时直接返回固定空回复）
   *
   * Input:
   *  - prologue (string, required): 对话开场白
   *  - includeKnowledge (boolean, required): 是否在 system prompt 注入 `{knowledge}`（用于 RAG grounding）
   *
   * Output:
   *  - return (object): prompt_config
   *
   * Why:
   *  - 后端检索到的 chunks 会被拼成 `knowledge` 字段，并通过 `prompt_config.system.format(**kwargs)` 注入 system prompt；
   *    若 system prompt 不包含 `{knowledge}`，LLM 将看不到召回内容，看起来就像“完全没读文档”。
   *  - 后端 `DialogService.chat` 在 “未召回任何 chunks” 且 `empty_response` 非空时，会直接返回 empty_response，
   *    不再调用 LLM（见 `api/db/services/dialog_service.py`）。
   *  - 对于泛化问题（不一定在文档中出现），我们仍希望 LLM 给出通用建议，因此将 `empty_response` 设为空字符串。
   *
   * References:
   *  - RAGFlow backend: `api/db/services/dialog_service.py` empty_response fast-path
   *
   * Example:
   *  - 输入: {prologue:"你好"} -> 输出: {system,prologue,parameters,empty_response:"",quote:true}
   */
  const knowledgeBlock = params.includeKnowledge
    ? '\n\n### Knowledge (from selected knowledge bases/documents)\n{knowledge}\n'
    : ''
  return {
    system:
      `You are a helpful assistant. Ground your answer in the provided knowledge when relevant. If no relevant knowledge is found, answer with general best-effort guidance and clearly state it is based on general knowledge.` +
      knowledgeBlock,
    prologue: params.prologue,
    parameters: [{ key: 'knowledge', optional: true }],
    empty_response: '',
    quote: true,
  }
}

function uuid32(): string {
  /**
   * 标题: uuid32 - 生成 32 位 hex id（兼容 RAGFlow 的主键格式）
   *
   * Input: 无
   *
   * Output:
   *  - return (string): 32 hex chars
   *
   * Why:
   *  - RAGFlow DB 主键多使用 Python uuid.hex（32 字符）；带 '-' 的 UUID 可能导致写库异常。
   */
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return (crypto as any).randomUUID().replace(/-/g, '')
  }
  const bytes = new Uint8Array(16)
  if (typeof crypto !== 'undefined' && 'getRandomValues' in crypto) {
    ;(crypto as any).getRandomValues(bytes)
  } else {
    for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256)
  }
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('')
}

function getCachedDialogId(key: string): string | null {
  if (typeof window === 'undefined') return null
  return window.localStorage.getItem(key)
}

async function createDialog(params: { name: string; prologue: string }): Promise<RagflowDialog> {
  /**
   * 标题: createDialog - 创建一个 dialog（多轮会话的模型/提示词配置载体）
   *
   * Input:
   *  - name (string, required)
   *  - prologue (string, required)
   *
   * Output:
   *  - return (RagflowDialog)
   *
   * Why:
   *  - `/v1/conversation/completion` 依赖 conversation_id + dialog_id；dialog 承载系统提示词与模型参数。
   *
   * Calls:
   *  - POST /v1/dialog/set
   */
  // Default to "no knowledge" for direct chat; multi chat uses a separate call path with knowledge injection.
  const prompt_config = buildPromptConfig({ prologue: params.prologue, includeKnowledge: false })
  return apiJson<RagflowDialog>('/dialog/set', {
    method: 'POST',
    body: JSON.stringify({
      name: params.name,
      kb_ids: [],
      prompt_config,
    }),
  })
}

export async function createKbDialog(params: { kbId: string; kbName?: string }): Promise<RagflowDialog> {
  /**
   * 标题: createKbDialog - 为单知识库对话创建 dialog（绑定 kb_id）（Vue 迁移版）
   *
   * Input:
   *  - kbId (string, required)
   *  - kbName (string, optional)
   *
   * Output:
   *  - return (RagflowDialog)
   *
   * Why:
   *  - `/v1/conversation/completion` 的检索范围来自 dialog.kb_ids，因此单 KB 对话需要绑定 kb_id 的 dialog。
   *
   * Calls:
   *  - POST /v1/dialog/set
   */
  const prompt_config = buildPromptConfig({
    prologue: '你好！我会基于当前知识库为你解答问题。你想了解什么？',
    includeKnowledge: true,
  })
  return apiJson<RagflowDialog>('/dialog/set', {
    method: 'POST',
    body: JSON.stringify({
      name: params.kbName ? `KB: ${params.kbName}` : 'KB Chat',
      kb_ids: [params.kbId],
      prompt_config,
    }),
  })
}

async function upgradeDialogEmptyResponseIfNeeded(params: { dialogId: string; kbIds: string[]; prologue: string }) {
  /**
   * 标题: upgradeDialogEmptyResponseIfNeeded - 升级已缓存 dialog 的 prompt_config（去掉固定 empty_response）
   *
   * Input:
   *  - dialogId (string, required)
   *  - kbIds (string[], required)
   *  - prologue (string, required)
   *
   * Output:
   *  - side effects: 调用 `/v1/dialog/set` 更新 prompt_config
   *
   * Why:
   *  - 老的 dialog 可能已在 localStorage/DB 中创建，且 empty_response=固定文案；
   *    这会让“0 召回”时直接返回固定空回复，表现为“知识库没有找到相关内容”。
   */
  const dialogId = String(params.dialogId || '').trim()
  if (!dialogId) return
  if (dialogUpgraded[dialogId]) return
  dialogUpgraded[dialogId] = true
  try {
    // Best-effort update; ignore failures (should not block normal chat).
    await apiJson<RagflowDialog>('/dialog/set', {
      method: 'POST',
      body: JSON.stringify({
        dialog_id: dialogId,
        kb_ids: params.kbIds,
        prompt_config: buildPromptConfig({ prologue: params.prologue, includeKnowledge: params.kbIds.length > 0 }),
      }),
    })
  } catch {
    // ignore
  }
}

export async function ensureKbDialogId(params: { kbId: string; kbName?: string }): Promise<string> {
  /**
   * 标题: ensureKbDialogId - 获取/创建某个 kb 的 dialog_id（本地缓存）（Vue 迁移版）
   *
   * Input:
   *  - kbId (string, required)
   *  - kbName (string, optional)
   *
   * Output:
   *  - return (string): dialog_id
   *
   * Calls:
   *  - createKbDialog (this file)
   */
  const kbId = String(params.kbId || '').trim()
  if (!kbId) throw new Error('kbId is required')
  const key = `knowledge:kb:${kbId}:dialog_id`
  if (typeof window !== 'undefined') {
    const cached = window.localStorage.getItem(key)
    if (cached) {
      // Upgrade prompt_config to avoid hard empty_response without requiring user to clear storage.
      void upgradeDialogEmptyResponseIfNeeded({
        dialogId: cached,
        kbIds: [kbId],
        prologue: '你好！我会基于当前知识库为你解答问题。你想了解什么？',
      })
      return cached
    }
  }
  if (kbDialogPromises[kbId]) return kbDialogPromises[kbId] as Promise<string>
  kbDialogPromises[kbId] = (async () => {
    const dialog = await createKbDialog({ kbId, kbName: params.kbName })
    if (typeof window !== 'undefined') window.localStorage.setItem(key, dialog.id)
    return dialog.id
  })()
  try {
    return await (kbDialogPromises[kbId] as Promise<string>)
  } finally {
    kbDialogPromises[kbId] = null
  }
}

export async function ensureDirectDialogId(): Promise<string> {
  /**
   * 标题: ensureDirectDialogId - 获取/创建“直接对话” dialog_id（本地缓存）
   */
  const cached = getCachedDialogId(DIRECT_DIALOG_ID_KEY)
  if (cached) {
    void upgradeDialogEmptyResponseIfNeeded({
      dialogId: cached,
      kbIds: [],
      prologue: '你好！我是你的 AI 助手。有什么可以帮你的吗？',
    })
    return cached
  }
  const dialog = await createDialog({
    name: 'Direct Chat',
    prologue: '你好！我是你的 AI 助手。有什么可以帮你的吗？',
  })
  if (typeof window !== 'undefined') window.localStorage.setItem(DIRECT_DIALOG_ID_KEY, dialog.id)
  return dialog.id
}

export async function ensureMultiDialogId(): Promise<string> {
  /**
   * 标题: ensureMultiDialogId - 获取/创建“多知识库对话” dialog_id（本地缓存）
   *
   * Why:
   *  - 多知识库对话应与 direct chat 的历史隔离（不同 dialog_id -> 不同会话列表）。
   */
  const cached = getCachedDialogId(MULTI_DIALOG_ID_KEY)
  if (cached) {
    void upgradeDialogEmptyResponseIfNeeded({
      dialogId: cached,
      kbIds: [],
      prologue: '你好！我会基于你选择的多个知识库/文件为你解答问题。你想了解什么？',
    })
    return cached
  }
  // Multi-chat relies on per-request kb_ids/kb_scopes; we still include `{knowledge}` in prompt
  // so LLM can see recalled chunks when backend injects `knowledge`.
  const dialog = await apiJson<RagflowDialog>('/dialog/set', {
    method: 'POST',
    body: JSON.stringify({
      name: 'Multi KB Chat',
      kb_ids: [],
      prompt_config: buildPromptConfig({
        prologue: '你好！我会基于你选择的多个知识库/文件为你解答问题。你想了解什么？',
        includeKnowledge: true,
      }),
    }),
  })
  if (typeof window !== 'undefined') window.localStorage.setItem(MULTI_DIALOG_ID_KEY, dialog.id)
  return dialog.id
}

export async function createConversation(params: { dialogId: string; name?: string }): Promise<RagflowConversation> {
  /**
   * 标题: createConversation - 创建新会话（会自动注入 prologue）
   *
   * Calls:
   *  - POST /v1/conversation/set
   */
  return apiJson<RagflowConversation>('/conversation/set', {
    method: 'POST',
    body: JSON.stringify({
      is_new: true,
      conversation_id: uuid32(),
      dialog_id: params.dialogId,
      name: params.name || 'New conversation',
    }),
  })
}

export async function listConversations(dialogId: string): Promise<RagflowConversation[]> {
  /**
   * 标题: listConversations - 列出某个 dialog 下的会话
   *
   * Calls:
   *  - GET /v1/conversation/list?dialog_id=...
   */
  return apiJson<RagflowConversation[]>(`/conversation/list?dialog_id=${encodeURIComponent(dialogId)}`)
}

export async function getConversation(conversationId: string): Promise<RagflowConversation> {
  /**
   * 标题: getConversation - 获取会话详情（含消息历史）
   *
   * Calls:
   *  - GET /v1/conversation/get?conversation_id=...
   */
  return apiJson<RagflowConversation>(`/conversation/get?conversation_id=${encodeURIComponent(conversationId)}`)
}

export async function deleteConversations(ids: string[]): Promise<boolean> {
  /**
   * 标题: deleteConversations - 删除会话（支持批量）
   *
   * Calls:
   *  - POST /v1/conversation/rm
   */
  const ok = await apiJson<boolean>('/conversation/rm', {
    method: 'POST',
    body: JSON.stringify({ conversation_ids: ids }),
  })
  return Boolean(ok)
}

function safeJsonParse<T>(raw: string | null): T | null {
  if (!raw) return null
  try {
    return JSON.parse(raw) as T
  } catch {
    return null
  }
}

export async function completionSseWithReference(params: {
  conversationId: string
  messages: RagflowChatMessage[]
  kbIds?: string[]
  kbScopes?: Array<{ kb_id: string; doc_ids?: string[] }>
  docIdsCsv?: string
  similarityThreshold?: number
}): Promise<{ answer: string; reference: RagflowReference }> {
  /**
   * 标题: completionSseWithReference - SSE 调用 `/v1/conversation/completion`（Vue 迁移版）
   *
   * Input:
   *  - conversationId/messages: 会话与多轮消息
   *  - kbIds/kbScopes/docIdsCsv: 检索范围（与现有后端扩展保持一致）
   *
   * Output:
   *  - answer + reference
   *
   * Why:
   *  - 多会话需要后端持久化（conversation）；多知识库检索范围通过请求参数传递。
   */
  const token = typeof window !== 'undefined' ? window.localStorage.getItem('token') || '' : ''
  const baseUrl = (import.meta.env.VITE_API_URL || '/v1').toString().trim().replace(/\/+$/, '')

  const resp = await fetch(`${baseUrl}/conversation/completion`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: token } : {}),
    },
    body: JSON.stringify({
      conversation_id: params.conversationId,
      messages: params.messages,
      ...(params.kbIds?.length ? { kb_ids: params.kbIds } : {}),
      ...(params.kbScopes?.length ? { kb_scopes: params.kbScopes } : {}),
      ...(params.docIdsCsv ? { doc_ids: params.docIdsCsv } : {}),
      ...(typeof params.similarityThreshold === 'number'
        ? { similarity_threshold: params.similarityThreshold }
        : {}),
    }),
  })

  if (!resp.ok) {
    const text = await resp.text().catch(() => '')
    throw new Error(text || `Completion failed (${resp.status})`)
  }
  const contentType = resp.headers.get('content-type') || ''
  if (contentType.includes('application/json')) {
    const raw = await resp.text().catch(() => '')
    const parsed = safeJsonParse<any>(raw)
    throw new Error(parsed?.message || raw || 'Completion failed (non-SSE JSON response)')
  }
  if (!resp.body) throw new Error('No response body')

  const reader = resp.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let lastAnswer = ''
  let lastReference: RagflowReference = {}

  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })

    let idx = buffer.indexOf('\n\n')
    while (idx !== -1) {
      const eventChunk = buffer.slice(0, idx)
      buffer = buffer.slice(idx + 2)
      idx = buffer.indexOf('\n\n')

      for (const line of eventChunk.split('\n')) {
        const trimmed = line.trim()
        if (!trimmed.startsWith('data:')) continue
        const jsonPart = trimmed.slice('data:'.length).trim()
        const parsed = safeJsonParse<any>(jsonPart)
        if (!parsed) continue
        if (parsed?.code && parsed.code !== 0) throw new Error(parsed?.message || 'Ask failed')
        const payload = parsed?.data
        if (payload === true) continue
        if (payload?.answer) lastAnswer = String(payload.answer)
        if (payload?.reference) lastReference = payload.reference
      }
    }
  }

  if (!lastAnswer) throw new Error('No answer (empty SSE stream)')
  return { answer: lastAnswer, reference: lastReference }
}

export async function completionSse(params: {
  conversationId: string
  messages: RagflowChatMessage[]
}): Promise<string> {
  /**
   * 标题: completionSse - SSE 调用 completion（仅返回 answer）（Vue 迁移版）
   *
   * Why:
   *  - direct chat 不一定需要引用来源；但复用同一套后端 completion SSE。
   */
  const { answer } = await completionSseWithReference({
    conversationId: params.conversationId,
    messages: params.messages,
  })
  return answer
}



