<template>
  <div class="layout">
    <ChatSidebar mode="multi" />
    <section class="content">
      <header class="header">
        <div class="header-left">
          <div class="title">多知识库对话（Vue）</div>
          <div class="subtitle">
            范围：命中 <b>{{ scopeSummary.kbCount }}</b> 个知识库 / <b>{{ activeDocuments.length }}</b> 个文件
          </div>
        </div>
        <div class="header-actions">
          <button class="btn" type="button" @click="scopeOpen = true">选择知识库/文件</button>
        </div>
      </header>

      <div class="messages">
        <div v-if="indexingTip" class="info">{{ indexingTip }}</div>
        <div v-if="error" class="error">{{ error }}</div>
        <div v-for="m in messages" :key="m.id" class="row" :class="{ right: m.role === 'user' }">
          <div class="bubble">
            <div class="scroll">
              <div class="text">{{ m.content }}</div>

              <div v-if="m.role === 'assistant' && m.sources?.length" class="sources">
                <div class="sources-title">引用来源</div>
                <div class="sources-list">
                  <div v-for="s in m.sources" :key="s.documentId" class="source-item">
                    <div class="source-name">
                      <span class="badge" :class="{ muted: s.status === 'not_recalled' }">
                        {{ s.status === 'not_recalled' ? '未召回' : '已召回' }}
                      </span>
                      <span class="file">{{ s.documentName }}</span>
                    </div>
                    <div class="source-meta">
                      <span class="kb">{{ s.knowledgeBaseName }}</span>
                      <span v-if="s.status !== 'not_recalled'" class="rel">relevance: {{ s.relevance.toFixed(2) }}</span>
                    </div>
                  </div>
                </div>
              </div>

              <div class="time">{{ m.timestamp }}</div>
            </div>
          </div>
        </div>
      </div>

      <form class="input" @submit.prevent="handleSend">
        <input v-model="input" :disabled="loading" placeholder="请输入问题..." />
        <button type="submit" :disabled="loading || !input.trim()">发送</button>
      </form>
    </section>

    <!-- Scope dialog -->
    <div v-if="scopeOpen" class="modal-backdrop" @click.self="scopeOpen = false">
      <div class="modal">
        <div class="modal-header">
          <div>
            <div class="modal-title">选择知识范围</div>
            <div class="modal-subtitle">每个知识库可选“全库”或“选文档”。选好后点“确认”。</div>
          </div>
          <button class="icon" type="button" @click="scopeOpen = false">×</button>
        </div>

        <div class="modal-body">
          <div v-if="kbLoading" class="muted">加载知识库/文档中...</div>
          <div v-if="kbError" class="error">{{ kbError }}</div>

          <div class="kb-list">
            <div v-for="kb in knowledgeBases" :key="kb.id" class="kb-item">
              <div class="kb-row">
                <div class="kb-name">
                  <b>{{ kb.name }}</b>
                  <span class="kb-meta">({{ docsByKb.get(kb.id)?.length || 0 }} 文件)</span>
                </div>
                <div class="kb-actions">
                  <label class="radio">
                    <input
                      type="radio"
                      :name="`kbmode:${kb.id}`"
                      :checked="kbMode(kb.id) === 'all'"
                      @change="setKbMode(kb.id, 'all')"
                    />
                    全库
                  </label>
                  <label class="radio">
                    <input
                      type="radio"
                      :name="`kbmode:${kb.id}`"
                      :checked="kbMode(kb.id) === 'partial'"
                      @change="setKbMode(kb.id, 'partial')"
                    />
                    选文档
                  </label>
                  <button class="small" type="button" @click="toggleExpand(kb.id)">
                    {{ expandedKbIds.has(kb.id) ? '收起' : '展开' }}
                  </button>
                </div>
              </div>

              <div v-if="kbMode(kb.id) === 'partial' || expandedKbIds.has(kb.id)" class="kb-docs">
                <div class="kb-docs-actions">
                  <button class="tiny" type="button" @click="selectAllDocs(kb.id)">全选</button>
                  <button class="tiny" type="button" @click="clearDocs(kb.id)">清空</button>
                </div>
                <div class="doc-list">
                  <label v-for="d in docsByKb.get(kb.id) || []" :key="d.id" class="doc-item">
                    <input type="checkbox" :checked="isDocSelected(kb.id, d.id)" @change="toggleDoc(kb.id, d.id)" />
                    <span class="doc-name">{{ d.name }}</span>
                  </label>
                </div>
              </div>
            </div>
          </div>
        </div>

        <div class="modal-footer">
          <button class="btn" type="button" @click="confirmScope">确认</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ChatSidebar from '../components/ChatSidebar.vue'
