<script setup lang="ts">
// 创作页：/ 向导 + 素材确认 + 生成进度（ProgressOverlay）+ 预览（逻辑自 App.vue 逐字搬移）
// 预览 URL 驱动（/?lesson=<id>）；localStorage 仅负责"生成中"的进度恢复
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import ProductReviewActions from '../components/ProductReviewActions.vue'
import { createLesson, excludeSource, generate, getAcquisition, getReviewProducts, getLesson, getScript, listExcludedSources, listLessonSources, listLessons, recheckAcquisition, req, startAcquisition } from '../api'
import LessonRenderer from '../shared/LessonRenderer.vue'
import ProgressOverlay from '../renderer/ProgressOverlay.vue'

const route = useRoute()
const router = useRouter()

const error = ref('')

function onEsc(e: KeyboardEvent) {
  if (e.key === 'Escape') error.value = ''
}
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onEsc)
  stopProgressWatch()  // 路由离开不残留 SSE 连接与看门狗轮询（P1 修复批次）
})

const step = ref<'input' | 'sources' | 'preview'>('input')
const topic = ref('')
const lessonId = ref('')

// localStorage 只存"当前生成中"的 lessonId；预览/浏览由 URL ?lesson= 驱动，不依赖本地状态
function saveState() {
  localStorage.setItem('xueban_current', JSON.stringify({ lessonId: lessonId.value }))
}

// 刷新后恢复：仅当任务仍在生成时回到素材页 + 进度浮层，其余一律清除
async function restoreFlow() {
  const raw = localStorage.getItem('xueban_current')
  if (!raw) return
  try {
    const st = JSON.parse(raw)
    if (!st.lessonId) return
    const l = await getLesson(st.lessonId)
    if (l.status === 'generating') {
      await gotoSources(st.lessonId)
      attachProgress()
    } else {
      localStorage.removeItem('xueban_current')
    }
  } catch { localStorage.removeItem('xueban_current') }
}

// 素材页（从库内取，不耗额度）
async function gotoSources(id: string) {
  lessonId.value = id
  const r = await req(`/api/lessons/${id}/sources`)
  if (r.ok) {
    candidates.value = (await r.json()).candidates
    step.value = 'sources'
  } else { error.value = '课件不存在' }
  // 已有完成的采集 → 恢复覆盖度报告（否则报告只在当次采集后可见）
  try {
    const a = await getAcquisition(id)
    // 只看素材采集段 300-304：事实抽取 305/306 是独立工序，失败不挡覆盖度报告恢复
    const core = (a.stages || []).filter((s: any) => s.stage >= 300 && s.stage <= 304)
    const done = core.length > 0 && core.every((s: any) => s.status === 'done')
    if (done && (a.coverage || []).length) acqReport.value = a
  } catch { /* 报告缺失不阻塞素材页 */ }
  await loadExcluded()  // 已剔除列表随素材页加载（否则重进页面找不到恢复入口）
}

// 预览唯一入口：课件库点开 / 生成完成跳转（/?lesson=<id>）
const reloadPreview = () => openLesson(lessonId.value)

async function openLesson(id: string) {
  lessonId.value = id
  const l = await getLesson(id)
  lessonStatus.value = l.status
  if ((l.status === 'ready' || l.status === 'pending_review' || l.status === 'approved') && l.content) {
    lesson.value = l.content
    // pending_review 时预览的是最新生成的内容（审核通过前用户不可见）
    if (l.status === 'pending_review') {
      try {
        const rv = await getReviewProducts(id)
        const d = rv.products.find((p: any) => p.product === 'content')?.draft
        if (d?.draft_json) lesson.value = d.draft_json
      } catch { /* 回退正式内容 */ }
    }
    sandboxStatusOfPreview.value = (l as any).sandbox_status || 'draft'
    try { scriptStatusOfPreview.value = (await getScript(id)).status } catch { scriptStatusOfPreview.value = 'draft' }
    step.value = 'preview'
  } else if (l.status === 'generating') {
    saveState()
    await gotoSources(id)
    attachProgress()
  } else {
    await gotoSources(id)
  }
}

