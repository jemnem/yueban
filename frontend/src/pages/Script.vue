<script setup lang="ts">
// 剧本杀演练页：/script?lesson=<id>（spec: script-ui）
// 状态机（D3）：draft/generating/pending_review/ready/failed。
// pending_review：默认只显示审核提示（学生不可见）；?review=1 为老师审核界面（逐幕只读预览 + 对照区 + 放行/打回）。
// ready：学生演练（选角色 → 逐幕选择 → 分支演变 → 终局对照）。「推演 · 非史实」水印常驻。
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter, onBeforeRouteLeave } from 'vue-router'
import { ElMessage } from 'element-plus'
import { getLesson, getScript, listLessonSources, startScript } from '../api'
import ProductReviewActions from '../components/ProductReviewActions.vue'
import ProgressOverlay from '../renderer/ProgressOverlay.vue'
import { actId, advance, branchText, settleEnding, type ScriptAct } from '../shared/engine'
import { resolveTheme } from '../shared/theme-resolver.mjs'
import themeDefault from '../shared/themes/default.json'
import themeLateQing from '../shared/themes/late-qing.json'
import themeTang from '../shared/themes/tang.json'
import themeSong from '../shared/themes/song.json'
import themeRepublic from '../shared/themes/republic.json'
import { scriptReady } from '../pageState'
import { abandonSession, endSession, reportShare, startSession, trackDecision } from '../shared/beacon'

const route = useRoute()
const router = useRouter()

const lessonId = ref('')
const status = ref('draft')
const script = ref<any>(null)
const stages = ref<{ stage: number; status: string; error: string }[]>([])
const error = ref('')
const sources = ref<any[]>([])
let timer = 0
const STAGE_NAMES = ['角色挖掘', '角色卡与幕次', '分支与结局', '适宜性审核', '落库']
const steps = computed(() => STAGE_NAMES.map((label, i) => ({
  label,
  status: stages.value.find((s) => s.stage === i + 400)?.status || 'pending',
})))


const THEMES: Record<string, any> = { default: themeDefault, 'late-qing': themeLateQing, tang: themeTang, song: themeSong, republic: themeRepublic }
const themeId = ref('default')
const tokens = computed(() => resolveTheme({ theme: { id: themeId.value } }, THEMES))
const rootStyle = computed(() => {
  const t = tokens.value
  const style: Record<string, string> = { '--bg': t.bg, '--primary': t.primary, '--secondary': t.secondary, '--ink': t.ink }
  for (const [k, v] of Object.entries({ gold: '--gold', line: '--line', line2: '--line2', paper2: '--paper2', ink2: '--ink2', ink3: '--ink3', fontContent: '--font-content', fontUi: '--font-ui' }))
    if (t[k]) style[v] = t[k]
  return style
})

// ---------- 加载与轮询（模式照抄 Sandbox.vue） ----------
const reload = () => openScript(lessonId.value)
async function openScript(id: string) {
  lessonId.value = id
  error.value = ''
  const r = await getScript(id)
  status.value = r.status
  stages.value = r.stages || []
  script.value = r.script
  if (r.status === 'ready' && r.script) {
    try { sources.value = (await listLessonSources(id)).candidates } catch { /* 溯源信息缺失不阻塞 */ }
    try { themeId.value = (await getLesson(id)).content?.theme || 'default' } catch { /* 主题缺省 */ }
    return
  }
  pollScript(id)
}

function pollScript(id: string) {
  window.clearInterval(timer)
  timer = window.setInterval(async () => {
    try {
      const r = await getScript(id)
      status.value = r.status
      stages.value = r.stages || []
      script.value = r.script
      if (['ready', 'approved', 'pending_review'].includes(r.status) && r.script) {
        window.clearInterval(timer)
        try { sources.value = (await listLessonSources(id)).candidates } catch { /* 溯源信息缺失不阻塞 */ }
        try { themeId.value = (await getLesson(id)).content?.theme || 'default' } catch { /* 主题缺省 */ }
      }
      if (r.status === 'failed') {
        window.clearInterval(timer)
        error.value = (r.stages || []).find((s: any) => s.status === 'failed')?.error || '生成失败'
      }
    } catch { /* 轮询容错，下次再取 */ }
  }, 2000)
}

