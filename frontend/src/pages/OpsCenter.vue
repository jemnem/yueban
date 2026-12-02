<script setup lang="ts">
/** 运营中心（ops-mvp1，design D9）：Tab「AI 洞察」（待处理/已驳回）+「已采纳」任务跟踪。
 * 洞察卡左侧信号证据 + 右侧 AI 卡；采纳本地秒回，重生成进度复用产物页 ProgressOverlay inline compact。 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import ProgressOverlay from '../renderer/ProgressOverlay.vue'
import type { ProductProgress } from '../api'
import {
  abandonOpsAction, adoptOpsInsight, deleteOpsInsight, dismissOpsInsight, errDetail,
  fetchOpsBoard, getProductProgress, getOpsOverview, listOpsActions, listOpsInsights,
  rejectOpsInsight, retryOpsAction, runOpsInsights,
  type OpsAction, type OpsBoard, type OpsEvidence, type OpsInsight, type OpsOverview,
} from '../api'
import { usePolling } from '@xueban/shared'

const route = useRoute()
const router = useRouter()
const { start: startPoll, stop: stopPoll } = usePolling()

// 顶层两页签（原型 sectabs）：数据看板 | AI 洞察；洞察内待处理/已采纳/已驳回
const tab = ref<'board' | 'insights'>('board')
const sub = ref<'pending' | 'adopted' | 'rejected'>('pending')
const overview = ref<OpsOverview | null>(null)
const insights = ref<OpsInsight[]>([])
const actions = ref<OpsAction[]>([])
const loading = ref(false)
const running = ref(false)
const runModal = ref(false)
const runMode = ref<'preset' | 'custom'>('preset')
const runPreset = ref(14)
const runRange = reactive({ start: '', end: '' })
const rejectModal = ref<OpsInsight | null>(null)
const rejectReason = ref('')
const notice = ref('')
const expanded = ref<Set<number>>(new Set())
const progressMap = reactive<Record<number, ProductProgress | null>>({})

// 运行洞察：通用进度条（ProgressOverlay inline compact，与产物页步进器同款）
const runSteps = ref([
  { label: '聚合游玩数据', status: 'pending' },
  { label: '规则判定', status: 'pending' },
  { label: 'AI 诊断起草', status: 'pending' },
  { label: '写入洞察', status: 'pending' },
])
const runError = ref('')
let runTimer: ReturnType<typeof setInterval> | null = null

function startRunSteps() {
  runError.value = ''
  runSteps.value.forEach((s, i) => { s.status = i === 0 ? 'running' : 'pending' })
  let idx = 0
  runTimer = setInterval(() => {
    if (idx < runSteps.value.length - 1) {
      runSteps.value[idx].status = 'done'
      idx += 1
      runSteps.value[idx].status = 'running'
    }
  }, 3000)
}

function finishRunSteps(ok: boolean) {
  if (runTimer) { clearInterval(runTimer); runTimer = null }
  runSteps.value.forEach((s) => { if (s.status === 'running') s.status = ok ? 'done' : 'failed' })
}

// 数据看板
const boardRange = ref<'day' | 'week' | 'month' | 'custom'>('week')
const boardRangeDays = { day: 1, week: 7, month: 30 } as const
const boardCustom = reactive({ start: '', end: '' })
const board = ref<OpsBoard | null>(null)
const boardOpen = ref<Set<string>>(new Set())

const nowTick = ref(Date.now())
let tickTimer: ReturnType<typeof setInterval> | null = null

function charName(ev: OpsEvidence | null, id: string) {
  return ev?.siblings?.find((s) => s.id === id)?.name || id
}

async function loadAll() {
  loading.value = true
  try {
    overview.value = await getOpsOverview()
    if (tab.value === 'board') {
      board.value = boardRange.value === 'custom' && (boardCustom.start || boardCustom.end)
        ? await fetchOpsBoard({ window_start: boardCustom.start ? new Date(boardCustom.start).toISOString() : '',
                                window_end: boardCustom.end ? new Date(boardCustom.end).toISOString() : '' })
        : await fetchOpsBoard({ days: boardRangeDays[boardRange.value as 'day' | 'week' | 'month'] })
      insights.value = []
      actions.value = []
    } else if (sub.value === 'adopted') {
      insights.value = []
      actions.value = await listOpsActions()
      syncGeneratingPoll()
    } else {
      actions.value = []
      insights.value = await listOpsInsights(sub.value)
    }
  } catch (e: any) { notice.value = e.message } finally { loading.value = false }
}

function syncGeneratingPoll() {
  const gens = actions.value.filter((a) => a.status === 'generating')
  if (!gens.length) { stopPoll(); return }
  startPoll(async () => {
    let busy = false
    for (const a of gens) {
      try {
        progressMap[a.id] = await getProductProgress(a.lesson_id, 'script')
        const st = progressMap[a.id]?.product === 'script' ? progressMap[a.id] : null
        // 进度接口 failed → 动作大概率已自愈/落败，刷新列表
        if (st?.failed) busy = true
      } catch { /* 容错 */ }
    }
    const fresh = await listOpsActions()
    actions.value = fresh
    busy = busy || fresh.some((a) => a.status === 'generating')
    if (!busy) stopPoll()
  }, 5000)
}

