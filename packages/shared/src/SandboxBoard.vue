<script setup lang="ts">
// 沙盘演练渲染器（spec: sandbox-ui）：棋盘 + 态势栏 + 选项卡 + 终局面板
// 数据契约见 sandbox/engine.ts；主题 token 复用 theme-resolver（与课前导读同族）
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'  // evictPlaces 亦随地理模式下线
import { ElMessage } from 'element-plus'
import { abandonSession, endSession, startSession, trackDecision } from './beacon'
import { authorityLabel } from './ui-helpers'
import { resolveTheme } from './theme-resolver'
import themeDefault from './themes/default.json'
import themeLateQing from './themes/late-qing.json'
import themeTang from './themes/tang.json'
import themeSong from './themes/song.json'
import themeRepublic from './themes/republic.json'
import {
  CANVAS, applyDeltas, barsOf, buildReview, deltasText, judgeEnding, layoutNodesWith,
  riverOf, timeLabel,
  type SandboxData, type SandboxStep,
} from './engine'

const props = defineProps<{ data: SandboxData; sources?: any[]; lesson?: string; keyboard?: boolean; preview?: boolean;
  /* 该课件是否有深度探究产物（spec: portal-product-flow）：不传=有（管理端预览兼容），无则复盘面板不显示「下一步：深度探究」 */ hasInquiry?: boolean }>()
const emit = defineEmits<{ (e: 'back'): void; (e: 'inquiry'): void }>()
const showInquiry = props.hasInquiry !== false

const THEMES: Record<string, any> = { default: themeDefault, 'late-qing': themeLateQing, tang: themeTang, song: themeSong, republic: themeRepublic }
const tokens = computed(() => resolveTheme({ theme: { id: props.data.theme } }, THEMES))
const rootStyle = computed(() => {
  const t = tokens.value
  const style: Record<string, string> = { '--bg': t.bg, '--primary': t.primary, '--secondary': t.secondary, '--ink': t.ink }
  for (const [k, v] of Object.entries({ gold: '--gold', line: '--line', line2: '--line2', paper2: '--paper2', ink2: '--ink2', ink3: '--ink3', fontContent: '--font-content', fontUi: '--font-ui' }))
    if (t[k]) style[v] = t[k]
  return style
})

// ---------- 状态 ----------
const state = reactive({
  bars: barsOf(props.data),
  path: [] as SandboxStep[],
  cur: props.data.nodes[0]?.id ?? '',
  scene: props.data.intro ?? '',
  ended: null as null | string,
})
const seenEndings = reactive(new Set<string>())
const view = reactive({ x: 0, y: 0, k: 1 })

// ---------- 相机（视图锁定：无拖拽/缩放交互，关口切换自动居中） ----------
const isMobile = ref(false)
function fitOf() {
  const el = boardEl.value!
  // 移动端 SVG 用 slice 铺满（CSS flex 拉高不再产生上下信箱空隙），映射系数取 max 与之同步
  if (isMobile.value) return Math.max(el.clientWidth / CANVAS.w, el.clientHeight / CANVAS.h) || 1
  return Math.min(el.clientWidth / CANVAS.w, el.clientHeight / CANVAS.h) || 1
}
const mobileK = () => Math.min(6, Math.max(2.5, 1.5 / fitOf()))
function flyToNode() {
  const n = curNode.value
  const svg = boardEl.value?.querySelector('svg')
  if (!n || !svg) return
  const rect = svg.getBoundingClientRect()
  const w = rect.width, h = rect.height
  // 映射系数与 SVG preserveAspectRatio 同源：移动端 slice 取 max，桌面 meet 取 min
  const fit = isMobile.value
    ? Math.max(w / CANVAS.w, h / CANVAS.h)
    : Math.min(w / CANVAS.w, h / CANVAS.h)
  const offX = (w - CANVAS.w * fit) / 2, offY = (h - CANVAS.h * fit) / 2
  const sx = offX + (view.x + n.x! * view.k) * fit
  const sy = offY + (view.y + n.y! * view.k) * fit
  // 桌面：节点在安全区内不打扰；移动端锁定视图：每次强制居中（视觉重心含上方卫星）
  if (!isMobile.value && sx > w * 0.18 && sx < w * 0.82 && sy > h * 0.18 && sy < h * 0.82) return
  const cyW = (n.y ?? 0) - (isMobile.value ? 20 : 0)
  // 移动端重心动态夹紧：卫星在节点上方 101px（画布坐标）× k×fit 屏幕系数，加上脉冲环余量；
  // 小屏（引言卡挤占后 svg 矮）固定 0.64 仍可能把卫星顶出上缘 → 按 cyMin 实测值放大重心，上限 0.8
  const cyMin = 101 * view.k * fit + 26
  const mRatio = Math.min(Math.max(0.64, cyMin / h), 0.8)
  let gx = (w * 0.5 - offX) / fit - (n.x ?? 0) * view.k
  let gy = (h * (isMobile.value ? mRatio : 0.5) - offY) / fit - cyW * view.k
  if (isMobile.value) {
    // slice 裁切下夹紧平移目标：画布四边始终盖住视口，不露画布外的空底（slice 时 offX/offY ≤ 0）
    gx = Math.max(Math.min(gx, -offX / fit), (w - offX) / fit - CANVAS.w * view.k)
    gy = Math.max(Math.min(gy, -offY / fit), (h - offY) / fit - CANVAS.h * view.k)
  }
  const fx0 = view.x, fy0 = view.y, t0 = performance.now()
  const step = (t: number) => {
    const p = Math.min((t - t0) / 600, 1), e = 1 - Math.pow(1 - p, 3)
    view.x = fx0 + (gx - fx0) * e; view.y = fy0 + (gy - fy0) * e
    if (p < 1) requestAnimationFrame(step)
  }
  requestAnimationFrame(step)
}
function applyMobileView() {
  // 与 CSS 媒体查询同源（按视口 768px 判定）：审核页预览容器偏窄时不应误切移动端布局
  const next = window.matchMedia('(max-width: 768px)').matches
  if (next === isMobile.value) return
  isMobile.value = next
  if (next) { view.k = mobileK(); flyToNode() }  // 一屏一关口：可读字号聚焦当前关
}
function onResize() { applyMobileView() }

