<template>
  <div class="layout">
    <ChatSidebar mode="kb" :kb-id="kbId" :kb-name="kbName" />
    <section class="content">
      <header class="header">
        <div class="header-left">
          <div class="title">知识库对话（Vue）</div>
          <div class="subtitle">
            KB: <b>{{ kbName }}</b>（{{ kbId }}）
          </div>
        </div>
        <div class="header-actions">
          <button class="btn" type="button" @click="uploadOpen = true">上传文档</button>
          <button class="btn" type="button" @click="attachOpen = true">选择文件</button>
        </div>
      </header>

      <div v-if="indexingTip" class="info">{{ indexingTip }}</div>
      <div v-if="error" class="error">{{ error }}</div>

      <div class="messages">
        <div v-for="m in messages" :key="m.id" class="row" :class="{ right: m.role === 'user' }">
          <div class="bubble">
            <div class="scroll">
              <div class="text">{{ m.content }}</div>

              <div v-if="m.role === 'assistant' && m.sources?.length" class="sources">
                <div class="sources-title">引用来源</div>
                <div class="sources-list">
                  <div v-for="s in m.sources" :key="s.id" class="source-item">
                    <div class="source-name">
                      <span class="file">{{ s.name }}</span>
                    </div>
                    <div class="source-meta">relevance: {{ s.relevance.toFixed(2) }}</div>
                  </div>
                </div>
              </div>

              <div class="time">{{ m.timestamp }}</div>
            </div>
          </div>
        </div>
      </div>

      <div v-if="selectedDocs.length" class="selected-docs">
        <div class="selected-docs-title">已选择文件（本次提问将优先在这些文件中检索）：</div>
        <div class="selected-docs-chips">
          <button v-for="d in selectedDocs" :key="d.id" class="chip" type="button" @click="toggleDoc(d.id)" :title="d.id">
            <span class="chip-name">{{ d.name }}</span>
            <span class="chip-x">×</span>
          </button>
          <button class="chip chip-clear" type="button" @click="selectedDocIds = new Set()">清空</button>
        </div>
      </div>

      <form class="input" @submit.prevent="handleSend">
        <input v-model="input" :disabled="loading" placeholder="请输入问题..." />
        <button type="submit" :disabled="loading || !input.trim()">发送</button>
      </form>

      <!-- attach dialog -->
      <div v-if="attachOpen" class="modal-backdrop" @click.self="attachOpen = false">
        <div class="modal">
          <div class="modal-header">
            <div>
              <div class="modal-title">选择要引用的文件（可选）</div>
              <div class="modal-subtitle">如果不选择，默认使用整个知识库进行检索。</div>
            </div>
            <button class="icon" type="button" @click="attachOpen = false">×</button>
          </div>
          <div class="modal-body">
            <div class="row">
              <input v-model="docKeyword" placeholder="搜索文件..." />
              <button class="btn" type="button" @click="toggleAll">全选/清空</button>
            </div>
            <div v-if="docsLoading" class="muted">加载文档中...</div>
            <div class="doc-list">
              <label v-for="d in filteredDocs" :key="d.id" class="doc-item">
                <input type="checkbox" :checked="selectedDocIds.has(d.id)" @change="toggleDoc(d.id)" />
                <span class="doc-name">{{ d.name }}</span>
              </label>
            </div>
          </div>
          <div class="modal-footer">
            <button class="btn" type="button" @click="attachOpen = false">确认</button>
          </div>
        </div>
      </div>

      <!-- upload dialog -->
      <div v-if="uploadOpen" class="modal-backdrop" @click.self="uploadOpen = false">
        <div class="modal">
          <div class="modal-header">
            <div>
              <div class="modal-title">上传文档到当前知识库</div>
              <div class="modal-subtitle">上传后会自动触发建索引；完成后即可在检索/对话中使用。</div>
            </div>
            <button class="icon" type="button" @click="uploadOpen = false">×</button>
          </div>
          <div class="modal-body">
            <div class="row">
              <input ref="uploadFileInputRef" type="file" @change="onPickUploadFile" />
              <button class="btn primary" type="button" @click="doUpload" :disabled="loading || !uploadFile">
                上传
              </button>
            </div>
          </div>
          <div class="modal-footer">
            <button class="btn" type="button" @click="uploadOpen = false">关闭</button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ChatSidebar from '../components/ChatSidebar.vue'
import { completionSseWithReference, createConversation, ensureKbDialogId, getConversation, type RagflowChatMessage } from '../lib/api/ragflowConversation'
import { getKnowledgeBase } from '../lib/api/knowledgeBases'
import { getDocumentInfos, listDocumentsByKb, triggerDocumentRun, uploadDocument, waitForDocumentsIndexed, type ChatDocument, type RagflowDocumentInfo } from '../lib/api/documents'

