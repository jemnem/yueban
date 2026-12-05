<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { LessonRenderer } from '@xueban/shared'
import { getPlay, nextFold, foldRoute, FOLD_LABEL, type FoldKey } from '../api'
import { trackVisit } from '@xueban/shared'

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
// 下一折级联（spec: portal-product-flow）：导读读完后出口屏指向下一个仍上架的产物；没有则不渲染出口屏
const next = computed(() => nextFold(data.value?.folds_available, 'content'))
// 出口屏文案按下一折定制（沙盘=推演话术 / 探究=多视角话术）
const EXIT_BODY: Partial<Record<FoldKey, string>> = {
  inquiry: '你已经看到这节课的四件事与完整因果。<br>深度探究里，有多视角的分析与论证——<br>换一个立场，再看一遍这段历史。',
}
const EXIT_NOTE: Partial<Record<FoldKey, string>> = {
  inquiry: '多视角 · 供思辨 · 观点不设标准答案',
}
const backToPkg = () => router.push(`/pkg/${route.params.id as string}`)
const goNext = () => next.value && router.push(foldRoute(next.value, route.params.id as string))
</script>

<template>
  <main class="page page-wide">
    <div v-if="err" class="err">{{ err }}<br /><button class="ghost" @click="backToPkg">返回卷宗架</button></div>
    <div v-else-if="!data" class="loading">展开案卷…</div>
    <div v-else-if="!content" class="err">导读内容缺失。<button class="ghost" @click="backToPkg">回到卷宗</button></div>
    <div v-else class="fold-view" style="--pager-bottom: 64px">
      <LessonRenderer :lesson="content"
        :sandbox-label="next === 'sandbox' ? FOLD_LABEL.sandbox : undefined"
        :next-label="next && next !== 'sandbox' ? FOLD_LABEL[next] : undefined"
        :exit-body="next ? EXIT_BODY[next] : undefined"
        :exit-note="next ? EXIT_NOTE[next] : undefined"
        back-label="回到卷宗" @sandbox="goNext" @next="goNext" @back="backToPkg" />
    </div>
  </main>
</template>
