<script setup lang="ts">
// 六屏课件渲染器（spec: rendering）——视觉基准：preview-four.html 样板（档案编辑部风）
// 编辑预览/分享页/放映模式共用；只消费 theme token + lesson JSON
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { resolveTheme } from './theme-resolver'
import FigureView from './FigureView.vue'
import themeDefault from './themes/default.json'
import themeLateQing from './themes/late-qing.json'
import themeTang from './themes/tang.json'
import themeSong from './themes/song.json'
import themeRepublic from './themes/republic.json'

const props = defineProps<{ lesson: any; fullscreen?: boolean; sandboxLabel?: string; scriptLabel?: string; backLabel?: string; keyboard?: boolean;
  /* 出口屏通用化（spec: portal-product-flow）：课件不一定有沙盘——nextLabel 让导读出口屏指向
     任意「下一折」产物，exitBody/exitNote 随之定制；sandboxLabel 路径（管理端）行为不变 */
  nextLabel?: string; exitBody?: string; exitNote?: string }>()
const emit = defineEmits<{ (e: 'flip', screen: number): void; (e: 'sandbox'): void; (e: 'script'): void; (e: 'back'): void; (e: 'next'): void }>()

const THEMES: Record<string, any> = { default: themeDefault, 'late-qing': themeLateQing, tang: themeTang, song: themeSong, republic: themeRepublic }
const tokens = computed(() => resolveTheme(props.lesson, THEMES))

const cur = ref(0)
const screens = computed(() => {
  const l = props.lesson
  if (!l?.meta) return []
  const list: any[] = [{ kind: 'cover' }]
  for (const s of l.sections ?? []) list.push({ kind: 'section', s })
  // 出口屏：导读 → 下一折的交接页。有任一 CTA（下一折/沙盘/回卷宗）即渲染——
  // 即使课件没有后续产物也保留收束屏（否则导读读完戛然而止），主按钮回落「回到卷宗」
  if (props.sandboxLabel || props.nextLabel || props.backLabel) list.push({ kind: 'exit' })
  return list
})
const next = () => { if (cur.value < screens.value.length - 1) { cur.value++; emit('flip', cur.value) } }
const prev = () => { if (cur.value > 0) { cur.value--; emit('flip', cur.value) } }

// —— 移动端纵向连续滚动形态（spec: mobile-scroll）——
// <768px：所有屏纵向铺开原生上滑，顶栏章节胶囊 + 金色进度条联动；≥768px 保留整屏翻页 deck
const isMobile = ref(false)
let mq: MediaQueryList | null = null
const onMqChange = (e: MediaQueryListEvent) => { isMobile.value = e.matches }

const deckRef = ref<HTMLElement | null>(null)
const screenEls: (HTMLElement | null)[] = []
const setScreenRef = (el: any, i: number) => { if (el) screenEls[i] = el }

const progress = ref(0)
const active = ref(0)
const onScroll = (e: Event) => {
  if (!isMobile.value) return
  const el = e.target as HTMLElement
  const max = el.scrollHeight - el.clientHeight
  progress.value = max > 0 ? Math.min(1, el.scrollTop / max) : 0
  // 当前小节：最后一个 offsetTop 已越过视口 35% 线的屏（与胶囊高亮/flip 事件联动）
  let idx = 0
  for (let i = 0; i < screenEls.length; i++) {
    const s = screenEls[i]
    if (s && s.offsetTop <= el.scrollTop + el.clientHeight * 0.35) idx = i
  }
  if (idx !== active.value) { active.value = idx; emit('flip', idx) }
}
const jumpTo = (i: number) => {
  const s = screenEls[i]
  if (!deckRef.value || !s) return
  deckRef.value.scrollTo({ top: Math.max(0, s.offsetTop - 54), behavior: 'smooth' })  // 54 ≈ 顶栏胶囊行底
}
// 章节胶囊文案：引 / 各节维度（缺省落中文数字）/ 局——与 screens 下标一一对应
const CN_NUM = ['壹', '贰', '叁', '肆', '伍', '陆', '柒', '捌', '玖', '拾']
const chapters = computed(() => {
  const list = ['引']
  ;(props.lesson?.sections ?? []).forEach((s: any, i: number) => list.push(s?.dim || CN_NUM[i] || String(i + 1)))
  if (props.sandboxLabel || props.nextLabel || props.backLabel) list.push('局')
  return list
})
watch(() => props.lesson, () => {  // 编辑预览换课时复位滚动位置
  progress.value = 0; active.value = 0
  deckRef.value?.scrollTo({ top: 0 })
})