/**
 * 标题: KnowledgeBaseChat - 单知识库对话（Vue 迁移版）
 *
 * Why:
 *  - 对齐 Next `dashboard/knowledge-base/[id]`：每个 kb 绑定独立 dialog，支持会话历史与可选 doc_ids 限定范围。
 */

type Source = { id: string; name: string; relevance: number }
type UiMessage = { id: string; role: 'user' | 'assistant'; content: string; timestamp: string; sources?: Source[] }

function nowLocal() {
  return new Date().toLocaleString()
}
function toRagflowMessages(msgs: UiMessage[]): RagflowChatMessage[] {
  return msgs.map((m) => ({ id: m.id, role: m.role, content: m.content }))
}

const route = useRoute()
const router = useRouter()

const kbId = computed(() => String(route.params.id || ''))
const kbName = ref('知识库对话')

const chatId = computed(() => String(route.query.chat || '') || '')
const conversationId = ref<string | null>(null)
const messages = ref<UiMessage[]>([])
const input = ref('')
const loading = ref(false)
const error = ref('')

// attachments
const attachOpen = ref(false)
const docsLoading = ref(false)
const docs = ref<ChatDocument[]>([])
const docKeyword = ref('')
const selectedDocIds = ref<Set<string>>(new Set())
const ensuredDocIds = ref<Set<string>>(new Set())
const indexingTip = ref('')

// upload
const uploadOpen = ref(false)
const uploadFile = ref<File | null>(null)
const uploadFileInputRef = ref<HTMLInputElement | null>(null)

const filteredDocs = computed(() => {
  const k = docKeyword.value.trim().toLowerCase()
  if (!k) return docs.value
  return docs.value.filter((d) => d.name.toLowerCase().includes(k) || d.id.toLowerCase().includes(k))
})

const selectedDocs = computed(() => {
  const picked = selectedDocIds.value
  if (!picked.size) return []
  const byId = new Map(docs.value.map((d) => [d.id, d]))
  return Array.from(picked)
    .map((id) => byId.get(id))
    .filter(Boolean) as ChatDocument[]
})

async function loadKb() {
  try {
    const kb = await getKnowledgeBase(kbId.value)
    kbName.value = kb.name || kbName.value
  } catch {
    // ignore
  }
}

async function loadDocs() {
  docsLoading.value = true
  try {
    docs.value = await listDocumentsByKb({ kbId: kbId.value, keyword: '' })
  } finally {
    docsLoading.value = false
  }
}

/**
 * 标题: doUpload - 上传文档到当前 KB，并触发建索引
 *
 * Input:
 *  - uploadFile (File, required): 用户选择的本地文件
 *  - Context:
 *      - kbId: 当前路由参数 `/dashboard/knowledge-base/:id`
 *
 * Output:
 *  - side effects:
 *      - 调用 `/v1/document/upload` 上传文件
 *      - 调用 `/v1/document/run` 触发建索引，并轮询等待 chunk 生成
 *      - 刷新文档列表（用于“选择文件”弹窗）
 *  - errors:
 *      - Error: 上传失败/建索引超时等
 *
 * Why:
 *  - 把“上传入口”放到单 KB 对话页，避免用户在多个页面之间跳转找入口。
 *
 * References:
 *  - RAGFlow (project) - `frontend-vue/src/lib/api/documents.ts#uploadDocument`
 *
 * Calls:
 *  - uploadDocument (`src/lib/api/documents.ts`): 上传文件到指定 KB
 *  - triggerDocumentRun (`src/lib/api/documents.ts`): 触发建索引
 *  - waitForDocumentsIndexed (`src/lib/api/documents.ts`): 等待建索引完成
 *  - loadDocs (this file): 刷新文档列表
 *
 * Example:
 *  - 输入: kbId="abc", uploadFile=xxx.pdf
 *  - 输出: 文档出现在“选择文件”列表，indexingTip 显示进度
 */
async function doUpload() {
  if (!uploadFile.value) return
  loading.value = true
  error.value = ''
  try {
    indexingTip.value = '上传中...'
    const out: RagflowDocumentInfo = await uploadDocument({ kbId: kbId.value, file: uploadFile.value })
    const docId = String((out as any)?.id ?? '')
    if (docId) {
      // Upload already auto-triggers processing on backend (run=RUNNING="1" by default).
      // Here we only wait for it to become ready to avoid unnecessary reruns.
      await waitForDocumentsIndexed({
        docIds: [docId],
        timeoutMs: 120000,
        intervalMs: 3000,
        onTick: (snap: RagflowDocumentInfo[]) => {
          const ready = snap.filter((s) => String((s as any)?.run) === '3' && String((s as any)?.status) === '1' && Number((s as any)?.chunk_num ?? 0) > 0).length
          indexingTip.value = `文档建索引进度：${ready}/1`
        },
      })
    }
    await loadDocs()
    uploadFile.value = null
    if (uploadFileInputRef.value) uploadFileInputRef.value.value = ''
    uploadOpen.value = false
    indexingTip.value = ''
  } catch (e) {
    indexingTip.value = ''
    error.value = e instanceof Error ? e.message : '上传失败'
  } finally {
    loading.value = false
  }
}