onMounted(async () => {
  await loadAll()
  tickTimer = setInterval(() => { nowTick.value = Date.now() }, 60_000)
  // 惰性自动运行（design D4）：当日未跑过 auto → 静默补跑一次 14 天窗口
  if (overview.value?.auto_due && route.query.auto !== '0') {
    try {
      const res = await runOpsInsights({ trigger: 'auto', window_days: 14 })
      if (res.insights_created > 0) notice.value = `自动洞察完成：新增 ${res.insights_created} 张卡`
      await loadAll()
    } catch { /* 409（并发已跑）等静默 */ }
  }
})
onBeforeUnmount(() => {
  stopPoll()
  if (tickTimer) clearInterval(tickTimer)
  if (runTimer) clearInterval(runTimer)
})

function switchTab(t: 'board' | 'insights') { tab.value = t; void loadAll() }
function switchSub(s: 'pending' | 'adopted' | 'rejected') { sub.value = s; void loadAll() }

function switchBoardRange(r: 'day' | 'week' | 'month' | 'custom') {
  boardRange.value = r
  boardOpen.value = new Set()
  void loadAll()
}

function toggleBoardRow(id: string) {
  const next = new Set(boardOpen.value)
  next.has(id) ? next.delete(id) : next.add(id)
  boardOpen.value = next
}

const boardRangeHint = computed(() => {
  if (!board.value) return ''
  const { start, end, days } = board.value.window
  return `当前范围：${days} 天窗口（${new Date(start).toLocaleDateString('zh-CN')} ~ ${new Date(end).toLocaleDateString('zh-CN')}）`
})

async function doRun() {
  running.value = true
  notice.value = ''
  startRunSteps()
  try {
    const body = runMode.value === 'preset'
      ? { trigger: 'manual' as const, window_days: runPreset.value }
      : { trigger: 'manual' as const,
          window_start: runRange.start ? new Date(runRange.start).toISOString() : '',
          window_end: runRange.end ? new Date(runRange.end).toISOString() : '' }
    const res = await runOpsInsights(body)
    finishRunSteps(true)
    notice.value = `运行完成：扫描 ${res.lessons_scanned} 个课题，新增 ${res.insights_created} 张洞察，LLM 调用 ${res.llm_calls} 次`
    setTimeout(() => { runModal.value = false }, 800)
    tab.value = 'insights'; sub.value = 'pending'
    await loadAll()
  } catch (e: any) {
    runError.value = e.message
    finishRunSteps(false)
  } finally { running.value = false }
}

async function adopt(card: OpsInsight) {
  try {
    const r = await adoptOpsInsight(card.id)
    if (!r.ok) throw new Error(await errDetail(r))
    tab.value = 'insights'
    sub.value = 'adopted'
    await loadAll()
    notice.value = '已采纳，剧本重生成已在后台启动'
  } catch (e: any) { notice.value = e.message }
}

async function confirmReject() {
  if (!rejectModal.value || !rejectReason.value.trim()) return
  try {
    await rejectOpsInsight(rejectModal.value.id, rejectReason.value.trim())
    rejectModal.value = null; rejectReason.value = ''
    await loadAll()
  } catch (e: any) { notice.value = e.message }
}

async function dismissCard(card: OpsInsight) {
  try { await dismissOpsInsight(card.id); await loadAll() }
  catch (e: any) { notice.value = e.message }
}

async function removeCard(card: OpsInsight) {
  try {
    await deleteOpsInsight(card.id)
    notice.value = '洞察卡已删除'
    await loadAll()
  } catch (e: any) { notice.value = e.message }
}

function toggleExpand(id: number) {
  const next = new Set(expanded.value)
  next.has(id) ? next.delete(id) : next.add(id)
  expanded.value = next
}

async function retry(a: OpsAction) {
  try {
    const r = await retryOpsAction(a.id)
    if (!r.ok) throw new Error(await errDetail(r))
    await loadAll()
  } catch (e: any) { notice.value = e.message }
}

