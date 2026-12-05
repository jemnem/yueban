<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { SandboxBoard } from '@xueban/shared'
import { getPlay, nextFold } from '../api'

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
// 折三：服务端下发的 sandbox_json（与教师端同一份 SandboxBoard，D1；全折开锁，仅审核闸门）
const sandbox = computed(() => data.value?.folds?.sandbox || null)
// 下一折级联（spec: portal-product-flow）：复盘面板的「下一步：深度探究」仅在该产物上架时显示
const next = computed(() => nextFold(data.value?.folds_available, 'sandbox'))
</script>

<template>
  <main class="page page-wide">
    <div v-if="err" class="err">{{ err }}<br /><button class="ghost" @click="router.push('/')">返回卷宗架</button></div>
    <div v-else-if="!data" class="loading">展开沙盘…</div>
    <template v-else>
      <section class="detail-hero"><h1>{{ data.title }} · 沙盘推演</h1></section>
      <div v-if="sandbox" class="fold-view">
        <SandboxBoard :data="sandbox" :lesson="data.lesson_id" :has-inquiry="next === 'inquiry'"
          @back="router.push(`/pkg/${data!.lesson_id}`)" @inquiry="router.push(`/inquiry/${data!.lesson_id}`)" />
      </div>
      <div v-else class="err">沙盘数据缺失。</div>
    </template>
  </main>
</template>
