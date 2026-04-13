<template>
  <aside class="sidebar">
    <div class="nav">
      <button class="nav-item" :class="{ active: isActive('/dashboard/chat') }" @click="go('/dashboard/chat')">
        直接对话
      </button>
      <button class="nav-item" :class="{ active: isActive('/dashboard/multi-chat') }" @click="go('/dashboard/multi-chat')">
        多知识库对话
      </button>
      <button class="nav-item" :class="{ active: isActive('/dashboard/documents') }" @click="go('/dashboard/documents')">文档中心</button>
      <button class="nav-item" :class="{ active: isActive('/dashboard') }" @click="go('/dashboard')">知识库</button>
    </div>

    <div class="section">
      <div class="section-header">
        <div class="section-title">对话记录</div>
        <button class="icon-btn" @click="handleNewChat" :disabled="loading">+</button>
      </div>

      <div v-if="error" class="error">{{ error }}</div>
      <div v-if="loading" class="muted">加载中...</div>

      <div class="chats">
        <button
          v-for="c in chats"
          :key="c.id"
          class="chat-item"
          :class="{ selected: currentChatId === c.id }"
          @click="go(`${basePath}?chat=${encodeURIComponent(c.id)}`)"
        >
          <div class="chat-title">{{ c.title }}</div>
          <div class="chat-meta">{{ c.timestamp }}</div>
        </button>
      </div>
    </div>
  </aside>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import {
  createConversation,
  ensureDirectDialogId,
  ensureMultiDialogId,
  listConversations,
  type RagflowConversation,
} from '../lib/api/ragflowConversation'

/**
 * 标题: ChatSidebar - Vue 迁移期对话侧边栏（direct/multi）
 *
 * Input:
 *  - props.mode: 'direct'|'multi'
 *
 * Output:
 *  - side effects:
 *      - 导航路由
 *      - 拉取/创建会话（/v1/conversation/*）
 *
 * Why:
 *  - 对齐 Next 前端的 `ChatHistorySidebar` 体验：新建会话、会话列表与切换。
 */
const props = defineProps<{
  mode: 'direct' | 'multi' | 'kb'
  kbId?: string
  kbName?: string
}>()

const router = useRouter()
const route = useRoute()

const loading = ref(false)
const error = ref('')
const dialogId = ref<string | null>(null)
const conversations = ref<RagflowConversation[]>([])

const currentChatId = computed(() => String(route.query.chat || '') || '')
const basePath = computed(() => {
  if (props.mode === 'multi') return '/dashboard/multi-chat'
  if (props.mode === 'kb') return `/dashboard/knowledge-base/${encodeURIComponent(String(props.kbId || ''))}`
  return '/dashboard/chat'
})

/**
 * 标题: isActive - 计算侧边栏导航高亮状态
 *
 * Input:
 *  - basePath (string, required): 目标页面 path 前缀，例如 `/dashboard/documents`
 *
 * Output:
 *  - return (boolean): 当前路由是否命中该 path（用于 active 样式）
 *
 * Why:
 *  - DashboardHome 等非聊天页以前强制高亮 “直接对话”（因为 props.mode=direct），导致用户误以为没有“文档中心”入口。
 *  - 用 route.path 做高亮更符合直觉。
 *
 * References:
 *  - Vue Router - https://router.vuejs.org/
 *
 * Calls:
 *  - route.path (vue-router): 读取当前 path
 *
 * Example:
 *  - 输入: basePath="/dashboard" 且 route.path="/dashboard" -> 输出: true
 */
function isActive(basePath: string): boolean {
  const p = String(route.path || '')
  if (basePath === '/dashboard') return p === '/dashboard' || p.startsWith('/dashboard/knowledge-base/')
  return p === basePath || p.startsWith(basePath + '/')
}

function convTimestamp(conv: any): string {
  const t = conv?.update_time ?? conv?.create_time ?? conv?.created_at
  try {
    if (typeof t === 'number') {
      const ms = t > 1e12 ? t : t * 1000
      return new Date(ms).toLocaleDateString()
    }
    if (typeof t === 'string') return new Date(t).toLocaleDateString()
  } catch {
    // ignore
  }
  return new Date().toLocaleDateString()
}

const chats = computed(() => {
  return (conversations.value || []).map((c) => ({
    id: c.id,
    title:
      c.name ||
      (c.message || []).find((m: any) => m.role === 'user')?.content?.slice(0, 20) ||
      'New conversation',
    timestamp: convTimestamp(c),
  }))
})

function go(path: string) {
  router.push(path)
}

async function reload() {
  loading.value = true
  error.value = ''
  try {
    if (props.mode === 'multi') dialogId.value = await ensureMultiDialogId()
    else if (props.mode === 'kb') {
      const kbId = String(props.kbId || '').trim()
      if (!kbId) throw new Error('kbId is required for kb mode')
      // Lazy import to avoid circular deps for non-kb pages.
      const mod = await import('../lib/api/ragflowConversation')
      dialogId.value = await (mod as any).ensureKbDialogId({ kbId, kbName: props.kbName })
    } else dialogId.value = await ensureDirectDialogId()
    conversations.value = await listConversations(dialogId.value)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '加载失败'
  } finally {
    loading.value = false
  }
}

async function handleNewChat() {
  try {
    loading.value = true
    error.value = ''
    let did = dialogId.value
    if (!did) {
      if (props.mode === 'multi') did = await ensureMultiDialogId()
      else if (props.mode === 'kb') {
        const kbId = String(props.kbId || '').trim()
        if (!kbId) throw new Error('kbId is required for kb mode')
        const mod = await import('../lib/api/ragflowConversation')
        did = await (mod as any).ensureKbDialogId({ kbId, kbName: props.kbName })
      } else did = await ensureDirectDialogId()
    }
    const conv = await createConversation({ dialogId: did })
    conversations.value = [conv, ...(conversations.value || [])]
    go(`${basePath.value}?chat=${encodeURIComponent(conv.id)}`)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '创建新对话失败'
  } finally {
    loading.value = false
  }
}

onMounted(reload)
watch(
  () => props.mode,
  () => reload(),
)

watch(
  () => props.kbId,
  () => {
    if (props.mode === 'kb') reload()
  },
)
</script>

<style scoped>
.sidebar {
  width: 280px;
  border-right: 1px solid #e5e7eb;
  height: 100%;
  display: flex;
  flex-direction: column;
}
.nav {
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-bottom: 1px solid #e5e7eb;
}
.nav-item {
  text-align: left;
  padding: 10px 12px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  cursor: pointer;
}
.nav-item.active {
  background: #eef2ff;
  border-color: #c7d2fe;
  font-weight: 600;
}
.section {
  padding: 12px;
  display: flex;
  flex-direction: column;
  min-height: 0;
  gap: 8px;
}
.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.section-title {
  font-size: 12px;
  color: #6b7280;
  font-weight: 700;
}
.icon-btn {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.chats {
  min-height: 0;
  overflow: auto;
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding-right: 6px;
}
.chat-item {
  text-align: left;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #e5e7eb;
  background: white;
  cursor: pointer;
}
.chat-item.selected {
  border-color: #a5b4fc;
  background: #eef2ff;
}
.chat-title {
  font-size: 13px;
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.chat-meta {
  font-size: 11px;
  color: #6b7280;
  margin-top: 4px;
}
.muted {
  font-size: 12px;
  color: #6b7280;
}
.error {
  font-size: 12px;
  color: #dc2626;
}
</style>



