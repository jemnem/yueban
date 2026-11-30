<script setup lang="ts">
// 登录页：用户名+密码 → POST /api/auth/login 换会话 token，成功才落 localStorage
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { login } from '../api'

const route = useRoute()
const router = useRouter()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  if (!username.value.trim() || !password.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    const { token } = await login(username.value.trim(), password.value)
    localStorage.setItem('adminToken', token)
    const next = typeof route.query.next === 'string' && route.query.next ? route.query.next : '/'
    router.replace(next)
  } catch (e) {
    error.value = e instanceof Error ? e.message : '登录失败，请重试'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="step">
    <h1 class="q">知乎学伴 · 管理端登录</h1>
    <el-input v-model="username" class="topic" placeholder="用户名" @keyup.enter="submit" />
    <el-input v-model="password" class="topic" type="password" show-password
      placeholder="密码" @keyup.enter="submit" />
    <el-button type="primary" size="large" :loading="busy"
      :disabled="!username.trim() || !password" @click="submit">登录</el-button>
    <p class="err" v-if="error">{{ error }}</p>
  </section>
</template>
