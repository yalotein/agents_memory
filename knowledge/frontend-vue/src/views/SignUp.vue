<template>
  <div class="page">
    <div class="card">
      <h2>注册（Vue 迁移版）</h2>
      <p class="muted">
        如果后端开启了注册（<code>REGISTER_ENABLED</code>），你可以在这里新建账号；成功后会自动写入
        <code>localStorage.token</code> 并跳转到控制台。
      </p>

      <form class="form" @submit.prevent="handleSignUp">
        <div v-if="error" class="error">{{ error }}</div>

        <label>
          <div class="label">Nickname（可选）</div>
          <input v-model="nickname" type="text" placeholder="Your name" />
        </label>

        <label>
          <div class="label">Email</div>
          <input v-model="email" type="email" placeholder="you@example.com" required />
        </label>

        <label>
          <div class="label">Password</div>
          <input v-model="password" type="password" placeholder="••••••••" required />
        </label>

        <label>
          <div class="label">Confirm password</div>
          <input v-model="confirmPassword" type="password" placeholder="••••••••" required />
        </label>

        <button type="submit" :disabled="loading">{{ loading ? 'Creating account...' : 'Create account' }}</button>
      </form>

      <div class="links">
        <button class="link" type="button" @click="router.push('/login')">已有账号？去登录</button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiFetch } from '../lib/api/client'
import { rsaEncryptPassword } from '../lib/crypto'

/**
 * 标题: SignUp - 注册并写入 localStorage.token
 *
 * Input:
 *  - nickname/email/password/confirmPassword
 *
 * Output:
 *  - side effects:
 *    - POST /v1/user/register
 *    - localStorage.token 写入
 *
 * Why:
 *  - Vue 迁移版需独立支持注册；否则用户看到“email not registered”无法自助创建账号。
 *
 * References:
 *  - Backend: `ragflow/api/apps/user_app.py#/register`（受 REGISTER_ENABLED 控制）
 */

const router = useRouter()
const nickname = ref('')
const email = ref('')
const password = ref('')
const confirmPassword = ref('')
const loading = ref(false)
const error = ref('')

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

async function handleSignUp() {
  if (password.value !== confirmPassword.value) {
    error.value = 'Passwords do not match'
    return
  }
  loading.value = true
  error.value = ''
  try {
    const encrypted = rsaEncryptPassword(password.value)
    const derivedNickname =
      nickname.value.trim() || (email.value.includes('@') ? email.value.split('@')[0] : email.value)

    const resp = await apiFetch('/user/register', {
      method: 'POST',
      body: JSON.stringify({ nickname: derivedNickname, email: email.value, password: encrypted }),
    })

    const token = resp.headers.get('authorization') || resp.headers.get('Authorization') || ''
    if (!token) {
      const raw = await resp.text().catch(() => '')
      const msg = parseRagflowMessage(raw)
      throw new Error(msg || 'Registration failed (no Authorization header returned)')
    }

    window.localStorage.setItem('token', token)
    router.replace('/dashboard')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Registration failed'
  } finally {
    loading.value = false
  }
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
</style>






