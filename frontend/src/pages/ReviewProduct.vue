<script setup lang="ts">
// 产物页：查看全文 + 生成进度 + 重新生成（带高优先级指令）+ 通过/驳回 + 返回工作台
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ReviewPanel from '../components/ReviewPanel.vue'
import ProgressOverlay from '../renderer/ProgressOverlay.vue'
import {
  generate, generateInquiry, generateSandbox, getProductProgress, startScript,
} from '../api'
import type { ProductProgress } from '../api'

const route = useRoute()
const router = useRouter()
const lessonId = ref((route.query.lesson as string) || '')
const product = ref((route.query.product as string) || 'content')
// 工作台点「生成」后带 started=1 进入：立即铺进度，不再先闪「该产物还没有内容」
const started = ref(route.query.started === '1')

const LABELS: Record<string, string> = {
  content: '课前导读', sandbox: '沙盘演练', script: '剧本杀', inquiry: '深度探究',
}
const label = computed(() => LABELS[product.value] || product.value)
const panel = ref<InstanceType<typeof ReviewPanel> | null>(null)
const progress = ref<ProductProgress | null>(null)
const starting = ref(false)
let timer: ReturnType<typeof setInterval> | null = null
let wasRunning = false

// 进度只在「生成中 / 生成失败」时展示；生成完成后内容本身就是结果，不再保留过程
const hidden = ref(false)
const dismissKey = computed(() => `progress-dismissed:${lessonId.value}:${product.value}`)
const failedStage = computed(() => progress.value?.stages.find((s) => s.status === 'failed') || null)
const dismissSig = computed(() => failedStage.value
  ? `${failedStage.value.stage}:${(failedStage.value.error || '').slice(0, 80)}` : '')
const progressError = computed(() => failedStage.value?.error || '')
const errorTitle = computed(() => {
  const st = failedStage.value
  if (!st || !progress.value) return ''
  return `第 ${progress.value.stages.indexOf(st) + 1} 步 · ${st.label} 生成失败`
})
const showProgress = computed(() => {
  const p = progress.value
  return (!!p && (p.running || p.failed) || started.value) && !hidden.value
})
// 关闭失败进度后不彻底消失，收成带重试的一条细栏（重试入口始终留在进度区）
const showFailedSlim = computed(() => !!progress.value?.failed && hidden.value)
// 已提交但进度接口还没返回 running 时，先显示一个占位节点
const displayStages = computed(() => {
  const p = progress.value
  if (p && (p.running || p.failed)) return p.stages
  if (started.value) return [{ label: '已提交，等待首个工序', status: 'running' }]
  return p?.stages || []
})

// 关闭过的失败进度按「产物 + 本轮失败内容」记住，刷新不再弹出；新一轮失败内容变化后自动恢复显示
function syncDismiss() {
  if (!progress.value?.failed) { hidden.value = false; return }
  hidden.value = localStorage.getItem(dismissKey.value) === dismissSig.value
}
function dismissProgress() {
  if (dismissSig.value) localStorage.setItem(dismissKey.value, dismissSig.value)
  hidden.value = true
}
function retryProgress() {
  localStorage.removeItem(dismissKey.value)
  hidden.value = false
  started.value = true
  void startGenerate()
}
function expandProgress() {
  localStorage.removeItem(dismissKey.value)
  hidden.value = false
}
const canGenerate = computed(() => {
  const p = progress.value
  return !!p && !p.running && !p.failed && !p.has_content && !started.value
})

async function refreshProgress() {
  if (!lessonId.value) return
  try {
    const p = await getProductProgress(lessonId.value, product.value)
    progress.value = p
    syncDismiss()
    if (wasRunning && !p.running) {
      started.value = false
      await panel.value?.reload()
      panel.value?.viewDraft()  // 生成完成自动切到草稿版
    }
    wasRunning = p.running
  } catch { /* 进度接口失败不打断页面 */ }
}

