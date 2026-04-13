<template>
  <div v-if="open" class="backdrop" @click.self="emit('close')">
    <div class="modal">
      <div class="header">
        <div class="title">
          <b>文档预览</b>
          <span class="muted">{{ doc?.name || doc?.id }}</span>
        </div>
        <div class="actions">
          <button class="btn" type="button" @click="download">下载</button>
          <button class="btn" type="button" @click="emit('close')">关闭</button>
        </div>
      </div>

      <div class="tabs">
        <button class="tab" :class="{ active: tab === 'preview' }" @click="tab = 'preview'">预览</button>
        <button class="tab" :class="{ active: tab === 'chunks' }" @click="tab = 'chunks'">Chunks</button>
        <button class="tab" :class="{ active: tab === 'annotations' }" @click="tab = 'annotations'">批注</button>
      </div>

      <div class="body">
        <div v-if="error" class="error">{{ error }}</div>

        <template v-if="tab === 'preview'">
          <div v-if="loading" class="muted">加载中...</div>
          <div v-else class="preview">
            <iframe v-if="blobUrl && canInline" :src="blobUrl" class="iframe" />
            <div v-else-if="textPreview" class="text-wrap">
              <div ref="textRootRef" class="text text-html" v-html="highlightedHtml" @mouseup="onTextMouseUp" @click="onTextClick" />

              <!-- selection toolbar -->
              <div
                v-if="selectionUi.open"
                class="selbar"
                :style="{ top: selectionUi.top + 'px', left: selectionUi.left + 'px' }"
              >
                <button class="selbtn" type="button" @click="createHighlight" :disabled="annSaving">高亮</button>
                <button class="selbtn" type="button" @click="createComment" :disabled="annSaving">批注</button>
                <button class="selbtn" type="button" @click="clearSelectionUi">×</button>
              </div>

              <!-- active annotation panel -->
              <div v-if="activeAnn" class="ann-inline">
                <div class="ann-inline-title">
                  <b>{{ activeAnn.type }}</b>
                  <span class="muted">#{{ activeAnn.id }}</span>
                  <button class="ann-inline-x" type="button" @click="activeAnn = null">×</button>
                </div>
                <div class="ann-inline-text">
                  <div v-if="activeAnn.text" class="muted">选中文本：{{ activeAnn.text }}</div>
                  <div v-if="activeAnn.content" class="content">{{ activeAnn.content }}</div>
                </div>
                <div class="row">
                  <button class="btn" type="button" @click="deleteAnn(activeAnn.id)">删除</button>
                </div>
              </div>
            </div>
            <div v-else class="muted">该文件类型暂不支持内联预览，请使用下载或查看 chunks。</div>
          </div>
        </template>

        <template v-else-if="tab === 'chunks'">
          <div class="row">
            <button class="btn" type="button" @click="loadChunks" :disabled="chunksLoading">刷新 chunks</button>
          </div>
          <div v-if="chunksLoading" class="muted">加载 chunks...</div>
          <div class="chunks">
            <div class="chunk-list">
              <button
                v-for="c in chunks"
                :key="c.chunk_id"
                class="chunk-item"
                :class="{ selected: selectedChunk?.chunk_id === c.chunk_id }"
                @click="selectChunk(c)"
              >
                <div class="chunk-title">{{ c.chunk_id }}</div>
                <div class="chunk-snippet">{{ (c.content_with_weight || '').slice(0, 60) }}</div>
              </button>
            </div>
            <div class="chunk-editor" v-if="selectedChunk">
              <div class="muted">编辑 chunk 内容（会影响检索与问答）</div>
              <textarea v-model="chunkDraft" class="textarea" />
              <div class="row">
                <button class="btn primary" type="button" @click="saveChunk" :disabled="chunkSaving">保存</button>
              </div>
            </div>
            <div v-else class="muted">选择一个 chunk 查看/编辑</div>
          </div>
        </template>

        <template v-else>
          <div class="row">
            <button class="btn" type="button" @click="loadAnnotations" :disabled="annLoading">刷新批注</button>
          </div>
          <div v-if="annLoading" class="muted">加载批注...</div>
          <div class="ann">
            <div class="ann-list">
              <div v-for="a in annotations" :key="a.id" class="ann-item">
                <div class="ann-title">
                  <b>{{ a.type }}</b>
                  <span class="muted">#{{ a.id }}</span>
                </div>
                <div class="ann-text">{{ a.text || a.content || '' }}</div>
                <div class="row">
                  <button class="btn" type="button" @click="deleteAnn(a.id)">删除</button>
                </div>
              </div>
            </div>
            <div class="ann-create">
              <div class="muted">创建批注</div>
              <select v-model="annType">
                <option value="comment">comment</option>
                <option value="highlight">highlight</option>
              </select>
              <input v-model="annText" placeholder="text（可选）" />
              <textarea v-model="annContent" class="textarea" placeholder="content（可选）" />
              <div class="row">
                <button class="btn primary" type="button" @click="createAnn" :disabled="annSaving">创建</button>
              </div>
            </div>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { downloadDocument } from '../lib/api/documents'