// ---------- 课题联想（共用课件库列表） ----------

const lessons = ref<any[]>([])
const querySuggestions = (q: string, cb: (items: any[]) => void) => {
  const k = q.trim()
  cb(k ? lessons.value.filter((l) => l.topic.includes(k)).slice(0, 6) : [])
}
const onPickSuggestion = (item: any) => {
  if (item.status === 'ready') openLessonUrl(item.id)
  else gotoLibrary(item.topic) // 未完成的进入课件库对应列表
}
const gotoLibrary = (q: string) => { router.push({ path: '/lessons', query: { q } }) }
const openLessonUrl = (id: string) => { router.push({ path: '/', query: { lesson: id } }) }

async function loadLibrary() {
  error.value = ''
  try {
    const r = await listLessons()
    lessons.value = r.lessons
  } catch (e: any) { error.value = e.message }
}

// 素材确认（勾选交互已退役，spec 7.4：生成默认用全部未剔除素材，剔除动作只在审阅中心）
const candidates = ref<any[]>([])

// 进度（SSE）
const stages = ref<{ stage: number; status: string }[]>([])
// 进度轮询定时器（原 EventSource + 双 watchdog 已合并为单一轮询，见 attachProgress）
const watchTimer: { value: ReturnType<typeof setInterval> | null } = { value: null }

// 预览
const lesson = ref<any>(null)
const lessonStatus = ref('')
const sandboxStatusOfPreview = ref('draft')
const scriptStatusOfPreview = ref('draft')

async function onSearch() {
  // 输入课题 → 建课件 → 立即进工作台；采集进度在工作台底座卡按节点展示
  error.value = ''
  if (!topic.value.trim()) { error.value = '请输入课题'; return }
  try {
    const l = await createLesson(topic.value)
    lessonId.value = l.lesson_id
    saveState()
    // 采集启动失败不挡进入：工作台有「智能采集」入口可重试
    try { await startAcquisition(l.lesson_id, 'fast') } catch { /* 交给工作台重试 */ }
    router.push({ path: '/workbench', query: { lesson: l.lesson_id } })
  } catch (e: any) { error.value = e.message }
}

// 直接生成：不带 source_ids → 后端取全部未剔除素材（spec 7.2 直接生成）
// 点生成自动先核查覆盖度（用户规则：核查不设独立按钮，随生成自动进行），再进入生成
// 进度浮层盖在素材审阅中心上（不切页），完成跳预览、失败回素材页
const generating = ref(false)
async function onStart() {
  error.value = ''
  // 已生成课件守卫（与后端 /generate 守卫同值域）：pending_review/approved/ready 不重跑生成，
  // 自动跳预览页（那里有审核/重新生成操作条），避免撞后端 400 死路
  try {
    const l = await getLesson(lessonId.value)
    if (['pending_review', 'approved', 'ready'].includes(l.status)) {
      ElMessage.info('导读已生成，进入「课前导读」审核/重新生成')
      openLessonUrl(lessonId.value)
      return
    }
  } catch { /* 状态查询失败不阻塞正常生成 */ }
  if (acqReport.value) {
    rechecking.value = true
    try {
      acqReport.value = await recheckAcquisition(lessonId.value)  // 覆盖度随生成自动核查
    } catch { /* 核查失败不阻塞生成（降级：沿用上次裁决） */ }
    finally { rechecking.value = false }
  }
  try {
    await generate(lessonId.value)
    saveState()
    stages.value = []
    attachProgress()
  } catch (e: any) { error.value = e.message }
}