// 移动端滑动翻页（仅桌面/窄窗口非滚动形态生效）：横向主导演才翻页（|dx|≥48px 且 |dx|>1.5|dy|），纵向滚动长屏内容不受影响
let touchX = 0, touchY = 0
const onTouchStart = (e: TouchEvent) => { touchX = e.touches[0].clientX; touchY = e.touches[0].clientY }
const onTouchEnd = (e: TouchEvent) => {
  if (isMobile.value) return  // 移动端走原生纵向滚动，横滑手势不再翻页
  const dx = e.changedTouches[0].clientX - touchX
  const dy = e.changedTouches[0].clientY - touchY
  if (Math.abs(dx) < 48 || Math.abs(dx) < Math.abs(dy) * 1.5) return
  if (dx < 0) next()
  else prev()
}
const onKey = (e: KeyboardEvent) => {
  if (isMobile.value) return
  if (e.key === 'ArrowRight' || e.key === ' ' || e.key === 'PageDown') { e.preventDefault(); next() }
  if (e.key === 'ArrowLeft' || e.key === 'PageUp') { e.preventDefault(); prev() }
}
onMounted(() => {
  mq = window.matchMedia('(max-width: 767px)')
  isMobile.value = mq.matches
  mq.addEventListener('change', onMqChange)
  if (props.keyboard !== false) window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  mq?.removeEventListener('change', onMqChange)
  window.removeEventListener('keydown', onKey)
})

// 主题核心 4 token + 可选扩展 token（gold/line/ink2/字体等），主题缺省时走 CSS fallback
const TOKEN_VAR: Record<string, string> = {
  gold: '--gold', line: '--line', line2: '--line2', paper2: '--paper2', ink2: '--ink2', ink3: '--ink3',
  fontContent: '--font-content', fontUi: '--font-ui',
}
const rootStyle = computed(() => {
  const t = tokens.value
  const style: Record<string, string> = { '--bg': t.bg, '--primary': t.primary, '--secondary': t.secondary, '--ink': t.ink }
  for (const [k, v] of Object.entries(TOKEN_VAR)) if (t[k]) style[v] = t[k]
  return style
})
const DIM_EN: Record<string, string> = { 时间: 'TIME', 地点: 'PLACE', 人物: 'PEOPLE', 事件: 'EVENT', 起因: 'CAUSE', 经过: 'COURSE', 结果: 'RESULT' }
// 出口屏文案：与具体产物解耦（课件不一定有沙盘）；调用方可经 exitBody 覆盖定制
const hasNextCta = computed(() => !!(props.nextLabel || props.sandboxLabel))
const exitBody = computed(() => props.exitBody
  || (hasNextCta.value
    ? '你已经看到这节课的四件事与完整因果。<br>接下来，换一个视角走进这段历史——<br>你看到的、做出的，都会不一样。'
    : '这段历史的四件事与完整因果，你已经读完。<br>回到卷宗——可以再走一局剧本，也可以读读其余几折。'))
// 按课题哈希轮换文案：同一课每次打开一致，不同课各不相同
const bySeed = (arr: string[], seed: string) => arr[Array.from(seed).reduce((a, c) => a + c.charCodeAt(0), 0) % arr.length]
const tip = computed(() => bySeed([
  '这一节课，先把事情看清楚。<br>看完这几屏，再往下走。',
  '课本里这节课只有一页。<br>背后的事，比你以为的长得多。',
  '先别翻书。<br>看完这几屏，再猜猜课本会怎么写。',
  '历史不是年份表。<br>今天这几屏，可能和你的印象不太一样。',
], props.lesson?.topic || ''))
</script>