onMounted(async () => {
  await refreshProgress()
  // 深度探究首次进入（无任何内容、无在途任务、无失败）直接自动触发一次视角生成
  const p = progress.value
  if (product.value === 'inquiry' && p && !p.has_content && !p.running && !p.failed && !started.value) {
    await startGenerate()
  }
  timer = setInterval(refreshProgress, 2500)
})
onBeforeUnmount(() => { if (timer) { clearInterval(timer); timer = null } })

async function startGenerate() {
  if (starting.value) return
  starting.value = true
  started.value = true
  try {
    if (product.value === 'content') await generate(lessonId.value)
    else if (product.value === 'sandbox') await generateSandbox(lessonId.value)
    else if (product.value === 'script') await startScript(lessonId.value)
    else await generateInquiry(lessonId.value)
    ElMessage.success('已开始生成')
    wasRunning = true
    await refreshProgress()
  } catch (e: any) {
    started.value = false
    ElMessage.error(e.message)
  } finally {
    starting.value = false
  }
}

function back() {
  router.push({ path: '/workbench', query: { lesson: lessonId.value } })
}
function onUpdated() { void refreshProgress() }
</script>

<template>
  <div class="review-page" :class="{ wide: product === 'sandbox' }">
    <header class="rp-header">
      <button class="rp-back" @click="back">← 返回工作台</button>
      <h1 class="rp-h1">{{ label }}</h1>
    </header>

    <section class="rp-progress" v-if="showProgress">
      <ProgressOverlay inline collapsible :steps="displayStages"
        :error="progressError" :error-title="errorTitle"
        retry-label="重试" closable
        @retry="retryProgress" @close="dismissProgress" />
    </section>

    <!-- 失败进度被关闭后收成一条细栏：重试入口仍留在进度区，不落到页面下方 -->
    <section class="rp-failbar" v-else-if="showFailedSlim">
      <span class="rp-failbar-text">生成失败：{{ errorTitle }}</span>
      <button type="button" class="rp-failbar-open" @click="expandProgress">查看详情</button>
      <el-button size="small" type="primary" :loading="starting" @click="retryProgress">重试</el-button>
    </section>

    <section class="rp-empty" v-if="canGenerate">
      <p>该产物还没有内容。</p>
      <el-button type="primary" :loading="starting" @click="startGenerate">生成{{ label }}</el-button>
    </section>

    <ReviewPanel ref="panel" :lesson-id="lessonId" :product="product"
      @updated="onUpdated" @retry="startGenerate" />
  </div>
</template>

<style scoped>
.review-page { max-width: 1100px; margin: 0 auto; padding: 20px 20px 40px; }
/* 沙盘预览：地图是宽幅画布，给到更宽的版面，等比缩放后文字才清晰可读 */
.review-page.wide { max-width: 1280px }
.rp-header { margin-bottom: 18px; }
.rp-back { border: none; background: none; padding: 0; color: #8c8278; font-size: 12px; cursor: pointer; }
.rp-back:hover { color: #a86b1d; }
.rp-h1 { margin: 6px 0 0; font-family: var(--font-content, 'Songti SC', serif); font-size: 26px;
  font-weight: 700; letter-spacing: .06em; color: #2b241a; }
.rp-progress { margin-bottom: 14px; }
.rp-failbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 14px;
  padding: 8px 12px; background: #fbe9e7; border: 1px solid #e6b3ad; border-radius: 8px; font-size: 12px; color: #a3241c; }
.rp-failbar-text { margin-right: auto; }
.rp-failbar-open { border: 0; background: none; padding: 0; color: #8c8278; font-size: 12px; cursor: pointer; text-decoration: underline; }
.rp-failbar-open:hover { color: #a3241c; }
.rp-empty { background: #fff; border: 1px dashed #dcdfe6; border-radius: 8px; padding: 28px; text-align: center; margin-bottom: 14px; color: #909399; }
</style>
