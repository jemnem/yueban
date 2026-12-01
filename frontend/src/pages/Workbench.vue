<script setup lang="ts">
// 课件工作台：课题级素材底座 + 四个产物卡片（交互规格见 openspec 讨论稿）
// 设计要点：采集入口唯一在底座；产物按钮由状态推导（后端 can_generate/block_reason 是唯一权威）；
// 素材版本失配只提示不自动失效（已通过产物对玩家继续可见）。
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  deleteLesson, excludeSource, extractFacts, generate, generateInquiry, generateSandbox, getAcquisition, getWorkbench,
  listExcludedSources, listLessonSources, patchPublish, recheckAcquisition,
  startAcquisition, startScript,
} from '../api'
import type { Workbench, WorkbenchProduct } from '../api'
import { authorityLabel as authorityLabelShared } from '@xueban/shared'

const route = useRoute()
const router = useRouter()
const lessonId = ref((route.query.lesson as string) || '')

const wb = ref<Workbench | null>(null)
const loading = ref(true)
const error = ref('')
const busy = ref('')          // 当前进行中的操作 key（按钮 loading）
let timer: ReturnType<typeof setInterval> | null = null

const P_ORDER = ['content', 'sandbox', 'script', 'inquiry'] as const
const P_LABEL: Record<string, string> = {
  content: '课前导读', sandbox: '沙盘演练', script: '剧本杀', inquiry: '深度探究',
}
const P_DESC: Record<string, string> = {
  content: '四要素事实 · 课前投屏导读',
  sandbox: '决策关口推演 · 非史实',
  script: '角色扮演 · 分支结局',
  inquiry: '论从史出 · 课后论证',
}
// 采集主流程节点（比赛展示用）：303/304 是按需节点，未触发时显示「未触发」
const ACQ_NODES = [
  { stage: 300, label: '主检索', hint: '知乎站内检索素材' },
  { stage: 301, label: '直答研读', hint: '按九项需求研读社区' },
  { stage: 302, label: '引用反查', hint: '核验直答引用真实性' },
  { stage: 303, label: '全网补检', hint: '站内不足时全网兜底' },
  { stage: 304, label: '定向补采', hint: '按缺口维度补采' },
  { stage: 305, label: '事实抽取', hint: '7 维事实结构化' },
  { stage: 306, label: '事实核对', hint: '校验事实出处' },
  { stage: 307, label: '覆盖度核查', hint: '9 项需求逐项裁决' },
] as const
const CORE_STAGES = [300, 301, 302, 305, 306, 307]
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

const products = computed<WorkbenchProduct[]>(() => {
  const list = wb.value?.products || []
  return P_ORDER.map((p) => list.find((x) => x.product === p)).filter(Boolean) as WorkbenchProduct[]
})
const materials = computed(() => wb.value?.materials)
// 事实基座摘要：与素材摘要同卡展示，不单独成层
const facts = computed(() => wb.value?.materials.facts)
// 只有后端明确判定不足（sufficient === false）才提示；旧后端无此字段时不误报
const materialShort = computed(() => materials.value?.sufficient === false)
const gapsLabel = computed(() => (facts.value?.gaps || []).join('/'))
const collecting = computed(() => !!wb.value?.collection.collecting)
// 事实抽取是独立工序：可与素材采集分开进行/重试
const factsExtracting = computed(() => !!wb.value?.collection.facts_extracting)
// 事实抽取失败降级：采集仍成功，只提示（产物生成回退旧逻辑）
const factsFailed = computed(() =>
  (wb.value?.collection.stages || []).some((s) => s.stage === 305 && s.status === 'failed'))
const staleList = computed(() => products.value.filter((p) => p.stale))
const staleNames = computed(() => staleList.value.map((p) => P_LABEL[p.product]).join('、'))

// ---------- 数据加载与轮询 ----------
async function refresh() {
  if (!lessonId.value) return
  try {
    wb.value = await getWorkbench(lessonId.value)
    error.value = ''
  } catch (e: any) {
    error.value = e.message
  } finally {
    loading.value = false
  }
  ensurePoll(collecting.value || factsExtracting.value || !!wb.value?.busy.any_generating)
}

let pollMs = 0
function ensurePoll(active: boolean) {
  const ms = active ? (collecting.value || factsExtracting.value ? 1500 : 4000) : 0
  if (!ms) {
    if (timer) { clearInterval(timer); timer = null; pollMs = 0 }
    return
  }
  if (timer && pollMs === ms) return
  if (timer) clearInterval(timer)
  pollMs = ms
  timer = setInterval(refresh, ms)
}

onMounted(() => { void refresh() })
onBeforeUnmount(() => { if (timer) { clearInterval(timer); timer = null } })

// ---------- 素材底座 ----------
const drawerOpen = ref(false)
const drawerTab = ref<'sources' | 'facts'>('sources')
const reviewLoading = ref(false)
const acq = ref<any>(null)
const candidates = ref<Record<number, any>>({})
const excludedList = ref<any[]>([])
const excludedOpen = ref(false)
const expandedNeed = ref('')
const rechecking = ref(false)

