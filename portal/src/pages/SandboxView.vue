<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import SandboxBoard from '@shared/SandboxBoard.vue'
import { getPlay } from '../api'

const route = useRoute()
const router = useRouter()
const data = ref<Awaited<ReturnType<typeof getPlay>> | null>(null)
const err = ref('')

onMounted(async () => {
  try {
    data.value = await getPlay(route.params.id as string)
  } catch (e: any) {
    err.value = e.message
  }
})
// 折三：完局后服务端下发的 sandbox_json（与教师端同一份 SandboxBoard，D1）
const sandbox = computed(() => data.value?.folds?.sandbox || null)
</script>

<template>
  <main class="page page-wide">
    <div v-if="err" class="err">{{ err }}<br /><button class="ghost" @click="router.push('/')">返回卷宗架</button></div>
    <div v-else-if="!data" class="loading">展开沙盘…</div>
    <div v-else-if="!data.finished" class="gate">
      <p>🔒 完局第一折（剧本杀）后，沙盘演练才会解锁。</p>
      <button class="ghost" @click="router.push(`/play/${data.lesson_id}`)">去推演 →</button>
    </div>
    <template v-else>
      <section class="detail-hero"><h1>{{ data.title }} · 沙盘推演</h1></section>
      <div v-if="sandbox" class="fold-view">
        <SandboxBoard :data="sandbox" :lesson="data.lesson_id" @back="router.push(`/pkg/${data!.lesson_id}`)" @inquiry="router.push(`/inquiry/${data!.lesson_id}`)" />
      </div>
      <div v-else class="err">沙盘数据缺失。</div>
    </template>
  </main>
</template>
