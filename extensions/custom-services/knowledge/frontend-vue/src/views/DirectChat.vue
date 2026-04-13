<template>
  <div class="layout">
    <ChatSidebar mode="direct" />
    <section class="content">
      <header class="header">
        <div>
          <div class="title">直接对话（Vue）</div>
          <div class="subtitle">会话持久化：/v1/conversation/*</div>
        </div>
      </header>

      <div class="messages">
        <div v-if="error" class="error">{{ error }}</div>
        <div v-for="m in messages" :key="m.id" class="row" :class="{ right: m.role === 'user' }">
          <div class="bubble">
            <div class="text">{{ m.content }}</div>
            <div class="time">{{ m.timestamp }}</div>
          </div>
        </div>
      </div>

      <form class="input" @submit.prevent="handleSend">
        <input v-model="input" :disabled="loading" placeholder="问我任何问题..." />
        <button type="submit" :disabled="loading || !input.trim()">发送</button>
      </form>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ChatSidebar from '../components/ChatSidebar.vue'
import {
  completionSse,
  createConversation,
  ensureDirectDialogId,
  getConversation,
  type RagflowChatMessage,
} from '../lib/api/ragflowConversation'

type UiMessage = { id: string; role: 'user' | 'assistant'; content: string; timestamp: string }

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

async function bootstrap() {
  error.value = ''
  try {
    const dialogId = await ensureDirectDialogId()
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
    router.replace(`/dashboard/chat?chat=${encodeURIComponent(conv.id)}`)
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

async function handleSend() {
  if (!input.value.trim() || loading.value) return
  if (!conversationId.value) {
    error.value = '对话尚未初始化完成，请稍后再试'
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
    const current = [...messages.value]
    const answer = await completionSse({ conversationId: conversationId.value, messages: toRagflowMessages(current) })
    const assistant: UiMessage = {
      id: (Date.now() + 1).toString(),
      role: 'assistant',
      content: answer,
      timestamp: nowLocal(),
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
}
.title {
  font-weight: 700;
}
.subtitle {
  font-size: 12px;
  color: #6b7280;
  margin-top: 2px;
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
  background: #f9fafb;
  border-radius: 12px;
  padding: 10px 12px;
}
.row.right .bubble {
  background: #111827;
  color: white;
  border-color: #111827;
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
.error {
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
}
</style>