async function loadReview() {
  reviewLoading.value = true
  try {
    const [report, src, exc] = await Promise.all([
      getAcquisition(lessonId.value),
      listLessonSources(lessonId.value),
      listExcludedSources(lessonId.value),
    ])
    acq.value = report
    candidates.value = Object.fromEntries((src.candidates || []).map((c: any) => [c.id, c]))
    excludedList.value = exc.excluded || []
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    reviewLoading.value = false
  }
}

function openDrawer(tab: 'sources' | 'facts') {
  drawerTab.value = tab
  drawerOpen.value = true
  if (tab === 'sources' && !acq.value) void loadReview()
}

// 事实抽取重试：只从现有素材重抽，不重新采集
async function onRetryFacts() {
  if (wb.value?.busy.any_generating) { ElMessage.warning('有产物正在生成，请完成后再抽取事实'); return }
  busy.value = 'facts'
  try {
    await extractFacts(lessonId.value)
    await refresh()
    ensurePoll(true)
    ElMessage.success('已开始抽取事实')
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

// 事实缺口徽标直达定向补采（按缺失维度追加检索）
async function onFillGaps() {
  const gaps = facts.value?.gaps || []
  if (!gaps.length) return
  if (wb.value?.busy.any_generating) { ElMessage.warning('有产物正在生成，请完成后再补采'); return }
  try {
    await ElMessageBox.confirm(
      `将按缺失维度（${gaps.join('、')}）追加定向检索，素材版本会升级，已通过产物会标记「基于旧素材」。`,
      '定向补采缺口', { type: 'warning', confirmButtonText: '补采', cancelButtonText: '取消' })
  } catch { return }
  busy.value = 'collect'
  try {
    await startAcquisition(lessonId.value, 'fast', gaps)
    await refresh()
    ensurePoll(true)
    ElMessage.success('已发起定向补采')
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

const coverageOf = (id: string) => (acq.value?.coverage || []).find((c: any) => c.id === id)
const verdictOf = (id: string) => coverageOf(id)?.verdict || 'missing'
const evidenceOf = (id: string) =>
  ((coverageOf(id)?.evidence || []) as number[]).map((sid) => candidates.value[sid]).filter(Boolean)
const authorityLabel = authorityLabelShared

async function onRecheck() {
  rechecking.value = true
  try {
    acq.value = await recheckAcquisition(lessonId.value)
    await refresh()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    rechecking.value = false
  }
}

async function onExclude(c: any) {
  busy.value = `ex-${c.id}`
  try {
    await excludeSource(lessonId.value, c.id, true)
    await loadReview()
    await refresh()
    ElMessage.success('已剔除，素材版本已更新')
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

async function onRestore(c: any) {
  busy.value = `ex-${c.id}`
  try {
    await excludeSource(lessonId.value, c.id, false)
    await loadReview()
    await refresh()
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

// 采集：先确认影响，再选模式
const acqModeOpen = ref(false)
const acqModel = ref<'fast' | 'thinking'>('fast')

async function askCollect() {
  if (wb.value?.busy.any_generating) { ElMessage.warning('有产物正在生成，请完成后再重新采集'); return }
  try {
    await ElMessageBox.confirm(
      '重新采集会追加新素材并清理未被引用的旧条目，素材版本将升级；已生成的产物会被标记「基于旧素材」，需要时可重新生成。',
      '重新采集素材', { type: 'warning', confirmButtonText: '继续', cancelButtonText: '取消' })
  } catch { return }
  acqModeOpen.value = true
}

async function startCollect() {
  busy.value = 'collect'
  try {
    await startAcquisition(lessonId.value, acqModel.value)
    acqModeOpen.value = false
    acq.value = null
    await refresh()
    ensurePoll(true)
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

const stageMap = computed(() => Object.fromEntries(
  (wb.value?.collection.stages || []).map((s) => [s.stage, s])) as Record<number, any>)
const acquisitionRunning = computed(() => collecting.value || factsExtracting.value)
// 305/306 失败由事实摘要行的「重试抽取」处理，不算采集中断
const acquisitionFailed = computed(() => (wb.value?.collection.stages || []).some((s) => s.status === 'failed' && s.stage <= 304))
const showBoard = computed(() => acquisitionRunning.value || acquisitionFailed.value)
const coreDone = computed(() => CORE_STAGES.filter((n) => stageMap.value[n]?.status === 'done').length)
const progressPct = computed(() => Math.round((coreDone.value / CORE_STAGES.length) * 100))

function nodeStatus(stage: number): string {
  const s = stageMap.value[stage]
  if (s) return s.status
  // 301 与 300 并行启动：主检索进行中时，直答研读已经在跑（工序行在 300 成功后才登记）
  if (stage === 301 && stageMap.value[300]?.status === 'running') return 'running'
  // 303/304 是按需节点：302 完成后仍无 304 行 → 未点名补采；采集结束仍无 303 行 → 未触发
  if (stage === 304) return stageMap.value[302]?.status === 'done' ? 'skipped' : 'pending'
  if (stage === 303) return collecting.value ? 'pending' : 'skipped'
  return 'pending'
}

function nodeDetail(stage: number): string {
  const s = stageMap.value[stage]
  if (!s) {
    if (nodeStatus(stage) === 'running') return '进行中…'
    return stage === 303 ? '素材充足时不触发' : stage === 304 ? '仅缺口补采时触发' : ''
  }
  if (s.status === 'failed') return s.error || '失败'
  if (s.status === 'running') return '进行中…'
  const o = s.output || {}
  if (stage === 300) return `站内检索 ${o.fetched ?? 0} 条 · 入库 ${o.saved ?? 0} 条`
  if (stage === 301) return o.degraded ? '直答不可用，已降级为纯检索' : `研读 ${(o.sections || []).length} 项 · 引用 ${o.refs ?? 0} 条`
  if (stage === 302) return `通过 ${o.verified ?? 0} 条 · 未通过 ${o.unverified ?? 0} 条`
  if (stage === 303) return o.triggered ? `全网补检 +${o.saved ?? 0} 条` : '素材充足，未触发'
  if (stage === 304) return `补采 ${(o.focus_dims || []).join('、') || '—'} · +${(o.log || []).reduce((n: number, x: any) => n + (x.saved || 0), 0)} 条`
  if (stage === 305) return `抽取 ${o.total ?? 0} 条 · 覆盖 ${o.dims ?? 0} 维`
  if (stage === 306) return `核对 ${o.checked ?? 0}/${o.total ?? 0}${(o.gaps || []).length ? ` · 缺口 ${o.gaps.join('/')}` : ''}`
  if (stage === 307) return `达标 ${o.satisfied ?? 0}/${o.total ?? 0}${(o.missing || []).length ? ` · 缺 ${o.missing.length} 项` : ''}`
  return ''
}

// ---------- 删除 / 返回列表 ----------
async function onDelete() {
  const l = wb.value?.lesson
  if (!l) return
  try {
    await ElMessageBox.confirm(
      `删除「${l.topic}」及其全部素材与产物，不可恢复。`,
      '删除课件', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch { return }
  busy.value = 'del'
  try {
    await deleteLesson(lessonId.value)
    ElMessage.success('已删除')
    router.replace('/lessons')
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

// ---------- 产物卡片 ----------
function badgeOf(p: WorkbenchProduct) {
  if (p.generating) return { text: '生成中', kind: 'gen' }
  if (p.approved && p.new_version_ready) return { text: '已通过 · 新版待审', kind: 'pend' }
  if (p.approved) return { text: '已通过', kind: 'ok' }
  if (p.status === 'pending_review') return { text: '待审核', kind: 'pend' }
  if (p.status === 'failed') return { text: '生成失败', kind: 'fail' }
  return { text: '未生成', kind: 'none' }
}

function openProduct(p: WorkbenchProduct) {
  router.push({ path: '/review', query: { lesson: lessonId.value, product: p.product } })
}

async function onGenerate(p: WorkbenchProduct) {
  if (!p.can_generate) { ElMessage.warning(p.block_reason || '当前不可生成'); return }
  busy.value = `gen-${p.product}`
  try {
    if (p.product === 'content') await generate(lessonId.value)
    else if (p.product === 'sandbox') await generateSandbox(lessonId.value)
    else if (p.product === 'script') await startScript(lessonId.value)
    else await generateInquiry(lessonId.value)
    // 生成过程在产物页内查看，工作台不铺过程；带 started 标记避免产物页先闪「尚未生成」
    router.push({ path: '/review', query: { lesson: lessonId.value, product: p.product, started: '1' } })
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

// ---------- 上架 ----------
async function onTogglePublish() {
  const l = wb.value?.lesson
  if (!l) return
  const want = !l.is_published
  if (!want) {
    try {
      await ElMessageBox.confirm('下架后玩家门户立即不可见，确认下架？', '下架课件',
        { type: 'warning', confirmButtonText: '下架', cancelButtonText: '取消' })
    } catch { return }
  }
  busy.value = 'pub'
  try {
    await patchPublish(lessonId.value, want)
    await refresh()
    ElMessage.success(want ? '已上架，玩家门户可见' : '已下架')
  } catch (e: any) {
    ElMessage.error(e.message)
  } finally {
    busy.value = ''
  }
}

const fmtTime = (iso: string | null) =>
  iso ? new Date(iso).toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false }) : '—'
</script>

<template>
  <section class="wb">
    <p class="err" v-if="error">{{ error }}</p>
    <p class="loading" v-if="loading">加载中…</p>
    <p class="loading" v-else-if="!wb">缺少课件参数，请从「课件库 → 工作台」进入</p>

    <template v-if="wb">
      <!-- 顶部条：课题 + 裁决计数 + 上架 -->
      <header class="wb-head">
        <h2 class="wb-topic">{{ wb.lesson.topic }}</h2>
        <span class="count" :class="{ zero: !wb.approved_count }">{{ wb.approved_count }}/4 已通过</span>
        <div class="head-actions">
          <button class="btn" @click="router.push('/lessons')">返回列表</button>
          <button class="btn danger" :disabled="busy === 'del' || collecting || factsExtracting || wb.busy.any_generating"
            title="生成/采集进行中不可删除" @click="onDelete">
            {{ busy === 'del' ? '删除中…' : '删除' }}
          </button>
          <button class="btn" :class="{ primary: !wb.lesson.is_published }" :disabled="busy === 'pub' || !wb.any_approved"
            :title="wb.any_approved ? '' : '至少一个产物通过审核后才可上架'" @click="onTogglePublish">
            {{ wb.lesson.is_published ? '已上架 · 点击下架' : '上架' }}
          </button>
        </div>
      </header>

      <!-- 素材版本失配提示：只提示，不自动失效；重生成在产物页完成 -->
      <div class="banner" v-if="staleList.length">
        <span>⚠ 素材已更新，「{{ staleNames }}」基于旧素材生成</span>
        <button class="link" @click="openProduct(staleList[0])">去产物页重新生成</button>
      </div>

      <!-- 素材底座：唯一采集入口（虚线边框 = 四个产物的共同根，不是第五个产物）
           一张卡两层摘要：素材摘要行 + 分隔线 + 事实摘要行；事实可独立存储但不再构成第二层可见结构 -->
      <section class="foundation" :class="{ empty: !materials?.count, running: acquisitionRunning, failed: acquisitionFailed }">
        <div class="f-main">
          <div class="f-title">
            课题素材底座
          </div>

          <!-- 素材摘要行：采集中显示核心节点完成度，详细过程见下方采集看板 -->
          <div class="f-meta">
            <template v-if="acquisitionRunning">
              <span class="cb-label">{{ collecting ? '正在采集素材' : '正在抽取事实' }}</span>
              <span class="dot">·</span>
              <span>核心节点 {{ coreDone }}/{{ CORE_STAGES.length }}</span>
            </template>
            <template v-else-if="acquisitionFailed">
              <span class="cb-label bad">采集中断</span>
              <span class="dot">·</span>
              <span>查看下方节点定位失败原因，可重新采集</span>
            </template>
            <template v-else-if="materials?.count">
              <b>{{ materials.count }}</b> 条素材
              <span class="dot">·</span>
              <span v-if="materials.coverage_degraded">覆盖度未完成（LLM 降级）</span>
              <span v-else-if="materials.coverage_total">覆盖度 <b>{{ materials.coverage_satisfied }}/{{ materials.coverage_total }}</b></span>
              <span v-else>尚未核查覆盖度</span>
              <span class="dot">·</span>
              <span>{{ fmtTime(materials?.acquired_at) }} 采集</span>
              <span class="warn-tag" v-if="materials.global_supplement?.saved">全网补检 +{{ materials.global_supplement.saved }}</span>
              <span class="warn-tag" v-if="materials.degraded">研读降级</span>
              <span class="warn-tag" v-if="materials.dims_basic_missing">基础维度不足</span>
              <span class="warn-tag" v-if="factsFailed">事实抽取失败</span>
            </template>
            <template v-else>尚未采集素材 · 四个产物都基于同一个素材池生成</template>
          </div>

          <!-- 全网补检后仍不足：明确提示，四个产物生成按钮由后端置灰 -->
          <div class="f-warn" v-if="materials?.count && materialShort">
            ⚠ 素材仍不足（{{ materials.count }} 条 / {{ materials.total_chars ?? 0 }} 字，需 ≥{{ materials.min_sources }} 条且 ≥{{ materials.min_chars ?? 3000 }} 字）
            · {{ materials.global_supplement?.triggered ? '已尝试全网补检，仍不足，' : '' }}请补充素材或重新采集
          </div>

          <!-- 事实摘要行：点击打开抽屉「事实清单」；缺口徽标直达定向补采；采集/抽取中由看板展示 -->
          <template v-if="materials?.count && !showBoard">
            <div class="f-div"></div>
            <div class="f-facts" @click="openDrawer('facts')">
              <template v-if="facts?.has_facts">
                <span class="ff-label">7 维事实 <b>{{ facts.total }}</b> 条</span>
                <button class="gap" v-if="facts.gaps.length" @click.stop="onFillGaps">⚠{{ gapsLabel }}缺 {{ facts.gaps.length }}</button>
                <button class="link" v-if="factsFailed" @click.stop="onRetryFacts">重试抽取</button>
                <span class="ff-more">›</span>
              </template>
              <template v-else>
                <span class="ff-label">{{ factsFailed ? '事实抽取失败' : '尚未抽取事实' }}</span>
                <button class="link" :disabled="busy === 'facts'" @click.stop="onRetryFacts">
                  {{ busy === 'facts' ? '抽取中…' : '抽取事实' }}
                </button>
                <span class="ff-more">›</span>
              </template>
            </div>
          </template>
        </div>
        <div class="f-actions">
          <button class="btn primary" :disabled="collecting || busy === 'collect' || wb.busy.any_generating" @click="askCollect">
            {{ collecting ? '采集中…' : materials?.count ? '重新采集' : '智能采集' }}
          </button>
          <button class="btn" :disabled="!materials?.count" @click="openDrawer('sources')">素材明细</button>
        </div>

        <!-- 采集过程看板：逐节点展示取数、核对、补检、事实抽取的结果（比赛演示重点） -->
        <div class="collect-board" v-if="showBoard">
          <div class="cb-head">
            <span class="cb-live" :class="{ bad: acquisitionFailed }"></span>
            <b>{{ acquisitionFailed ? '采集未完成' : collecting ? '素材采集中' : '事实抽取中' }}</b>
            <span class="cb-progress">核心节点 {{ coreDone }}/{{ CORE_STAGES.length }}</span>
          </div>
          <div class="cb-track"><i :style="{ width: progressPct + '%' }"></i></div>
          <ol class="cb-nodes">
            <li v-for="n in ACQ_NODES" :key="n.stage" :data-s="nodeStatus(n.stage)">
              <span class="cb-dot"></span>
              <div class="cb-copy">
                <span class="cb-name">{{ n.label }}</span>
                <span class="cb-hint">{{ nodeDetail(n.stage) || n.hint }}</span>
              </div>
            </li>
          </ol>
        </div>
      </section>

      <!-- 素材底座抽屉：素材明细（覆盖度/剔除恢复）+ 事实清单 -->
      <el-drawer v-model="drawerOpen" :title="`素材底座 · ${wb.lesson.topic}`" size="560px">
        <el-tabs v-model="drawerTab">
          <el-tab-pane label="素材明细" name="sources">
            <p class="loading" v-if="reviewLoading">读取素材报告…</p>
            <template v-else>
              <div class="rv-head">
                <span class="rv-title">九项需求覆盖度</span>
                <button class="link" :disabled="rechecking" @click="onRecheck">{{ rechecking ? '核查中…' : '重新核查' }}</button>
              </div>
              <div v-for="id in NEEDS_ORDER" :key="id" class="need" :data-v="verdictOf(id)">
                <button class="need-head" @click="expandedNeed = expandedNeed === id ? '' : id">
                  <span class="need-mark">{{ verdictOf(id) === 'satisfied' ? '✓' : '✗' }}</span>
                  <span class="need-desc">{{ NEEDS_META[id].desc }}</span>
                  <span class="need-prod">{{ NEEDS_META[id].products }}</span>
                  <span class="need-count">{{ evidenceOf(id).length }} 条</span>
                </button>
                <div class="need-body" v-if="expandedNeed === id">
                  <div class="ev" v-for="c in evidenceOf(id)" :key="c.id">
                    <span class="ev-title">{{ c.title }}</span>
                    <span class="lv" :data-lv="c.authority_level">权威 {{ authorityLabel(c.authority_level) }}</span>
                    <a class="link" @click.stop="onExclude(c)">剔除</a>
                  </div>
                  <p class="ev-empty" v-if="!evidenceOf(id).length">（无关联素材）</p>
                </div>
              </div>
              <div class="excluded" v-if="excludedList.length">
                <button class="link" @click="excludedOpen = !excludedOpen">已剔除（{{ excludedList.length }}）{{ excludedOpen ? '▲' : '▼' }}</button>
                <div v-if="excludedOpen">
                  <div class="ev" v-for="c in excludedList" :key="c.id">
                    <span class="ev-title">{{ c.title }}</span>
                    <a class="link" @click.stop="onRestore(c)">恢复</a>
                  </div>
                </div>
              </div>
            </template>
          </el-tab-pane>

          <el-tab-pane label="事实清单" name="facts">
            <div class="fx" v-for="d in facts?.dims || []" :key="d.dim">
              <div class="fx-head">
                <b>{{ d.dim }}</b>
                <span class="fx-count">{{ d.count }} 条</span>
                <span class="fx-gap" v-if="!d.count">缺口</span>
              </div>
              <div class="fx-fact" v-for="(f, i) in d.facts" :key="i">
                <span class="fx-text">{{ f.text }}</span>
                <span class="fx-ref">引用 {{ f.refs.length }} 条</span>
              </div>
              <p class="ev-empty" v-if="!d.facts.length">（该维度暂无事实）</p>
            </div>
          </el-tab-pane>
        </el-tabs>
      </el-drawer>

      <!-- 四产物卡片 -->
      <section class="grid">
        <article class="pcard clickable" v-for="p in products" :key="p.product"
          :class="{ focus: p.status === 'pending_review' || p.new_version_ready }"
          @click="openProduct(p)">
          <div class="pc-head">
            <span class="pc-name">{{ P_LABEL[p.product] }}</span>
            <span class="pc-badge" :data-kind="badgeOf(p).kind">{{ badgeOf(p).text }}</span>
          </div>
          <p class="pc-desc">{{ P_DESC[p.product] }}</p>
          <span class="pc-hint stale" v-if="p.stale">素材已更新，进入产物页重新生成</span>

          <div class="pc-actions">
            <!-- 工作台只保留首次「生成」：失败重试/重新生成/审核都在产物页 -->
            <template v-if="!p.generating && !p.approved && !p.new_version_ready && p.status !== 'pending_review' && p.status !== 'failed'">
              <!-- @click.stop：点「生成」不触发整卡的查看详情跳转 -->
              <button class="btn primary" :disabled="!p.can_generate || !!busy" :title="p.block_reason"
                @click.stop="onGenerate(p)">生成</button>
              <span class="pc-hint" v-if="!p.can_generate && p.block_reason">{{ p.block_reason }}</span>
            </template>
            <template v-else>
              <span class="pc-hint pc-hint-link" @click.stop="openProduct(p)">查看详情 ›</span>
            </template>
          </div>
        </article>
      </section>
    </template>

    <!-- 采集模式选择 -->
    <el-dialog v-model="acqModeOpen" title="智能采集（直答研读）" width="460px" align-center>
      <p class="dlg-tip">直答研读社区讨论，自动反查引用并入候选池，并按四件套需求清单裁决覆盖度。消耗检索额度 ≤5 次 + 直答 1 次。</p>
      <div class="modes">
        <button class="mode" :class="{ on: acqModel === 'fast' }" @click="acqModel = 'fast'">
          <b>简单模式</b><span>约数十秒 · 覆盖度够用即可</span>
        </button>
        <button class="mode" :class="{ on: acqModel === 'thinking' }" @click="acqModel = 'thinking'">
          <b>深度模式</b><span>约 1-2 分钟 · 素材更扎实</span>
        </button>
      </div>
      <template #footer>
        <el-button @click="acqModeOpen = false">取消</el-button>
        <el-button type="primary" :loading="busy === 'collect'" @click="startCollect">开始采集</el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.wb { width: min(1000px, 94%); margin: 0 auto; padding: var(--space-4) 0 var(--space-6); display: flex; flex-direction: column; gap: var(--space-3); }
.wb-head { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; }
.wb-topic { font-family: var(--font-content); font-size: var(--text-xl); margin: 0; }
.head-actions { margin-left: auto; display: flex; gap: var(--space-2); }
.count { font-size: var(--text-xs); border: 1px solid var(--primary); color: var(--primary); border-radius: 999px; padding: 2px 10px; }
.count.zero { border-color: var(--line2); color: var(--ink3); }

.banner { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap; font-size: var(--text-sm);
  background: color-mix(in srgb, var(--gold) 10%, var(--paper2)); border: 1px solid var(--gold); border-radius: var(--radius-ui); padding: var(--space-2) var(--space-3); }
.banner .link { margin-left: auto; }

.foundation { display: flex; align-items: center; gap: var(--space-3); flex-wrap: wrap;
  background: var(--paper2); border: 1px dashed var(--primary); border-radius: 10px; padding: var(--space-3); }
.foundation.empty { border-color: var(--gold); }
.f-main { display: flex; flex-direction: column; gap: 4px; min-width: 260px; }
.f-title { font-family: var(--font-content); font-size: var(--text-base); }
.f-meta { font-size: var(--text-xs); color: var(--ink2); display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.f-meta b { color: var(--ink); }
.f-meta .dot { color: var(--line2); }
.f-warn { font-size: var(--text-xs); color: var(--gold); line-height: 1.6; }
.f-div { height: 1px; background: color-mix(in srgb, var(--ink) 12%, transparent); margin: 2px 0; }
.f-facts { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: var(--text-xs);
  color: var(--ink2); cursor: pointer; padding: 2px 0; }
.f-facts:hover .ff-label { color: var(--primary); }
.f-facts.collecting { cursor: default; }
.ff-label b { color: var(--ink); }
.ff-dim { border: 1px solid var(--line2); border-radius: 999px; padding: 0 6px; color: var(--ink3); }
.gap { border: 1px solid var(--gold); background: transparent; color: var(--gold); border-radius: 999px;
  padding: 0 8px; font-size: var(--text-xs); cursor: pointer; }
.gap:hover { background: color-mix(in srgb, var(--gold) 12%, transparent); }
.ff-more { margin-left: auto; color: var(--ink3); }
.warn-tag { border: 1px solid var(--gold); color: var(--gold); border-radius: 999px; padding: 0 8px; }
.f-actions { margin-left: auto; display: flex; gap: var(--space-2); }

.cb-label { color: var(--primary); font-weight: 600; }
.foundation.running { border-style: solid; border-color: color-mix(in srgb, var(--primary) 45%, var(--line2)); }
.collect-board { flex-basis: 100%; order: 3; display: flex; flex-direction: column; gap: 8px;
  border-top: 1px dashed color-mix(in srgb, var(--primary) 30%, transparent); padding-top: var(--space-2); }
.cb-head { display: flex; align-items: center; gap: 8px; font-size: var(--text-xs); color: var(--ink2); }
.cb-head b { color: var(--ink); font-weight: 600; }
.cb-live { width: 7px; height: 7px; border-radius: 50%; background: var(--primary); animation: cbLive 1.3s ease-out infinite; }
.cb-live.bad { background: var(--gold); animation: none; }
.cb-label.bad { color: var(--gold); }
.cb-progress { margin-left: auto; color: var(--ink3); }
.cb-track { height: 3px; border-radius: 999px; background: var(--line); overflow: hidden; }
.cb-track > i { display: block; height: 100%; background: var(--primary); border-radius: inherit; transition: width .45s ease; }
.cb-nodes { list-style: none; margin: 0; padding: 2px 0 0; display: grid; grid-template-columns: repeat(8, 1fr); gap: 8px; position: relative; }
.cb-nodes::before { content: ""; position: absolute; left: 12px; right: 12px; top: 11px; height: 1px; background: var(--line2); }
.cb-nodes li { position: relative; display: flex; flex-direction: column; gap: 4px; min-width: 0; }
.cb-dot { width: 19px; height: 19px; border-radius: 50%; border: 2px solid var(--line2); background: var(--paper2);
  position: relative; z-index: 1; transition: all .3s ease; }
.cb-nodes li[data-s="running"] .cb-dot { border-color: var(--primary); animation: cbPulse 1.1s ease-in-out infinite; }
.cb-nodes li[data-s="done"] .cb-dot { border-color: var(--primary); background: var(--primary); }
.cb-nodes li[data-s="done"] .cb-dot::after { content: "✓"; position: absolute; inset: 0; display: grid; place-items: center;
  color: #fff; font-size: 11px; line-height: 1; }
.cb-nodes li[data-s="failed"] .cb-dot { border-color: var(--gold); background: var(--gold); }
.cb-nodes li[data-s="failed"] .cb-dot::after { content: "!"; position: absolute; inset: 0; display: grid; place-items: center;
  color: #fff; font-size: 11px; font-weight: 700; }
.cb-nodes li[data-s="skipped"] { opacity: .42; }
.cb-copy { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.cb-name { font-size: var(--text-xs); color: var(--ink); }
.cb-hint { font-size: 11px; color: var(--ink3); line-height: 1.4; }
@keyframes cbPulse { 0%, 100% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--primary) 35%, transparent); }
  50% { box-shadow: 0 0 0 5px transparent; } }
@keyframes cbLive { 0% { box-shadow: 0 0 0 0 color-mix(in srgb, var(--primary) 45%, transparent); }
  100% { box-shadow: 0 0 0 7px transparent; } }
@media (max-width: 1100px) {
  .cb-nodes { grid-template-columns: repeat(4, 1fr); }
  .cb-nodes::before { display: none; }
}
@media (max-width: 720px) {
  .cb-nodes { grid-template-columns: repeat(2, 1fr); }
}

.review { background: var(--paper2); border: 1px solid var(--line2); border-radius: 10px; padding: var(--space-3); display: flex; flex-direction: column; gap: var(--space-2); }
.rv-head { display: flex; align-items: center; gap: var(--space-3); }
.rv-title { font-size: var(--text-sm); font-weight: 600; }
.rv-head .link { margin-left: auto; }
.need { border-bottom: 1px solid color-mix(in srgb, var(--ink) 10%, transparent); }
.need-head { width: 100%; display: flex; align-items: center; gap: var(--space-2); padding: 6px 0; background: transparent; border: none; cursor: pointer; text-align: left; }
.need-mark { width: 16px; color: var(--primary); }
.need[data-v="satisfied"] .need-mark { color: var(--secondary); }
.need-desc { font-size: var(--text-xs); color: var(--ink); flex: 1; min-width: 0; }
.need-prod { font-size: var(--text-xs); color: var(--ink3); }
.need-count { font-size: var(--text-xs); color: var(--ink3); width: 48px; text-align: right; }
.need-body { padding: 0 0 8px 24px; display: flex; flex-direction: column; gap: 6px; }
.ev { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-xs); }
.ev-title { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink2); }
.ev-empty { font-size: var(--text-xs); color: var(--ink3); margin: 0; }
.lv { border: 1px solid var(--line2); border-radius: 999px; padding: 0 6px; color: var(--ink3); }
.lv[data-lv="4"] { border-color: var(--primary); color: var(--primary); }
.lv[data-lv="3"] { border-color: var(--primary); color: var(--primary); }
.excluded { display: flex; flex-direction: column; gap: 6px; padding-top: var(--space-2); }
.fx { border-bottom: 1px solid color-mix(in srgb, var(--ink) 10%, transparent); padding: var(--space-2) 0; }
.fx:last-child { border-bottom: none; }
.fx-head { display: flex; align-items: center; gap: var(--space-2); font-size: var(--text-sm); }
.fx-count { font-size: var(--text-xs); color: var(--ink3); }
.fx-gap { font-size: var(--text-xs); color: var(--gold); border: 1px solid var(--gold); border-radius: 999px; padding: 0 8px; }
.fx-fact { display: flex; align-items: flex-start; gap: var(--space-2); padding: 3px 0 0 12px; font-size: var(--text-xs); }
.fx-text { flex: 1; min-width: 0; color: var(--ink2); line-height: 1.6; }
.fx-ref { color: var(--ink3); white-space: nowrap; }
.fx-ref.bad { color: var(--gold); }

.grid { display: grid; grid-template-columns: 1fr 1fr; gap: var(--space-3); }
@media (max-width: 720px) { .grid { grid-template-columns: 1fr; } }
.pcard { background: var(--paper2); border: 1px solid var(--line2); border-radius: 10px; padding: var(--space-3);
  display: flex; flex-direction: column; gap: var(--space-2); }
.pcard.clickable { cursor: pointer; transition: border-color .15s, box-shadow .15s; }
.pcard.clickable:hover { border-color: var(--primary); box-shadow: 0 2px 10px rgba(0,0,0,.06); }
.pcard.focus { border-color: var(--gold); }
.pc-head { display: flex; align-items: center; gap: var(--space-2); }
.pc-name { font-family: var(--font-content); font-size: var(--text-base); }
.pc-badge { margin-left: auto; font-size: var(--text-xs); border-radius: 999px; padding: 1px 10px; border: 1px solid var(--line2); color: var(--ink3); }
.pc-badge[data-kind="ok"] { border-color: var(--secondary); color: var(--secondary); }
.pc-badge[data-kind="pend"] { border-color: var(--gold); color: var(--gold); }
.pc-badge[data-kind="gen"] { border-color: var(--primary); color: var(--primary); }
.pc-badge[data-kind="fail"] { border-color: var(--primary); color: var(--primary); }
.pc-desc { font-size: var(--text-xs); color: var(--ink3); margin: 0; }
.pc-progress { height: 3px; background: var(--line); border-radius: 999px; overflow: hidden; }
.pc-progress > i { display: block; height: 100%; width: 60%; background: var(--primary); animation: pulse 1.4s ease-in-out infinite alternate; }
@keyframes pulse { from { width: 30%; } to { width: 85%; } }
.pc-actions { display: flex; align-items: center; gap: var(--space-2); flex-wrap: wrap; margin-top: auto; }
.pc-hint { font-size: var(--text-xs); color: var(--ink3); }
.pc-hint.stale { color: var(--gold); }
.pc-hint-link { cursor: pointer; }
.pc-hint-link:hover { color: var(--primary); }

.btn { border: 1px solid var(--line2); background: transparent; color: var(--ink2); font-size: var(--text-xs);
  padding: 5px 14px; border-radius: var(--radius-ui); cursor: pointer; transition: all var(--transition-fast); }
.btn:hover:not(:disabled) { border-color: var(--primary); color: var(--primary); }
.btn.primary { background: var(--ink); border-color: var(--ink); color: var(--paper2); }
.btn.primary:hover:not(:disabled) { background: var(--primary); border-color: var(--primary); color: #fff; }
.btn.danger { color: var(--primary); border-color: color-mix(in srgb, var(--primary) 40%, var(--line2)); }
.btn.danger:hover:not(:disabled) { background: color-mix(in srgb, var(--primary) 8%, transparent); }
.btn:disabled { opacity: .45; cursor: not-allowed; }
.link { background: transparent; border: none; color: var(--primary); font-size: var(--text-xs); cursor: pointer; padding: 0; text-decoration: underline; }
.link:disabled { opacity: .5; cursor: wait; }
.loading { font-size: var(--text-sm); color: var(--ink3); }
.dlg-tip { font-size: var(--text-xs); color: var(--ink3); line-height: 1.7; }
.modes { display: flex; gap: var(--space-2); margin-top: var(--space-3); }
.mode { flex: 1; display: flex; flex-direction: column; gap: 2px; padding: var(--space-2); border: 1px solid var(--line2);
  border-radius: var(--radius-ui); background: transparent; cursor: pointer; text-align: left; }
.mode.on { border-color: var(--primary); }
.mode b { font-size: var(--text-sm); }
.mode span { font-size: var(--text-xs); color: var(--ink3); }
</style>
