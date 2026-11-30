<script setup lang="ts">
// 深度探究 v2（用户指示：零填写，选角度 → AI 生成深度分析 → 持久化可切换）
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { generateInquiry, getInquiry, listLessonSources, req } from '../api'
import { ElMessageBox } from 'element-plus'

const props = defineProps<{ lessonId: string }>()
const emit = defineEmits<{ (e: 'back'): void }>()

const status = ref<string>('draft')
const stages = ref<any[]>([])
const pkg = ref<any>(null)
const sources = ref<any[]>([])
const error = ref('')
const loading = ref(false)

// 角度选择与已生成分析
const angle = ref('')
const showCustom = ref(false)
const customInput = ref<any>(null)
const analyses = ref<any[]>([])
const current = ref<any>(null)
const generating = ref(false)
// 生成进度弹窗：阶段步骤逐项点亮；生成期间留在视角选择页
const overlay = ref(false)
const overlayStep = ref(0)
const overlaySteps = ['检索知乎社区讨论', '融合证据卡与视角', '结构化生成分析']
const overlayStepList = computed(() => overlaySteps.map((label, i) => ({
  label, status: i < overlayStep.value ? 'done' : i === overlayStep.value ? 'running' : 'pending',
})))


async function load() {
  const r = await getInquiry(props.lessonId)
  status.value = r.status
  stages.value = r.stages || []
  if (r.status === 'ready' && r.inquiry) {
    pkg.value = r.inquiry
    try { sources.value = (await listLessonSources(props.lessonId)).candidates } catch { /* 溯源缺失不阻塞 */ }
    await loadAnalyses()
  }
  if (r.status === 'generating') poll()
}

let timer = 0
function poll() {
  window.clearInterval(timer)
  timer = window.setInterval(async () => {
    try {
      const r = await getInquiry(props.lessonId)
      status.value = r.status
      stages.value = r.stages || []
      if (r.status === 'ready' && r.inquiry) { window.clearInterval(timer); pkg.value = r.inquiry; await loadAnalyses() }
      if (r.status === 'failed') {
        window.clearInterval(timer)
        error.value = (r.stages || []).find((s: any) => s.status === 'failed')?.error || '生成失败'
      }
    } catch { /* 轮询容错 */ }
  }, 2000)
}

async function start() {
  error.value = ''
  await generateInquiry(props.lessonId)
  status.value = 'generating'
  poll()
}

async function loadAnalyses() {
  const r = await req(`/api/lessons/${props.lessonId}/inquiry/analyses`).then((x) => x.json())
  // 按角度去重（保留最新一份），rail 不堆重复条目
  const seen = new Set<string>()
  analyses.value = (r.analyses || []).filter((a: any) => !seen.has(a.angle) && seen.add(a.angle))
  if (analyses.value.length && !current.value) await open(analyses.value[0].card_id)
}

async function open(cardId: string) {
  const r = await req(`/api/inquiry/cards/${cardId}`).then((x) => x.json())
  current.value = r
}

async function generate() {
  if (!angle.value || generating.value) return
  // 同一角度已生成过 → 直接打开持久化的分析，不重复调 LLM
  const exist = analyses.value.find((a) => a.angle === angle.value)
  if (exist) { await open(exist.card_id); return }
  generating.value = true
  error.value = ''
  overlay.value = true
  overlayStep.value = 0
  let stageCount = 0
  try {
    const resp = await req(`/api/lessons/${props.lessonId}/inquiry/analyze/stream?angle=${encodeURIComponent(angle.value)}`)
    if (!resp.ok) throw new Error((await resp.json()).detail)
    const reader = resp.body!.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    while (true) {
      const { done, value } = await reader.read()
      if (done) break
      buf += decoder.decode(value, { stream: true })
      let idx
      while ((idx = buf.indexOf('\n\n')) >= 0) {
        const chunk = buf.slice(0, idx)
        buf = buf.slice(idx + 2)
        const lines = chunk.split('\n')
        const event = (lines.find((l) => l.startsWith('event: ')) || '').slice(7)
        const dataLine = lines.find((l) => l.startsWith('data: '))
        if (!event || !dataLine) continue
        const data = JSON.parse(dataLine.slice(6))
        // delta 只收下不渲染，等 done 后由正常渲染路径展示完整文章
        if (event === 'stage') overlayStep.value = Math.min(stageCount++, overlaySteps.length - 1)
        if (event === 'done') { await loadAnalyses(); await open(data.card_id) }
        if (event === 'error') error.value = data.message
      }
    }
  } catch (e: any) { error.value = e.message }
  generating.value = false
  overlay.value = false
}

const authLabel = (n: number) => ['', '低', '中', '高', '超'][n] ?? '低'
// 正文按【小节】拆段渲染
const sections = computed(() => (current.value?.content || '').split(/(?=【)/).filter((s: string) => s.trim()))


