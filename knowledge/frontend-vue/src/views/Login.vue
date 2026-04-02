<template>
  <div class="page">
    <div class="card">
      <h2>登录（Vue 迁移版）</h2>
      <p class="muted">
        Vue 前端运行在 <code>localhost:3001</code>，与 Next 前端的 <code>3000</code> 不是同一站点，因此需要单独登录（token
        存在各自的 localStorage）。
      </p>

      <form class="form" @submit.prevent="handleLogin">
        <div v-if="error" class="error">{{ error }}</div>

        <label>
          <div class="label">Email</div>
          <input v-model="email" type="email" placeholder="you@example.com" required />
        </label>

        <label>
          <div class="label">Password</div>
          <input v-model="password" type="password" placeholder="••••••••" required />
        </label>

        <button type="submit" :disabled="loading">{{ loading ? 'Signing in...' : 'Sign in' }}</button>
      </form>

      <div class="links">
        <button class="link" type="button" @click="router.push('/signup')">没有账号？去注册</button>
      </div>

      <details class="details">
        <summary>已有 token？直接粘贴导入</summary>
        <div class="muted">把 Next 前端（3000）localStorage 里的 token 粘贴到这里即可。</div>
        <div class="row">
          <input v-model="tokenInput" placeholder="Authorization token..." />
          <button type="button" @click="importToken" :disabled="!tokenInput.trim()">导入</button>
        </div>
      </details>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiFetch } from '../lib/api/client'
import { rsaEncryptPassword } from '../lib/crypto'

/**
 * 标题: Vue Login - 登录并写入 localStorage.token
 *
 * Why:
 *  - Vue 迁移版与 Next 前端不同源，必须单独获取 token，才能访问 /v1 接口。
 */
const router = useRouter()
const email = ref('')
const password = ref('')
const loading = ref(false)
const error = ref('')
const tokenInput = ref('')

function parseRagflowMessage(raw: string): string {
  if (!raw) return ''
  try {
    const parsed = JSON.parse(raw) as any
    if (parsed?.message) return String(parsed.message)
    return raw
  } catch {
    return raw
  }
}

async function handleLogin() {
  loading.value = true
  error.value = ''
  try {
    const encrypted = rsaEncryptPassword(password.value)
    const resp = await apiFetch('/user/login', {
      method: 'POST',
      body: JSON.stringify({ email: email.value, password: encrypted }),
    })
    const token = resp.headers.get('authorization') || resp.headers.get('Authorization') || ''
    if (!token) {
      const raw = await resp.text().catch(() => '')
      const msg = parseRagflowMessage(raw)
      throw new Error(msg || 'Login failed (no Authorization header returned)')
    }
    window.localStorage.setItem('token', token)
    router.replace('/dashboard')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Login failed'
  } finally {
    loading.value = false
  }
}

function importToken() {
  const t = tokenInput.value.trim()
  if (!t) return
  window.localStorage.setItem('token', t)
  router.replace('/dashboard')
}
</script>

<style scoped>
.page {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}
.card {
  width: 520px;
  border: 1px solid #e5e7eb;
  border-radius: 12px;
  padding: 16px;
}
.muted {
  color: #6b7280;
  font-size: 13px;
  line-height: 1.6;
}
.form {
  margin-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.label {
  font-size: 12px;
  color: #374151;
  font-weight: 600;
  margin-bottom: 6px;
}
input {
  width: 100%;
  height: 40px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  padding: 0 12px;
}
button {
  height: 40px;
  border: 1px solid #e5e7eb;
  border-radius: 10px;
  background: #111827;
  color: white;
  cursor: pointer;
}
button:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
.error {
  border: 1px solid #fecaca;
  background: #fef2f2;
  color: #b91c1c;
  padding: 10px 12px;
  border-radius: 10px;
  font-size: 13px;
}
.details {
  margin-top: 12px;
}
.links {
  margin-top: 12px;
  display: flex;
  justify-content: space-between;
}
.link {
  height: 34px;
  background: white;
  color: #111827;
}
.row {
  margin-top: 8px;
  display: flex;
  gap: 8px;
}
.row input {
  flex: 1;
}
.row button {
  width: 100px;
  background: white;
  color: #111827;
}
</style>