import {
  completionSseWithReference,
  createConversation,
  ensureMultiDialogId,
  getConversation,
  type RagflowChatMessage,
} from '../lib/api/ragflowConversation'
import { getKnowledgeBases, type KnowledgeBase } from '../lib/api/knowledgeBases'
import {
  getDocumentInfos,
  listAllDocuments,
  triggerDocumentRun,
  waitForDocumentsIndexed,
  type ChatDocument,
  type RagflowDocumentInfo,
} from '../lib/api/documents'

type ScopeRuleType = 'kb' | 'kbDocs' | 'doc' | 'docExclude'
type ScopeRule =
  | { id: string; type: 'kb'; kbId: string }
  | { id: string; type: 'kbDocs'; kbId: string; docIds: string[] }
  | { id: string; type: 'doc'; docId: string }
  | { id: string; type: 'docExclude'; docId: string }

type SourceItem = {
  documentId: string
  documentName: string
  knowledgeBaseName: string
  knowledgeBaseId: string
  relevance: number
  status?: 'recalled' | 'not_recalled'
}

type UiMessage = {
  id: string
  role: 'user' | 'assistant'
  content: string
  timestamp: string
  sources?: SourceItem[]
}

function nowLocal() {
  return new Date().toLocaleString()
}

function toRagflowMessages(msgs: UiMessage[]): RagflowChatMessage[] {
  return msgs.map((m) => ({ id: m.id, role: m.role, content: m.content }))
}

const route = useRoute()
const router = useRouter()
const chatId = computed(() => String(route.query.chat || '') || '')

const conversationId = ref<string | null>(null)
const messages = ref<UiMessage[]>([])
const input = ref('')
const loading = ref(false)
const error = ref('')

// --- scope state ---
const scopeOpen = ref(false)
const kbLoading = ref(false)
const kbError = ref('')
const knowledgeBases = ref<KnowledgeBase[]>([])
const allDocuments = ref<ChatDocument[]>([])
const scopeRules = ref<ScopeRule[]>([])
const expandedKbIds = ref<Set<string>>(new Set())
const ensuredDocIds = ref<Set<string>>(new Set())
const indexingTip = ref('')

function getScopeStorageKey(convId: string): string {
  return `knowledge:multi:scope:${convId}`
}

function loadScope(convId: string): ScopeRule[] {
  try {
    const raw = window.localStorage.getItem(getScopeStorageKey(convId))
    if (!raw) return []
    const parsed = JSON.parse(raw)
    return Array.isArray(parsed) ? (parsed as ScopeRule[]) : []
  } catch {
    return []
  }
}

function saveScope(convId: string, rules: ScopeRule[]) {
  try {
    window.localStorage.setItem(getScopeStorageKey(convId), JSON.stringify(rules || []))
  } catch {
    // ignore
  }
}

const docsByKb = computed(() => {
  const m = new Map<string, ChatDocument[]>()
  for (const d of allDocuments.value || []) {
    const kbId = String((d as any).knowledgeBaseId || '')
    if (!kbId) continue
    if (!m.has(kbId)) m.set(kbId, [])
    m.get(kbId)!.push(d)
  }
  return m
})

