<script setup lang="ts">
/** 折四深度探究（竖屏）：已生成分析的卡片墙 → 点卡片读内容（阅读态统一由 shared/InquiryReader 渲染）。
 * 生成（含视角选择/自定义）在管理后台完成，学生侧纯浏览（用户指示 2026-11-27）。 */
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { InquiryReader } from '@xueban/shared'
import { getInquiryAnalyses, getInquiryCard } from '../api'
import { trackVisit } from '@xueban/shared'

const route = useRoute()
const lessonId = route.params.id as string

const err = ref('')
const loading = ref(true)
const analyses = ref<any[]>([])

onMounted(load)
async function load() {
  loading.value = true
  try {
    analyses.value = (await getInquiryAnalyses(lessonId)).analyses || []
    trackVisit(lessonId) // 访问埋点：仅内容加载成功计数
  } catch (e: any) {
    err.value = e.message
  }
  loading.value = false
}
</script>

<template>
  <main class="page">
    <div class="meta-row">
      <span>第肆折 · 深度探究</span>
      <button class="ghost back-pkg" @click="$router.push(`/pkg/${lessonId}`)">← 回卷宗</button>
    </div>
    <InquiryReader :analyses="analyses" :load-card="getInquiryCard" />
    <p v-if="err" class="err">{{ err }}</p>
    <div v-if="loading" class="loading">展开卷宗…</div>
  </main>
</template>