import { listChunks, updateChunk, type RagflowChunkListItem } from '../lib/api/chunks'
import { createAnnotation, deleteAnnotation, listAnnotations, type RagflowAnnotation, type RagflowAnnotationType } from '../lib/api/annotations'

/**
 * 标题: DocumentViewer - 文档预览 / chunk 编辑 / 批注（Vue 迁移版，简化）
 *
 * Input:
 *  - open (boolean): 是否打开
 *  - doc ({id,name}?): 当前文档
 *
 * Output:
 *  - side effects: 下载 blob、读写 chunks、读写 annotations
 */

const props = defineProps<{ open: boolean; doc: { id: string; name?: string } | null }>()
const emit = defineEmits<{ (e: 'close'): void }>()

const tab = ref<'preview' | 'chunks' | 'annotations'>('preview')
const error = ref('')
const loading = ref(false)
const blobUrl = ref<string | null>(null)
const textPreview = ref<string | null>(null)

const chunksLoading = ref(false)
const chunks = ref<RagflowChunkListItem[]>([])
const selectedChunk = ref<RagflowChunkListItem | null>(null)
const chunkDraft = ref('')
const chunkSaving = ref(false)

const annLoading = ref(false)
const annotations = ref<RagflowAnnotation[]>([])
const annType = ref<RagflowAnnotationType>('comment')
const annText = ref('')
const annContent = ref('')
const annSaving = ref(false)

const textRootRef = ref<HTMLElement | null>(null)
const selectionUi = ref<{ open: boolean; top: number; left: number; start: number; end: number; text: string }>({
  open: false,
  top: 0,
  left: 0,
  start: 0,
  end: 0,
  text: '',
})
const activeAnn = ref<RagflowAnnotation | null>(null)

const ext = computed(() => {
  const n = (props.doc?.name || '').toLowerCase()
  const parts = n.split('.')
  return parts.length > 1 ? parts[parts.length - 1] : ''
})
const canInline = computed(() => ['pdf', 'png', 'jpg', 'jpeg'].includes(ext.value))
const canText = computed(() => ['txt', 'md', 'markdown', 'json', 'csv'].includes(ext.value))

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;')
}

type AnnRange = { id: string; type: RagflowAnnotationType; start: number; end: number; color?: string; content?: string; text?: string }

function normalizeAnnRanges(raw: RagflowAnnotation[], textLen: number): AnnRange[] {
  const out: AnnRange[] = []
  for (const a of raw || []) {
    const positions = (a as any)?.positions
    if (!Array.isArray(positions)) continue
    for (const p of positions) {
      let start = -1
      let end = -1
      if (p && typeof p === 'object' && 'start' in p && 'end' in p) {
        start = Number((p as any).start)
        end = Number((p as any).end)
      } else if (Array.isArray(p) && p.length >= 2) {
        start = Number(p[0])
        end = Number(p[1])
      }
      if (!Number.isFinite(start) || !Number.isFinite(end)) continue
      start = Math.max(0, Math.min(textLen, Math.floor(start)))
      end = Math.max(0, Math.min(textLen, Math.floor(end)))
      if (end <= start) continue
      out.push({ id: a.id, type: a.type, start, end, color: a.color, content: a.content, text: a.text })
    }
  }
  // Sort by start asc, then longer first.
  out.sort((x, y) => (x.start - y.start) || (y.end - y.start) - (x.end - x.start))
  // Merge overlaps into non-overlapping segments (MVP); keep first id/type in merged.
  const merged: AnnRange[] = []
  for (const r of out) {
    const last = merged[merged.length - 1]
    if (!last || r.start >= last.end) {
      merged.push({ ...r })
    } else {
      // overlap: extend end and keep the first range metadata
      last.end = Math.max(last.end, r.end)
    }
  }
  return merged
}