// 示意图模式（用户决策 2026-11-24：撤除真实地理投影——LLM 经纬度不可保证准确性，
// 且当前使用场景无地理需求；terrain 数据契约保留在 DB，将来学生版地理沙盘
// 按"地名坐标字典校准"方案实现后再启用，参见与用户的讨论记录）
const nodes = computed(() => layoutNodesWith(props.data.nodes, riverOf(props.data)))
const stripX = (n: { x?: number }) => Math.max(130, Math.min(1110, n.x || 0))
const curNode = computed(() => nodes.value.find((n) => n.id === state.cur))
const riverY = computed(() => riverOf(props.data))

function snap() { return { ...state.bars } }
function snapshotOf(s: SandboxStep) { return s.snapshot }

const pendingNext = ref('')
const resultSheet = ref<null | { oldBars: Record<string, number>; opt: SandboxStep['opt']; nextStage: number | null }>(null)
const drawerOpen = ref(false)

function applyChoice(optIdx: number) {
  if (state.ended || !curNode.value) return
  const opt = curNode.value.opts[optIdx]
  if (!opt) return
  const fromId = state.cur
  // 埋点：本关口选择（dwell = 进入该节点到点击）
  trackDecision(fromId, optIdx, Date.now() - nodeEnterAt)
  state.path.push({ nodeId: state.cur, optIdx, opt, snapshot: { bars: snap(), scene: state.scene } })
  applyDeltas(state.bars, opt.deltas)
  state.scene = opt.scene || ''
  // 一次性特效：改写涟漪 + 态势浮动数字（从做选择的节点飘出）
  if (!opt.hist) rippleAt.value = fromId
  const dt = deltasText(props.data, opt)
  floatText.value = dt ? { nodeId: fromId, text: dt, hist: !!opt.hist } : null
  window.clearTimeout(fxTimer)
  fxTimer = window.setTimeout(() => { rippleAt.value = ''; floatText.value = null }, 1800)
  selSat.value = null
  if (opt.end) { finish(opt.end); return }
  if (!nextOf(curNode.value.id, opt)) { finish(judgeEnding(props.data, { ...state.bars })); return }
  pendingNext.value = nextOf(curNode.value.id, opt)!  // 推进动作延迟：移动端等结果浮层「继续」再切关口
}

function choose(optIdx: number) {
  if (state.ended || !curNode.value || resultSheet.value || pendingNext.value) return  // 结果浮层打开时屏蔽快捷键推进
  applyChoice(optIdx)
  advanceNext()
}

function advanceNext() {
  if (!pendingNext.value) return
  state.cur = pendingNext.value
  pendingNext.value = ''
  if (isMobile.value) view.k = mobileK()  // 移动端一屏一关口：可读字号聚焦当前关
  nodeEnterAt = Date.now() // 埋点：重置本节点 dwell 起点
  flyToNode()
}
let fxTimer = 0
let nodeEnterAt = Date.now() // 埋点：进入当前节点的时间戳
const rippleAt = ref('')
const floatText = ref<{ nodeId: string; text: string; hist: boolean } | null>(null)
const boardEl = ref<HTMLElement | null>(null)

// 下一关口：契约默认按 stage 顺序（nodes 已按 stage 排布）
function nextOf(nodeId: string, opt: { end?: string }): string | null {
  void opt
  const i = nodes.value.findIndex((n) => n.id === nodeId)
  return nodes.value[i + 1]?.id ?? null
}

function finish(endingIdOrEnding: string | { id: string }) {
  const id = typeof endingIdOrEnding === 'string' ? endingIdOrEnding : endingIdOrEnding.id
  state.ended = id
  seenEndings.add(id)
  endSession(id) // 埋点：完局
}

function rewind(stepIdx: number) {
  const step = state.path[stepIdx]
  if (!step) return
  selSat.value = null
  resultSheet.value = null
  pendingNext.value = ''
  state.bars = { ...step.snapshot.bars }
  state.scene = step.snapshot.scene || ''
  state.cur = step.nodeId
  state.path = state.path.slice(0, stepIdx)
  state.ended = null
  if (isMobile.value) view.k = mobileK()
  nodeEnterAt = Date.now() // 埋点：回溯不上报，只重置 dwell 起点
  flyToNode()
}

function restart() {
  selSat.value = null
  resultSheet.value = null
  drawerOpen.value = false
  pendingNext.value = ''
  state.bars = barsOf(props.data)
  state.path = []
  state.cur = nodes.value[0]?.id ?? ''
  state.scene = props.data.intro ?? ''
  state.ended = null
  // 视角一并归位：镜头飞回关口 1（否则停在终局前最后关口，重开后画面与初始不一致）
  if (isMobile.value) view.k = mobileK()
  flyToNode()
  // 埋点：重开视为新一轮
  if (props.lesson) startSession('sandbox', props.lesson)
  nodeEnterAt = Date.now()
}

// ---------- 派生 ----------
const takenAt = (nodeId: string) => state.path.find((p) => p.nodeId === nodeId)
const ending = computed(() => (state.ended ? props.data.endings.find((e) => e.id === state.ended) : null))
const reviewQ = computed(() => buildReview(props.data, state.path))
const histCount = computed(() => state.path.filter((p) => p.opt.hist).length)
const legend = computed(() => {
  const seen = new Set<string>()
  return nodes.value.filter((n) => !seen.has(n.owner) && seen.add(n.owner))
    .map((n) => ({ color: props.data.palette[n.owner] || '#6b6257', name: n.ownerName }))
})
const colorOf = (id: string) => props.data.palette[id] || '#6b6257'

// ---------- 地图派生 ----------
const riverD = computed(() => {
  const RY = riverY.value
  return `M0 ${RY! - 26} Q 310 ${RY! - 44} 620 ${RY} T 1240 ${RY! - 20}`
})
const pathSegs = computed(() => {
  const segs: { x1: number; y1: number; x2: number; y2: number; hist: boolean; len: number }[] = []
  for (let i = 0; i < state.path.length - 1; i++) {
    const a = nodes.value.find((n) => n.id === state.path[i].nodeId)
    const b = nodes.value.find((n) => n.id === state.path[i + 1].nodeId)
    if (!a || !b) continue
    segs.push({ x1: a.x!, y1: a.y!, x2: b.x!, y2: b.y!, hist: state.path[i].opt.hist, len: Math.round(Math.hypot(b.x! - a.x!, b.y! - a.y!)) })
  }
  return segs
})
const isSouth = (n: { y?: number } | undefined) => n && riverY.value !== null && n.y! > riverY.value
const bannerW = computed(() => (curNode.value ? curNode.value.lead.length * 18 + 48 : 0))
const nodeById = (id: string) => nodes.value.find((n) => n.id === id)
function satsOf(n: typeof nodes.value[number]) {
  return n.opts.map((_, i) => {
    const spread = (i - (n.opts.length - 1) / 2) * 56
    return { dx: spread * 0.9, dy: -(74 + Math.abs(spread) * 0.25) }
  })
}
const satChosen = (n: { id: string }, oi: number) => takenAt(n.id)?.optIdx === oi
const satClickable = (n: { id: string }, oi: number) =>
  (n.id === state.cur && !state.ended) || (!!takenAt(n.id) && takenAt(n.id)!.optIdx !== oi)
