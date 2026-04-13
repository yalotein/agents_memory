<template>
  <div class="layout">
    <ChatSidebar mode="direct" />
    <section class="content">
      <header class="header">
        <div class="header-left">
          <div class="title">文档中心（Vue）</div>
          <div class="subtitle">聚合查看所有知识库的文档；支持上传、重命名、删除、下载与预览。</div>
        </div>
        <div class="header-actions">
          <button class="btn" type="button" @click="reload" :disabled="loading">刷新</button>
        </div>
      </header>

      <div class="toolbar">
        <input v-model="keyword" placeholder="搜索文档..." />
        <select v-model="uploadKbId">
          <option value="">选择上传目标知识库</option>
          <option v-for="kb in knowledgeBases" :key="kb.id" :value="kb.id">{{ kb.name }}</option>
        </select>
        <input ref="fileInputRef" type="file" @change="onPickFile" />
        <button class="btn primary" type="button" @click="doUpload" :disabled="!uploadKbId || !pickedFile || loading">
          上传
        </button>
      </div>

      <div v-if="error" class="error">{{ error }}</div>
      <div v-if="loading" class="muted">加载中...</div>

      <div class="table">
        <div class="thead">
          <div>文件</div>
          <div>知识库</div>
          <div>状态</div>
          <div class="right">操作</div>
        </div>
        <div v-for="d in filteredDocs" :key="d.id" class="tr">
          <div class="cell">
            <div class="doc-name">{{ d.name }}</div>
            <div class="doc-id">{{ d.id }}</div>
          </div>
          <div class="cell">{{ d.knowledgeBaseName || d.knowledgeBaseId }}</div>
          <div class="cell">
            <span class="badge" :class="{ ok: isReady(d), warn: !isReady(d) }">
              {{ isReady(d) ? 'ready' : 'processing' }}
            </span>
          </div>
          <div class="cell right">
            <button class="small" type="button" @click="openViewer(d)">预览</button>
            <button class="small" type="button" @click="download(d)">下载</button>
            <button class="small" type="button" @click="rename(d)">重命名</button>
            <button class="small danger" type="button" @click="remove(d)">删除</button>
          </div>
        </div>
      </div>

      <DocumentViewer :open="viewerOpen" :doc="viewerDoc" @close="viewerOpen = false" />
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import ChatSidebar from '../components/ChatSidebar.vue'
import DocumentViewer from '../components/DocumentViewer.vue'
import { getKnowledgeBases, type KnowledgeBase } from '../lib/api/knowledgeBases'
import {
  deleteDocuments,
  downloadDocument,
  listAllDocuments,
  renameDocument,
  uploadDocument,
  type ChatDocument,
  type RagflowDocumentInfo,
} from '../lib/api/documents'

/**
 * 标题: DocumentsCenter - 文档中心（Vue 迁移版）
 *
 * Why:
 *  - 对齐 Next `dashboard/documents`：提供聚合文档管理能力，支撑后续 chunk/批注编辑与检索排障。
 */

type UiDoc = ChatDocument & { run?: string | number; status?: string | number; chunk_num?: number }

const loading = ref(false)
const error = ref('')
const keyword = ref('')

const knowledgeBases = ref<KnowledgeBase[]>([])
const docs = ref<UiDoc[]>([])
const kbNameById = ref<Map<string, string>>(new Map())

const uploadKbId = ref('')
const pickedFile = ref<File | null>(null)
const fileInputRef = ref<HTMLInputElement | null>(null)

const viewerOpen = ref(false)
const viewerDoc = ref<{ id: string; name: string } | null>(null)

const route = useRoute()

function isReady(d: UiDoc): boolean {
  const run = String((d as any)?.run ?? '')
  const status = String((d as any)?.status ?? '')
  const chunkNum = Number((d as any)?.chunk_num ?? 0)
  return run === '3' && status === '1' && chunkNum > 0
}

const filteredDocs = computed(() => {
  const k = keyword.value.trim().toLowerCase()
  if (!k) return docs.value
  return docs.value.filter((d) => d.name.toLowerCase().includes(k) || d.id.toLowerCase().includes(k))
})

