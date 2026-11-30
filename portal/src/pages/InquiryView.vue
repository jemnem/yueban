<script setup lang="ts">
/** 折四深度探究（竖屏）：已生成分析的卡片墙 → 点卡片读内容（阅读态统一由 shared/InquiryReader 渲染）。
 * 生成（含视角选择/自定义）在管理后台完成，学生侧纯浏览（用户指示 2026-11-27）。 */
import { onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import InquiryReader from '@shared/InquiryReader.vue'
import { getInquiryAnalyses, getInquiryCard } from '../api'
import { trackVisit } from '@shared/beacon'

const route = useRoute()
const lessonId = route.params.id as string

const gate = ref(false)
const err = ref('')
const loading = ref(true)
const analyses = ref<any[]>([])

onMounted(load)
async function load() {
  loading.value = true
  try {
    analyses.value = (await getInquiryAnalyses(lessonId)).analyses || []
    trackVisit(lessonId) // 访问埋点：仅内容可读（未过完局门槛）才计数
  } catch (e: any) {
    if (e.code === 403) gate.value = true
    else err.value = e.message
  }
  loading.value = false
}
</script>

<template>
  <main class="page">
    <div v-if="gate" class="gate">
      <p>🔒 完局第一折（剧本杀）后，深度探究才会解锁。</p>
      <button class="ghost" @click="$router.push(`/play/${lessonId}`)">去推演 →</button>
    </div>
    <template v-else>
      <div class="meta-row">
        <span>第肆折 · 深度探究</span>
      </div>
      <InquiryReader :analyses="analyses" :load-card="getInquiryCard" />
      <p v-if="err" class="err">{{ err }}</p>
    </template>
    <div v-if="!gate && loading" class="loading">展开卷宗…</div>
  </main>
</template>

<style scoped>
.gate { text-align: center; padding: 80px 20px; font-size: 14px; color: var(--ink-2); }
</style>