async function startGenerate() {
  error.value = ''
  await startScript(lessonId.value)
  status.value = 'generating'
  pollScript(lessonId.value)
}

// ---------- 溯源徽标：复制素材链接（浏览器自行核验，参考 Create.vue copyLink） ----------
async function copyLink(url: string) {
  try { await navigator.clipboard.writeText(url) } catch {
    const ta = document.createElement('textarea') // fallback: execCommand 需要一个选中态的输入元素
    ta.value = url; document.body.appendChild(ta); ta.select()
    document.execCommand('copy'); ta.remove()
  }
  ElMessage.success('链接已复制，可在浏览器打开')
}
const srcOf = (si: number) => (sources.value || [])[si]
const idxs = (v: any): number[] => v || []
const authLabel = (n: number) => ['', '低', '中', '高', '超'][n] ?? '低'

// ---------- 演练状态 ----------
const play = reactive({
  charId: '',
  phase: 'select' as 'select' | 'act' | 'branch' | 'end',
  actIdx: 0,   // 展示用兜底序号；推进/回溯以 curAct/path 的幕 id 为准（goto 分支语义）
  path: [] as { actId: string; optIdx: number }[],
  pending: null as null | ReturnType<typeof advance>,  // 选定后待应用的推进结果（goto 分支）
  branchText: '',
  fate: 50,
  endingId: '',
})
const char = computed(() => (script.value?.characters || []).find((c: any) => c.id === play.charId))
// 新契约：acts[].character_id —— 选角后只走该角色专属剧情线（每角色 ≥3 幕）；推进走 shared/engine（goto 分支）
const myActs = computed(() => (script.value?.acts || []).filter((a: any) => a.character_id === play.charId))
const curActRef = ref<ScriptAct | null>(null)
const curAct = computed(() => curActRef.value as ScriptAct)  // phase 门控保证非空；模板直用
// 埋点：进入当前幕的时间戳（算 dwell）；完局分享标记
let actEnterAt = 0
const shared = ref(false)
const realEnding = computed(() => (script.value?.endings || []).find((e: any) => e.character_id === play.charId && e.real))
const actOfPath = (p: { actId: string; optIdx: number }) =>
  (script.value?.acts || []).find((a: any) => actId(a) === p.actId)
const chosenOf = (act: ScriptAct) => play.path.find((p) => p.actId === actId(act))

function pickChar(c: any) {
  play.charId = c.id
  play.phase = 'act'
  play.actIdx = 0
  play.path = []
  play.branchText = ''
  play.fate = 50
  play.endingId = ''
  curActRef.value = myActs.value[0] || null
  // 埋点：开局（选角进入第一幕）
  startSession('script', lessonId.value)
  actEnterAt = Date.now()
}

function choose(optIdx: number) {
  if (play.phase !== 'act' || !curActRef.value) return
  const opt = curActRef.value.choices[optIdx]
  if (!opt) return
  // 埋点：本幕选择（dwell = 进入该幕到点击）
  trackDecision(curActRef.value.no, optIdx, Date.now() - actEnterAt)
  play.path.push({ actId: actId(curActRef.value), optIdx })
  play.fate += (opt.deltas?.fate as number) || 0
  // 分支演变：角色×幕×选项 → 后果文本浮现（引擎取键，单一来源）
  play.branchText = branchText(script.value, curActRef.value, optIdx)
  play.pending = advance(script.value, play.charId, curActRef.value, optIdx)
  play.phase = 'branch'
}

function nextAct() {
  const p = play.pending
  if (!p) { finish(); return }
  play.pending = null
  if (p.kind === 'ending') { play.endingId = p.ending.id; play.phase = 'end'; shared.value = false; endSession(p.ending.id); return }
  if (p.kind === 'settle') { finish(); return }
  curActRef.value = p.act
  if (p.index > 0) play.actIdx = p.index - 1
  play.phase = 'act'
  actEnterAt = Date.now() // 埋点：重置本幕 dwell 起点
}