async function reload() {
  loading.value = true
  error.value = ''
  try {
    const [kbs, all] = await Promise.all([getKnowledgeBases(), listAllDocuments({ keyword: '' })])
    knowledgeBases.value = kbs
    kbNameById.value = new Map(kbs.map((k) => [k.id, k.name]))
    docs.value = all.map((d) => ({ ...d, knowledgeBaseName: kbNameById.value.get(d.knowledgeBaseId) || d.knowledgeBaseName }))

    // If user navigates with `/dashboard/documents?kb=<kbId>`, preselect upload target.
    const kbFromQuery = String(route.query.kb || '').trim()
    if (kbFromQuery && kbs.some((x) => String(x.id) === kbFromQuery)) {
      uploadKbId.value = kbFromQuery
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载失败'
  } finally {
    loading.value = false
  }
}

function onPickFile(e: Event) {
  const input = e.target as HTMLInputElement
  pickedFile.value = input.files?.[0] || null
}

async function doUpload() {
  if (!uploadKbId.value || !pickedFile.value) return
  loading.value = true
  error.value = ''
  try {
    const out: RagflowDocumentInfo = await uploadDocument({ kbId: uploadKbId.value, file: pickedFile.value })
    // optimistic insert
    const kbName = kbNameById.value.get(uploadKbId.value) || ''
    docs.value = [
      { id: String(out.id), name: String(out.name ?? pickedFile.value.name), knowledgeBaseId: uploadKbId.value, knowledgeBaseName: kbName, run: out.run, status: out.status, chunk_num: out.chunk_num },
      ...docs.value,
    ]
    pickedFile.value = null
    if (fileInputRef.value) fileInputRef.value.value = ''
  } catch (e) {
    error.value = e instanceof Error ? e.message : '上传失败'
  } finally {
    loading.value = false
  }
}

function openViewer(d: UiDoc) {
  viewerDoc.value = { id: d.id, name: d.name }
  viewerOpen.value = true
}

async function download(d: UiDoc) {
  try {
    const blob = await downloadDocument(d.id)
    const url = URL.createObjectURL(blob)
    const a = window.document.createElement('a')
    a.href = url
    a.download = d.name || d.id
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '下载失败'
  }
}

async function rename(d: UiDoc) {
  const next = window.prompt('重命名文档', d.name)
  if (!next || !next.trim() || next.trim() === d.name) return
  try {
    await renameDocument({ docId: d.id, name: next.trim() })
    docs.value = docs.value.map((x) => (x.id === d.id ? { ...x, name: next.trim() } : x))
  } catch (e) {
    error.value = e instanceof Error ? e.message : '重命名失败'
  }
}

async function remove(d: UiDoc) {
  if (!window.confirm(`确认删除文档：${d.name}？`)) return
  try {
    await deleteDocuments([d.id])
    docs.value = docs.value.filter((x) => x.id !== d.id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '删除失败'
  }
}

onMounted(reload)

watch(
  () => route.query.kb,
  () => {
    const kbFromQuery = String(route.query.kb || '').trim()
    if (kbFromQuery) uploadKbId.value = kbFromQuery
  },
)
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
.toolbar {
  padding: 12px 16px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  border-bottom: 1px solid #e5e7eb;
}
.toolbar input,
.toolbar select {
  height: 36px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 10px;
}
.btn {
  height: 36px;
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
.table {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 10px 16px 16px;
}
.thead,
.tr {
  display: grid;
  grid-template-columns: 2fr 1fr 140px 240px;
  gap: 12px;
  align-items: center;
}
.thead {
  font-size: 12px;
  color: #6b7280;
  font-weight: 700;
  padding: 8px 10px;
}
.tr {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px;
  margin-top: 8px;
}
.cell.right {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
.doc-name {
  font-weight: 700;
}
.doc-id {
  font-size: 11px;
  color: #6b7280;
  margin-top: 2px;
}
.badge {
  display: inline-block;
  font-size: 12px;
  border-radius: 999px;
  padding: 2px 8px;
  border: 1px solid #e5e7eb;
}
.badge.ok {
  background: #ecfdf5;
  border-color: #a7f3d0;
  color: #065f46;
}
.badge.warn {
  background: #fffbeb;
  border-color: #fde68a;
  color: #92400e;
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
.small.danger {
  border-color: #fecaca;
  color: #b91c1c;
}
.error {
  margin: 10px 16px;
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
}
.muted {
  margin: 10px 16px;
  font-size: 12px;
  color: #6b7280;
}
</style>