const highlightedHtml = computed(() => {
  const t = textPreview.value || ''
  if (!t) return ''
  const ranges = normalizeAnnRanges(annotations.value || [], t.length)
  if (!ranges.length) return `<pre class="pre">${escapeHtml(t)}</pre>`

  let html = ''
  let cursor = 0
  for (const r of ranges) {
    if (r.start > cursor) {
      html += escapeHtml(t.slice(cursor, r.start))
    }
    const cls = r.type === 'comment' ? 'hl hl-comment' : 'hl hl-highlight'
    const colorStyle = r.color ? ` style="background:${escapeHtml(String(r.color))};"` : ''
    html += `<span class="${cls}" data-ann-id="${escapeHtml(r.id)}"${colorStyle}>${escapeHtml(t.slice(r.start, r.end))}</span>`
    cursor = r.end
  }
  if (cursor < t.length) html += escapeHtml(t.slice(cursor))
  return `<pre class="pre">${html}</pre>`
})

function cleanupUrl() {
  if (blobUrl.value) URL.revokeObjectURL(blobUrl.value)
  blobUrl.value = null
}

function clearSelectionUi() {
  selectionUi.value = { open: false, top: 0, left: 0, start: 0, end: 0, text: '' }
  try {
    const sel = window.getSelection()
    sel?.removeAllRanges()
  } catch {
    // ignore
  }
}

function computeGlobalOffset(root: HTMLElement, targetTextNode: Node, localOffset: number): number {
  const walker = window.document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  let total = 0
  let n: Node | null = walker.nextNode()
  while (n) {
    if (n === targetTextNode) return total + Math.max(0, localOffset)
    total += (n.textContent || '').length
    n = walker.nextNode()
  }
  return total
}

function onTextMouseUp() {
  if (!textRootRef.value) return
  const root = textRootRef.value
  const sel = window.getSelection()
  if (!sel || sel.rangeCount === 0) {
    clearSelectionUi()
    return
  }
  const range = sel.getRangeAt(0)
  const txt = sel.toString()
  if (!txt || !txt.trim()) {
    clearSelectionUi()
    return
  }
  // Ensure selection is inside preview root.
  const common = range.commonAncestorContainer
  if (!root.contains(common)) {
    clearSelectionUi()
    return
  }
  const startNode = range.startContainer
  const endNode = range.endContainer
  if (startNode.nodeType !== Node.TEXT_NODE || endNode.nodeType !== Node.TEXT_NODE) {
    clearSelectionUi()
    return
  }
  const start = computeGlobalOffset(root, startNode, range.startOffset)
  const end = computeGlobalOffset(root, endNode, range.endOffset)
  const a = Math.min(start, end)
  const b = Math.max(start, end)
  if (b <= a) {
    clearSelectionUi()
    return
  }
  const rect = range.getBoundingClientRect()
  const rootRect = root.getBoundingClientRect()
  const top = Math.max(0, rect.top - rootRect.top - 36) + root.scrollTop
  const left = Math.max(0, rect.left - rootRect.left) + root.scrollLeft
  selectionUi.value = { open: true, top, left, start: a, end: b, text: txt.slice(0, 200) }
}

function onTextClick(e: MouseEvent) {
  const el = e.target as HTMLElement
  const annId = el?.closest?.('[data-ann-id]')?.getAttribute?.('data-ann-id') || ''
  if (!annId) return
  const found = (annotations.value || []).find((a) => a.id === annId) || null
  activeAnn.value = found
  clearSelectionUi()
}