function finish() {
  // fate 结算（引擎同语义：该角色结局池按序首条命中，goto 指定结局已在 nextAct 直接采用）
  play.endingId = settleEnding(script.value, play.charId, play.fate)?.id || ''
  play.phase = 'end'
  shared.value = false
  endSession(play.endingId) // 埋点：完局
}

const ending = computed(() => (script.value?.endings || []).find((e: any) => e.id === play.endingId))

function rewind(pathIdx: number) {
  const step = play.path[pathIdx]
  if (!step) return
  const act = actOfPath(step)
  const opt = act?.choices[step.optIdx]
  play.fate -= (opt?.deltas?.fate as number) || 0
  play.path = play.path.slice(0, pathIdx)
  curActRef.value = act || myActs.value[0] || null
  const idx = myActs.value.findIndex((a: any) => actId(a) === actId(curActRef.value!))
  play.actIdx = idx >= 0 ? idx : 0
  play.branchText = ''
  play.phase = 'act'
  play.endingId = ''
  // 埋点：回溯不触发任何上报，只重置 dwell 起点（避免后续 dwell 巨大）
  actEnterAt = Date.now()
}

function restart() {
  play.charId = ''
  play.phase = 'select'
  play.path = []
  play.pending = null
  play.branchText = ''
  play.fate = 50
  play.endingId = ''
}

// 复盘三问（后端未提供 review 字段：按 D4 复用沙盘 review 模式，meta.intro + 对照文本兜底）
const reviewQ = computed(() => {
  const c = char.value
  const re = realEnding.value
  const infer = play.path.filter((p) => actOfPath(p)?.choices[p.optIdx]?.plausible).length
  const base = script.value?.meta?.intro ? `回到开场：「${String(script.value.meta.intro).slice(0, 60)}…」——现在再看这句话，你的理解变了吗？` : '这段历史里，哪些是时代注定的必然，哪些是个人选择的偶然？'
  return [
    base,
    `史实中${c?.name || '他'}的选择：${c?.real_choice || '（见对照）'}。你认为这一选择是必然还是偶然？`,
    infer ? `你改写了 ${infer} 处选择。这些「更诱人」的选项，为什么当时的当事人没有选？` : '你全程走了史料记载之路。若你是他，哪一步最让你犹豫？',
    `对照真实结局「${re?.title || ''}」：如果能替${c?.name || '他'}改写一个瞬间，你想改哪一步？改了之后会更好吗？`,
  ]
})
// 终局小结：走了几幕、几步推演
const inferCount = computed(() => play.path.filter((p) => actOfPath(p)?.choices[p.optIdx]?.plausible).length)

// 分享顶位（V0.2 结局卡出来前）：复制当前页链接，置 share_clicked 重新上报
async function shareEnding() {
  shared.value = true
  reportShare(play.endingId)
  try { await navigator.clipboard.writeText(location.href) } catch {
    const ta = document.createElement('textarea') // fallback: execCommand 需要一个选中态的输入元素
    ta.value = location.href; document.body.appendChild(ta); ta.select()
    document.execCommand('copy'); ta.remove()
  }
  ElMessage.success('链接已复制，快分享给同事体验吧')
}


// ---------- 键盘：选项 1/2/3 + Backspace 回溯（与沙盘一致） ----------
function onKey(e: KeyboardEvent) {
  if (status.value !== 'ready') return
  if (play.phase === 'act' && ['1', '2', '3'].includes(e.key)) choose(Number(e.key) - 1)
  if (play.phase === 'branch' && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); nextAct() }
  if ((play.phase === 'act' || play.phase === 'branch') && e.key === 'Backspace' && play.path.length) {
    e.preventDefault(); rewind(play.path.length - 1)
  }
}
onMounted(() => window.addEventListener('keydown', onKey))
// 弃坑埋点：关页/路由离开且未完局（完局/重开后 beacon 内部 ended 守卫会忽略误报）
function guardAbandon() {
  if (play.charId && play.phase !== 'end') abandonSession(curActRef.value?.no ?? play.actIdx + 1)
}
const onUnload = () => guardAbandon()
onBeforeRouteLeave(() => { guardAbandon(); return true })
onMounted(() => window.addEventListener('beforeunload', onUnload))
onBeforeUnmount(() => { window.removeEventListener('keydown', onKey); window.removeEventListener('beforeunload', onUnload); window.clearInterval(timer); scriptReady.value = false })