function satTip(n: typeof nodes.value[number], oi: number): string {
  const o = n.opts[oi]
  const dt = deltasText(props.data, o)
  const clickable = satClickable(n, oi)
  return clickable && dt ? `${o.label}（${dt}）` : o.label
}
const selSat = ref<{ nodeId: string; idx: number } | null>(null)
function isSel(n: { id: string }, oi: number) { return selSat.value?.nodeId === n.id && selSat.value.idx === oi }
function onSat(n: { id: string }, oi: number) {
  if (n.id === state.cur && !state.ended) {
    // 移动端：两段式（点卫星 → 确认卡），防误触；桌端保持单击即选
    if (isMobile.value) selSat.value = { nodeId: n.id, idx: oi }
    else choose(oi)
  } else if (takenAt(n.id) && takenAt(n.id)!.optIdx !== oi) rewind(state.path.findIndex((p) => p.nodeId === n.id))
}
const selNode = computed(() => (selSat.value ? nodeById(selSat.value.nodeId) : null))
const selOpt = computed(() => (selNode.value && selSat.value ? selNode.value.opts[selSat.value.idx] : null))
function confirmSat() {
  if (!selSat.value || !selNode.value || !selOpt.value) return
  const opt = selOpt.value
  const oldBars: Record<string, number> = { ...state.bars }
  applyChoice(selSat.value.idx)
  drawerOpen.value = false
  // 移动端结果浮层（原型状态二）：印章 + 旧值→新值 + 叙事反馈；已完局则直接由终局面板接管
  if (!state.ended && pendingNext.value) {
    const nextNode = nodeById(pendingNext.value)
    resultSheet.value = { oldBars, opt, nextStage: nextNode?.stage ?? null }
  }
}
function continueNext() {
  resultSheet.value = null
  advanceNext()
}
const resultChips = computed(() => {
  if (!resultSheet.value) return []
  const oldB = resultSheet.value.oldBars
  return props.data.bars
    .filter((b) => Math.round(oldB[b.id] ?? 0) !== Math.round(state.bars[b.id] ?? 0))
    .map((b) => {
      const fmt = (v: number) => (b.id === 'time' ? timeLabel(props.data.timeLabels, v) : String(Math.round(v)))
      return { name: b.name.slice(0, 2), o: fmt(oldB[b.id] ?? 0), nv: fmt(state.bars[b.id] ?? 0), up: (state.bars[b.id] ?? 0) > (oldB[b.id] ?? 0) }
    })
})
// 溯源折叠（诚实定位：应用内给依据原文 + 摘要条目 + 复制链接，全文交给浏览器）
const basisOpenKey = ref('')
function copySrcLink(si: number) {
  const u = (props.sources || [])[si]?.url || ''
  if (u) navigator.clipboard.writeText(u).then(() => ElMessage.success('出处链接已复制，可在浏览器打开原文'))
}

// 选项卡 hover 联动卫星
const hl = ref('')
function onCardEnter(i: number) { hl.value = `${state.cur}:${i}` }
function onCardLeave() { hl.value = '' }

// ---------- 键盘 ----------
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') {
    if (drawerOpen.value) { drawerOpen.value = false; return }
    if (selSat.value) { selSat.value = null; return }
    if (state.ended) { state.ended = null; return }
  }
  if (state.ended) return
  if (['1', '2', '3'].includes(e.key)) choose(Number(e.key) - 1)
  if (e.key === 'Backspace' && state.path.length) { e.preventDefault(); rewind(state.path.length - 1) }
}
onMounted(() => {
  if (props.keyboard !== false) window.addEventListener('keydown', onKey)
  applyMobileView()
  window.addEventListener('resize', onResize)
  // 埋点：沙盘开局（首轮）。restart() 只管重开轮次——缺此行则剧本杀完局残留的 cur.ended
  // 会把首轮 trackDecision/endSession 全部吞掉，沙盘折数据系统性丢失
  if (props.lesson) startSession('sandbox', props.lesson)
})
onBeforeUnmount(() => {
  window.removeEventListener('keydown', onKey)
  window.removeEventListener('resize', onResize)
})

defineExpose({ state, view })
</script>

