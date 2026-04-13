<template>
  <div class="layout">
    <ChatSidebar mode="direct" />
    <section class="content">
      <header class="header">
        <div>
          <div class="title">知识库（Vue）</div>
          <div class="subtitle">管理知识库，并进入单知识库对话/文档中心/多知识库对话。</div>
        </div>
        <div class="header-actions">
          <button class="btn" type="button" @click="openCreate = true">新建知识库</button>
          <button class="btn" type="button" @click="reload" :disabled="loading">刷新</button>
        </div>
      </header>

      <div class="toolbar">
        <input v-model="keyword" placeholder="搜索知识库..." />
        <button class="btn" type="button" @click="go('/dashboard/chat')">直接对话</button>
        <button class="btn" type="button" @click="go('/dashboard/documents')">文档中心</button>
        <button class="btn" type="button" @click="go('/dashboard/multi-chat')">多知识库对话</button>
      </div>

      <div v-if="error" class="error">{{ error }}</div>
      <div v-if="loading" class="muted">加载中...</div>

      <div class="grid">
        <div v-for="kb in filteredKbs" :key="kb.id" class="kb-card">
          <div class="kb-name">{{ kb.name }}</div>
          <div class="kb-desc">{{ kb.description || '—' }}</div>
          <div class="kb-meta">docs: {{ kb.documentCount ?? 0 }}</div>
          <div class="kb-actions">
            <button class="small" type="button" @click="goKbChat(kb)">进入对话</button>
            <button class="small" type="button" @click="goUpload(kb)">上传文档</button>
            <button class="small" type="button" @click="editKb(kb)">编辑</button>
            <button class="small danger" type="button" @click="removeKb(kb)">删除</button>
          </div>
        </div>
      </div>

      <!-- create dialog -->
      <div v-if="openCreate" class="modal-backdrop" @click.self="openCreate = false">
        <div class="modal">
          <div class="modal-header">
            <div>
              <div class="modal-title">新建知识库</div>
              <div class="modal-subtitle">创建后可在“进入对话”中使用。</div>
            </div>
            <button class="icon" type="button" @click="openCreate = false">×</button>
          </div>
          <div class="modal-body">
            <label class="field">
              <div class="label">名称</div>
              <input v-model="createName" placeholder="例如：产品文档" />
            </label>
            <label class="field">
              <div class="label">描述</div>
              <textarea v-model="createDesc" class="textarea" placeholder="可选" />
            </label>
          </div>
          <div class="modal-footer">
            <button class="btn" type="button" @click="openCreate = false">取消</button>
            <button class="btn primary" type="button" @click="doCreate" :disabled="!createName.trim() || loading">
              创建
            </button>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import ChatSidebar from '../components/ChatSidebar.vue'
import { createKnowledgeBase, deleteKnowledgeBase, getKnowledgeBases, updateKnowledgeBase, type KnowledgeBase } from '../lib/api/knowledgeBases'

/**
 * 标题: DashboardHome - 知识库列表（Vue 迁移版）
 *
 * Why:
 *  - 对齐 Next `dashboard/page.tsx`：提供 KB 列表/搜索/创建/删除/进入单 KB 对话的入口。
 */

const router = useRouter()
const loading = ref(false)
const error = ref('')
const keyword = ref('')
const kbs = ref<KnowledgeBase[]>([])

const openCreate = ref(false)
const createName = ref('')
const createDesc = ref('')

function go(path: string) {
  router.push(path)
}

function goKbChat(kb: KnowledgeBase) {
  router.push(`/dashboard/knowledge-base/${encodeURIComponent(kb.id)}`)
}

/**
 * 标题: goUpload - 跳转到文档中心并预选上传目标知识库
 *
 * Input:
 *  - kb (KnowledgeBase, required): 目标知识库
 *
 * Output:
 *  - side effects: 路由跳转到 `/dashboard/documents?kb=<kbId>`
 *
 * Why:
 *  - 降低“上传入口难找”的成本：在 KB 列表卡片上直接提供上传按钮。
 *
 * References:
 *  - Vue Router - https://router.vuejs.org/
 *
 * Calls:
 *  - router.push (vue-router): 路由导航
 *
 * Example:
 *  - 输入: kb.id="abc" -> 输出: 跳转到 `/dashboard/documents?kb=abc`
 */
function goUpload(kb: KnowledgeBase) {
  router.push(`/dashboard/documents?kb=${encodeURIComponent(String(kb.id))}`)
}

const filteredKbs = computed(() => {
  const k = keyword.value.trim().toLowerCase()
  if (!k) return kbs.value
  return kbs.value.filter((x) => x.name.toLowerCase().includes(k) || x.id.toLowerCase().includes(k))
})

async function reload() {
  loading.value = true
  error.value = ''
  try {
    kbs.value = await getKnowledgeBases()
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function doCreate() {
  if (!createName.value.trim()) return
  loading.value = true
  error.value = ''
  try {
    const kb = await createKnowledgeBase({ name: createName.value.trim(), description: createDesc.value.trim() })
    kbs.value = [kb, ...kbs.value]
    createName.value = ''
    createDesc.value = ''
    openCreate.value = false
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建失败'
  } finally {
    loading.value = false
  }
}

async function removeKb(kb: KnowledgeBase) {
  if (!window.confirm(`确认删除知识库：${kb.name}？`)) return
  loading.value = true
  error.value = ''
  try {
    await deleteKnowledgeBase(kb.id)
    kbs.value = kbs.value.filter((x) => x.id !== kb.id)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '删除失败'
  } finally {
    loading.value = false
  }
}

async function editKb(kb: KnowledgeBase) {
  const name = window.prompt('更新知识库名称', kb.name)
  if (!name || !name.trim() || name.trim() === kb.name) return
  loading.value = true
  error.value = ''
  try {
    const updated = await updateKnowledgeBase(kb.id, { name: name.trim() })
    kbs.value = kbs.value.map((x) => (x.id === kb.id ? updated : x))
  } catch (e) {
    error.value = e instanceof Error ? e.message : '更新失败'
  } finally {
    loading.value = false
  }
}

onMounted(reload)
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
.header-actions {
  display: flex;
  gap: 8px;
}
.toolbar {
  padding: 12px 16px;
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  border-bottom: 1px solid #e5e7eb;
}
.toolbar input {
  height: 36px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 10px;
  min-width: 280px;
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
.grid {
  flex: 1;
  min-height: 0;
  overflow: auto;
  padding: 16px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.kb-card {
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.kb-name {
  font-weight: 800;
}
.kb-desc {
  font-size: 13px;
  color: #6b7280;
  min-height: 34px;
}
.kb-meta {
  font-size: 12px;
  color: #6b7280;
}
.kb-actions {
  display: flex;
  gap: 8px;
  margin-top: 6px;
}
.small {
  height: 32px;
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
  margin: 10px 16px 0;
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
}
.muted {
  margin: 10px 16px 0;
  font-size: 12px;
  color: #6b7280;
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
  width: min(680px, 100%);
  height: min(70vh, 520px);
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
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.field .label {
  font-size: 12px;
  color: #374151;
  font-weight: 700;
  margin-bottom: 6px;
}
.field input {
  height: 38px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 10px;
}
.textarea {
  width: 100%;
  min-height: 120px;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 10px 12px;
  font-size: 13px;
  line-height: 1.6;
}
.modal-footer {
  padding: 12px 16px;
  border-top: 1px solid #e5e7eb;
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>