async function createHighlight() {
  if (!props.doc?.id || !selectionUi.value.open) return
  annSaving.value = true
  error.value = ''
  try {
    await createAnnotation({
      docId: props.doc.id,
      type: 'highlight',
      text: selectionUi.value.text,
      color: '#fde68a',
      positions: [{ start: selectionUi.value.start, end: selectionUi.value.end }],
    })
    await loadAnnotations()
    clearSelectionUi()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建高亮失败'
  } finally {
    annSaving.value = false
  }
}

async function createComment() {
  if (!props.doc?.id || !selectionUi.value.open) return
  const content = window.prompt('请输入批注内容（comment）', '')
  if (!content || !content.trim()) return
  annSaving.value = true
  error.value = ''
  try {
    await createAnnotation({
      docId: props.doc.id,
      type: 'comment',
      text: selectionUi.value.text,
      content: content.trim(),
      color: '#bfdbfe',
      positions: [{ start: selectionUi.value.start, end: selectionUi.value.end }],
    })
    await loadAnnotations()
    clearSelectionUi()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建批注失败'
  } finally {
    annSaving.value = false
  }
}

async function loadPreview() {
  error.value = ''
  cleanupUrl()
  textPreview.value = null
  if (!props.open || !props.doc?.id) return
  if (!canInline.value && !canText.value) return
  loading.value = true
  try {
    const blob = await downloadDocument(props.doc.id)
    if (canInline.value) {
      blobUrl.value = URL.createObjectURL(blob)
    } else if (canText.value) {
      textPreview.value = await blob.text()
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function download() {
  if (!props.doc?.id) return
  try {
    const blob = await downloadDocument(props.doc.id)
    const url = URL.createObjectURL(blob)
    const a = window.document.createElement('a')
    a.href = url
    a.download = props.doc.name || props.doc.id
    a.click()
    URL.revokeObjectURL(url)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '下载失败'
  }
}

async function loadChunks() {
  if (!props.doc?.id) return
  chunksLoading.value = true
  error.value = ''
  try {
    const res = await listChunks({ docId: props.doc.id, page: 1, size: 200 })
    chunks.value = res.chunks || []
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载 chunks 失败'
  } finally {
    chunksLoading.value = false
  }
}

function selectChunk(c: RagflowChunkListItem) {
  selectedChunk.value = c
  chunkDraft.value = String(c.content_with_weight ?? '')
}

async function saveChunk() {
  if (!props.doc?.id || !selectedChunk.value) return
  chunkSaving.value = true
  error.value = ''
  try {
    await updateChunk({ docId: props.doc.id, chunkId: selectedChunk.value.chunk_id, contentWithWeight: chunkDraft.value })
    await loadChunks()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '保存失败'
  } finally {
    chunkSaving.value = false
  }
}

async function loadAnnotations() {
  if (!props.doc?.id) return
  annLoading.value = true
  error.value = ''
  try {
    const res = await listAnnotations({ docId: props.doc.id, page: 1, pageSize: 200 })
    annotations.value = res.annotations || []
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载批注失败'
  } finally {
    annLoading.value = false
  }
}

async function createAnn() {
  if (!props.doc?.id) return
  annSaving.value = true
  error.value = ''
  try {
    await createAnnotation({
      docId: props.doc.id,
      type: annType.value,
      ...(annText.value.trim() ? { text: annText.value.trim() } : {}),
      ...(annContent.value.trim() ? { content: annContent.value.trim() } : {}),
    })
    annText.value = ''
    annContent.value = ''
    await loadAnnotations()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建批注失败'
  } finally {
    annSaving.value = false
  }
}

async function deleteAnn(id: string) {
  if (!props.doc?.id) return
  if (!window.confirm('确认删除该批注？')) return
  error.value = ''
  try {
    await deleteAnnotation({ annotationId: id, docId: props.doc.id })
    await loadAnnotations()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '删除批注失败'
  }
}

watch(
  () => [props.open, props.doc?.id, props.doc?.name] as const,
  () => {
    tab.value = 'preview'
    selectedChunk.value = null
    chunks.value = []
    annotations.value = []
    if (props.open) loadPreview()
    else cleanupUrl()
  },
)

watch(
  () => tab.value,
  (t) => {
    if (!props.open || !props.doc?.id) return
    if (t === 'chunks' && !chunks.value.length) loadChunks()
    if (t === 'annotations' && !annotations.value.length) loadAnnotations()
    if (t === 'preview') loadPreview()
    // For text preview, load annotations so we can render highlights inline.
    if (t === 'preview' && canText.value && !annotations.value.length) loadAnnotations()
  },
)

onBeforeUnmount(() => cleanupUrl())
</script>

<style scoped>
.backdrop {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.35);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  z-index: 60;
}
.modal {
  width: min(1100px, 100%);
  height: min(84vh, 860px);
  background: white;
  border-radius: 12px;
  border: 1px solid #e5e7eb;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.header {
  padding: 12px 16px;
  border-bottom: 1px solid #e5e7eb;
  display: flex;
  justify-content: space-between;
  gap: 10px;
}
.title {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.actions {
  display: flex;
  gap: 8px;
}
.tabs {
  display: flex;
  gap: 6px;
  padding: 10px 16px;
  border-bottom: 1px solid #e5e7eb;
}
.tab {
  height: 32px;
  padding: 0 10px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
  font-size: 12px;
}
.tab.active {
  background: #111827;
  color: white;
  border-color: #111827;
}
.body {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 12px 16px;
}
.preview {
  height: 100%;
}
.text-wrap {
  position: relative;
}
.iframe {
  width: 100%;
  height: 70vh;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
}
.text {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-size: 13px;
  line-height: 1.6;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
}
.text-html {
  user-select: text;
}
.text-html :deep(.pre) {
  margin: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', 'Courier New', monospace;
}
.text-html :deep(.hl) {
  border-radius: 4px;
  padding: 0 2px;
  cursor: pointer;
}
.text-html :deep(.hl-highlight) {
  background: #fde68a;
}
.text-html :deep(.hl-comment) {
  background: #bfdbfe;
}
.selbar {
  position: absolute;
  z-index: 10;
  background: #111827;
  color: white;
  border-radius: 10px;
  padding: 6px;
  display: flex;
  gap: 6px;
  box-shadow: 0 8px 20px rgba(0, 0, 0, 0.15);
}
.selbtn {
  height: 28px;
  padding: 0 10px;
  border-radius: 8px;
  border: 1px solid rgba(255, 255, 255, 0.2);
  background: transparent;
  color: white;
  cursor: pointer;
  font-size: 12px;
}
.selbtn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.ann-inline {
  margin-top: 10px;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
  background: #fff;
}
.ann-inline-title {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ann-inline-x {
  margin-left: auto;
  width: 28px;
  height: 28px;
  border-radius: 8px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.ann-inline-text {
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.ann-inline-text .content {
  margin-top: 6px;
}
.chunks {
  display: grid;
  grid-template-columns: 320px 1fr;
  gap: 12px;
  margin-top: 10px;
}
.chunk-list {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  overflow: auto;
  max-height: 64vh;
}
.chunk-item {
  width: 100%;
  text-align: left;
  padding: 10px 10px;
  border: 0;
  border-bottom: 1px solid #f3f4f6;
  background: white;
  cursor: pointer;
}
.chunk-item.selected {
  background: #eef2ff;
}
.chunk-title {
  font-size: 12px;
  font-weight: 700;
}
.chunk-snippet {
  font-size: 12px;
  color: #6b7280;
  margin-top: 4px;
}
.chunk-editor {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.textarea {
  width: 100%;
  min-height: 46vh;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
}
.ann {
  display: grid;
  grid-template-columns: 1fr 340px;
  gap: 12px;
  margin-top: 10px;
}
.ann-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.ann-item {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
}
.ann-title {
  display: flex;
  gap: 8px;
  align-items: center;
}
.ann-text {
  margin-top: 6px;
  font-size: 13px;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
.ann-create {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ann-create input,
.ann-create select {
  height: 34px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 10px;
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
.row {
  display: flex;
  gap: 8px;
  align-items: center;
}
.error {
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
  margin-bottom: 8px;
}
.muted {
  font-size: 12px;
  color: #6b7280;
}
</style>