<template>
  <div class="sb" :style="rootStyle">
    <header class="sb-head">
      <div class="sb-title">{{ data.meta.title }}<small>{{ data.meta.era }}</small></div>
      <span class="sb-tag">推 演 · 非 史 实</span>
      <div class="sb-spacer"></div>
      <span class="sb-collect" v-if="seenEndings.size">结局 {{ seenEndings.size }}/{{ data.endings.length }}</span>
      <button v-if="isMobile && !state.ended" class="sb-btn sb-dw-btn" @click="drawerOpen = true">态势 ▾</button>
      <button v-if="!preview" class="sb-btn" @click="emit('back')">← 回卷宗</button>
      <button v-if="!isMobile" class="sb-btn" @click="restart">重开沙盘</button>
    </header>
    <main class="sb-main">
      <div class="sb-board" ref="boardEl">
        <div class="sb-lead-m" v-if="isMobile && curNode && !state.ended">
          <span class="sb-lead-cap">关口{{ curNode.stage }} · {{ curNode.title }}（{{ curNode.ownerName }}）</span>
          <span class="sb-lead-txt">{{ curNode.lead }}</span>
          <span class="sb-lead-hint">▲ 点击图中选项，做出你的抉择</span>
          <span class="sb-legend-m"><span v-for="l in legend" :key="l.name"><i :style="{ background: l.color }"></i>{{ l.name }}</span></span>
        </div>
        <svg :viewBox="`0 0 ${CANVAS.w} ${CANVAS.h}`" :preserveAspectRatio="isMobile ? 'xMidYMid slice' : 'xMidYMid meet'"
          role="img" aria-label="沙盘地图">
          <defs>
            <pattern id="grid" width="62" height="62" patternUnits="userSpaceOnUse">
              <path d="M62 0H0V62" fill="none" stroke="rgba(0,0,0,.07)" stroke-width=".5" />
            </pattern>
          </defs>
          <rect width="1240" height="560" fill="url(#grid)" />
          <g :transform="`translate(${view.x},${view.y}) scale(${view.k})`">
            <template v-if="riverY !== null">
              <path :d="riverD" stroke="#7d95a6" stroke-width="52" fill="none" opacity=".3" />
              <path :d="riverD" stroke="#5b7284" stroke-width="1.2" fill="none" opacity=".5" />
              <text :x="90" :y="(riverY || 0) + 8" font-size="18" fill="#5b7284" letter-spacing="6">{{ data.terrain?.river?.label }}</text>
            </template>
            <line v-for="(seg, i) in pathSegs" :key="i" :x1="seg.x1" :y1="seg.y1" :x2="seg.x2" :y2="seg.y2"
              :stroke="seg.hist ? 'var(--secondary)' : 'var(--gold)'" stroke-width="2.4" opacity=".85"
              :class="{ grow: i === state.path.length - 2 }" :style="i === state.path.length - 2 ? { '--len': seg.len } : {}"
              :stroke-dasharray="i === state.path.length - 2 ? seg.len : undefined" />
            <!-- 顶部标尺条：关口标题固定在画布顶部，地图中部留给地形与节点 -->
            <g v-for="n in nodes" :key="'cap' + n.id" class="stagecap">
              <text :x="stripX(n)" y="33" text-anchor="middle" font-size="17" class="cap-strong">关口{{ n.stage }} · {{ n.title }}</text>
              <text :x="stripX(n)" y="55" text-anchor="middle" font-size="14" class="cap">（{{ n.ownerName }}）</text>
            </g>
            <line x1="40" y1="62" x2="1200" y2="62" stroke="rgba(32,24,16,.14)" stroke-width="1" />
            <g v-for="n in nodes" :key="n.id">
              <circle v-if="n.id === state.cur && !state.ended" :cx="n.x" :cy="n.y" r="36" fill="none"
                :stroke="colorOf(n.owner)" stroke-width="1.4" opacity=".5" class="pulse" />
              <circle :cx="n.x" :cy="n.y" r="28" :fill="n.id === state.cur || takenAt(n.id) ? colorOf(n.owner) : 'var(--paper2, #faf7ef)'"
                :stroke="colorOf(n.owner)" stroke-width="2" :stroke-dasharray="n.id === state.cur || takenAt(n.id) ? 'none' : '5 4'"
                :opacity="n.id === state.cur || takenAt(n.id) ? 1 : .55" />
              <text :x="n.x" :y="n.y! + 8" text-anchor="middle" font-size="22" class="seal-txt"
                :fill="n.id === state.cur || takenAt(n.id) ? '#fff' : colorOf(n.owner)">{{ n.seal }}</text>
              <!-- 选项卫星：当前关口可选，已过关口的未选项可回溯 -->
              <g v-for="(pos, oi) in satsOf(n)" :key="oi" class="sat"
                :class="{ hl: hl === `${n.id}:${oi}`, sel: isSel(n, oi), flash: isMobile && n.id === state.cur && !state.ended && !takenAt(n.id) }"
                :style="satClickable(n, oi) ? 'cursor:pointer' : ''" @click.stop="onSat(n, oi)">
                <title>{{ satTip(n, oi) }}</title>
                <line :x1="n.x" :y1="n.y" :x2="n.x! + pos.dx" :y2="n.y! + pos.dy"
                  :stroke="satChosen(n, oi) ? (takenAt(n.id)!.opt.hist ? 'var(--secondary)' : 'var(--gold)') : 'var(--line2, #c9a96a)'"
                  :stroke-width="satChosen(n, oi) ? 2 : 1.2" :stroke-dasharray="satChosen(n, oi) ? 'none' : '5 4'" opacity=".7" />
                <circle :cx="n.x! + pos.dx" :cy="n.y! + pos.dy" r="17"
                  :fill="satChosen(n, oi) ? (takenAt(n.id)!.opt.hist ? 'var(--secondary)' : 'var(--gold)') : 'var(--paper2, #faf7ef)'"
                  stroke="#a86b1d" stroke-width="1.3" :stroke-dasharray="satChosen(n, oi) ? 'none' : '4 3'"
                  :style="{ animationDelay: (oi * 0.8) + 's' }" />
                <text :x="n.x! + pos.dx" :y="n.y! + pos.dy + 5" text-anchor="middle" font-size="14"
                  :fill="satChosen(n, oi) ? '#fff' : (n.id === state.cur ? colorOf(n.owner) : 'var(--ink2, #463e37)')">{{ n.opts[oi]?.seal }}</text>
              </g>
            </g>
            <!-- 情势横幅：北岸在节点下方，南岸横置江面 -->
            <template v-if="!isMobile && curNode && !state.ended">
              <rect :x="curNode.x! - bannerW / 2" :y="curNode.y! - (isSouth(curNode) ? 150 : -96)" :width="bannerW" height="34"
                rx="2" fill="var(--paper2, #faf7ef)" stroke="var(--line2, #c9bfa9)" />
              <text :x="curNode.x" :y="curNode.y! - (isSouth(curNode) ? 126 : -120)" text-anchor="middle" font-size="16" class="cap">{{ curNode.lead }}</text>
            </template>
            <!-- 一次性特效：改写涟漪 + 态势浮动数字 -->
            <circle v-if="rippleAt" :cx="nodeById(rippleAt)?.x" :cy="nodeById(rippleAt)?.y" r="26" fill="none"
              stroke="var(--gold)" stroke-width="2" class="ripple" />
            <text v-if="floatText" :x="nodeById(floatText.nodeId)?.x" :y="(nodeById(floatText.nodeId)?.y || 0) + (isSouth(nodeById(floatText.nodeId)) ? 50 : 40)"
              text-anchor="middle" class="floatd" :fill="floatText.hist ? 'var(--secondary)' : 'var(--gold)'">{{ floatText.text }}</text>
          </g>
        </svg>
        <!-- 移动端确认卡（原型状态一）：眉标 + 印章标题 + 依据 + 涨跌 chips + 全宽落子 -->
        <div class="sb-cf-mask" v-if="isMobile && selOpt" @click="selSat = null"></div>
        <div class="sb-confirm" v-if="isMobile && selOpt && selNode">
          <div class="sb-cf-head">
            <span class="sb-cf-eyebrow">你 的 抉 择</span>
            <span class="sb-hist" :class="{ alt: !selOpt.hist }">{{ selOpt.hist ? '正史之路' : '改写推演' }}</span>
            <button class="cf-close" @click.stop="selSat = null">收起</button>
          </div>
          <h4>{{ selOpt.seal }} {{ selOpt.label }}</h4>
          <p class="sb-cf-basis" v-if="selOpt.basis">{{ selOpt.basis }}</p>
          <div class="sb-chips">
            <span v-for="[id, d] in Object.entries(selOpt.deltas || {})" :key="id" class="sb-chip"
              :style="{ color: data.bars.find((b) => b.id === id)?.color, borderColor: data.bars.find((b) => b.id === id)?.color }">
              {{ data.bars.find((b) => b.id === id)?.name.slice(0, 2) }}{{ d > 0 ? '▲' + d : d < 0 ? '▼' + (-d) : '持平' }}
            </span>
          </div>
          <button class="cf-ok" @click.stop="confirmSat">落 子</button>
        </div>
        <!-- 移动端结果浮层（原型状态二）：印章 + 旧值→新值 + 叙事反馈 + 继续推演 -->
        <template v-if="isMobile && resultSheet">
          <div class="sb-rs-mask"></div>
          <div class="sb-result">
            <div class="sb-rs-head">
              <div class="sb-rs-seal">{{ resultSheet.opt.seal }}</div>
              <div>
                <span class="sb-cf-eyebrow">已 落 子</span>
                <h4>{{ resultSheet.opt.label }}</h4>
              </div>
            </div>
            <div class="sb-chips">
              <span v-for="c in resultChips" :key="c.name" class="sb-chip sb-rs-chip" :class="c.up ? 'up' : 'down'">{{ c.name }} {{ c.o }} → {{ c.nv }}</span>
            </div>
            <p class="sb-rs-scene" v-if="resultSheet.opt.scene">{{ resultSheet.opt.scene }}</p>
            <button class="cf-next" @click.stop="continueNext">{{ resultSheet.nextStage ? `关口${resultSheet.nextStage} · 继续推演` : '查 看 终 局' }}</button>
          </div>
        </template>
        <div class="sb-opts" v-if="!isMobile && curNode && !state.ended">
          <div v-for="(o, i) in curNode.opts" :key="i" class="sb-opt" tabindex="0" role="button"
            @click="choose(i)" @mouseenter="onCardEnter(i)" @mouseleave="onCardLeave()"
            @keydown.enter.prevent="choose(i)" @keydown.space.prevent="choose(i)">
            <span class="sb-hist" :class="{ alt: !o.hist }">{{ o.hist ? '正史之路' : '改写推演' }}</span>
            <div class="sb-seal" :style="{ background: o.hist ? 'var(--secondary)' : 'var(--gold)' }">{{ o.seal }}</div>
            <h4>{{ o.label }}</h4>
            <div class="sb-chips">
              <span v-for="[id, d] in Object.entries(o.deltas || {})" :key="id" class="sb-chip"
                :style="{ color: data.bars.find((b) => b.id === id)?.color, borderColor: data.bars.find((b) => b.id === id)?.color }">
                {{ data.bars.find((b) => b.id === id)?.name.slice(0, 2) }}{{ d > 0 ? '▲' + d : d < 0 ? '▼' + (-d) : '持平' }}
              </span>
            </div>
            <div class="sb-basis-row" @click.stop="basisOpenKey = basisOpenKey === `${state.cur}:${i}` ? '' : `${state.cur}:${i}`">
              史实依据 ({{ o.source_idx?.length || 0 }}) {{ basisOpenKey === `${state.cur}:${i}` ? '▲' : '▾' }}
            </div>
            <div v-if="basisOpenKey === `${state.cur}:${i}`" class="sb-basis-detail">
              <p v-if="o.basis" class="sb-basis-text">{{ o.basis }}</p>
              <div v-for="si in o.source_idx" :key="si" class="sb-src-line">
                <span class="sb-src-name">{{ (sources || [])[si]?.title || `来源${si + 1}` }}</span>
                <span class="sb-src-lv">权威{{ authorityLabel((sources || [])[si]?.authority_level) }}</span>
                <a class="sb-src-copy" @click.stop="copySrcLink(si)">复制链接</a>
              </div>
              <p v-if="!o.source_idx?.length" class="sb-basis-text">（本选项未挂素材出处）</p>
            </div>
          </div>
        </div>
      </div>
      <aside class="sb-aside">
        <div class="sb-cap">态 势</div>
        <div class="sb-barrow" v-for="b in data.bars" :key="b.id">
          <div class="sb-bl"><b>{{ b.name }}</b><span>{{ b.id === 'time' ? timeLabel(data.timeLabels, state.bars[b.id]) : Math.round(state.bars[b.id]) }}</span></div>
          <div class="sb-track"><div class="sb-fill" :style="{ width: Math.min(state.bars[b.id], 100) + '%', background: b.color }"></div></div>
        </div>
        <div class="sb-cap">情 势</div>
        <div class="sb-scene">{{ state.scene }}</div>
      </aside>
    </main>

    <!-- 移动端态势抽屉：常驻态势/情势栏收进底部抽屉，地图占满剩余空间 -->
    <template v-if="isMobile">
      <div class="sb-drawer-mask" v-if="drawerOpen" @click="drawerOpen = false"></div>
      <div class="sb-drawer" :class="{ open: drawerOpen }">
        <div class="sb-dw-head">
          <span class="sb-cap">态 势 · 情 势</span>
          <button class="cf-close" @click="drawerOpen = false">收起</button>
        </div>
        <div class="sb-barrow" v-for="b in data.bars" :key="b.id">
          <div class="sb-bl"><b>{{ b.name }}</b><span>{{ b.id === 'time' ? timeLabel(data.timeLabels, state.bars[b.id]) : Math.round(state.bars[b.id]) }}</span></div>
          <div class="sb-track"><div class="sb-fill" :style="{ width: Math.min(state.bars[b.id], 100) + '%', background: b.color }"></div></div>
        </div>
        <div class="sb-cap sb-dw-cap">情 势</div>
        <div class="sb-scene">{{ state.scene }}</div>
      </div>
    </template>

    <!-- 终局面板 -->
    <div class="sb-overlay" v-if="ending">
      <div class="sb-panel">
        <div class="sb-endtag">沙 盘 终 局 · 推 演 非 史 实</div>
        <div class="sb-title-row">
          <span class="sb-tineseal">{{ ending.tone }}</span>
          <div class="sb-title-txt">
            <h2>{{ ending.title }}</h2>
            <div class="sb-sub">{{ ending.sub }}</div>
          </div>
        </div>
        <div class="sb-capsm">终局态势（左：你的结局 · 右灰：真实历史）</div>
        <div class="sb-cmp">
          <div v-for="b in data.bars" :key="b.id" class="sb-crow">
            <span>{{ b.name }}</span>
            <div class="sb-track"><div class="sb-fill" :style="{ width: Math.min(state.bars[b.id], 100) + '%', background: b.color }"></div></div>
            <div class="sb-track dim"><div class="sb-fill" :style="{ width: Math.min(data.realEnd[b.id] || 0, 100) + '%', background: b.color }"></div></div>
          </div>
        </div>
        <h3>复盘三问</h3>
        <ol><li v-for="(q, i) in reviewQ" :key="i">{{ q }}</li></ol>
        <p class="sb-note">本局走了 {{ state.path.length }} 个关口，其中 {{ histCount }} 步与正史一致；已探索 {{ seenEndings.size }} 种结局。</p>
        <div class="sb-actions">
          <button v-if="!preview" class="sb-btn" @click="emit('back')">回到卷宗</button>
          <button class="sb-btn" @click="restart">重开沙盘</button>
          <button v-if="!preview && showInquiry" class="sb-btn sb-inquiry" @click="emit('inquiry')">下一步：深度探究 →</button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.sb { height: 100vh; display: flex; flex-direction: column; background: var(--bg); color: var(--ink); font-family: var(--font-ui, var(--font-content)); position: relative; }  /* relative：移动端抽屉/浮层的定位锚 */