async function abandon(a: OpsAction) {
  try {
    const r = await abandonOpsAction(a.id)
    if (!r.ok) throw new Error(await errDetail(r))
    await loadAll()
  } catch (e: any) { notice.value = e.message }
}

const STATUS_LABEL: Record<string, string> = {
  generating: '生成中', reviewing: '审核中', published: '已上架 · 回看中',
  done_valid: '回执 · 有效', done_invalid: '回执 · 未达预期', failed: '失败', abandoned: '已放弃',
}

function verifyCountdown(a: OpsAction): string {
  if (!a.verify_at) return ''
  const days = Math.ceil((new Date(a.verify_at).getTime() - nowTick.value) / 86_400_000)
  return days > 0 ? `回看剩 ${days} 天` : '回看已到期，刷新出回执'
}

function genSteps(a: OpsAction) {
  const p = progressMap[a.id]
  if (p && (p.running || p.failed)) return p.stages
  return [{ label: '已提交，等待首个工序', status: 'running' }]
}

function genError(a: OpsAction) {
  const p = progressMap[a.id]
  return a.error || p?.stages.find((s) => s.status === 'failed')?.error || ''
}

async function viewScript(lessonId: string) {
  // 查看角色剧本 v1：复用产物页（spec product-review-gate），零改动跳转
  await router.push({ path: '/review', query: { lesson: lessonId, product: 'script' } })
}

const formatPct = (v?: number) => `${v ?? 0}%`
</script>