function backToLesson() { router.push({ path: '/', query: { lesson: lessonId.value } }) }
function openEditor() { router.push({ path: '/script-editor', query: { lesson: lessonId.value } }) }

onMounted(async () => {
  const id = (route.query.lesson as string) || ''
  if (!id) return
  await openScript(id)
  // 预览页 CTA 触发的自动生成：sessionStorage 标记避免污染 URL（刷新后不重复触发）
  const go = sessionStorage.getItem('xueban_script_go')
  if (go === id) {
    sessionStorage.removeItem('xueban_script_go')
    if (status.value === 'draft' || status.value === 'failed') await startGenerate()
  }
})

watch(script, (v) => { scriptReady.value = status.value === 'ready' && !!v }, { immediate: true })
</script>

<template>
  <div class="sk" :style="rootStyle">
    <header class="sk-head">
      <div class="sk-title">{{ script?.meta?.title || '剧本杀' }}<small>{{ script?.meta?.era_note }}</small></div>
      <span class="sk-tag">推 演 · 非 史 实</span>
      <div class="sk-spacer"></div>
      <button v-if="status === 'ready'" class="sk-btn" @click="restart">重开推演</button>
      <button v-if="script && (status === 'ready' || status === 'pending_review')" class="sk-btn" @click="openEditor">剧本编辑</button>
      <button class="sk-btn" @click="backToLesson">返回课件</button>
    </header>

    <main class="sk-main">
      <!-- 未生成/失败：开始推演（模式照抄沙盘等待页） -->
      <section v-if="status === 'draft' || status === 'failed' || (!script && status === 'ready')" class="sk-step">
        <h2 class="sk-h">剧本杀推演 <small>（关键历史人物的选择推演）</small></h2>
        <p class="sk-note">{{ script?.meta?.intro || '走进历史，扮演一位历史人物，亲手做出你的选择。' }}</p>
        <p class="sk-err" v-if="error">{{ error }}</p>
        <div class="sk-actions">
          <el-button type="primary" size="large" @click="startGenerate">
            {{ status === 'failed' ? '重试推演' : '开始推演' }}
          </el-button>
        </div>
      </section>

      <!-- pending_review：审核条叠加在原演练视图上（草稿数据走原有预览方式） -->
      <ProductReviewActions v-if="status === 'pending_review' && lessonId"
        :lesson-id="lessonId" product="script" :status="status" @changed="reload" />

      <!-- 演练（ready / pending_review 草稿预览） -->
      <template v-else-if="(status === 'ready' || status === 'pending_review') && script">
        <!-- 选角色：卡墙（身份/处境/信息差/史料徽标） -->
        <section v-if="play.phase === 'select'" class="sk-step">
          <h2 class="sk-h">选择你的角色 <small>（每个人物都真实存在）</small></h2>
          <p class="sk-note">{{ script.meta?.intro }}</p>
          <div class="sk-cards">
            <div v-for="c in (script.characters || []) as any[]" :key="c.id" class="sk-card" @click="pickChar(c)">
              <div class="sk-card-name">{{ c.name }}<span class="sk-card-tag">{{ c.status || '历史人物' }}</span></div>
              <div class="sk-card-id">{{ c.identity }}</div>
              <p class="sk-card-sit"><b>处境</b>{{ c.situation }}</p>
              <p class="sk-card-sit"><b>你只知道</b>{{ c.knows }}</p>
              <div class="sk-src">
                <button v-for="si in idxs(c.source_idx)" :key="si" class="sk-src-btn" @click.stop="copyLink(srcOf(si)?.url || '')">
                  史料 · {{ srcOf(si)?.title || `素材${si + 1}` }} · 权威{{ authLabel(srcOf(si)?.authority_level ?? 0) }}
                </button>
              </div>
            </div>
          </div>
        </section>

        <!-- 幕次推进 -->
        <template v-else>
          <!-- 时间线锚点（共享时间线投影，与沙盘/导读零矛盾） -->
          <div class="sk-timeline">
            <div v-for="t in (script.timeline || []) as any[]" :key="t.no" class="sk-tl" :data-on="curAct?.anchor_year === t.year ? '' : undefined">
              <span class="sk-tl-year">{{ t.year }}</span>
              <span class="sk-tl-event">{{ t.event }}</span>
            </div>
          </div>

          <!-- 当前幕 -->
          <section v-if="play.phase === 'act'" class="sk-act">
            <div class="sk-act-head">第{{ curAct.no }}幕 · {{ curAct.title }} <small>（{{ curAct.anchor_year }} 年 · 本线 {{ myActs.length }} 幕）</small></div>
            <p class="sk-scene">{{ curAct.scene }}</p>
            <div class="sk-opts">
              <div v-for="(o, i) in (curAct.choices || []) as any[]" :key="i" class="sk-opt" tabindex="0" role="button"
                :data-plausible="o.plausible ? '' : undefined"
                @click="choose(i)" @keydown.enter.prevent="choose(i)" @keydown.space.prevent="choose(i)">
                <span class="sk-hist" :class="{ alt: o.plausible }">{{ o.plausible ? '推演 · 非史实' : '史料记载' }}</span>
                <div class="sk-opt-top"><span class="sk-key">{{ i + 1 }}</span><span class="sk-seal sm">{{ o.seal }}</span></div>
                <h4>{{ o.label }}</h4>
                <div class="sk-basis" v-if="o.outcome_hint">{{ o.outcome_hint }}</div>
                <div class="sk-chips">
                  <span v-if="o.deltas?.fate" class="sk-chip">{{ (o.deltas.fate as number) > 0 ? '命运▲' + o.deltas.fate : '命运▼' + -(o.deltas.fate as number) }}</span>
                </div>
                <div class="sk-src">
                  <button v-for="si in idxs(o.source_idx)" :key="si" class="sk-src-btn" @click.stop="copyLink(srcOf(si)?.url || '')">
                    来源{{ si + 1 }} · {{ srcOf(si)?.title || '?' }} · 权威{{ authLabel(srcOf(si)?.authority_level ?? 0) }}
                  </button>
                </div>
              </div>
            </div>
            <p class="sk-hint">键盘 1 / 2 / 3 选择 · Backspace 回溯上一幕</p>
          </section>

          <!-- 分支演变：后果文本浮现 -->
          <section v-else-if="play.phase === 'branch'" class="sk-act">
            <div class="sk-act-head">第{{ curAct.no }}幕 · 你的选择</div>
            <div class="sk-branch">
              <div class="sk-branch-cap">后 来</div>
              <p>{{ play.branchText }}</p>
            </div>
            <div class="sk-actions">
              <button class="sk-btn" @click="rewind(play.path.length - 1)">← 换个选择</button>
              <el-button type="primary" size="large" @click="nextAct">
                {{ !play.pending || play.pending.kind !== 'act' ? '走向结局' : '下一幕' }}
              </el-button>
            </div>
          </section>

          <!-- 终局：个人结局 + 真实历史对照 + 复盘 -->
          <section v-else-if="play.phase === 'end' && ending" class="sk-act sk-end">
            <div class="sk-endtag">剧 终 · 推 演 非 史 实</div>
            <h2 class="sk-end-title">{{ ending.title }}<small>{{ ending.sub }}</small></h2>
            <div class="sk-end-tone" :data-real="ending.real ? '' : undefined">
              {{ ending.real ? '—— 这正是史实中的结局' : '—— 这是你推演出的命运，历史上并未发生' }}
            </div>
            <p class="sk-end-body">{{ ending.tone }}</p>

            <div class="sk-cmp-block">
              <div class="sk-cap">真实历史结局对照</div>
              <div class="sk-cmp-row"><span class="sk-cmp-k">推演结局</span><span class="sk-cmp-v"><b>{{ ending.title }}</b> — {{ ending.sub }}</span></div>
              <div class="sk-cmp-row"><span class="sk-cmp-k">真实结局</span><span class="sk-cmp-v real"><b>{{ realEnding?.title }}</b> — {{ realEnding?.sub }}</span></div>
              <div class="sk-cmp-row"><span class="sk-cmp-k">史实选择</span><span class="sk-cmp-v real">{{ char?.real_choice }}</span></div>
              <div class="sk-cmp-row" v-if="script.meta?.era_note"><span class="sk-cmp-k">时代注脚</span><span class="sk-cmp-v">{{ script.meta.era_note }}</span></div>
            </div>

            <div class="sk-cmp-block">
              <div class="sk-cap">复盘</div>
              <ol class="sk-review-q"><li v-for="(q, i) in reviewQ" :key="i">{{ q }}</li></ol>
            </div>

            <p class="sk-note">本局 {{ play.path.length }} 幕，其中 {{ inferCount }} 步为推演改写。</p>
            <div class="sk-actions">
              <button v-for="(p, i) in play.path as any[]" :key="i" class="sk-btn" @click="rewind(i)">回到第{{ actOfPath(p)?.no }}幕重选</button>
              <button class="sk-btn" @click="shareEnding">{{ shared ? '再次复制链接' : '复制链接 · 分享' }}</button>
              <button class="sk-btn" @click="restart">换个角色重开</button>
            </div>
          </section>
        </template>
      </template>
    </main>

    <span class="sk-watermark">推 演 · 非 史 实</span>

    <!-- 生成进度浮层：stage 400-404 横向步进器 -->
    <ProgressOverlay v-if="status === 'generating'" :steps="steps"
      :note="`剧本推演中，约 3-5 分钟 · ${steps.filter((s) => s.status === 'done').length} / ${STAGE_NAMES.length} 阶段完成`" />
  </div>