function computeActiveDocuments(rules: ScopeRule[], docs: ChatDocument[]): ChatDocument[] {
  const docIds = new Set<string>()
  const excluded = new Set<string>()
  for (const r of rules) {
    if (r.type === 'doc') docIds.add(r.docId)
    else if (r.type === 'docExclude') excluded.add(r.docId)
    else if (r.type === 'kbDocs') for (const id of r.docIds || []) docIds.add(id)
    else if (r.type === 'kb') {
      for (const d of docs) if (d.knowledgeBaseId === r.kbId) docIds.add(d.id)
    }
  }
  return docs.filter((d) => docIds.has(d.id) && !excluded.has(d.id))
}

const activeDocuments = computed(() => computeActiveDocuments(scopeRules.value, allDocuments.value))

const scopeSummary = computed(() => {
  const kbCount = scopeRules.value.filter((r) => r.type === 'kb' || r.type === 'kbDocs').length
  const docCount = activeDocuments.value.length
  return { kbCount, docCount }
})

function kbMode(kbId: string): 'none' | 'all' | 'partial' {
  if (scopeRules.value.some((r) => r.type === 'kb' && r.kbId === kbId)) return 'all'
  if (scopeRules.value.some((r) => r.type === 'kbDocs' && r.kbId === kbId)) return 'partial'
  return 'none'
}

function setKbMode(kbId: string, mode: 'all' | 'partial') {
  // Remove existing kb/kbDocs for this kb
  const rest = scopeRules.value.filter((r) => !((r.type === 'kb' || r.type === 'kbDocs') && (r as any).kbId === kbId))
  if (mode === 'all') {
    scopeRules.value = [...rest, { id: `kb:${kbId}`, type: 'kb', kbId }]
    return
  }
  // partial defaults to empty selection (user can pick docs)
  scopeRules.value = [...rest, { id: `kbDocs:${kbId}`, type: 'kbDocs', kbId, docIds: [] }]
  expandedKbIds.value = new Set([...expandedKbIds.value, kbId])
}

function toggleExpand(kbId: string) {
  const next = new Set(expandedKbIds.value)
  if (next.has(kbId)) next.delete(kbId)
  else next.add(kbId)
  expandedKbIds.value = next
}

function isDocSelected(kbId: string, docId: string): boolean {
  const r = scopeRules.value.find((x) => x.type === 'kbDocs' && x.kbId === kbId) as any
  return !!r?.docIds?.includes(docId)
}

function toggleDoc(kbId: string, docId: string) {
  scopeRules.value = scopeRules.value.map((r) => {
    if (r.type !== 'kbDocs' || r.kbId !== kbId) return r
    const next = new Set<string>(r.docIds || [])
    if (next.has(docId)) next.delete(docId)
    else next.add(docId)
    return { ...r, docIds: Array.from(next) }
  })
}

function selectAllDocs(kbId: string) {
  const docs = docsByKb.value.get(kbId) || []
  const ids = docs.map((d) => d.id).filter(Boolean)
  scopeRules.value = scopeRules.value.map((r) => (r.type === 'kbDocs' && r.kbId === kbId ? { ...r, docIds: ids } : r))
}

function clearDocs(kbId: string) {
  scopeRules.value = scopeRules.value.map((r) => (r.type === 'kbDocs' && r.kbId === kbId ? { ...r, docIds: [] } : r))
}

function confirmScope() {
  if (!conversationId.value) {
    scopeOpen.value = false
    return
  }
  // validate empty partial selections
  const emptyPartial = scopeRules.value.some((r) => r.type === 'kbDocs' && (!r.docIds || r.docIds.length === 0))
  if (emptyPartial) {
    kbError.value = '存在“选文档”知识库但未选择任何文件'
    return
  }
  saveScope(conversationId.value, scopeRules.value)
  ensuredDocIds.value = new Set()
  scopeOpen.value = false
}

