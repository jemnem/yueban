<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getCatalog, getPlayProgress } from '../api'
import { getAnonUuid } from '../user'
import { loggedIn, loginEmail, signOut, authAvailable } from '../auth'
import { notify } from '../ui'

const router = useRouter()
const pkgs = ref<Awaited<ReturnType<typeof getCatalog>>['packages']>([])
const finishedMap = ref<Record<string, boolean>>({})

onMounted(async () => {
  try {
    const { packages } = await getCatalog()
    pkgs.value = packages
    // 完局进度：单次轻量请求（P1 修复：不再逐包拉全量 play 数据）
    const { progress } = await getPlayProgress()
    finishedMap.value = progress
  } catch { /* 目录/进度失败不阻塞我的页 */ }
})

function onLogin() {
  // 知乎 OAuth 未批准前不展示（spec: email-otp-login 任务 6.1），登录入口走邮箱验证码
  // 携带来源页：登录成功后回跳「我的」恢复意图（optimize-email-login-flow design D4）
  router.push({ path: '/login', query: { redirect: '/me' } })
}

async function onLogout() {
  await signOut()
  // SIGNED_OUT 事件会把 loggedIn 归零（auth.ts onAuthStateChange）；本机匿名进度不受影响
  notify('已退出登录，本机进度保留')
}

const open = (id: string) => router.push(`/pkg/${id}`)
</script>

<template>
  <main class="page">
    <section class="hero"><h1>我的卷宗</h1></section>
    <div class="me-grid">
      <div class="me-card">
      <h3>匿名玩家</h3>
      <p>当前以匿名身份游玩：进度与选择仅保存在本机与服务端匿名档案中，不涉及任何个人信息。</p>
      <div class="me-uid">匿名 ID：{{ getAnonUuid() }}</div>
      <div class="me-list">
        <div v-if="!pkgs.length" class="me-item"><span>暂无上架卷宗</span></div>
        <div v-for="p in pkgs" :key="p.lesson_id" class="me-item" @click="open(p.lesson_id)" style="cursor: pointer">
          <span>{{ p.title }}</span>
          <span class="st">{{ finishedMap[p.lesson_id] ? '已完局 · 可复盘' : '进行中' }}</span>
        </div>
      </div>
    </div>

    <!-- 登录态：账号卡（spec: email-otp-login 任务 6.2） -->
    <div v-if="loggedIn" class="me-card">
      <h3>账号</h3>
      <p>已解锁全部历史档案，畅玩无阻。</p>
      <div class="me-uid">邮箱：{{ loginEmail || '已登录' }}</div>
      <div style="display: grid; margin-top: 12px">
        <button class="primary" style="font-size: 14px; padding: 12px" @click="onLogout">退出登录</button>
      </div>
    </div>

    <!-- 匿名态：登录入口卡（spec: email-otp-login 任务 6.1；知乎入口在其能力启用前不展示） -->
    <div v-else class="me-card">
      <h3>账号</h3>
      <p>登录后可解锁全部历史档案。</p>
      <div v-if="authAvailable" style="display: grid; margin-top: 12px">
        <button class="primary" style="font-size: 14px; padding: 12px" @click="onLogin">使用邮箱验证码登录</button>
      </div>
      <p v-else style="margin-top: 12px; font-size: 12px; color: var(--ink-2)">登录暂未开放</p>
    </div>
    </div>
  </main>
</template>