</template>
<style scoped>
.sk { min-height: 100vh; display: flex; flex-direction: column; background: var(--bg); color: var(--ink); font-family: var(--font-ui, var(--font-content)); position: relative; }
.sk-head { display: flex; align-items: center; gap: 14px; padding: 14px 22px; border-bottom: 1px solid var(--line, #dcd3c1); flex-wrap: wrap; }
.sk-title { font-family: var(--font-content); font-size: 21px; font-weight: 700; letter-spacing: .14em; }
.sk-title small { font-size: 12px; color: var(--ink3, #8c8278); letter-spacing: .2em; margin-left: 10px; }
.sk-tag { border: 1px solid var(--primary); color: var(--primary); font-size: 11px; letter-spacing: .18em; padding: 3px 12px; border-radius: 999px; }
.sk-spacer { flex: 1; }
.sk-btn { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); color: var(--ink2, #463e37); font-size: 12px; padding: 6px 14px; cursor: pointer; letter-spacing: .12em; }
.sk-btn:hover { border-color: var(--gold, #a86b1d); color: var(--gold, #a86b1d); }
.sk-main { flex: 1; width: 100%; }
.sk-step { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 82vh; gap: 14px; padding: 24px; text-align: center; }
.sk-h { font-family: var(--font-content); font-size: 26px; letter-spacing: .1em; margin: 0; }
.sk-h small { font-size: 12px; color: var(--ink3, #8c8278); letter-spacing: .2em; margin-left: 10px; }
.sk-note { font-size: 14px; color: var(--ink2, #463e37); line-height: 2; max-width: 640px; }
.sk-err { color: var(--primary); font-size: var(--text-sm, 13px); }
.sk-actions { display: flex; gap: 12px; margin-top: 12px; flex-wrap: wrap; }
.sk-cap { font-size: 11px; letter-spacing: .32em; color: var(--ink3, #8c8278); }
.sk-watermark { position: fixed; right: 26px; top: 68px; font-size: 12px; letter-spacing: .4em; color: var(--ink3, #8c8278); opacity: .55; pointer-events: none; transform: rotate(-8deg); z-index: 10; }

/* 角色卡墙 */
.sk-cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; width: min(1040px, 94vw); text-align: left; }
.sk-card { background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); padding: 16px 18px; cursor: pointer; transition: transform .15s, border-color .15s; position: relative; }
.sk-card:hover { transform: translateY(-4px); border-color: var(--gold, #a86b1d); }
.sk-card-name { font-family: var(--font-content); font-size: 19px; font-weight: 700; letter-spacing: .1em; display: flex; align-items: center; gap: 10px; }
.sk-card-tag { font-size: 10px; letter-spacing: .15em; padding: 2px 8px; border-radius: 999px; color: #fff; background: var(--secondary); font-weight: 400; }
.sk-card-id { font-size: 12px; color: var(--primary); letter-spacing: .12em; margin: 4px 0 8px; }
.sk-card-sit { font-size: 12.5px; color: var(--ink2, #463e37); line-height: 1.8; margin: 4px 0; }
.sk-card-sit b { color: var(--ink3, #8c8278); font-weight: 600; margin-right: 8px; font-size: 11px; letter-spacing: .2em; }

/* 时间线锚点 */
.sk-timeline { display: flex; gap: 8px; overflow-x: auto; padding: 14px 22px 6px; border-bottom: 1px dashed var(--line, #dcd3c1); }
.sk-tl { flex: 0 0 auto; max-width: 220px; font-size: 11px; color: var(--ink3, #8c8278); padding: 4px 10px; border: 1px solid transparent; border-radius: 3px; }
.sk-tl-year { font-family: var(--font-content); font-weight: 700; color: var(--ink2, #463e37); margin-right: 6px; }
.sk-tl[data-on] { border-color: var(--gold, #a86b1d); color: var(--gold, #a86b1d); }
.sk-tl[data-on] .sk-tl-year { color: var(--gold, #a86b1d); }

/* 幕 */
.sk-act { width: min(880px, 94vw); margin: 0 auto; padding: 30px 0 60px; }
.sk-act-head { font-family: var(--font-content); font-size: 20px; font-weight: 700; letter-spacing: .1em; margin-bottom: 14px; }
.sk-act-head small { font-size: 12px; color: var(--ink3, #8c8278); font-weight: 400; }
.sk-scene { font-family: var(--font-content); font-size: 15.5px; letter-spacing: .04em; border-left: 3px solid var(--primary); padding: 8px 14px; background: color-mix(in srgb, var(--primary) 5%, transparent); line-height: 2; }
.sk-opts { display: flex; flex-direction: column; gap: 14px; margin-top: 22px; }
.sk-opt { position: relative; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); padding: 14px 18px; cursor: pointer; display: flex; gap: 14px; transition: transform .15s, border-color .15s; }
.sk-opt:not(.read):hover, .sk-opt:not(.read):focus-visible { transform: translateY(-3px); border-color: var(--gold, #a86b1d); outline: none; }
.sk-opt[data-plausible] { border-style: dashed; }
.sk-opt.read { cursor: default; }
.sk-hist { position: absolute; top: -9px; right: 12px; font-size: 10px; letter-spacing: .15em; padding: 2px 8px; border-radius: 999px; color: #fff; background: var(--secondary); }
.sk-hist.alt { background: var(--gold, #a86b1d); }
.sk-opt-top { display: flex; align-items: center; gap: 8px; }
.sk-key { width: 22px; height: 22px; border: 1px solid var(--line2, #c9bfa9); border-radius: 50%; display: flex; align-items: center; justify-content: center; font-size: 12px; color: var(--ink2, #463e37); flex: 0 0 auto; }
.sk-seal { width: 34px; height: 34px; display: flex; align-items: center; justify-content: center; color: #fff; font-family: var(--font-content); font-size: 19px; font-weight: 700; border-radius: 3px; background: var(--secondary); flex: 0 0 auto; }
.sk-seal.sm { width: 28px; height: 28px; font-size: 15px; }
.sk-opt[data-plausible] .sk-seal { background: var(--gold, #a86b1d); }
.sk-opt h4 { font-family: var(--font-content); font-size: 15px; letter-spacing: .06em; margin: 2px 0 6px; }
.sk-basis { font-size: 11px; color: var(--ink3, #8c8278); line-height: 1.6; }
.sk-chips { display: flex; gap: 6px; margin-top: 6px; }
.sk-chip { font-size: 10.5px; padding: 2px 6px; border: 1px solid var(--gold, #a86b1d); color: var(--gold, #a86b1d); border-radius: 999px; font-weight: 600; }
.sk-src { display: flex; gap: 8px; margin-top: 8px; flex-wrap: wrap; }
.sk-src-btn { border: none; background: transparent; color: var(--secondary); font-size: 11px; cursor: pointer; padding: 0; text-decoration: underline dotted; }
.sk-hint { font-size: 11px; color: var(--ink3, #8c8278); letter-spacing: .2em; margin-top: 16px; }

/* 分支演变浮现 */
.sk-branch { animation: sk-float .7s ease-out both; border-left: 3px solid var(--gold, #a86b1d); background: color-mix(in srgb, var(--gold, #a86b1d) 6%, transparent); padding: 18px 22px; }
.sk-branch-cap { font-size: 11px; letter-spacing: .4em; color: var(--gold, #a86b1d); margin-bottom: 10px; }
.sk-branch p { font-family: var(--font-content); font-size: 15.5px; line-height: 2.1; margin: 0; }
@keyframes sk-float { from { opacity: 0; transform: translateY(14px); } to { opacity: 1; transform: none; } }

/* 终局对照 */
.sk-endtag { font-size: 11px; letter-spacing: .3em; color: var(--ink3, #8c8278); margin-bottom: 10px; }
.sk-end-title { font-family: var(--font-content); font-size: 32px; letter-spacing: .1em; margin: 0 0 6px; }
.sk-end-title small { font-size: 13px; color: var(--ink3, #8c8278); letter-spacing: .2em; margin-left: 12px; }
.sk-end-tone { font-size: 13px; color: var(--gold, #a86b1d); margin-bottom: 18px; }
.sk-end-tone[data-real] { color: var(--primary); }
.sk-end-body { font-family: var(--font-content); font-size: 15px; color: var(--ink2, #463e37); line-height: 2; }
.sk-cmp-block { margin: 22px 0; }
.sk-cmp-block .sk-cap { margin-bottom: 12px; }
.sk-cmp-char { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); padding: 14px 16px; margin-bottom: 12px; }
.sk-cmp-name { font-family: var(--font-content); font-size: 16px; font-weight: 700; margin-bottom: 8px; }
.sk-cmp-name small { font-size: 12px; color: var(--ink3, #8c8278); font-weight: 400; margin-left: 8px; }
.sk-cmp-row { display: grid; grid-template-columns: 76px 1fr; gap: 10px; margin-bottom: 6px; font-size: 12.5px; line-height: 1.8; }
.sk-cmp-k { color: var(--ink3, #8c8278); letter-spacing: .1em; }
.sk-cmp-v { color: var(--ink2, #463e37); }
.sk-cmp-v.real { color: var(--primary); }
.sk-mini { display: inline-block; font-size: 11px; border: 1px solid var(--secondary); color: var(--secondary); border-radius: 999px; padding: 1px 8px; margin: 0 6px 4px 0; }
.sk-mini.alt { border-color: var(--gold, #a86b1d); color: var(--gold, #a86b1d); border-style: dashed; }
.sk-rule { font-size: 11px; color: var(--ink3, #8c8278); font-family: monospace; margin-left: 8px; }
.sk-review-q { padding-left: 20px; font-size: 13.5px; color: var(--ink2, #463e37); line-height: 2.1; }

/* 审核界面 */
.sk-review { width: min(880px, 94vw); margin: 0 auto; padding: 26px 0 60px; }
.sk-rev-head { margin-bottom: 18px; }
.sk-act-read { margin-bottom: 26px; }
.sk-act-read .sk-opt { margin-top: 12px; }

@media (max-width: 900px) {
  .sk-cards { grid-template-columns: 1fr; }
  .sk-cmp-row { grid-template-columns: 1fr; gap: 2px; }
  .sk-head { padding: 12px 14px; }
  .sk-watermark { top: auto; bottom: 16px; right: 14px; }
}
</style>
