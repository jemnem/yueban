<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import LessonRenderer from '@shared/LessonRenderer.vue'
import { getPlay } from '../api'
import { trackVisit } from '@shared/beacon'

const route = useRoute()
const router = useRouter()
const data = ref<Awaited<ReturnType<typeof getPlay>> | null>(null)
const err = ref('')

onMounted(async () => {
  try {
    data.value = await getPlay(route.params.id as string)
    trackVisit(route.params.id as string, 'guide') // 访问埋点：折二案卷导读（仅内容加载成功计数）
  } catch (e: any) {
    err.value = e.message
  }
})
// 折四：案卷导读渲染 content_json（与课件页同一份 LessonRenderer，shared 单一来源 D1）
const content = computed(() => data.value?.folds?.content || null)
</script>

<template>
  <main class="page page-wide">
    <div v-if="err" class="err">{{ err }}<br /><button class="ghost" @click="router.push('/')">返回卷宗架</button></div>
    <div v-else-if="!data" class="loading">展开案卷…</div>
    <template v-else>
      <section class="detail-hero"><h1>{{ data.title }} · 案卷导读</h1></section>
      <div v-if="content" class="fold-view" style="--pager-bottom: 64px">
        <LessonRenderer :lesson="content" sandbox-label="进入沙盘演练" @sandbox="$router.push(`/sandbox/${$route.params.id}`)" back-label="回到卷宗" @back="$router.push(`/pkg/${$route.params.id}`)" />
      </div>
      <div v-else class="err">导读内容缺失。</div>
    </template>
  </main>
</template>
