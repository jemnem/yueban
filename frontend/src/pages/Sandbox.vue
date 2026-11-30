<script setup lang="ts">
// 沙盘演练页：/sandbox?lesson=<id>，自管轮询（逻辑自 App.vue 逐字搬移）
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { generateInquiry, generateSandbox, getInquiry, getReviewProducts, getSandbox, listLessonSources } from '../api'
import ProductReviewActions from '../components/ProductReviewActions.vue'
import SandboxBoard from '../shared/SandboxBoard.vue'
import ProgressOverlay from '../renderer/ProgressOverlay.vue'
import { sandboxReady } from '../pageState'

const route = useRoute()
const router = useRouter()

const sandboxLessonId = ref('')
const sandboxData = ref<any>(null)
const sandboxStages = ref<{ stage: number; status: string; error: string }[]>([])
const sandboxStatus = ref('draft')
const sandboxError = ref('')
const sandboxSources = ref<any[]>([])
let sandboxTimer = 0
const SANDBOX_STAGE_NAMES = ['决策点抽取', '分支推演', '分支复盘与审核', '落库']
// 生成进度浮层：stage 101-104 映射为横向步进器（与创作页 ProgressOverlay 用法一致）
const sandboxSteps = computed(() => SANDBOX_STAGE_NAMES.map((label, i) => ({
  label,
  status: sandboxStages.value.find((s) => s.stage === i + 101)?.status || 'pending',
})))

const reload = () => openSandbox(sandboxLessonId.value)

async function openSandbox(id: string) {
  sandboxLessonId.value = id
  sandboxError.value = ''
  const r = await getSandbox(id)
  sandboxStatus.value = r.status
  sandboxStages.value = r.stages || []
  if (r.status === 'pending_review') {
    // 待审核：优先展示最新生成的内容（草稿），正式接口返回的是旧通过版
    try {
      const rv = await getReviewProducts(id)
      const d = rv.products.find((p: any) => p.product === 'sandbox')?.draft
      sandboxData.value = d?.draft_json || r.sandbox
      sandboxStatus.value = d?.draft_json ? 'pending_review' : r.status
      try { sandboxSources.value = (await listLessonSources(id)).candidates } catch { /* 不阻塞 */ }
      return
    } catch { /* 回退轮询 */ }
  }
  if (['ready', 'approved'].includes(r.status) && r.sandbox) {
    sandboxData.value = r.sandbox
    try { sandboxSources.value = (await listLessonSources(id)).candidates } catch { /* 溯源信息缺失不阻塞 */ }
    return
  }
  pollSandbox(id)
}

function pollSandbox(id: string) {
  window.clearInterval(sandboxTimer)
  sandboxTimer = window.setInterval(async () => {
    try {
      const r = await getSandbox(id)
      sandboxStatus.value = r.status
      sandboxStages.value = r.stages || []
      if (['ready', 'approved', 'pending_review'].includes(r.status) && r.sandbox) {
        window.clearInterval(sandboxTimer)
        sandboxData.value = r.sandbox
        try { sandboxSources.value = (await listLessonSources(id)).candidates } catch { /* 溯源信息缺失不阻塞 */ }
      }
      if (r.status === 'failed') {
        window.clearInterval(sandboxTimer)
        sandboxError.value = (r.stages || []).find((s: any) => s.status === 'failed')?.error || '生成失败'
      }
    } catch { /* 轮询容错，下次再取 */ }
  }, 2000)
}

async function startSandbox(id: string) {
  sandboxError.value = ''
  await generateSandbox(id)
  sandboxStatus.value = 'generating'
  pollSandbox(id)
}

function backToLesson() { router.push({ path: '/', query: { lesson: sandboxLessonId.value } }) }

// 沙盘终局 CTA：就绪直达，未生成触发生成后进入（作业页自管轮询）
async function onInquiryCta() {
  const r = await getInquiry(sandboxLessonId.value)
  if (r.status !== 'ready') await generateInquiry(sandboxLessonId.value)
  router.push({ path: '/inquiry', query: { lesson: sandboxLessonId.value } })
}

onMounted(async () => {
  const id = (route.query.lesson as string) || ''
  if (!id) return
  await openSandbox(id)
  // 预览页 CTA 触发的自动推演：sessionStorage 标记避免污染 URL（刷新后不重复触发）
  const go = sessionStorage.getItem('xueban_sandbox_go')
  if (go === id) {
    sessionStorage.removeItem('xueban_sandbox_go')
    if (sandboxStatus.value === 'draft' || sandboxStatus.value === 'failed') await startSandbox(id)
  }
})

watch(sandboxData, (v) => { sandboxReady.value = !!v }, { immediate: true })
onBeforeUnmount(() => { window.clearInterval(sandboxTimer); sandboxReady.value = false })
</script>

<template>
  <!-- 沙盘演练页（spec: sandbox-ui） -->
  <!-- 产物级审核（spec: product-review-gate）：审核操作内嵌沙盘页面，pending_review 时以审核为主视图 -->

  <!-- 审核操作条：叠加在原预览之上（pending=通过/驳回；approved=撤回/重生成） -->
  <ProductReviewActions v-if="['pending_review', 'approved'].includes(sandboxStatus) && sandboxData"
    :lesson-id="sandboxLessonId" product="sandbox" :status="sandboxStatus" @changed="reload" />

  <SandboxBoard v-if="sandboxData && ['approved', 'pending_review'].includes(sandboxStatus)" :data="sandboxData" :sources="sandboxSources" :lesson="sandboxLessonId"
    @back="backToLesson" @inquiry="onInquiryCta" />

  <!-- 沙盘生成等待页（生成中盖进度浮层，轮询） -->
  <section v-else class="step">
    <h2 class="step-title">沙盘演练 <small>（推演工序）</small></h2>
    <p class="err" v-if="sandboxError">{{ sandboxError }}</p>
    <div class="actions">
      <el-button v-if="['draft', 'failed'].includes(sandboxStatus)" type="primary" size="large" @click="startSandbox(sandboxLessonId)">
        {{ sandboxStatus === 'failed' ? '重试推演' : '开始推演' }}
      </el-button>
    </div>
  </section>

  <!-- 沙盘生成进度浮层：横向步进器 -->
  <ProgressOverlay v-if="!sandboxData && sandboxStatus === 'generating'" :steps="sandboxSteps"
    :note="`推演生成中，约 1-2 分钟 · ${sandboxSteps.filter((s) => s.status === 'done').length} / ${SANDBOX_STAGE_NAMES.length} 阶段完成`" />
</template>