// lessonId 由父级在 onMounted 时才注入
watch(() => props.lessonId, (id) => { if (id) void load() }, { immediate: true })
</script>

<template>
  <div class="iq">
    <!-- <a class="iq-back" @click="emit('back')">← 返回课件</a> -->

    <!-- 生成中/未生成 -->
    <section v-if="!pkg" class="iq-step">
      <h2>深度探究</h2>
      <p class="iq-note">基于讨论素材，生成多视角卡片，用于深度探究历史的可能性</p>
      <div v-if="status === 'generating'" class="iq-loading">
        <div class="iq-spinner"></div>
        <p class="iq-note">正在生成卡片…</p>
      </div>
      <p class="iq-err" v-if="error">{{ error }}</p>
      <el-button v-if="status === 'draft' || status === 'failed'" type="primary" size="large" @click="start">
        {{ status === 'failed' ? '重试' : '生成卡片' }}
      </el-button>
    </section>

    <!-- Step 1 选角度（证据卡包就绪后；生成期间停留在此页，卡片不可点） -->
    <section v-else-if="pkg && !current" class="iq-step">
      <h2>选择一个视角，生成深度分析</h2>
      <p class="iq-note">每个视角都会调用知乎直答，生成一篇结构化分析；已生成的可随时切换查看</p>
      <p class="iq-note" v-if="generating" style="color: var(--primary)">⚡ 知乎直答深度思考中…（约 1 分钟，基于社区真实讨论）</p>
      <div class="iq-stances" :style="generating ? 'opacity:.5;pointer-events:none' : ''">
        <div v-for="s in pkg?.stances || []" :key="s.stance" class="iq-stance" @click="angle = s.stance; generate()">
          <b>{{ s.stance }}</b>
          <p>{{ s.desc }}</p>
        </div>
        <!-- 自定义视角：虚线追加卡，点击展开输入 -->
        <div class="iq-stance iq-addtile" :class="{ open: showCustom }" @click="!showCustom && (showCustom = true); showCustom && nextTick(() => customInput.value?.focus())">
          <template v-if="!showCustom"><span class="iq-addtile-plus">＋</span>自定义视角</template>
          <template v-else>
            <el-input ref="customInput" v-model="angle" placeholder="输入你的视角（<=20 字）" maxlength="20"
              @keyup.enter="generate()" @click.stop />
            <button class="iq-addtile-go" :disabled="!angle.trim()" @click.stop="generate()">生成分析</button>
          </template>
        </div>
      </div>
      <p class="iq-err" v-if="error">{{ error }}</p>
    </section>

    <!-- Step 2 深度分析展示（生成完成后才进入：完整渲染，无骨架/流式） -->
    <section v-else-if="current" class="iq-read">
      <div class="iq-rail">
        <h3>已生成的分析</h3>
        <div v-for="a in analyses" :key="a.card_id" class="iq-rail-item" :class="{ on: current?.card_id === a.card_id }"
          @click="open(a.card_id)">
          <b>{{ a.angle }}</b>
          <p>{{ a.title }}</p>
        </div>
        <button class="iq-btn iq-newangle" @click="angle = ''; current = null">＋ 换个视角</button>
      </div>
      <article class="iq-article">
        <div class="iq-art-tag">深 度 分 析 · 推 演 · 非标准答案</div>
        <h2>{{ current?.claim }}</h2>
        <div class="iq-art-meta">视角：{{ current?.stance }} · 基于 {{ pkg?.cards?.length || 0 }} 张证据卡</div>
        <p v-for="(sec, i) in sections" :key="i" class="iq-sec">{{ sec }}</p>
        <div class="iq-foot">AI 深度推演 · 基于已审核知乎素材 · 建议对照知乎原页阅读</div>
      </article>
    </section>

    <!-- 生成进度弹窗：生成期间停留视角选择页，此弹窗展示阶段进度 -->
    <el-dialog v-model="overlay" title="生成深度分析" width="520px" align-center
      :close-on-click-modal="false" :close-on-press-escape="false" :show-close="false">
      <div class="iq-steps">
        <div v-for="(s, i) in overlayStepList" :key="s.label" class="iq-step-row" :data-status="s.status">
          <span class="iq-step-dot">{{ s.status === 'done' ? '✓' : i + 1 }}</span>
          <span class="iq-step-label">{{ s.label }}</span>
        </div>
      </div>
      <p class="iq-note" style="text-align: center">基于知乎社区真实讨论 · 直答检索 + 证据卡融合</p>
    </el-dialog>

  </div>
</template>