<template>
  <main class="ops-wrap">
    <header class="ops-head">
      <h1>运营中心</h1>
      <p v-if="overview" class="ops-sub">
        上次运行：<template v-if="overview.last_run">
          {{ new Date(overview.last_run.started_at).toLocaleString('zh-CN') }}
          · {{ overview.last_run.trigger === 'auto' ? '自动' : '手动' }} · {{ overview.last_run.window_days }} 天窗口
          · 新增 {{ overview.last_run.insights_created }} 卡 / LLM {{ overview.last_run.llm_calls }} 次
        </template>
        <template v-else>从未运行</template>
        <span v-if="overview.auto_due" class="due-hint">今日自动洞察待执行</span>
      </p>
      <div class="ops-toolbar">
        <div class="tabs sectabs">
          <button :data-on="tab === 'board' ? '' : undefined" @click="switchTab('board')">数据看板</button>
          <button :data-on="tab === 'insights' ? '' : undefined" @click="switchTab('insights')">
            AI 洞察<em v-if="overview?.counts.pending">{{ overview.counts.pending }}</em>
          </button>
        </div>
      </div>
    </header>

    <p v-if="notice" class="notice" @click="notice = ''">{{ notice }}</p>

    <!-- 数据看板（原型 pane-board）：只呈现数据，判断交给 AI 洞察 -->
    <section v-if="tab === 'board'">
      <div class="board-toolbar">
        <div class="tabs range-tabs">
          <button v-for="r in (['day', 'week', 'month', 'custom'] as const)" :key="r"
                  :data-on="boardRange === r ? '' : undefined" @click="switchBoardRange(r)">
            {{ { day: '最近一天', week: '最近一周', month: '最近一个月', custom: '自定义…' }[r] }}
          </button>
        </div>
        <span v-if="boardRange !== 'custom'" class="range-hint">{{ boardRangeHint }}</span>
        <span v-else class="range-hint">
          <input v-model="boardCustom.start" type="date" @change="loadAll()" />
          <span> 至 </span>
          <input v-model="boardCustom.end" type="date" @change="loadAll()" />
        </span>
      </div>
      <div class="board-panel">
        <div class="bp-cap">主题热度排行
          <small>（原始数据 · 完局率 = 完局局数 ÷ 开局局数 · 首次尝试口径 · 与 AI 洞察同口径）</small>
        </div>
        <p v-if="!loading && !board?.lessons.length" class="empty">当前时间范围内暂无数据。</p>
        <table v-if="board?.lessons.length" class="bp-table">
          <thead>
            <tr><th>课题</th><th>剧本杀开局</th><th>完局</th><th>完局率</th><th>导读访问</th><th>沙盘</th><th>探究</th></tr>
          </thead>
          <tbody>
            <template v-for="row in board.lessons" :key="row.lesson_id">
              <tr class="hot-row" @click="toggleBoardRow(row.lesson_id)">
                <td>{{ row.topic }} {{ boardOpen.has(row.lesson_id) ? '▴' : '▾' }}</td>
                <td>{{ row.script_opens }}</td>
                <td>{{ row.script_finished }}</td>
                <td :class="{ bad: row.script_rate < 50 }">{{ row.script_rate }}%</td>
                <td>{{ row.guide_opens }}</td>
                <td>{{ row.sandbox_opens }}</td>
                <td>{{ row.inquiry_opens }}</td>
              </tr>
              <tr v-if="boardOpen.has(row.lesson_id)" class="char-row">
                <td colspan="7">
                  <div class="char-cap">角色完局率（原始数据，样本不足 {{ board.min_sample }} 局灰显）</div>
                  <template v-if="row.chars.length">
                    <div class="sibling-bars">
                      <div v-for="c in row.chars" :key="c.id" class="bar-row" :data-low="c.low_sample ? '' : undefined">
                        <span class="bar-name">{{ c.name }}</span>
                        <div class="bar-track"><div class="bar" :style="{ width: Math.min(c.rate, 100) + '%' }" /></div>
                        <span class="bar-val">{{ c.finished }}/{{ c.n }} 局<template v-if="c.low_sample">*</template></span>
                      </div>
                    </div>
                    <div class="char-note">完局率：{{ row.chars.map(c => `${c.name} ${c.rate}%`).join(' · ') }}<template v-if="row.chars.some(c => c.low_sample)">　* 样本不足，仅供参考</template></div>
                  </template>
                  <span v-else class="char-note">该课题窗口内无可统计角色数据（旧客户端未上报角色）。</span>
                </td>
              </tr>
            </template>
          </tbody>
        </table>
        <p class="bp-note">点击课题行展开该课题的角色完局率。完局率标红仅为视觉提示，<b>看板不做任何判断</b>——谁该修、为什么修，由「AI 洞察」给结论。</p>
      </div>
    </section>

    <!-- AI 洞察 -->
    <section v-else>
      <div class="insights-toolbar">
        <div class="sub-tabs">
          <button :data-on="sub === 'pending' ? '' : undefined" @click="switchSub('pending')">
            待处理<em v-if="overview?.counts.pending">{{ overview.counts.pending }}</em>
          </button>
          <button :data-on="sub === 'adopted' ? '' : undefined" @click="switchSub('adopted')">
            已采纳<em v-if="overview?.counts.adopted">{{ overview.counts.adopted }}</em>
          </button>
          <button :data-on="sub === 'rejected' ? '' : undefined" @click="switchSub('rejected')">
            已驳回<em v-if="overview?.counts.rejected">{{ overview.counts.rejected }}</em>
          </button>
        </div>
        <div class="insights-toolbar-right">
          <button class="btn-run" :disabled="running" @click="runModal = true">
            {{ running ? '运行中…' : '▶ 运行洞察' }}
          </button>
        </div>
      </div>
      <template v-if="sub !== 'adopted'">
      <p v-if="!loading && !insights.length" class="empty">
        {{ sub === 'pending' ? '暂无待处理洞察。运行洞察后，显著落后于同类课题的角色会在这里出现。' : '暂无驳回记录。' }}
      </p>
      <article v-for="card in insights" :key="card.id" class="insight-card" :data-type="card.insight_type">
        <div class="evi">
          <div class="evi-head">
            <span class="topic">{{ card.lesson_topic }}</span>
            <span class="tag">{{ card.insight_type === 'observation' ? '观察' : '行动' }}</span>
            <span class="win">{{ card.evidence.window.days }} 天窗口 · 首次尝试口径</span>
          </div>
          <div class="evi-rows">
            <div class="row">
              <span class="k">课题完局率</span>
              <span class="v">{{ formatPct(card.evidence.lesson_rate) }}<i>中位数 {{ formatPct(card.evidence.median) }}</i></span>
            </div>
            <div class="row">
              <span class="k">样本</span>
              <span class="v">{{ card.evidence.lesson_n }} 局（首次尝试）</span>
            </div>
            <div v-if="card.character_id" class="row target">
              <span class="k">目标角色 {{ charName(card.evidence, card.character_id) }}</span>
              <span class="v warn">{{ formatPct(card.evidence.char_rate) }}<i>完局 {{ card.evidence.char_finished }}/{{ card.evidence.char_n }}</i></span>
            </div>
          </div>
          <div v-if="card.evidence.siblings?.length" class="sibling-bars">
            <div v-for="s in card.evidence.siblings" :key="s.id" class="bar-row"
                 :data-target="s.id === card.character_id ? '' : undefined">
              <span class="bar-name">{{ s.name }}</span>
              <div class="bar-track"><div class="bar" :style="{ width: Math.min(s.rate, 100) + '%' }" /></div>
              <span class="bar-val">{{ s.rate }}%<i>n={{ s.n }}</i></span>
            </div>
          </div>
        </div>
        <div class="card-right">
          <template v-if="card.insight_type === 'action' && card.llm_card">
            <h3>{{ card.llm_card.title }}</h3>
            <p class="diag"><b>诊断</b>{{ card.llm_card.diagnosis }}</p>
            <p class="brief"><b>修订指令</b>{{ card.llm_card.revision_brief }}</p>
            <p class="effect"><b>预期</b>{{ card.llm_card.expected_effect }}</p>
          </template>
          <p v-else-if="card.insight_type === 'observation'" class="obs-note">
            课题完局率偏低，但未定位到显著落后角色——先观察，暂不动手改内容。
          </p>
          <p v-else class="obs-note">AI 诊断暂不可用（fail-closed），请依据左侧证据人工判断。</p>
          <div class="card-actions">
            <template v-if="sub === 'pending'">
              <button v-if="card.insight_type === 'action'" class="btn-primary" @click="adopt(card)">采纳</button>
              <button @click="rejectModal = card; rejectReason = ''">驳回</button>
            </template>
            <span v-else class="reject-reason">驳回理由：{{ card.rejected_reason }}</span>
            <button class="ghost" @click="viewScript(card.lesson_id)">查看角色剧本</button>
            <button class="ghost danger" @click="removeCard(card)">删除</button>
          </div>
        </div>
      </article>
      </template>

      <!-- 已采纳（洞察内第三页签，原型 tab=adopted） -->
      <template v-if="sub === 'adopted'">
      <p v-if="!loading && !actions.length" class="empty">暂无已采纳任务。采纳洞察卡后会在这里跟踪生成 → 过审 → 上架 → 回执全链路。</p>
      <article v-for="a in actions" :key="a.id" class="task-card" :data-status="a.status">
        <header class="task-head" @click="toggleExpand(a.id)">
          <span class="caret">{{ expanded.has(a.id) ? '▾' : '▸' }}</span>
          <span class="topic">{{ a.lesson_topic }}</span>
          <span class="badge" :data-status="a.status">{{ STATUS_LABEL[a.status] || a.status }}</span>
          <span v-if="a.status === 'published'" class="countdown">{{ verifyCountdown(a) }}</span>
          <span class="meta">{{ a.character_name || a.character_id }} · 基线 {{ a.baseline_rate }}%</span>
        </header>
        <div v-if="expanded.has(a.id)" class="task-body">
          <p class="brief"><b>修订指令</b>{{ a.revision_brief }}</p>

          <ProgressOverlay v-if="a.status === 'generating'" inline compact collapsible
            :steps="genSteps(a) as any" :error="genError(a)" />

          <div v-if="a.status === 'reviewing'" class="task-ops">
            <button class="btn-primary" @click="viewScript(a.lesson_id)">去产物页审批</button>
            <span v-if="a.review_round" class="hint">已打回 {{ a.review_round }} 轮</span>
          </div>

          <div v-if="a.status === 'failed'" class="fail-block">
            <p class="fail-err">{{ a.error }}</p>
            <div class="task-ops">
              <button class="btn-primary" @click="retry(a)">重试</button>
              <button @click="viewScript(a.lesson_id)">去产物页手动生成</button>
              <button @click="abandon(a)">放弃</button>
            </div>
          </div>

          <div v-if="a.receipt" class="receipt" :data-verdict="a.receipt.verdict">
            <b>{{ a.receipt.verdict === 'valid' ? '回执 · 有效' : '回执 · 未达预期' }}</b>
            基线 {{ a.receipt.baseline_rate }}% → 现值 {{ a.receipt.current_rate }}%
            （Δ {{ a.receipt.delta_pp > 0 ? '+' : '' }}{{ a.receipt.delta_pp }}pp，n={{ a.receipt.n }}，
            同 {{ a.receipt.window_days }} 天窗口口径）
            <span v-if="a.receipt.verdict === 'invalid'">建议换向重新修订。</span>
          </div>

          <p class="created">采纳于 {{ new Date(a.created_at).toLocaleString('zh-CN') }}</p>
        </div>
      </article>
      </template>
    </section>

    <!-- 运行窗口弹框 -->
    <div v-if="runModal" class="modal-mask" @click.self="!running && (runModal = false)">
      <div class="modal">
        <h3>运行洞察</h3>
        <p class="modal-sub">聚合近段游玩数据 → 规则判定 → AI 诊断（每轮最多 2 次调用）</p>
        <template v-if="!running && !runError">
          <div class="preset-row">
            <label v-for="d in [7, 14, 30]" :key="d">
              <input v-model="runPreset" type="radio" :value="d" :disabled="runMode === 'custom'" />近 {{ d }} 天
            </label>
            <label><input v-model="runMode" type="radio" value="custom" />自定义</label>
          </div>
          <div v-if="runMode === 'custom'" class="range-row">
            <input v-model="runRange.start" type="date" />
            <span>至</span>
            <input v-model="runRange.end" type="date" />
          </div>
          <div class="modal-actions">
            <button @click="runModal = false">取消</button>
            <button class="btn-primary" :disabled="running" @click="doRun">开始运行</button>
          </div>
        </template>
        <!-- 运行中/失败：通用步进器（ProgressOverlay inline compact） -->
        <template v-else>
          <ProgressOverlay inline compact closable
            :steps="runSteps as any" :error="runError"
            @close="runModal = false; runError = ''" />
          <div v-if="!running" class="modal-actions">
            <button @click="runModal = false; runError = ''">关闭</button>
            <button class="btn-primary" @click="doRun">重试</button>
          </div>
        </template>
      </div>
    </div>

    <!-- 驳回理由弹框 -->
    <div v-if="rejectModal" class="modal-mask" @click.self="rejectModal = null">
      <div class="modal">
        <h3>驳回洞察</h3>
        <p class="modal-sub">理由必填（参与规则复盘）；驳回仅记录理由，下次运行若仍命中会出新卡，旧卡可手动删除。</p>
        <textarea v-model="rejectReason" rows="4" placeholder="例如：该角色近期改版过，数据尚未反映" />
        <div class="modal-actions">
          <button @click="rejectModal = null">取消</button>
          <button class="btn-primary" :disabled="!rejectReason.trim()" @click="confirmReject">确认驳回</button>
        </div>
      </div>
    </div>
  </main>