function attachProgress() {
  generating.value = true
  stages.value = []
  stopProgressWatch()
  // 进度轮询（P0 修复：原 SSE 因 EventSource 无法携带 Authorization 头恒 401，工序事件从未到达；
  // 改为统一轮询 getLesson——工序状态与完成判定一个接口解决，同时不再占用 SSE 长连接线程）
  watchTimer.value = setInterval(async () => {
    watchdogTicks.value++
    if (watchdogTicks.value > 300) { finishGeneration('timeout'); return }  // 20 分钟上限
    try {
      const l = await getLesson(lessonId.value)
      stages.value = l.stages || []
      // spec: product-review-gate——新值域：生成完成即落 pending_review（待审核），不再是 ready
      if (['ready', 'approved', 'pending_review', 'failed'].includes(l.status)) finishGeneration(l.status)
    } catch { /* 网络抖动忽略，下轮再查 */ }
  }, 2500)
}

// 进度观察清理：finishGeneration 与组件卸载共用（轮询定时器必须收掉）
function stopProgressWatch() {
  if (watchTimer.value) { clearInterval(watchTimer.value); watchTimer.value = null }
  watchdogTicks.value = 0
}
const watchdogTicks = ref(0)

async function finishGeneration(status: string) {
  stopProgressWatch()
  localStorage.removeItem('xueban_current')
  generating.value = false
  if (['ready', 'approved', 'pending_review'].includes(status)) {
    // URL 已带 ?lesson= 时 push 是 no-op（watcher 不触发），直接就地进预览
    if (route.query.lesson === lessonId.value) await openLesson(lessonId.value)
    else router.push({ path: '/', query: { lesson: lessonId.value } })
  } else if (status === 'failed') {
    error.value = '生成失败，可在课件库重新生成'
    void gotoSources(lessonId.value)
  } else {
    error.value = '生成中断（超时或连接断开），请重试'
    void gotoSources(lessonId.value)
  }
}

// 创作进度浮层：11 道内部工序归并为 4 个用户可感的阶段（横向步进器）
const PHASES: [string, number[]][] = [
  ['解析课题', [0]],
  ['采集并审核素材', [1, 2]],
  ['知识加工与核对', [3, 4, 5]],
  ['组织成课', [6, 7, 8, 9, 10]],
]
const progressSteps = computed(() => PHASES.map(([label, ids]) => {
  const st = ids.map((i) => stages.value.find((s) => s.stage === i)?.status || 'pending')
  const status = st.includes('failed') ? 'failed' : st.every((x) => x === 'done') ? 'done' : st.includes('running') ? 'running' : 'pending'
  return { label, status }
}))
const authorityLabel = (n: number) => ['', '低', '中', '高', '超'][n] ?? '低'