<template>
  <div ref="deckRef" class="deck" :style="rootStyle" :data-full="fullscreen ? '' : undefined"
    :data-mobile="isMobile ? '' : undefined" tabindex="0"
    @touchstart.passive="onTouchStart" @touchend.passive="onTouchEnd" @scroll.passive="onScroll">
    <!-- 移动端顶栏：章节胶囊（横向可滑）+ 金色进度条；左上回卷宗浮层钉在其上方 -->
    <div v-if="isMobile" class="mtop">
      <div class="caps">
        <button v-for="(c, i) in chapters" :key="i" class="cap" :class="{ on: i === active }"
          @click.stop="jumpTo(i)">{{ c }}</button>
      </div>
      <div class="pbar"><div class="pfill" :style="{ width: (progress * 100).toFixed(1) + '%' }" /></div>
    </div>
    <template v-for="(sc, i) in screens" :key="i">
      <section v-show="isMobile || i === cur" class="screen" :class="{ cover: sc.kind === 'cover', exitkind: sc.kind === 'exit' }"
        :ref="el => setScreenRef(el, i)">
        <!-- 封面：课前引导 + 大标题 + 四要素分隔线速览 -->
        <div v-if="sc.kind === 'cover'" class="wrap center">
          <div class="t0">课 前 引 导</div>
          <h1 class="h1">{{ lesson.meta.title }}</h1>
          <div class="sub">四件事</div>
          <div class="four">
            <div v-for="f in lesson.meta.four" :key="f.k">
              <div class="k">{{ f.k.split('').join(' ') }}</div>
              <div class="v">{{ f.v }}</div>
            </div>
          </div>
          <div class="tip" v-html="tip"></div>
          <div class="swipe-hint">{{ isMobile ? '↑ 上下滑动阅读' : '← 左右滑动翻页 →' }}</div>
        </div>

        <!-- 事实屏：档案头 + 大字维度 + 左红线事实行 + 图形（figure 使 figcaption 合法） -->
        <figure v-else-if="sc.kind === 'section'" class="wrap">
          <div class="dossier">
            <div class="no">{{ sc.s.no.split('').join(' ') }}</div>
            <div class="field">{{ lesson.topic }}</div>
          </div>
          <div class="bigw">{{ sc.s.dim }}<span class="en">{{ DIM_EN[sc.s.dim] || '' }}</span></div>
          <div v-if="sc.s.fact?.length" class="factlines">
            <p v-for="(f, j) in sc.s.fact" :key="j" class="factline">{{ f.text }}</p>
          </div>
          <!-- 叙事三维折叠（起因/经过/结果）：事件屏主体事实行下方的子块；旧数据无 narrative 键渲染不变 -->
          <div v-for="g in (sc.s.narrative || []).filter((g: any) => g.facts?.length)" :key="g.dim" class="narr-group">
            <div class="narr-title">{{ g.dim }}</div>
            <p v-for="(f, j) in g.facts" :key="j" class="factline">{{ f.text }}</p>
          </div>
          <!-- 图形：figure 数据缺失/畸形时 FigureView 渲染 null（退化为纯文字屏） -->
          <FigureView v-if="sc.s.figure" :type="sc.s.figure?.type" :data="sc.s.figure?.data" />
          <figcaption>{{ sc.s.caption }}，具体表述以史料记载为准</figcaption>
        </figure>

        <!-- 出口屏：导读 → 下一折产物的交接（spec: sandbox-entry；portal-product-flow 通用化） -->
        <div v-else-if="sc.kind === 'exit'" class="wrap center exit-screen">
          <div class="t0 gold">课 已 导 读</div>
          <h2 class="exit-h">历史读完了，<span class="exit-hl">接下来怎么走？</span></h2>
          <p class="exit-p" v-html="exitBody"></p>
          <!-- 主按钮：有下一折指向下一折；产物读完时主按钮就是「回到卷宗」（不再重复渲染次按钮） -->
          <button v-if="nextLabel || sandboxLabel" class="exit-cta"
                  @click.stop="nextLabel ? emit('next') : emit('sandbox')">{{ nextLabel || sandboxLabel }} →</button>
          <button v-else-if="backLabel" class="exit-cta" @click.stop="emit('back')">← {{ backLabel }}</button>
          <div v-if="scriptLabel"><button class="exit-cta script" @click.stop="emit('script')">{{ scriptLabel }} →</button></div>
          <div v-if="backLabel && hasNextCta"><button class="exit-cta back" @click.stop="emit('back')">← {{ backLabel }}</button></div>
          <div class="exit-note">{{ exitNote || (hasNextCta ? '推演 · 非史实 · 结局由你改写' : '一折已毕 · 其余各折见卷宗页') }}</div>
        </div>
      </section>
    </template>

    <template v-if="!isMobile">
      <button class="zone left" aria-label="上一屏" @click="prev" />
      <button class="zone right" aria-label="下一屏" @click="next" />
      <span class="pager">{{ cur + 1 }} / {{ screens.length }}</span>
    </template>
    <!-- 常驻回卷宗指引：任何一屏都可返回（此前只有出口屏有，翻到一半回不去） -->
    <button v-if="backLabel" class="back-float" @click.stop="emit('back')">← {{ backLabel }}</button>
  </div>