</template>

<style scoped>
.ops-wrap { max-width: 960px; margin: 0 auto; padding: var(--space-5, 24px) var(--space-4, 16px); }
.ops-head h1 { font-size: 20px; margin: 0 0 4px; }
.ops-sub { font-size: 12px; color: var(--ink3, #8c8278); margin: 0 0 12px; }
.due-hint { margin-left: 8px; color: var(--primary, #8e2321); font-weight: 600; }
.ops-toolbar { display: flex; align-items: center; gap: 12px; }
.tabs { display: flex; gap: 4px; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-radius: 8px; padding: 3px; }
.tabs button { border: 0; background: none; padding: 6px 16px; border-radius: 6px; font-size: var(--text-sm, 13px); cursor: pointer; color: var(--ink2, #463e37); }
.tabs button[data-on] { background: var(--primary, #8e2321); color: #fff; font-weight: 600; }
.tabs em { font-style: normal; font-size: 11px; margin-left: 4px; opacity: .85; }
.btn-run { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); color: var(--ink2, #463e37); padding: 6px 14px; border-radius: 6px; cursor: pointer; font-size: var(--text-sm, 13px); }
.btn-run:disabled { opacity: .5; cursor: wait; }
.notice { background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-left: 3px solid var(--primary, #8e2321); padding: 8px 12px; font-size: 12px; color: var(--ink2, #463e37); cursor: pointer; }
.sub-tabs { display: flex; gap: 12px; border-bottom: 1px solid var(--line2, #c9bfa9); }
.insights-toolbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin: 12px 0; flex-wrap: wrap; }
.insights-toolbar .sub-tabs { flex: 1 1 auto; margin: 0; }
.insights-toolbar-right { display: flex; align-items: center; gap: 10px; margin-left: auto; }
.sub-tabs button { border: 0; background: none; padding: 6px 2px; font-size: 13px; color: var(--ink3, #8c8278); cursor: pointer; border-bottom: 2px solid transparent; }
.sub-tabs button[data-on] { color: var(--primary, #8e2321); border-bottom-color: var(--primary, #8e2321); font-weight: 600; }
.sub-tabs em { font-style: normal; font-size: 11px; margin-left: 4px; opacity: .8; }
.empty { text-align: center; color: var(--ink3, #8c8278); font-size: 13px; padding: 40px 0; }

/* 洞察卡：左证据 + 右 AI 卡 */
.insight-card { display: flex; gap: 16px; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-radius: 10px; padding: 16px; margin-bottom: 12px; }
.insight-card[data-type="observation"] { opacity: .92; }
.evi { flex: 1 1 46%; min-width: 0; border-right: 1px dashed var(--line2, #c9bfa9); padding-right: 16px; }
.evi-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; margin-bottom: 8px; }
.evi-head .topic { font-weight: 700; font-size: 15px; }
.tag { font-size: 11px; border: 1px solid var(--line2, #c9bfa9); border-radius: 4px; padding: 1px 6px; color: var(--ink3, #8c8278); }
.insight-card[data-type="action"] .tag { color: var(--primary, #8e2321); border-color: var(--primary, #8e2321); }
.win { font-size: 11px; color: var(--ink3, #8c8278); }
.evi-rows .row { display: flex; justify-content: space-between; font-size: 13px; padding: 3px 0; }
.evi-rows .k { color: var(--ink3, #8c8278); }
.evi-rows .v i { font-style: normal; margin-left: 8px; font-size: 11px; color: var(--ink3, #8c8278); }
.evi-rows .target .v.warn { color: #b3261e; font-weight: 700; }
.sibling-bars { margin-top: 10px; }
.bar-row { display: flex; align-items: center; gap: 8px; font-size: 12px; padding: 2px 0; }
.bar-row .bar-name { width: 64px; text-align: right; color: var(--ink2, #463e37); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.bar-track { flex: 1; height: 8px; background: rgba(0, 0, 0, .06); border-radius: 4px; overflow: hidden; }
.bar { height: 100%; background: var(--ink3, #8c8278); border-radius: 4px; }
.bar-row[data-target] .bar { background: #b3261e; }
.bar-row[data-target] .bar-name, .bar-row[data-target] .bar-val { color: #b3261e; font-weight: 700; }
.bar-val { width: 84px; color: var(--ink2, #463e37); white-space: nowrap; }
.bar-val i { font-style: normal; font-size: 10px; color: var(--ink3, #8c8278); margin-left: 4px; }
.card-right { flex: 1 1 54%; min-width: 0; display: flex; flex-direction: column; }
.card-right h3 { font-size: 15px; margin: 0 0 6px; }
.card-right p { font-size: 12px; line-height: 1.7; margin: 0 0 6px; color: var(--ink2, #463e37); }
.card-right p b { color: var(--ink3, #8c8278); font-weight: 600; margin-right: 6px; }
.obs-note { color: var(--ink3, #8c8278) !important; }
.card-actions { margin-top: auto; display: flex; gap: 8px; padding-top: 8px; }
.card-actions button { border: 1px solid var(--line2, #c9bfa9); background: var(--paper, #fff); color: var(--ink2, #463e37); font-size: 12px; padding: 5px 14px; border-radius: 4px; cursor: pointer; }
.card-actions .btn-primary { background: var(--primary, #8e2321); border-color: var(--primary, #8e2321); color: #fff; }
.card-actions .ghost { border-color: transparent; background: none; color: var(--ink3, #8c8278); text-decoration: underline; }
.reject-reason { font-size: 12px; color: #b3261e; line-height: 1.6; }
.card-actions .ghost.danger { color: #b3261e; }

/* 数据看板（原型 pane-board） */
.sectabs button { padding: 6px 18px; }
.board-toolbar { display: flex; align-items: center; gap: 12px; margin: 12px 0; flex-wrap: wrap; }
.range-tabs { background: none; border: 0; padding: 0; }
.range-tabs button { border: 1px solid var(--line2, #c9bfa9); background: var(--paper, #fff); padding: 5px 12px; }
.range-tabs button[data-on] { background: var(--primary, #8e2321); border-color: var(--primary, #8e2321); }
.range-hint { font-size: 12px; color: var(--ink3, #8c8278); }
.range-hint input { border: 1px solid var(--line2, #c9bfa9); border-radius: 4px; padding: 2px 6px; font-size: 12px; }
.board-panel { background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-radius: 10px; padding: 16px; }
.bp-cap { font-weight: 700; font-size: 14px; margin-bottom: 10px; }
.bp-cap small { font-weight: 400; font-size: 11px; color: var(--ink3, #8c8278); margin-left: 6px; }
.bp-table { width: 100%; border-collapse: collapse; font-size: 13px; }
.bp-table th { text-align: left; font-weight: 600; color: var(--ink3, #8c8278); font-size: 12px; padding: 6px 10px; border-bottom: 1px solid var(--line2, #c9bfa9); }
.bp-table td { padding: 7px 10px; border-bottom: 1px solid rgba(201, 191, 169, .45); }
.bp-table .hot-row { cursor: pointer; }
.bp-table .hot-row:hover { background: rgba(142, 35, 33, .04); }
.bp-table td.bad { color: #b3261e; font-weight: 700; }
.char-row td { background: rgba(23, 19, 15, .03); padding: 10px 10px 12px 28px; }
.char-cap { font-size: 11px; letter-spacing: .1em; color: var(--ink3, #8c8278); margin-bottom: 8px; }
.char-note { font-size: 11px; color: var(--ink3, #8c8278); margin-top: 6px; }
.bar-row[data-low] .bar { opacity: .45; }
.bar-row[data-low] .bar-name, .bar-row[data-low] .bar-val { opacity: .6; }
.bp-note { font-size: 11px; color: var(--ink3, #8c8278); margin-top: 8px; }
.bp-note b { color: var(--ink2, #463e37); }

/* 任务卡 */
.task-card { background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-radius: 10px; margin-bottom: 10px; overflow: hidden; }
.task-head { display: flex; align-items: center; gap: 10px; padding: 12px 16px; cursor: pointer; user-select: none; }
.task-head .topic { font-weight: 700; font-size: 14px; }
.caret { color: var(--ink3, #8c8278); font-size: 12px; }
.badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: rgba(0, 0, 0, .06); color: var(--ink2, #463e37); }
.badge[data-status="generating"] { background: #fff3e0; color: #b26a00; }
.badge[data-status="reviewing"] { background: #e8f0fe; color: #1a56b8; }
.badge[data-status="published"] { background: #e6f4ea; color: #1e7d34; }
.badge[data-status="done_valid"] { background: #e6f4ea; color: #1e7d34; }
.badge[data-status="done_invalid"] { background: #fbe9e7; color: #b3261e; }
.badge[data-status="failed"] { background: #fbe9e7; color: #b3261e; }
.countdown { font-size: 11px; color: #1e7d34; }
.task-head .meta { margin-left: auto; font-size: 11px; color: var(--ink3, #8c8278); }
.task-body { padding: 0 16px 14px; border-top: 1px dashed var(--line2, #c9bfa9); }
.task-body .brief, .task-body p { font-size: 12px; line-height: 1.7; color: var(--ink2, #463e37); }
.task-body b { color: var(--ink3, #8c8278); font-weight: 600; margin-right: 6px; }
.task-ops { display: flex; gap: 8px; align-items: center; margin-top: 8px; }
.task-ops button { border: 1px solid var(--line2, #c9bfa9); background: var(--paper, #fff); color: var(--ink2, #463e37); font-size: 12px; padding: 5px 14px; border-radius: 4px; cursor: pointer; }
.task-ops .btn-primary { background: var(--primary, #8e2321); border-color: var(--primary, #8e2321); color: #fff; }
.hint { font-size: 11px; color: var(--ink3, #8c8278); }
.fail-block { margin-top: 8px; }
.fail-err { background: #fbe9e7; border-radius: 6px; padding: 8px 10px; color: #b3261e; white-space: pre-wrap; word-break: break-word; }
.receipt { margin-top: 8px; padding: 8px 10px; border-radius: 6px; font-size: 12px; }
.receipt[data-verdict="valid"] { background: #e6f4ea; color: #1e7d34; }
.receipt[data-verdict="invalid"] { background: #fbe9e7; color: #b3261e; }
.receipt b { margin-right: 6px; }
.created { font-size: 11px; color: var(--ink3, #8c8278); margin-top: 8px; }

/* 弹框 */
.modal-mask { position: fixed; inset: 0; background: rgba(32, 24, 16, .4); display: flex; align-items: center; justify-content: center; z-index: 40; }
.modal { width: min(420px, 92vw); background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-radius: 10px; padding: 20px; }
.modal h3 { margin: 0 0 4px; font-size: 16px; }
.modal-sub { font-size: 12px; color: var(--ink3, #8c8278); margin: 0 0 14px; }
.preset-row { display: flex; gap: 14px; font-size: 13px; margin-bottom: 10px; }
.range-row { display: flex; gap: 8px; align-items: center; font-size: 13px; margin-bottom: 10px; }
.range-row input, .preset-row input { accent-color: var(--primary, #8e2321); }
textarea { width: 100%; box-sizing: border-box; font: inherit; font-size: 13px; border: 1px solid var(--line2, #c9bfa9); border-radius: 6px; padding: 8px; background: var(--paper, #fff); resize: vertical; }
.modal-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 14px; }
.modal-actions button { border: 1px solid var(--line2, #c9bfa9); background: var(--paper, #fff); color: var(--ink2, #463e37); font-size: 13px; padding: 6px 16px; border-radius: 4px; cursor: pointer; }
.modal-actions .btn-primary { background: var(--primary, #8e2321); border-color: var(--primary, #8e2321); color: #fff; }
.modal-actions .btn-primary:disabled { opacity: .5; cursor: not-allowed; }
</style>
