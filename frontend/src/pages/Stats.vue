<script setup lang="ts">
// 数据看板（任务 2）：两层钻取——第一层主题热度排行，第二层四折访问拆分 + 率值/趋势（纯 CSS，不引图表库）
import { computed, onMounted, ref } from 'vue'
import { getStatsDashboard } from '../api'

const lessonId = ref('')
const d = ref<any>(null)
const loading = ref(false)
const errMsg = ref('')

// 时间范围：当天/近7天/近30天（预设档）或自定义日期段
const rangeMode = ref<'1' | '7' | '30'>('30')
const customRange = ref<[string, string] | null>(null)

// 'YYYY-MM-DD' → 本地当天 0 点的 UTC ISO（created_at 为 UTC 存储，避免时区错位）
const localMidnightIso = (ymd: string) => {
  const [y, m, dd] = ymd.split('-').map(Number)
  return new Date(y, m - 1, dd).toISOString()
}
const addDays = (ymd: string, n: number) => {
  const [y, m, dd] = ymd.split('-').map(Number)
  const dt = new Date(y, m - 1, dd + n)
  return `${dt.getFullYear()}-${String(dt.getMonth() + 1).padStart(2, '0')}-${String(dt.getDate()).padStart(2, '0')}`
}

function rangeParams(): { lesson_id?: string; days?: string; start?: string; end?: string } {
  const p: { lesson_id?: string; days?: string; start?: string; end?: string } = {}
  if (lessonId.value) p.lesson_id = lessonId.value  // 下钻：率值/趋势按主题过滤（P0 修复：此前漏传，钻取层渲染的是全局数据）
  if (customRange.value) {
    p.start = localMidnightIso(customRange.value[0])
    p.end = localMidnightIso(addDays(customRange.value[1], 1))
  } else {
    p.days = rangeMode.value
  }
  return p
}

function load() {
  loading.value = true
  errMsg.value = ''
  getStatsDashboard(rangeParams())
    .then((r) => { d.value = r })
    .catch((e: any) => { errMsg.value = e?.message || '看板数据拉取失败' }) // 失败提示但保留旧数据
    .finally(() => { loading.value = false })
}

// 预设档 / 自定义段切换：互斥，改完即拉
function pickRange(mode: '1' | '7' | '30') {
  rangeMode.value = mode
  customRange.value = null
  load()
}
function pickCustom(v: [string, string] | null) {
  customRange.value = v || null
  load()
}

// 排行行点击 = 下钻：再点一次可回到排行
function pickLesson(id: string) {
  lessonId.value = lessonId.value === id ? '' : id
  load()
}

// 下钻主题：by_lesson 里找当前选中项（范围内无数据时为空）
const selectedTopic = computed(() => (d.value?.by_lesson || []).find((t: any) => t.lesson_id === lessonId.value))

function pct(rate: number) {
  return `${Math.round(rate * 100)}%`
}

const duration = (ms: number) => {
  if (!ms) return '-'
  if (ms >= 60000) return `${Math.floor(ms / 60000)}分${Math.round((ms % 60000) / 1000)}秒`
  return `${Math.round(ms / 1000)}秒`
}

// 趋势柱：高度按开局数归一，实心段 = 完局数
const trendMax = computed(() => Math.max(1, ...(d.value?.daily || []).map((b: any) => b.opening)))
const dayLabel = (iso: string) => `${+iso.slice(5, 7)}/${+iso.slice(8, 10)}`

onMounted(load)
</script>