</template>

<style scoped>
.deck {
  position: relative; width: 100%; height: 100vh; overflow-y: auto; cursor: pointer;
  background: var(--bg); color: var(--ink);
  font-family: var(--font-content); line-height: 1.8; -webkit-font-smoothing: antialiased;
}
.deck[data-full] { position: fixed; inset: 0; z-index: 50; }
.screen { min-height: 100%; display: flex; flex-direction: column; justify-content: flex-start; border-bottom: 1px solid var(--line, #dcd3c1); }
.screen.cover, .screen.exitkind { justify-content: center; }
.wrap { max-width: var(--content-max, 1200px); margin: 0 auto; padding: 44px var(--space-4, 24px); width: 100%; }
.wrap.center { text-align: center; }

/* 封面 */
.screen.cover { background: radial-gradient(circle at 50% 44%, color-mix(in srgb, var(--primary) 5%, transparent), transparent 66%); }
.t0 { font-family: var(--font-ui); font-size: 12px; letter-spacing: .5em; color: var(--primary); margin-bottom: 30px; font-weight: 600; }
.t0.gold { color: var(--gold, #b8860b); letter-spacing: .42em; }
.h1 { font-family: var(--font-content); font-size: clamp(44px, 7.4vw, 74px); font-weight: 700; letter-spacing: .1em; margin: 0 0 14px; }
.sub { font-family: var(--font-ui); font-size: 15px; color: var(--ink2, #463e37); letter-spacing: .24em; margin-bottom: 48px; }
.four { display: grid; grid-template-columns: repeat(4, 1fr); max-width: 700px; margin: 0 auto 50px; border-top: 1px solid var(--line, #dcd3c1); border-bottom: 1px solid var(--line, #dcd3c1); }
.four > div { padding: 20px 8px; border-right: 1px solid var(--line, #dcd3c1); font-family: var(--font-ui); }
.four > div:last-child { border-right: none; }
.four .k { font-size: 11px; color: var(--ink3, #8c8278); letter-spacing: .2em; margin-bottom: 7px; }
.four .v { font-size: 14.5px; color: var(--ink); font-weight: 700; line-height: 1.5; }
.tip { font-family: var(--font-ui); font-size: 13.5px; color: var(--ink3, #8c8278); line-height: 2; max-width: 520px; margin: 0 auto; }
.swipe-hint { display: none; font-family: var(--font-ui); font-size: 13px; color: var(--primary); letter-spacing: .18em; margin-top: 26px; }
/* 移动端：四要素 4 列挤成细柱 → 2×2 网格（列宽翻倍），行间以底边线分隔 */
@media (max-width: 640px) {
  .swipe-hint { display: block; }  /* 触屏提示：滑动为主、点击热区为辅 */
  .four { grid-template-columns: repeat(2, 1fr); }
  .four > div { border-right: 1px solid var(--line, #dcd3c1); border-bottom: 1px solid var(--line, #dcd3c1); padding: 14px 10px; }
  .four > div:nth-child(2n) { border-right: none; }
  .four > div:nth-child(n + 3) { border-bottom: none; }
  .four .v { font-size: 13px; }
}

/* 档案头 */
.dossier { display: flex; align-items: stretch; margin-bottom: 20px; border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); }
.dossier .no { background: var(--primary); color: #fff; padding: 13px 20px; font-family: var(--font-ui); font-size: 12px; letter-spacing: .24em; font-weight: 700; display: flex; align-items: center; white-space: nowrap; }
.dossier .field { padding: 13px 18px; border-left: 1px solid var(--line, #dcd3c1); font-family: var(--font-content); font-size: 17px; font-weight: 700; color: var(--ink, #2b2420); display: flex; align-items: center; white-space: nowrap; letter-spacing: .08em; }

.bigw { font-family: var(--font-content); font-size: clamp(42px, 5.6vw, 64px); font-weight: 700; line-height: 1.05; letter-spacing: .08em; margin-bottom: 4px; }
.bigw .en { font-family: Georgia, serif; font-size: .3em; color: var(--line2, #c9bfa9); letter-spacing: .12em; margin-left: 14px; vertical-align: middle; }
.factlines { margin: 16px 0 26px; }
.narr-group { margin-bottom: 14px; }
.narr-title { font-family: Georgia, 'Songti SC', serif; font-size: 14px; font-weight: 700; color: var(--primary); letter-spacing: .3em; margin-bottom: 8px; }
.narr-group .factline { font-size: 13.5px; margin-bottom: 8px; }
.factline {
  font-family: var(--font-content); font-size: 15.5px; color: var(--ink2, #463e37);
  max-width: 700px; margin: 0 0 10px; padding-left: 16px;
  border-left: 3px solid var(--primary); line-height: 1.95; text-align: left;
}
figcaption { font-family: var(--font-ui); font-size: 12px; color: var(--ink3, #8c8278); text-align: left; margin-top: 18px; padding-top: 12px; border-top: 1px solid var(--line, #dcd3c1); }

/* 出口屏：绢本风格（末屏承接） */
.screen.exit-screen { background: radial-gradient(circle at 50% 40%, color-mix(in srgb, var(--gold, #a86b1d) 8%, transparent), transparent 60%); }
.exit-h { font-family: var(--font-content); font-size: clamp(34px, 5vw, 54px); color: var(--ink); font-weight: 700; letter-spacing: .06em; margin: 0 0 26px; }
.exit-hl { color: var(--primary); border-bottom: 4px solid var(--gold, #a86b1d); }
.exit-p { font-family: var(--font-ui); font-size: 15px; line-height: 2.2; color: var(--ink2, #463e37); margin: 0 0 40px; letter-spacing: .06em; }
.exit-cta { display: inline-block; background: var(--primary); color: #fff; border: none; cursor: pointer; font-family: var(--font-content); font-size: 19px; letter-spacing: .18em; padding: 18px 54px; border-radius: 4px; box-shadow: 0 6px 24px color-mix(in srgb, var(--primary) 35%, transparent); transition: transform .15s, box-shadow .15s; }
.exit-cta:hover { transform: translateY(-3px); box-shadow: 0 10px 30px color-mix(in srgb, var(--primary) 45%, transparent); }
.exit-cta.script { margin-top: 16px; background: transparent; color: var(--primary); border: 1.5px solid var(--gold, #a86b1d); box-shadow: none; font-size: 16px; padding: 13px 40px; }
.exit-cta.script:hover { background: color-mix(in srgb, var(--gold, #a86b1d) 10%, transparent); box-shadow: none; }
.exit-cta.back { margin-top: 16px; background: transparent; color: var(--ink2, #463e37); border: 1.5px solid var(--line2, #c9bfa9); box-shadow: none; font-size: 16px; padding: 13px 40px; }
.exit-cta.back:hover { border-color: var(--primary); color: var(--primary); background: transparent; box-shadow: none; }
.exit-note { margin-top: 22px; font-family: var(--font-ui); font-size: 12px; letter-spacing: .3em; color: var(--ink3, #8c8278); }

.zone { position: absolute; top: 0; bottom: 0; width: 30%; border: none; background: transparent; cursor: pointer; }
.zone.left { left: 0 } .zone.right { right: 0 }
/* 常驻回卷宗浮层：对齐深度探究页 ghost 设计（透明底 + 细描边 + 箭头「← 回卷宗」） */
.back-float {
  position: fixed; top: 12px; left: 12px; z-index: 8; cursor: pointer;
  font-family: var(--font-ui); font-size: 12.5px; letter-spacing: .08em;
  color: var(--ink2, #463e37); background: transparent;
  border: 1px solid var(--line2, #c9bfa9); border-radius: 12px; padding: 7px 14px;
  transition: border-color .15s, color .15s;
}
.back-float:hover { color: var(--primary); border-color: var(--primary); }
.pager { position: fixed; right: 20px; bottom: var(--pager-bottom, 16px); z-index: 6; pointer-events: none; font-family: var(--font-ui); font-size: var(--text-xs, 12px); color: var(--ink3, #8c8278); }  /* fixed：长屏滚动时页标始终钉在视口右下角，不混入内容 */
.deck .pager { color: inherit; opacity: .45; }

/* —— 移动端纵向连续滚动形态（data-mobile 分支，<768px 由 JS matchMedia 控制）—— */
/* 屏从「整页」变「纸卡」：高度随内容自然延展，卡片间以分隔线呼吸 */
.deck[data-mobile] .screen { min-height: auto; }
.deck[data-mobile] .wrap { padding: 30px 18px 34px; }
.deck[data-mobile] .screen.cover { min-height: 82vh; }
.deck[data-mobile] .screen.exitkind { min-height: 72vh; }
.deck[data-mobile] .h1 { font-size: clamp(36px, 10vw, 52px); }
.deck[data-mobile] .bigw { font-size: clamp(34px, 9vw, 46px); }

/* 顶栏：章节胶囊 + 金色进度条；sticky 钉在滚动容器顶，back-float 钉在其上方 */
.mtop { position: sticky; top: 0; z-index: 7; padding-top: 42px;
  background: color-mix(in srgb, var(--bg) 94%, transparent);
  backdrop-filter: blur(8px); -webkit-backdrop-filter: blur(8px);
  border-bottom: 1px solid var(--line, #dcd3c1); }
.caps { display: flex; gap: 8px; overflow-x: auto; padding: 9px 12px; scrollbar-width: none; -ms-overflow-style: none; }
.caps::-webkit-scrollbar { display: none; }
.cap { flex: 0 0 auto; font-family: var(--font-ui); font-size: 12px; letter-spacing: .1em;
  padding: 5px 14px; border-radius: 999px; border: 1px solid var(--line2, #c9bfa9);
  background: transparent; color: var(--ink2, #463e37); cursor: pointer; transition: background .15s, color .15s; }
.cap.on { background: var(--primary); border-color: var(--primary); color: #fff; }
.pbar { height: 2px; background: var(--line, #dcd3c1); }
.pfill { height: 100%; background: var(--gold, #b8860b); transition: width .15s linear; }
.deck[data-mobile] .back-float { top: 7px; }  /* 回卷宗浮层移入顶栏 padding 区，不遮胶囊 */
.deck[data-mobile] .swipe-hint { margin-top: 18px; }
</style>