// 复制知乎原文链接到剪贴板（不在应用内跳转，由用户自行在浏览器打开）
async function copyLink(url: string) {
  try {
    await navigator.clipboard.writeText(url)
  } catch {
    const ta = document.createElement('textarea') // fallback: execCommand 需要一个选中态的输入元素
    ta.value = url
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  ElMessage.success('链接已复制，可在浏览器打开')
}

// 自定义素材功能已按用户决策移除（后端端点保留，UI 无入口）

// 预览出口屏 CTA：就绪直达，未生成则触发生成并进入进度页（标记由 Sandbox 页消费）
async function onSandboxCta() {
  if (sandboxStatusOfPreview.value !== 'ready') sessionStorage.setItem('xueban_sandbox_go', lessonId.value)
  router.push({ path: '/sandbox', query: { lesson: lessonId.value } })
}

// 剧本杀 CTA（spec: script-ui 入口）：同沙盘模式，标记由 Script 页消费
function onScriptCta() {
  if (scriptStatusOfPreview.value !== 'ready') sessionStorage.setItem('xueban_script_go', lessonId.value)
  router.push({ path: '/script', query: { lesson: lessonId.value, ...(scriptStatusOfPreview.value === 'pending_review' ? { review: '1' } : {}) } })
}

// ---------- 智能采集（直答研读，design D5）：模式选择 → 弹窗进度 → 覆盖度报告 ----------
// 采集只做素材入库：覆盖度/事实抽取不再阻塞采集（覆盖度改为工作台手动核查）
const ACQ_STAGES: [number, string][] = [
  [300, '主检索'], [301, '直答研读'], [302, '引用反查'],
]
// 需求清单展示元数据（与后端 pipeline/needs.py D1 清单一致，前端只读展示）
const NEEDS_META: Record<string, { desc: string; products: string }> = {
  dims_basic: { desc: '时间/地点/人物/事件基础事实', products: '导读' },
  causation: { desc: '起因/经过/结果完整因果链', products: '导读' },
  decision_points: { desc: '≥3 个真实决策关口及当时真实选项', products: '沙盘' },
  factions: { desc: '阵营/势力划分与对立', products: '沙盘' },
  stances: { desc: '≥2 个可辩护对立立场及证据', products: '深度探究' },
  minor_figures: { desc: '≥3 个有据角色（处境/选择/结局有据）', products: '剧本杀' },
  timeline_nodes: { desc: '时间线关键节点（年份+事件）', products: '剧本杀/导读' },
  concrete_details: { desc: '含数字/日期/金额的具体细节', products: '剧本杀/导读' },
  controversy: { desc: '社区争议点与分歧焦点', products: '深度探究/剧本杀' },
}
const NEEDS_ORDER = Object.keys(NEEDS_META)

const modeOpen = ref(false) // 模式选择弹窗（简单/深度）
const acqOpen = ref(false) // 采集进度弹窗
const acqStages = ref<Record<number, string>>({})
const acqError = ref('')
const acqReport = ref<any>(null)
let acqTimer: ReturnType<typeof setInterval> | null = null

const acqStepRows = computed(() => ACQ_STAGES.map(([n, label]) => ({ label, status: acqStages.value[n] || 'pending' })))
// 事实抽取失败：采集仍成功，只提示可去工作台重试
const factsFailed = computed(() => acqStages.value[305] === 'failed')
const coverageOf = (id: string) => (acqReport.value?.coverage || []).find((c: any) => c.id === id)
const verdictOf = (id: string) => coverageOf(id)?.verdict || 'missing'

// URL 归一化（对齐后端 normalize_url：剥 www/utm/尾斜杠，zhuanlan/answer 按 id 全等），用于来源徽标比对
function normUrl(u: string): string {
  if (!u) return ''
  try {
    const x = new URL(u)
    const host = x.host.toLowerCase().replace(/^www\./, '')
    const p = x.pathname.replace(/\/+$/, '') || '/'
    const zh = host === 'zhuanlan.zhihu.com' ? p.match(/\/p\/(\d+)/) : null
    if (zh) return `zhuanlan.zhihu.com/p/${zh[1]}`
    const qa = p.match(/\/question\/(\d+)(?:\/[^/]+)*\/answer\/(\d+)/)
    if (qa) return `zhihu.com/question/${qa[1]}/answer/${qa[2]}`
    return host + p
  } catch { return u.trim() }
}
const verifiedSet = computed(() => new Set((acqReport.value?.refs_verified || []).map((r: any) => normUrl(r.url))))
const isVerified = (c: any) => verifiedSet.value.has(normUrl(c.url || ''))

async function startSmart(model: 'fast' | 'thinking') {
  modeOpen.value = false
  error.value = ''
  acqError.value = ''
  try {
    await startAcquisition(lessonId.value, model)
  } catch (e: any) { error.value = e.message; return }
  // 采集态由 stages 推断：先置全部 pending，防止上一轮残留状态误报完成
  acqStages.value = Object.fromEntries(ACQ_STAGES.map(([n]) => [n, 'pending']))
  acqReport.value = null
  acqOpen.value = true
  if (acqTimer) clearInterval(acqTimer)
  acqTimer = setInterval(pollAcquisition, 2000)
  void pollAcquisition()
}

async function pollAcquisition() {
  let d: any
  try {
    d = await getAcquisition(lessonId.value)
  } catch { return } // 网络抖动忽略，下轮再查
  for (const s of d.stages || []) acqStages.value[s.stage] = s.status
  // 事实抽取 305/306 与素材采集解耦：其失败不算采集失败，只降级提示
  const failed = (d.stages || []).find((s: any) => s.status === 'failed' && s.stage >= 300 && s.stage <= 304)
  const allDone = ACQ_STAGES.every(([n]) => acqStages.value[n] === 'done')
  if (failed) {
    stopAcquirePolling()
    acqOpen.value = false
    error.value = `采集失败：${failed.error || '未知错误'}`
  } else if (allDone) {
    stopAcquirePolling()
    acqOpen.value = false
    // 素材一旦采到就直接进工作台（覆盖度/事实抽取是增强项，失败也不阻塞）
    router.push({ path: '/workbench', query: { lesson: lessonId.value } })
  }
}

function stopAcquirePolling() {
  if (acqTimer) { clearInterval(acqTimer); acqTimer = null }
}

// ---------- 审阅中心：需求项展开关联素材 + 剔除 + 直接生成（点生成自动核查覆盖度） ----------
const expandedNeed = ref('')
const rechecking = ref(false)

const evidenceOf = (id: string) => {
  const ev: number[] = coverageOf(id)?.evidence || []
  return candidates.value.filter((c: any) => ev.includes(c.id))
}
const readyCount = computed(() => acqReport.value ? acqReport.value.coverage.filter((c: any) => c.verdict === 'satisfied').length : null)

// 剔除关联素材：标记 excluded → 卡片移除；**不自动重新核查**（覆盖度随「直接生成」自动核查，避免逐条烧 LLM）
const excludingId = ref(0)
async function onExclude(c: any) {
  if (excludingId.value) return
  excludingId.value = c.id
  error.value = ''
  try {
    await excludeSource(lessonId.value, c.id, true)
    candidates.value = candidates.value.filter((x: any) => x.id !== c.id)
    await loadExcluded()  // 剔除的素材实时进入"已剔除"列表
    ElMessage.success('已剔除')
  } catch (e: any) { error.value = e.message }
  finally { excludingId.value = 0 }
}

// 已剔除素材（次级折叠区）：可恢复；恢复同样不自动重新审核（用户规则同剔除）
const excludedSources = ref<any[]>([])
const excludedOpen = ref(false)

async function loadExcluded() {
  try {
    excludedSources.value = (await listExcludedSources(lessonId.value)).excluded
  } catch { /* 列表缺失不阻塞素材页 */ }
}

const restoringId = ref(0)
async function onRestore(c: any) {
  if (restoringId.value) return
  restoringId.value = c.id
  error.value = ''
  try {
    await excludeSource(lessonId.value, c.id, false)
    excludedSources.value = excludedSources.value.filter((x: any) => x.id !== c.id)
    candidates.value = (await listLessonSources(lessonId.value)).candidates
    ElMessage.success('已恢复')
  } catch (e: any) { error.value = e.message }
  finally { restoringId.value = 0 }
}

onBeforeUnmount(stopAcquirePolling)

onMounted(() => {
  window.addEventListener('keydown', onEsc)
  void loadLibrary() // 课题联想与课件库共用同一份列表
  const lid = (route.query.lesson as string) || ''
  if (lid) openLesson(lid)
  else restoreFlow()
})

// 站内跳转更新 ?lesson= 时进入预览（生成完成 / 课件库点开）
watch(() => route.query.lesson, (lid) => {
  if (route.path !== '/') return
  if (lid) void openLesson(lid as string)
})
</script>

<template>
  <!-- Step 1 · 输入课题 -->
  <section v-if="step === 'input'" class="step">
    <h1 class="q">你想探究哪个历史课题？</h1>
    <el-autocomplete v-model="topic" :fetch-suggestions="querySuggestions" :trigger-on-focus="false"
      placeholder="如：辛亥革命" class="topic" @keyup.enter="onSearch" @select="onPickSuggestion">
      <template #default="{ item }">
        <div class="ac-item">
          <b class="ac-title">{{ item.topic }}</b>
          <a class="ac-view" @click.stop="gotoLibrary(item.topic)">查看课件库 →</a>
        </div>
      </template>
    </el-autocomplete>
    <el-button type="primary" size="large" :disabled="!topic.trim()" @click="onSearch">开始创作</el-button>
    <p class="err" v-if="error">{{ error }}</p>
  </section>

  <!-- Step 2/3 · 素材审阅中心（生成时其上盖进度浮层） -->
  <section v-else-if="step === 'sources'" class="step wide">
    <div class="review-head">
      <h2 class="step-title">素材审阅中心
        <span class="review-status">{{ readyCount !== null ? `${readyCount}/9 就绪 · ` : '' }}{{ candidates.length }} 条素材
          <span v-if="acqReport?.degraded" class="acq-degraded">直答研读失败，已降级为关键词检索</span>
          <span v-if="factsFailed" class="acq-degraded">事实抽取失败，可在工作台重试</span></span>
      </h2>
      <div style="display: flex; gap: 10px"></div>
    </div>

    <!-- 审阅中心：9 项需求手风琴（默认全部收起，展开审阅/剔除/补齐建议） -->
    <div v-if="acqReport" class="acq-list">
      <div v-for="id in NEEDS_ORDER" :key="id" class="acq-block">
        <button class="acq-item" :data-v="verdictOf(id)" @click="expandedNeed = expandedNeed === id ? '' : id">
          <span class="acq-mark">{{ verdictOf(id) === 'satisfied' ? '✓' : '✗' }}</span>
          <span class="acq-desc">{{ NEEDS_META[id].desc }}</span>
          <span class="acq-prod">{{ NEEDS_META[id].products }}</span>
          <span class="acq-ev-count">{{ evidenceOf(id).length }} 条素材</span>
          <span class="acq-caret">{{ expandedNeed === id ? '▲' : '▼' }}</span>
        </button>
        <div v-if="expandedNeed === id" class="acq-ev">
          <div v-for="c in evidenceOf(id)" :key="c.id" class="acq-ev-card">
            <span class="c-title">{{ c.title }}</span>
            <span class="badge" :data-lv="c.authority_level">权威 {{ authorityLabel(c.authority_level) }}</span>
            <span class="c-links">
              <a v-if="c.url" class="c-ft" @click.stop.prevent="copyLink(c.url)">复制链接</a>
              <a class="c-ft acq-exclude" @click.stop.prevent="onExclude(c)">{{ excludingId === c.id ? '剔除中…' : '剔除' }}</a>
            </span>
          </div>
          <p v-if="!evidenceOf(id).length" class="acq-ev-empty">（无关联素材）</p>
          <p v-if="verdictOf(id) === 'missing'" class="acq-suggest">
            ✗ 该项素材不足（{{ coverageOf(id)?.evidence.length }} 条），建议更换关键词重新采集补齐
          </p>
        </div>
      </div>
    </div>
    <div v-if="acqReport?.dims_basic_missing" class="acq-warn">
      ⚠ 基础维度素材不足，建议更换关键词重新采集后再生成（可自行权衡后继续）
    </div>

    <!-- 已剔除素材：紧随手风琴（剔除动作的就近出口），可恢复 -->
    <div v-if="excludedSources.length" class="excluded-row">
      <button class="sec-link" @click="excludedOpen = !excludedOpen">已剔除 ({{ excludedSources.length }}) {{ excludedOpen ? '▲' : '▼' }}</button>
      <span class="excluded-hint">点开可恢复素材</span>
      <div v-if="excludedOpen" class="acq-refs">
        <div v-for="c in excludedSources" :key="c.id" class="acq-ref">
          <span class="badge" :data-lv="c.authority_level">权威 {{ authorityLabel(c.authority_level) }}</span>
          <span class="acq-ref-title">{{ c.title }}</span>
          <a @click="onRestore(c)">{{ restoringId === c.id ? '恢复中…' : '恢复' }}</a>
        </div>
      </div>
    </div>

    <div class="actions">
      <el-button type="primary" size="large" :loading="rechecking" @click="onStart">生成课前导读（{{ candidates.length }} 条未剔除素材）</el-button>
      <span v-if="acqReport?.dims_basic_missing" class="gen-warn">⚠ 基础维度素材缺失，建议先补齐再生成</span>
    </div>
    <p class="err" v-if="error">{{ error }}</p>
  </section>

  <!-- Step 4 · 预览（入口在课件库；导出/放映仅在分享页提供） -->
  <section v-else-if="step === 'preview' && lesson" class="preview">
    <!-- 产物级审核操作条（spec: product-review-gate）：审核通过 / 重新生成内嵌导读预览 -->
    <ProductReviewActions v-if="['pending_review', 'approved'].includes(lessonStatus)"
      :lesson-id="lessonId" product="content" :status="lessonStatus" @changed="reloadPreview" />
    <LessonRenderer :lesson="lesson" :sandbox-label="sandboxStatusOfPreview === 'ready' ? '带着答案，进沙盘' : '生成沙盘演练'"
      :script-label="scriptStatusOfPreview === 'ready' ? '带着答案，进剧本杀' : scriptStatusOfPreview === 'pending_review' ? '查看剧本审核' : '生成剧本杀演练'"
      @sandbox="onSandboxCta" @script="onScriptCta" />
  </section>

  <!-- 创作生成进度浮层：盖在素材审阅中心上，完成后跳预览 -->
  <ProgressOverlay v-if="generating" :steps="progressSteps"
    :note="`${progressSteps.filter((s) => s.status === 'done').length} / ${PHASES.length} 阶段完成`" />

  <!-- 智能采集 · 模式选择 -->
  <el-dialog v-model="modeOpen" title="智能采集（直答研读）" width="460px" align-center>
    <p class="acq-mode-tip">直答研读知乎社区讨论，自动反查引用并入候选池，并按四件套需求清单裁决素材覆盖度。采集消耗检索额度 ≤5 次 + 直答 1 次。</p>
    <div class="acq-modes">
      <button class="acq-mode" @click="startSmart('fast')">
        <b>简单模式</b>
        <span>直答 fast 模型 · 约数十秒</span>
      </button>
      <button class="acq-mode" @click="startSmart('thinking')">
        <b>深度模式</b>
        <span>直答 thinking 模型 · 约 1-2 分钟</span>
      </button>
    </div>
  </el-dialog>

  <!-- 智能采集 · 进度浮层（共用 ProgressOverlay，轮询 GET acquire，五阶段点亮） -->
  <ProgressOverlay v-if="acqOpen" :steps="acqStepRows" note="直答研读 · 引用反查 · 素材入库" />
</template>

<style scoped>
/* 新增：卡片上的原文外链 / 自定义素材全文按钮（低调、沿用现有字号变量） */
.c-links { display: flex; gap: 12px; font-size: var(--text-xs); opacity: 0.6; }
.c-links:hover { opacity: 1; }
.c-links a { text-decoration: none; }
.c-ft { cursor: pointer; }

/* 智能采集：来源徽标 / 审阅中心 / 弹窗进度 */
.badge[data-origin="zhida"] { background: var(--primary, #8e2321); color: #fff; }
.badge[data-origin="search"] { opacity: 0.65; }
/* 列宽恒定（根因修复）：.step 是 align-items:center 的纵向 flex，子元素按内容收缩，
   展开的素材行一宽整列跟着撑宽、收起又缩回。给审阅中心各块统一显式宽度，
   素材行被宽度约束（单行省略号生效），展开/收起零位移。 */
.review-head, .acq-list, .acq-warn, .secondary, .actions { width: min(760px, 94vw); }
.review-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
.review-status { font-family: var(--font-content); font-size: 13px; font-weight: normal; color: var(--ink3, #8c8278); margin-left: 10px; }
.acq-degraded { margin-left: 10px; font-size: 12px; color: var(--primary, #8e2321); }
.acq-warn { background: rgba(142, 35, 33, .08); border: 1px solid var(--primary, #8e2321); color: var(--primary, #8e2321); padding: 10px 14px; font-size: 13px; margin: 12px 0; }
.acq-list { display: flex; flex-direction: column; border-top: 1px solid var(--line2, #c9bfa9); }
.acq-block { border-bottom: 1px solid var(--line2, #c9bfa9); padding: 4px 0; }
.acq-item { width: 100%; border: none; background: none; cursor: pointer; padding: 0; text-align: left; font-family: inherit; display: flex; align-items: baseline; gap: 8px; font-size: 13.5px; line-height: 1.9; }
.acq-mark { flex-shrink: 0; font-weight: 700; }
.acq-item[data-v="satisfied"] .acq-mark { color: #2e7d43; }
.acq-item[data-v="missing"] .acq-mark { color: var(--primary, #8e2321); }
.acq-item[data-v="missing"] .acq-desc { color: var(--ink3, #8c8278); }
.acq-prod { flex-shrink: 0; font-size: 11px; color: var(--ink3, #8c8278); border: 1px solid var(--line2, #c9bfa9); padding: 0 6px; }
.acq-ev-count { flex-shrink: 0; margin-left: auto; font-size: 11px; color: var(--ink3, #8c8278); }
.acq-caret { flex-shrink: 0; font-size: 10px; color: var(--ink3, #8c8278); }
/* 展开区与手风琴行同宽（不缩进、不横向溢出），避免收起/展开切换时页面跳宽 */
.acq-ev { margin: 6px 0 8px; padding: 0; display: flex; flex-direction: column; gap: 4px; max-height: 240px; overflow-y: auto; overflow-x: hidden; min-width: 0; }
.acq-ev-card { display: flex; align-items: center; gap: 8px; font-size: 13.5px; line-height: 1.9; background: rgba(255, 255, 255, .5); padding: 4px 8px; min-width: 0; overflow: hidden; flex-shrink: 0; }
.acq-ev-card .c-title { font-size: 12.5px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex-shrink: 1; }
.acq-ev-card .badge { flex-shrink: 0; }
.acq-ev-card .c-links { display: flex; gap: 8px; flex-shrink: 0; margin-left: auto; }
.acq-ev-empty { font-size: 12px; color: var(--ink3, #8c8278); margin: 0; }
.acq-exclude { color: var(--primary, #8e2321); }
.gen-warn { font-size: 13px; color: var(--primary, #8e2321); font-weight: 700; }
.acq-suggest { font-size: 12.5px; color: var(--primary, #8e2321); margin: 0; line-height: 1.7; }
.sec-link { border: none; background: none; cursor: pointer; font-size: 12px; color: var(--ink3, #8c8278); padding: 0 0 0 14px; text-decoration: underline; }
.sec-link:first-of-type { padding-left: 0; }
.excluded-row { margin-top: 2px; padding: 2px 0; }
.excluded-hint { font-size: 11.5px; color: var(--ink3, #8c8278); }
.acq-refs { margin-top: 10px; }
.acq-refs-title { font-size: 12.5px; color: var(--ink3, #8c8278); margin-bottom: 8px; }
.acq-ref { display: flex; align-items: center; gap: 10px; font-size: 12.5px; line-height: 1.9; }
.acq-ref-badge { flex-shrink: 0; font-size: 11px; color: #a06a00; border: 1px solid #a06a00; padding: 0 6px; }
.acq-ref-title { flex: 1; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink2, #463e37); }
.acq-ref a { cursor: pointer; flex-shrink: 0; }
.acq-mode-tip { font-size: 13px; color: var(--ink2, #463e37); line-height: 1.8; margin: 0 0 14px; }
.acq-modes { display: flex; gap: 12px; }
.acq-mode { flex: 1; border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); padding: 16px; cursor: pointer; display: flex; flex-direction: column; gap: 6px; transition: border-color .15s, transform .15s; }
.acq-mode:hover { border-color: var(--primary, #8e2321); transform: translateY(-2px); }
.acq-mode b { font-family: var(--font-content); font-size: 15px; color: var(--primary, #8e2321); }
.acq-mode span { font-size: 12px; color: var(--ink3, #8c8278); }

</style>