<template>
  <section class="step wide">
    <h2 class="step-title">数据看板 <small style="font-size:12px;opacity:.6">主题热度排行</small></h2>

    <el-alert v-if="errMsg" type="error" :closable="false" show-icon :title="errMsg" style="width: min(880px, 94%); margin-bottom: 12px" />
    <el-alert v-if="d && d.opening < 30" type="warning" :closable="false" show-icon
      title="样本不足，仅验证链路，不做内容判断" style="width: min(880px, 94%); margin-bottom: 12px" />

    <!-- 第一层：主题热度排行（四折访问合计，按热度降序），点行下钻 -->
    <div class="panel" v-if="d" v-loading="loading">
      <div class="panel-head">
        <div class="panel-cap">主题热度排行</div>
        <div class="range-ctl">
          <el-radio-group :model-value="customRange ? '' : rangeMode" size="small" @change="(v: any) => pickRange(v)">
            <el-radio-button label="1">当天</el-radio-button>
            <el-radio-button label="7">近7天</el-radio-button>
            <el-radio-button label="30">近30天</el-radio-button>
          </el-radio-group>
          <el-date-picker v-model="customRange" type="daterange" size="small" value-format="YYYY-MM-DD"
            start-placeholder="开始" end-placeholder="结束" style="width: 230px" :clearable="true" @change="pickCustom" />
        </div>
      </div>
      <p v-if="!d.by_lesson.length" class="empty">暂无数据</p>
      <table class="lib-table topic-table" v-else>
        <thead>
          <tr><th style="width:50px">排名</th><th>主题</th><th style="width:110px">总访问</th></tr>
        </thead>
        <tbody>
          <tr v-for="(t, i) in d.by_lesson" :key="t.lesson_id" class="topic-row" :data-on="lessonId === t.lesson_id ? '' : undefined" @click="pickLesson(t.lesson_id)">
            <td class="t-rank">{{ Number(i) + 1 }}</td>
            <td class="t-topic">{{ t.topic }}</td>
            <td class="t-num t-total">{{ t.opening }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 第二层：单主题四折访问拆分 -->
    <div class="panel" v-if="lessonId && d && selectedTopic">
      <div class="panel-head">
        <div class="panel-cap">「{{ selectedTopic.topic }}」四折访问</div>
        <el-button size="small" @click="pickLesson(lessonId)">← 返回排行</el-button>
      </div>
      <div class="folds4">
        <div class="fold"><div class="fold-num">{{ selectedTopic.script_opening }}</div><div class="fold-label">剧本杀</div></div>
        <div class="fold"><div class="fold-num">{{ selectedTopic.guide_opening }}</div><div class="fold-label">案卷导读</div></div>
        <div class="fold"><div class="fold-num">{{ selectedTopic.sandbox_opening }}</div><div class="fold-label">沙盘演练</div></div>
        <div class="fold"><div class="fold-num">{{ selectedTopic.inquiry_opening }}</div><div class="fold-label">深度探究</div></div>
      </div>
    </div>
    <p v-if="lessonId && d && !selectedTopic" class="empty" style="width: min(880px, 94%)">所选主题在该范围内暂无访问</p>

    <!-- 第二层延伸：率值指标（口径不含导读/探究） -->
    <div class="cards4" v-if="lessonId && d" v-loading="loading">
      <div class="stat">
        <div class="stat-label">完局率</div>
        <div class="stat-num">{{ pct(d.completion_rate) }}</div>
        <div class="stat-sub">{{ d.finished }}/{{ d.opening }}</div>
      </div>
      <div class="stat">
        <div class="stat-label">分享率</div>
        <div class="stat-num">{{ pct(d.share_rate) }}</div>
        <div class="stat-sub">{{ d.shared_count }}/{{ d.finished }}</div>
      </div>
      <div class="stat">
        <div class="stat-label">平均时长</div>
        <div class="stat-num">{{ duration(d.avg_dwell_ms) }}</div>
        <div class="stat-sub">全部开局</div>
      </div>
      <div class="stat">
        <div class="stat-label">开局数</div>
        <div class="stat-num">{{ d.opening }}</div>
        <div class="stat-sub">sessions</div>
      </div>
    </div>

    <!-- 近 14 天趋势：纯 CSS 柱状（实心=完局，浅色=开局） -->
    <div class="panel" v-if="lessonId && d">
      <div class="panel-cap">访问趋势 <span style="opacity:.6">（按日 · 实心 = 完局，浅色 = 弃坑）</span></div>
      <div class="trend">
        <div v-for="b in d.daily" :key="b.date" class="trend-col">
          <div class="trend-bars">
            <div class="trend-finish" :style="{ height: (b.finished / trendMax) * 100 + '%' }"></div>
            <div class="trend-rest" :style="{ height: ((b.opening - b.finished) / trendMax) * 100 + '%' }"></div>
          </div>
          <span class="trend-day">{{ dayLabel(b.date) }}</span>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.panel { width: min(880px, 94%); margin-bottom: 22px; }
.panel-cap { font-size: 13px; font-weight: 600; margin-bottom: 10px; }
.panel-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.range-ctl { display: flex; align-items: center; gap: 8px; }
.empty { font-size: 13px; opacity: .6; }
.cards4 { display: flex; gap: 14px; width: min(880px, 94%); margin-bottom: 18px; }
.stat { flex: 1; border: 1px solid color-mix(in srgb, var(--ink) 18%, transparent); padding: 16px 18px; text-align: center; }
.stat-label { font-size: 12px; letter-spacing: .2em; opacity: .6; }
.stat-num { font-size: 30px; font-weight: 700; color: var(--primary); margin: 4px 0; }
.stat-sub { font-size: 12px; opacity: .6; }

/* 主题热度表（复用 App.vue 全局 lib-table） */
.topic-table { max-width: 100%; }
.topic-row { cursor: pointer; transition: background var(--transition-fast); }
.topic-row:hover { background: color-mix(in srgb, var(--primary) 6%, transparent); }
.topic-row[data-on] .t-topic, .topic-row[data-on] .t-total, .topic-row[data-on] .t-rank { color: var(--primary); font-weight: 700; }
.t-rank { text-align: center; opacity: .5; }
.t-topic { font-family: var(--font-content); font-size: 14px; }
.t-num { text-align: center; opacity: .75; }
.t-total { text-align: center; font-weight: 600; }

/* 四折拆分卡 */
.folds4 { display: flex; gap: 14px; }
.fold { flex: 1; text-align: center; padding: 14px 10px; border: 1px solid color-mix(in srgb, var(--ink) 18%, transparent); }
.fold-num { font-size: 26px; font-weight: 700; color: var(--primary); }
.fold-label { font-size: 12px; opacity: .6; margin-top: 4px; letter-spacing: .1em; }

/* 趋势柱状 */
.trend { display: flex; gap: 6px; align-items: flex-end; height: 110px; padding-top: 6px; }
.trend-col { flex: 1; display: flex; flex-direction: column; align-items: center; height: 100%; justify-content: flex-end; }
.trend-bars { flex: 1; width: 100%; max-width: 34px; display: flex; flex-direction: column; justify-content: flex-end; }
.trend-finish { width: 100%; background: var(--primary); }
.trend-rest { width: 100%; background: color-mix(in srgb, var(--ink) 12%, transparent); }
.trend-day { font-size: 10px; opacity: .55; margin-top: 4px; white-space: nowrap; }
</style>