function onPickUploadFile(e: Event) {
  const inputEl = e.target as HTMLInputElement
  uploadFile.value = inputEl.files?.[0] || null
}

async function bootstrap() {
  error.value = ''
  try {
    await loadKb()
    await loadDocs()
    const dialogId = await ensureKbDialogId({ kbId: kbId.value, kbName: kbName.value })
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
        // fall through
      }
    }
    const conv = await createConversation({ dialogId })
    conversationId.value = conv.id
    router.replace(`/dashboard/knowledge-base/${encodeURIComponent(kbId.value)}?chat=${encodeURIComponent(conv.id)}`)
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
watch(() => kbId.value, () => bootstrap())
watch(() => chatId.value, () => bootstrap())

function toggleDoc(id: string) {
  const next = new Set(selectedDocIds.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  selectedDocIds.value = next
}
function toggleAll() {
  if (selectedDocIds.value.size) selectedDocIds.value = new Set()
  else selectedDocIds.value = new Set(docs.value.map((d) => d.id))
}

async function ensureDocsIndexed(docIds: string[]) {
  const pending = docIds.filter((id) => id && !ensuredDocIds.value.has(id))
  if (!pending.length) return
  indexingTip.value = `检查文档建索引状态：${pending.length} 个...`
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
    await triggerDocumentRun({ docIds: notReady })
  }
  await waitForDocumentsIndexed({
    docIds: pending,
    timeoutMs: 120000,
    intervalMs: 3000,
    onTick: (snap: RagflowDocumentInfo[]) => {
      const ready = snap.filter((s) => String((s as any)?.run) === '3' && String((s as any)?.status) === '1' && Number((s as any)?.chunk_num ?? 0) > 0).length
      indexingTip.value = `文档建索引进度：${ready}/${pending.length}`
    },
  })
  for (const id of pending) ensuredDocIds.value.add(id)
  indexingTip.value = ''
}

async function handleSend() {
  if (!input.value.trim() || loading.value) return
  if (!conversationId.value) {
    error.value = '对话尚未初始化完成，请稍后再试'
    return
  }
  const user: UiMessage = { id: Date.now().toString(), role: 'user', content: input.value, timestamp: nowLocal() }
  messages.value = [...messages.value, user]
  input.value = ''
  loading.value = true
  error.value = ''
  try {
    const current = [...messages.value]
    const ragMsgs = toRagflowMessages(current)
    const docIds = Array.from(selectedDocIds.value)
    if (docIds.length) await ensureDocsIndexed(docIds)
    const resp = await completionSseWithReference({
      conversationId: conversationId.value,
      messages: ragMsgs,
      kbIds: [kbId.value],
      ...(docIds.length ? { docIdsCsv: docIds.join(',') } : {}),
      ...(docIds.length ? { similarityThreshold: 0.0 } : {}),
    })
    const sources = Array.isArray(resp.reference?.doc_aggs)
      ? (resp.reference.doc_aggs as any[]).slice(0, 6).map((d: any, idx: number) => ({
          id: String(d?.doc_id ?? ''),
          name: String(d?.doc_name ?? 'Unknown'),
          relevance: Math.max(0.5, 0.95 - idx * 0.05),
        }))
      : []
    const assistant: UiMessage = { id: (Date.now() + 1).toString(), role: 'assistant', content: resp.answer, timestamp: nowLocal(), sources }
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
  justify-content: space-between;
  gap: 12px;
}
.title {
  font-weight: 800;
}
.subtitle {
  font-size: 12px;
  color: #6b7280;
  margin-top: 2px;
}
.btn {
  height: 34px;
  padding: 0 12px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.btn.primary {
  background: #111827;
  color: white;
  border-color: #111827;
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
.file {
  font-weight: 600;
}
.source-meta {
  margin-top: 2px;
  opacity: 0.8;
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
.selected-docs {
  padding: 8px 16px 0;
}
.selected-docs-title {
  font-size: 12px;
  color: #6b7280;
  font-weight: 700;
  margin-bottom: 6px;
}
.selected-docs-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.chip {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  height: 30px;
  padding: 0 10px;
  border-radius: 999px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
  font-size: 12px;
  max-width: 360px;
}
.chip-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chip-x {
  opacity: 0.6;
}
.chip:hover .chip-x {
  opacity: 1;
}
.chip-clear {
  border-style: dashed;
  color: #6b7280;
}
.info {
  margin: 10px 16px 0;
  border: 1px solid #e5e7eb;
  background: #fff;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
  color: #6b7280;
}
.error {
  margin: 10px 16px 0;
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
  width: min(860px, 100%);
  height: min(70vh, 680px);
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
.row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.row input {
  flex: 1;
  height: 36px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 10px;
}
.doc-list {
  margin-top: 10px;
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