<style scoped>
.iq { min-height: 100vh; background: var(--bg); color: var(--ink); font-family: var(--font-ui); }
.iq-back { position: fixed; right: 22px; top: 16px; z-index: 10; font-size: 12px; color: var(--ink3, #8c8278); cursor: pointer; }
.iq-spinner { width: 34px; height: 34px; margin: 0 auto 16px; border: 3px solid rgba(142,35,33,.2); border-top-color: var(--primary); border-radius: 50%; animation: iq-spin .8s linear infinite; }
@keyframes iq-spin { to { transform: rotate(360deg); } }
.iq-step { display: flex; flex-direction: column; align-items: center; padding: 48px 20px; gap: 14px; }
.iq-step h2 { font-family: var(--font-content); font-size: 22px; letter-spacing: .1em; margin: 0; }
.iq-note { font-size: 13px; opacity: .65; }
.iq-err { color: var(--primary); font-size: 13px; }
.iq-stances { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; width: min(820px, 94%); }
.iq-stance { border: 1px solid var(--line2, #c9bfa9); padding: 14px 16px; cursor: pointer; background: var(--paper2, #faf7ef); transition: border-color .15s, transform .15s; }
.iq-stance:hover { border-color: var(--primary); transform: translateY(-2px); }
.iq-stance b { font-family: var(--font-content); font-size: 16px; color: var(--primary); }
.iq-addtile { border-style: dashed; color: var(--ink3, #8c8278); display: flex; align-items: center; justify-content: center; gap: 6px; font-size: 14px; min-height: 74px; }
.iq-addtile-plus { font-size: 20px; color: var(--primary); }
.iq-addtile.open { cursor: default; }
.iq-addtile-go { margin-top: 8px; border: 1px solid var(--primary); background: transparent; color: var(--primary); font-size: 12px; padding: 4px 14px; cursor: pointer; }
.iq-addtile-go:disabled { opacity: .4; cursor: not-allowed; }
.iq-stance p { font-size: 12.5px; color: var(--ink2, #463e37); margin: 6px 0 0; line-height: 1.7; }
.iq-custom { width: min(560px, 94%); }

.iq-read { display: flex; gap: 20px; padding: 20px; align-items: flex-start; justify-content: center; }
.iq-rail { width: 250px; flex-shrink: 0; position: sticky; top: 20px; }
.iq-rail h3 { font-family: var(--font-content); font-size: 15px; letter-spacing: .1em; margin: 0 0 10px; }
.iq-rail-item { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); padding: 10px 12px; margin-bottom: 8px; cursor: pointer; }
.iq-rail-item.on { border-color: var(--primary); background: color-mix(in srgb, var(--primary) 6%, var(--paper2, #faf7ef)); }
.iq-rail-item b { font-size: 13px; color: var(--primary); display: block; }
.iq-rail-item p { font-size: 11.5px; color: var(--ink3, #8c8278); margin: 4px 0 0; }
.iq-newangle { width: 100%; margin-bottom: 8px; }
.iq-article { max-width: 760px; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); padding: 30px 36px; }
.iq-art-tag { font-size: 11px; letter-spacing: .3em; color: var(--primary); margin-bottom: 8px; }
.iq-article h2 { font-family: var(--font-content); font-size: 26px; letter-spacing: .08em; margin: 0 0 6px; }
.iq-art-meta { font-size: 12px; color: var(--ink3, #8c8278); margin-bottom: 18px; }
.iq-sec { font-family: var(--font-content); font-size: 15px; line-height: 2.1; color: var(--ink2, #463e37); white-space: pre-wrap; }
.iq-auth { display: inline-block; font-size: 10.5px; border: 1px solid var(--secondary); color: var(--secondary); border-radius: 999px; padding: 1px 8px; }
.iq-foot { margin-top: 16px; font-size: 11px; color: var(--ink3, #8c8278); border-top: 1px dashed var(--line, #dcd3c1); padding-top: 10px; }
/* 生成进度弹窗内的阶段步骤列表 */
.iq-steps { display: flex; flex-direction: column; gap: 12px; padding: 4px 8px 12px; }
.iq-step-row { display: flex; align-items: center; gap: 12px; font-size: 14px; color: var(--ink3, #8c8278); }
.iq-step-dot { width: 26px; height: 26px; flex-shrink: 0; border-radius: 50%; border: 2px solid var(--line2, #c9bfa9); display: flex; align-items: center; justify-content: center; font-size: 12px; }
.iq-step-row[data-status="running"] { color: var(--primary); font-weight: 700; }
.iq-step-row[data-status="running"] .iq-step-dot { border-color: var(--primary); color: var(--primary); }
.iq-step-row[data-status="done"] { color: var(--ink2, #463e37); }
.iq-step-row[data-status="done"] .iq-step-dot { background: var(--primary); border-color: var(--primary); color: #fff; }
@media (max-width: 900px) { .iq-read { flex-direction: column-reverse; } .iq-rail { width: 100%; position: static; } }
</style>
