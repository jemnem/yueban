<script setup lang="ts">
// 深度探究页：/inquiry?lesson=<id>（逻辑自 App.vue 逐字搬移）
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import InquiryBoard from '../components/InquiryBoard.vue'
import ProductReviewActions from '../components/ProductReviewActions.vue'
import { getReviewProducts } from '../api'
import { trackVisit } from '@xueban/shared'

const route = useRoute()
const router = useRouter()
const inquiryLessonId = ref((route.query.lesson as string) || '')

// 访问埋点（V1 最小集）：探究无完局/弃坑概念，只计访问数
const inquiryStatus = ref('')
async function reloadStatus() {
  if (!inquiryLessonId.value) return
  try {
    const rv = await getReviewProducts(inquiryLessonId.value)
    inquiryStatus.value = rv.products.find((p: any) => p.product === 'inquiry')?.status || ''
  } catch { /* 忽略 */ }
}
onMounted(() => {
  if (inquiryLessonId.value) { trackVisit(inquiryLessonId.value); void reloadStatus() }
})

function backToInquiry() { router.push({ path: '/', query: { lesson: inquiryLessonId.value } }) }
</script>

<template>
  <!-- 产物级审核操作条（spec: product-review-gate）：审核通过 / 重新生成内嵌探究页 -->
  <ProductReviewActions v-if="inquiryLessonId && inquiryStatus"
    :lesson-id="inquiryLessonId" product="inquiry" :status="inquiryStatus" @changed="reloadStatus" />
  <InquiryBoard :lesson-id="inquiryLessonId" @back="backToInquiry" />
</template>