async function ensureDocsIndexed(docIds: string[], opts?: { label?: string }) {
  const pending = docIds.filter((id) => id && !ensuredDocIds.value.has(id))
  if (!pending.length) return

  indexingTip.value = opts?.label || `检查文档建索引状态：${pending.length} 个...`

  // Preflight: if already ready, skip /document/run to avoid unnecessary reruns.
  const snap0 = await getDocumentInfos(pending)
  const byId0 = new Map(snap0.map((s: any) => [String(s?.id ?? ''), s]))
  const notReady = pending.filter((id) => {
    const s = byId0.get(id)
    if (!s) return true
    const run = String((s as any)?.run ?? '')
    const status = String((s as any)?.status ?? '')
    const chunkNum = Number((s as any)?.chunk_num ?? 0)
    return !(run === '3' && status === '1' && chunkNum > 0)
  })
  if (notReady.length) {
    indexingTip.value = `触发文档建索引：${notReady.length} 个...`
    // Important: backend expects numeric run status ("1" for RUNNING). `triggerDocumentRun` maps legacy "running" safely.
    await triggerDocumentRun({ docIds: notReady })
  }

  const lastSnap = await waitForDocumentsIndexed({
    docIds: pending,
    timeoutMs: 120000,
    intervalMs: 3000,
    onTick: (snap: RagflowDocumentInfo[]) => {
      const ready = snap.filter((s) => String((s as any)?.run) === '3' && String((s as any)?.status) === '1' && Number((s as any)?.chunk_num ?? 0) > 0).length
      indexingTip.value = `文档建索引进度：${ready}/${pending.length}`
    },
  })

  // Mark ensured
  for (const id of pending) ensuredDocIds.value.add(id)
  indexingTip.value = ''
  return lastSnap
}

async function bootstrap() {
  error.value = ''
  try {
    const dialogId = await ensureMultiDialogId()
    if (chatId.value) {
      try {
        const conv = await getConversation(chatId.value)
        conversationId.value = conv.id
        messages.value = (conv.message || [])
          .filter((m: any) => m.role === 'user' || m.role === 'assistant')
          .map((m: any, idx: number) => ({
            id: m.id || `${conv.id}:${idx}`,
            role: m.role,
            content: String(m.content ?? ''),
            timestamp: nowLocal(),
          }))
        return
      } catch {
        // fall through to create new
      }
    }

    const conv = await createConversation({ dialogId })
    conversationId.value = conv.id
    router.replace(`/dashboard/multi-chat?chat=${encodeURIComponent(conv.id)}`)
    messages.value = (conv.message || [])
      .filter((m: any) => m.role === 'user' || m.role === 'assistant')
      .map((m: any, idx: number) => ({
        id: m.id || `${conv.id}:${idx}`,
        role: m.role,
        content: String(m.content ?? ''),
        timestamp: nowLocal(),
      }))
  } catch (e) {
    error.value = e instanceof Error ? e.message : '初始化失败'
  }
}

onMounted(bootstrap)
watch(chatId, () => bootstrap())
watch(
  () => conversationId.value,
  async (cid) => {
    if (!cid) return
    scopeRules.value = loadScope(cid)
    ensuredDocIds.value = new Set()
  },
)

async function loadKbDocs() {
  kbLoading.value = true
  kbError.value = ''
  try {
    const [kbs, docs] = await Promise.all([getKnowledgeBases(), listAllDocuments()])
    knowledgeBases.value = kbs
    allDocuments.value = docs
  } catch (e) {
    kbError.value = e instanceof Error ? e.message : '加载知识库/文档失败'
  } finally {
    kbLoading.value = false
  }
}

onMounted(loadKbDocs)

