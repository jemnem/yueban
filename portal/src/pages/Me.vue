<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getCatalog, getPlayProgress } from '../api'
import { getAnonUuid } from '../user'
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
  // P0：OAuth 未批准 → 提示；P1：跳 /api/oauth/start?anon_uuid=…（302 到知乎授权）
  notify('知乎 OAuth 申请中，暂未开放登录')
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
    <div class="me-card">
      <h3>账号</h3>
      <p>绑定知乎账号后，进度可跨设备漫游（功能筹备中）。登录开放后可在此退出登录。</p>
      <div style="display: grid; margin-top: 12px">
        <button class="primary" style="font-size: 14px; padding: 12px" @click="onLogin">使用知乎账号登录</button>
      </div>
    </div>
    </div>
  </main>
</template>