.sb-head { display: flex; align-items: center; gap: 14px; padding: 12px 22px; border-bottom: 1px solid var(--line, #dcd3c1); flex-wrap: wrap; }
.sb-title { font-family: var(--font-content); font-size: 21px; font-weight: 700; letter-spacing: .14em; }
.sb-title small { font-size: 12px; color: var(--ink3, #8c8278); letter-spacing: .3em; margin-left: 10px; }
.sb-tag { border: 1px solid var(--primary); color: var(--primary); font-size: 11px; letter-spacing: .18em; padding: 3px 12px; border-radius: 999px; }
.sb-spacer { flex: 1; }
.sb-collect { font-size: 12px; color: var(--gold, #a86b1d); }
.sb-btn { border: 1px solid var(--line2, #c9bfa9); background: transparent; color: var(--ink2, #463e37); font-size: 12px; padding: 6px 14px; cursor: pointer; letter-spacing: .12em; border-radius: 12px; }  /* 对齐深度探究 ghost 设计：透明底细描边 */
.sb-btn:hover { border-color: var(--gold, #a86b1d); color: var(--gold, #a86b1d); }
.sb-main { flex: 1; display: flex; min-height: 0; }
.sb-board { flex: 1; position: relative; min-width: 0; display: flex; flex-direction: column; overflow: hidden; }
svg { width: 100%; height: 100%; display: block; flex: 1; min-height: 0; }
.seal-txt { font-family: var(--font-content); font-weight: 700; }
.cap { fill: var(--ink2, #463e37); font-family: var(--font-content); }
.cap-strong { fill: var(--ink); font-family: var(--font-content); font-weight: 700; }
.pulse { animation: sb-pulse 2s ease-out infinite; }
@keyframes sb-pulse { 0% { opacity: .5; } 50% { opacity: .15; } 100% { opacity: .5; } }
g.sat { transition: transform .15s; transform-box: fill-box; transform-origin: center; }
g.sat:hover, g.sat.hl { transform: scale(1.3); }
line.grow { animation: sb-grow .6s ease-out both; }
@keyframes sb-grow { from { stroke-dashoffset: var(--len); } to { stroke-dashoffset: 0; } }
circle.ripple { animation: sb-ripple .9s ease-out 2; }
@keyframes sb-ripple { from { r: 26; opacity: .65; } to { r: 96; opacity: 0; } }
text.floatd { animation: sb-float 1.5s ease-out both; font-family: var(--font-content); font-size: 17px; font-weight: 700; }
@keyframes sb-float { from { opacity: 0; transform: translateY(10px); } 15% { opacity: 1; } to { opacity: 0; transform: translateY(-36px); } }

/* 选项卡常驻地图下方（不再悬浮遮挡地形与卫星选项） */
.sb-opts { position: static; display: flex; flex-wrap: wrap; gap: 14px; z-index: 5; padding: 10px 16px 16px; justify-content: center;
  background: linear-gradient(180deg, rgba(0, 0, 0, 0), var(--bg, #f4f0e6) 38%); }
.sb-opt { width: 196px; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); padding: 12px 14px 10px; cursor: pointer; box-shadow: 0 2px 10px rgba(32,24,16,.08); transition: transform .15s, border-color .15s; position: relative; }
.sb-opt:hover, .sb-opt:focus-visible { transform: translateY(-4px); border-color: var(--gold, #a86b1d); outline: none; }
.sb-hist { position: absolute; top: -9px; right: 10px; font-size: 10px; letter-spacing: .15em; padding: 2px 8px; border-radius: 999px; color: #fff; background: var(--secondary); }
.sb-hist.alt { background: var(--gold, #a86b1d); }
.sb-seal { width: 34px; height: 34px; display: flex; align-items: center; justify-content: center; color: #fff; font-family: var(--font-content); font-size: 19px; font-weight: 700; border-radius: 3px; margin-bottom: 8px; }
.sb-opt h4 { font-family: var(--font-content); font-size: 15px; letter-spacing: .08em; margin: 0 0 6px; }
.sb-chips { display: flex; gap: 6px; flex-wrap: wrap; }
.sb-chip { font-size: 10.5px; padding: 2px 6px; border: 1px solid; border-radius: 999px; font-weight: 600; }
.sb-basis-row { font-size: 10.5px; color: var(--ink3, #8c8278); margin-top: 7px; cursor: pointer; user-select: none; }
.sb-basis-row:hover { color: var(--secondary); }
.sb-basis-detail { margin-top: 4px; padding: 6px 8px; background: rgba(255, 255, 255, .45); border: 1px solid var(--line2, #c9bfa9); }
.sb-basis-text { font-size: 11px; color: var(--ink3, #8c8278); line-height: 1.6; margin: 0 0 4px; }
.sb-src-line { display: flex; align-items: center; gap: 6px; font-size: 11px; line-height: 1.8; min-width: 0; }
.sb-src-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; color: var(--ink2, #463e37); }
.sb-src-lv { flex-shrink: 0; color: var(--ink3, #8c8278); }
.sb-src-copy { flex-shrink: 0; color: var(--secondary); cursor: pointer; text-decoration: underline dotted; }

.sb-aside { width: 272px; border-left: 1px solid var(--line, #dcd3c1); background: var(--paper2, #faf7ef); padding: 18px 18px 12px; display: flex; flex-direction: column; gap: 14px; overflow-y: auto; }
.sb-cap { font-size: 11px; letter-spacing: .32em; color: var(--ink3, #8c8278); }
.sb-barrow { margin-bottom: 6px; }
.sb-bl { display: flex; justify-content: space-between; font-size: 12px; color: var(--ink2, #463e37); margin-bottom: 4px; }
.sb-bl b { font-weight: 600; }
.sb-track { height: 10px; background: rgba(0,0,0,.07); border-radius: 1px; position: relative; overflow: hidden; flex: 1; }
.sb-fill { height: 100%; border-radius: 1px; transition: width .7s cubic-bezier(.2,.8,.2,1); }
.sb-scene { font-family: var(--font-content); font-size: 15px; letter-spacing: .06em; border-left: 3px solid var(--primary); padding: 6px 10px; background: color-mix(in srgb, var(--primary) 5%, transparent); min-height: 34px; }
.sb-legend { display: flex; gap: 10px; flex-wrap: wrap; font-size: 11px; color: var(--ink3, #8c8278); }
.sb-legend i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 4px; vertical-align: -1px; }

.sb-overlay { position: fixed; inset: 0; background: rgba(32,24,16,.45); display: flex; align-items: center; justify-content: center; z-index: 20; overscroll-behavior: contain; touch-action: none; }  /* touch-action: none 锁背景滚动；面板内滚动由 sb-panel 自行开启 */
.sb-panel { touch-action: pan-y; }
.sb-panel { width: min(720px, 92vw); max-height: 88vh; overflow-y: auto; background: var(--bg); border: 1px solid var(--line2, #c9bfa9); padding: 28px 34px; box-shadow: 0 10px 40px rgba(32,24,16,.25); }
.sb-endtag { font-size: 11px; letter-spacing: .3em; color: var(--ink3, #8c8278); margin-bottom: 8px; }
.sb-panel h2 { font-family: var(--font-content); font-size: 30px; letter-spacing: .1em; margin: 0 0 4px; }
.sb-panel h2 small { display: none; }
.sb-title-row { display: flex; align-items: center; gap: 18px; margin-bottom: 10px; }
.sb-tineseal { width: 68px; height: 68px; flex-shrink: 0; display: flex; align-items: center; justify-content: center; background: var(--primary); color: #fff; font-family: var(--font-content); font-size: 28px; font-weight: 700; border-radius: 10px; transform: rotate(-6deg); box-shadow: 0 6px 18px rgba(32, 24, 16, 0.35), inset 0 0 0 2px rgba(255, 255, 255, 0.4); }
.sb-sub { font-size: 14px; color: var(--ink2, #463e37); letter-spacing: 0.06em; line-height: 1.9; margin: 0 0 6px; }
.sb-capsm { font-size: 11px; letter-spacing: .32em; color: var(--ink3, #8c8278); margin: 14px 0 8px; }
.sb-cmp { margin: 8px 0 22px; }
.sb-crow { display: grid; grid-template-columns: 76px 1fr 1fr; gap: 10px; align-items: center; margin-bottom: 8px; font-size: 12px; color: var(--ink2, #463e37); }
.sb-track.dim { opacity: .45; }
.sb-panel h3 { font-family: var(--font-content); font-size: 16px; letter-spacing: .14em; margin: 18px 0 10px; color: var(--primary); }
.sb-panel ol { padding-left: 20px; font-size: 13.5px; color: var(--ink2, #463e37); line-height: 2; }
.sb-note { font-size: 12px; color: var(--ink3, #8c8278); margin-top: 10px; }
.sb-actions { display: flex; gap: 12px; margin-top: 24px; flex-wrap: wrap; }
.sb-actions .sb-btn { padding: 9px 22px; font-size: 13px; }
.sb-btn.sb-inquiry { border-color: var(--gold, #a86b1d); color: var(--gold, #a86b1d); }
.sb-btn.sb-inquiry:hover { background: color-mix(in srgb, var(--gold, #a86b1d) 10%, transparent); }

@media (max-width: 900px) { .sb-aside { width: 220px; } .sb-opt { width: 150px; } }
@media (max-width: 768px) {
  .sb-overlay { background: rgba(32, 24, 16, 0.35); backdrop-filter: blur(10px) saturate(1.05); -webkit-backdrop-filter: blur(10px) saturate(1.05); }
  .sb-aside { overflow: visible; }
}  /* 终局遮罩深色底：浅色面板浮起有层次，背景完全隐藏 */

/* 移动端方案 B（≤768px，原型定稿 2026-12-01）：去掉常驻态势/情势栏与悬浮选项卡条，
   地图占满 header+引言卡之外的全部空间；选择入口只有卫星（两段式确认卡）；
   态势数据收进 header「态势 ▾」抽屉 */
@media (max-width: 768px) {
  .sb { height: 100vh; }
  .sb-head { padding: 10px 12px; gap: 8px; }
  .sb-title { font-size: 16px; }
  .sb-main { flex-direction: column; }
  .sb-board { flex: 1; min-height: 0; display: flex; flex-direction: column; }  /* 地图占满：无下方面板分高 */
  .sb-board svg { flex: 1; min-height: 0; height: auto; }
  .sb-lead-m { display: block; margin: 5px 8px; padding: 6px 10px; border: 1px solid var(--gold, #a86b1d); background: var(--paper2, #faf7ef); font-size: 12.5px; line-height: 1.6; color: var(--ink2, #463e37); text-align: left; flex: none; }
  /* 关口标尺（画布顶部 stagecap）在移动端收进引言卡，画布顶部全留给卫星选项 */
  .stagecap { display: none; }
  .sb-lead-cap { display: block; font-size: 11px; font-weight: 700; letter-spacing: .08em; color: var(--primary); margin-bottom: 3px; }
  .sb-lead-txt { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }  /* 长引言限 3 行：引言卡过高会挤压地图、顶掉卫星 */
  .sb-aside { display: none; }  /* 态势/情势收进底部抽屉（sb-drawer），不再常驻 */
  .sb-legend-m { display: flex; justify-content: flex-end; gap: 10px; align-items: center; margin-top: 8px; padding-top: 6px; border-top: 1px dashed var(--line, #dcd3c1); font-size: 10px; color: var(--ink3, #8c8278); }
  .sb-legend-m i { width: 9px; height: 9px; border-radius: 50%; display: inline-block; margin-right: 4px; }
  .sb-dw-btn { padding: 5px 10px; }
}
</style>

<style scoped>
/* 移动端确认卡 / 结果浮层（原型定稿 2026-12-01）：底部 sheet 化，遮罩可关确认卡 */
.sb-cf-mask, .sb-rs-mask { position: absolute; inset: 0; z-index: 8; background: rgba(32, 24, 16, 0.22); }
.sb-confirm, .sb-result { position: absolute; left: 0; right: 0; bottom: 0; z-index: 9;
  background: var(--paper2, #faf7ef); border-top: 2px solid var(--gold, #a86b1d); border-radius: 16px 16px 0 0;
  padding: 12px 16px calc(14px + env(safe-area-inset-bottom)); box-shadow: 0 -8px 30px rgba(32, 24, 16, 0.28);
  animation: sb-sheet-up 0.28s ease-out; }
@keyframes sb-sheet-up { from { transform: translateY(100%); } to { transform: translateY(0); } }
.sb-cf-head { display: flex; align-items: center; gap: 8px; }
.sb-cf-eyebrow { font-size: 11px; letter-spacing: 0.18em; color: var(--ink3, #8c8278); }
.sb-confirm .sb-hist { position: static; margin-left: auto; }
.cf-close { font-size: 12px; color: var(--ink3, #8c8278); background: none; border: none; padding: 2px 4px; }
.sb-confirm .sb-hist + .cf-close { margin-left: 6px; }
.sb-confirm h4 { font-family: var(--font-content); font-size: 17px; letter-spacing: 0.06em; margin: 8px 0 4px; color: var(--ink, #2b2420); }
.sb-cf-basis { font-size: 12.5px; line-height: 1.7; color: var(--ink2, #463e37); margin: 0 0 8px;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.sb-confirm .sb-chips { margin-bottom: 12px; }
.sb-confirm .cf-ok { width: 100%; padding: 12px; font-size: 14.5px; background: var(--primary); color: #fff;
  border: none; letter-spacing: 0.35em; text-indent: 0.35em; cursor: pointer; }
/* 结果浮层：印章 + 旧值→新值 chips + 叙事 + 深色继续按钮（流程节点，无遮罩关闭） */
.sb-rs-head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.sb-rs-seal { width: 44px; height: 44px; flex: none; display: flex; align-items: center; justify-content: center;
  background: var(--primary); color: #fff; font-family: var(--font-content); font-size: 18px; font-weight: 700;
  border-radius: 4px; transform: rotate(-4deg); box-shadow: inset 0 0 0 2px rgba(255, 255, 255, 0.4); }
.sb-rs-head h4 { font-family: var(--font-content); font-size: 15px; letter-spacing: 0.06em; margin: 1px 0 0; color: var(--ink, #2b2420); }
.sb-rs-chip { font-size: 11px; padding: 3px 9px; border: none; font-weight: 600; }
.sb-rs-chip.up { background: rgba(99, 153, 34, 0.16); color: #3b6d11; }
.sb-rs-chip.down { background: rgba(226, 75, 74, 0.14); color: #a32d2d; }
.sb-rs-scene { font-size: 12.5px; line-height: 1.7; color: var(--ink2, #463e37); margin: 8px 0 12px;
  border-left: 3px solid var(--primary); padding-left: 10px;
  display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.sb-result .cf-next { width: 100%; padding: 12px; font-size: 14px; background: var(--ink, #2b2420); color: #f6f1e6;
  border: none; letter-spacing: 0.2em; cursor: pointer; }
/* 态势抽屉：header「态势 ▾」把手唤起，常驻栏的完整替代 */
.sb-drawer-mask { position: absolute; inset: 0; z-index: 14; background: rgba(32, 24, 16, 0.3); }
.sb-drawer { position: absolute; left: 0; right: 0; bottom: 0; z-index: 15; background: var(--paper2, #faf7ef);
  border-top: 2px solid var(--gold, #a86b1d); border-radius: 16px 16px 0 0;
  padding: 14px 16px calc(14px + env(safe-area-inset-bottom)); max-height: 62vh; overflow-y: auto;
  transform: translateY(105%); transition: transform 0.28s ease-out; }
.sb-drawer.open { transform: translateY(0); }
.sb-dw-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
.sb-drawer .sb-barrow { margin-bottom: 8px; }
.sb-drawer .sb-dw-cap { margin-top: 12px; }
.sb-drawer .sb-scene { border-left: 3px solid var(--primary); padding: 6px 10px; font-size: 13px; line-height: 1.8; }
.sat.sel circle { stroke-width: 2.6; stroke: var(--primary); fill: var(--gold, #a86b1d); }
.sat.sel text { fill: #fff; }
</style>

<style scoped>
/* 追加：引言卡引导提示 + 卫星脉冲 */
.sb-lead-hint { display: block; margin-top: 6px; font-size: 12px; color: var(--primary); font-weight: 700; letter-spacing: 0.04em; }
@keyframes satFlash {
  0%, 100% { opacity: 0.75; stroke-width: 1.6; fill: #f7edd6; }
  50% { opacity: 1; stroke-width: 2.8; fill: #ecd9a8; }
}
.sat.flash circle { animation: satFlash 2.4s ease-in-out infinite; }  /* 只闪环，印章文字保持清晰 */
</style>