async function handleSend() {
  if (!input.value.trim() || loading.value) return
  if (!conversationId.value) {
    error.value = '对话尚未初始化完成，请稍后再试'
    return
  }
  if (!scopeRules.value.length) {
    error.value = '请先选择知识库/文件范围'
    scopeOpen.value = true
    return
  }
  const userMsg: UiMessage = {
    id: Date.now().toString(),
    role: 'user',
    content: input.value,
    timestamp: nowLocal(),
  }
  messages.value = [...messages.value, userMsg]
  input.value = ''
  loading.value = true
  error.value = ''
  try {
    const hitDocIds = activeDocuments.value.map((d) => d.id).filter(Boolean)
    if (!hitDocIds.length) {
      throw new Error('当前范围内没有可检索的文档（请确认文档已上传并在范围内）')
    }
    await ensureDocsIndexed(hitDocIds, { label: `检查/触发文档建索引：${hitDocIds.length} 个...` })

    const question = userMsg.content
    const qLower = question.toLowerCase()
    const compareIntent =
      /\b(compare|difference|different|vs\.?|versus)\b/.test(qLower) || /对比|区别|比较|差异|不同/.test(question)
    const perDocIntent =
      !compareIntent && (/\b(each|respectively|per[- ]doc)\b/.test(qLower) || /分别|逐个|每个文件|每份文件/.test(question))

    const current = [...messages.value]
    const ragflowMsgs = toRagflowMessages(current)
    const questionForModel = perDocIntent ? `${question}\n\n请对每个文件分别总结（逐个输出），并在每段小标题中标出文件名。` : question
    if (ragflowMsgs.length && ragflowMsgs[ragflowMsgs.length - 1].role === 'user') {
      ragflowMsgs[ragflowMsgs.length - 1] = { ...ragflowMsgs[ragflowMsgs.length - 1], content: questionForModel }
    }

    const hasComplexRules = scopeRules.value.some((r) => r.type === 'doc' || r.type === 'docExclude')
    const kbScopes = scopeRules.value
      .filter((r): r is any => r.type === 'kb')
      .map((r: any) => ({ kb_id: r.kbId }))
    const kbDocsScopes = scopeRules.value
      .filter((r): r is any => r.type === 'kbDocs')
      .map((r: any) => ({ kb_id: r.kbId, doc_ids: (r.docIds || []).slice() }))
    const scoped = [...kbScopes, ...kbDocsScopes].filter((s) => !!s.kb_id)
    const emptyPartial = kbDocsScopes.some((s) => !s.doc_ids || s.doc_ids.length === 0)
    if (emptyPartial) {
      throw new Error('存在“选文档”知识库但未选择任何文件')
    }

    const docById = new Map(allDocuments.value.map((d) => [d.id, d]))
    const activeKbIds = Array.from(new Set(activeDocuments.value.map((d) => d.knowledgeBaseId).filter(Boolean)))
    const resp = await completionSseWithReference({
      conversationId: conversationId.value,
      messages: ragflowMsgs,
      kbIds: activeKbIds,
      ...(hasComplexRules ? { docIdsCsv: hitDocIds.join(',') } : scoped.length ? { kbScopes: scoped } : {}),
      ...(hasComplexRules || kbDocsScopes.length ? { similarityThreshold: 0.0 } : {}),
    })

    const recalledSources = Array.isArray(resp.reference?.doc_aggs)
      ? (resp.reference.doc_aggs as any[]).slice(0, 6).map((d: any, idx: number) => {
          const docId = String(d?.doc_id ?? '')
          const doc = docById.get(docId)
          return {
            documentId: docId,
            documentName: String(d?.doc_name ?? doc?.name ?? docId),
            knowledgeBaseName: (doc as any)?.knowledgeBaseName ?? '',
            knowledgeBaseId: (doc as any)?.knowledgeBaseId ?? '',
            relevance: Math.max(0.5, 0.95 - idx * 0.05),
            status: 'recalled' as const,
          }
        })
      : []
    const recalledSet = new Set(recalledSources.map((s: any) => s.documentId))
    const missing = activeDocuments.value
      .filter((d) => d.id && !recalledSet.has(d.id))
      .slice(0, Math.max(0, 6 - recalledSources.length))
      .map((d) => ({
        documentId: d.id,
        documentName: d.name,
        knowledgeBaseName: (d as any).knowledgeBaseName || '',
        knowledgeBaseId: (d as any).knowledgeBaseId || '',
        relevance: 0,
        status: 'not_recalled' as const,
      }))

    const assistant: UiMessage = {
      id: (Date.now() + 1).toString(),
      role: 'assistant',
      content: resp.answer,
      timestamp: nowLocal(),
      sources: [...recalledSources, ...missing],
    }
    messages.value = [...messages.value, assistant]
  } catch (e) {
    error.value = e instanceof Error ? e.message : '请求失败'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.layout {
  height: 100%;
  display: flex;
}
.content {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  height: 100%;
}
.header {
  padding: 12px 16px;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.header-left {
  min-width: 0;
}
.title {
  font-weight: 700;
}
.subtitle {
  font-size: 12px;
  color: #6b7280;
  margin-top: 2px;
}
.header-actions {
  display: flex;
  gap: 8px;
}
.btn {
  height: 34px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.messages {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.row {
  display: flex;
  justify-content: flex-start;
}
.row.right {
  justify-content: flex-end;
}
.bubble {
  max-width: 70%;
  border: 1px solid #e5e7eb;
  background: #f3f4f6;
  border-radius: 12px;
  padding: 0;
  overflow: hidden;
}
.row.right .bubble {
  background: #111827;
  color: white;
  border-color: #111827;
}
.scroll {
  max-height: 60vh;
  overflow: auto;
  padding: 10px 12px;
}
.text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  line-height: 1.6;
  font-size: 14px;
}
.time {
  margin-top: 8px;
  font-size: 12px;
  opacity: 0.7;
}
.sources {
  margin-top: 12px;
  border-top: 1px dashed rgba(0, 0, 0, 0.15);
  padding-top: 10px;
}
.row.right .sources {
  border-top-color: rgba(255, 255, 255, 0.25);
}
.sources-title {
  font-size: 12px;
  font-weight: 700;
  opacity: 0.8;
}
.sources-list {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.source-item {
  font-size: 12px;
}
.source-name {
  display: flex;
  align-items: center;
  gap: 8px;
}
.badge {
  border: 1px solid rgba(0, 0, 0, 0.15);
  background: rgba(0, 0, 0, 0.04);
  padding: 2px 6px;
  border-radius: 999px;
  font-size: 11px;
}
.row.right .badge {
  border-color: rgba(255, 255, 255, 0.25);
  background: rgba(255, 255, 255, 0.1);
}
.badge.muted {
  opacity: 0.65;
}
.file {
  font-weight: 600;
}
.source-meta {
  margin-top: 2px;
  opacity: 0.8;
  display: flex;
  gap: 10px;
}
.input {
  padding: 12px 16px;
  border-top: 1px solid #e5e7eb;
  display: flex;
  gap: 8px;
}
.input input {
  flex: 1;
  height: 40px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 12px;
}
.input button {
  height: 40px;
  padding: 0 14px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.info {
  border: 1px solid #e5e7eb;
  background: #fff;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
  color: #6b7280;
}
.error {
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
}

/* modal */
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.35);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  z-index: 50;
}
.modal {
  width: min(960px, 100%);
  height: min(80vh, 760px);
  background: white;
  border-radius: 12px;
  border: 1px solid #e5e7eb;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.modal-header {
  padding: 12px 16px;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.modal-title {
  font-weight: 800;
}
.modal-subtitle {
  font-size: 12px;
  color: #6b7280;
  margin-top: 2px;
}
.icon {
  width: 34px;
  height: 34px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.modal-body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 12px 16px;
}
.modal-footer {
  padding: 12px 16px;
  border-top: 1px solid #e5e7eb;
  display: flex;
  justify-content: flex-end;
}
.kb-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.kb-item {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
}
.kb-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.kb-name {
  min-width: 0;
}
.kb-meta {
  margin-left: 6px;
  font-size: 12px;
  color: #6b7280;
}
.kb-actions {
  display: flex;
  align-items: center;
  gap: 10px;
}
.radio {
  font-size: 12px;
  color: #374151;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.small {
  height: 30px;
  padding: 0 10px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
  font-size: 12px;
}
.kb-docs {
  margin-top: 10px;
  border-top: 1px dashed #e5e7eb;
  padding-top: 10px;
}
.kb-docs-actions {
  display: flex;
  gap: 8px;
  margin-bottom: 8px;
}
.tiny {
  height: 28px;
  padding: 0 10px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
  font-size: 12px;
}
.doc-list {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 6px 10px;
}
.doc-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  color: #111827;
}
.doc-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.muted {
  font-size: 12px;
  color: #6b7280;
}
</style>



