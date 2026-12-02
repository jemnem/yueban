<script setup lang="ts">
// 深度探究产物工作台：视角卡墙（含自定义视角）→ 一次生成一篇观点 → 逐篇独立审核。
// 审核动作固定在观点内容右上角；未通过的观点不会下发给客户端。
import { computed, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  approveInquiryAnalysis, createInquiryStance, deleteInquiryAnalysis, deleteInquiryStance, errDetail,
  getInquiryAnalysis, listInquiryAnalyses, regenerateProduct, rejectInquiryAnalysis, req,
} from '../api'
import type { InquiryAnalysisItem } from '../api'
import ProgressOverlay from '../renderer/ProgressOverlay.vue'

const props = defineProps<{ lessonId: string; pkg: any | null; status?: string }>()
const emit = defineEmits<{ (e: 'updated'): void }>()

const analyses = ref<InquiryAnalysisItem[]>([])
const current = ref<any>(null)
const loading = ref(false)
const busy = ref(false)
const err = ref('')

// 生成态：一次只能生成一篇，弹窗内点亮进度节点
const generatingAngle = ref('')
const overlay = ref(false)
const overlayStep = ref(0)
const overlaySteps = ['检索知乎社区讨论', '融合证据卡与视角', '结构化生成观点']
const overlayStepList = computed(() => overlaySteps.map((label, i) => ({
  label, status: i < overlayStep.value ? 'done' : i === overlayStep.value ? 'running' : 'pending',
})))

// 自定义视角输入
const customOpen = ref(false)
const customBusy = ref(false)
const customAngle = ref('')

// 驳回 / 重新生成意见
const noteOpen = ref(false)
const noteKind = ref<'reject' | 'regen'>('reject')
const note = ref('')

// 视角卡包整体重新生成（仅尚无观点时开放，避免与逐篇观点审核打架）
const pkgOpen = ref(false)
const pkgNote = ref('')
const pkgBusy = ref(false)
function openPkgRegen() { pkgNote.value = ''; pkgOpen.value = true }
const canRegenPkg = computed(() => !!props.pkg && props.status !== 'generating')

// 视角 / 观点删除
const stanceMenu = ref('')
const articleMenu = ref(false)
const delOpen = ref(false)
const delKind = ref<'stance' | 'article'>('stance')
const delTarget = ref('')
const delTitle = ref('')
const delDetail = ref('')
const delBusy = ref(false)

function closeMenus() { stanceMenu.value = ''; articleMenu.value = false }
function toggleStanceMenu(name: string) {
  if (generatingAngle.value) return
  stanceMenu.value = stanceMenu.value === name ? '' : name
  articleMenu.value = false
}
function askDeleteStance(s: any) {
  const list = analyses.value.filter((a) => a.angle === s.stance)
  const approved = list.filter((a) => a.status === 'approved').length
  delKind.value = 'stance'
  delTarget.value = s.stance
  delTitle.value = `删除视角「${s.stance}」`
  delDetail.value = list.length
    ? `该视角下已有 ${list.length} 篇观点（其中 ${approved} 篇已通过），会一并删除；客户端立即不可见，且不可恢复。`
    : '该视角将被移出视角卡墙，其证据卡一并移除，且不可恢复。'
  closeMenus()
  delOpen.value = true
}
function askDeleteArticle() {
  if (!current.value) return
  delKind.value = 'article'
  delTarget.value = current.value.card_id
  delTitle.value = '删除观点'
  delDetail.value = current.value.status === 'approved'
    ? '该观点已通过、正在客户端展示，删除后立即不可见；所在视角会回到「未生成观点」，可重新生成。'
    : '删除后不可恢复；所在视角会回到「未生成观点」，可重新生成。'
  closeMenus()
  delOpen.value = true
}
async function submitDelete() {
  if (delBusy.value) return
  delBusy.value = true
  try {
    if (delKind.value === 'stance') {
      await deleteInquiryStance(props.lessonId, delTarget.value)
      if (current.value?.stance === delTarget.value) current.value = null
      ElMessage.success('视角及关联观点已删除')
    } else {
      await deleteInquiryAnalysis(props.lessonId, delTarget.value)
      current.value = null
      ElMessage.success('观点已删除')
    }
    await loadAnalyses()
    delOpen.value = false
    emit('updated')
  } catch (e: any) {
    ElMessage.error(e.message)
  }
  delBusy.value = false
}

const stances = computed(() => (props.pkg?.stances || [])
  .map((x: any) => (typeof x === 'string' ? { stance: x, desc: '' } : x))
  .filter((x: any) => x?.stance))
const evidenceCount = (stance: string) =>
  (props.pkg?.cards || []).filter((c: any) => c.stance === stance).length
const latestFor = (angle: string) => analyses.value.find((a) => a.angle === angle)
const statusText = (a?: InquiryAnalysisItem) =>
  !a ? '未生成观点' : a.status === 'approved' ? '已通过 · 客户端可见'
    : a.status === 'rejected' ? '已驳回' : '待审核'
const statusKind = (a?: InquiryAnalysisItem) => (!a ? 'none' : a.status)

const sections = computed(() => (current.value?.content || '').split(/(?=【)/)
  .filter((s: string) => s.trim())
  .map((sec: string) => {
    const m = sec.match(/^(【[^】]+】)([\s\S]*)$/)
    return m ? { title: m[1], body: m[2].trim() } : { title: '', body: sec.trim() }
  }))

async function loadAnalyses() {
  try {
    analyses.value = (await listInquiryAnalyses(props.lessonId)).analyses || []
  } catch (e: any) {
    err.value = e.message
  }
}

watch(() => props.lessonId, () => { current.value = null; void loadAnalyses() }, { immediate: true })

async function openAnalysis(a: { card_id: string }) {
  closeMenus()
  busy.value = true
  err.value = ''
  try {
    current.value = await getInquiryAnalysis(a.card_id)
  } catch (e: any) {
    err.value = e.message
  }
  busy.value = false
}

function onStance(s: any) {
  closeMenus()
  if (generatingAngle.value) return
  // 卡片只负责查看已有观点；没有观点时通过卡片内的「生成观点」按钮显式触发
  const card = latestFor(s.stance)
  if (card) void openAnalysis(card)
}

async function onCustom() {
  closeMenus()
  const angle = customAngle.value.trim()
  if (!angle || generatingAngle.value || customBusy.value) return
  const card = latestFor(angle)
  if (card) { customOpen.value = false; customAngle.value = ''; void openAnalysis(card); return }
  customBusy.value = true
  try {
    // 只生成视角卡，不直接生成观点；观点由卡片上的「生成观点」手动触发
    await createInquiryStance(props.lessonId, angle)
    customOpen.value = false
    customAngle.value = ''
    emit('updated')
    ElMessage.success('已添加视角卡，点击卡片里的「生成观点」继续')
  } catch (e: any) {
    ElMessage.error(e.message)
  }
  customBusy.value = false
}

async function generate(angle: string, opts: { cardId?: string; feedback?: string } = {}) {
  generatingAngle.value = angle
  err.value = ''
  overlay.value = true
  overlayStep.value = 0
  let stageCount = 0
  try {
    const q = new URLSearchParams({ angle })
    if (opts.cardId) q.set('card_id', opts.cardId)
    if (opts.feedback) q.set('feedback', opts.feedback)
    const resp = await req(`/api/lessons/${props.lessonId}/inquiry/analyze/stream?${q.toString()}`)
    if (!resp.ok) throw new Error(await errDetail(resp))
    const reader = resp.body!.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    let doneCardId = ''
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
        if (event === 'stage') overlayStep.value = Math.min(stageCount++, overlaySteps.length - 1)
        if (event === 'done') doneCardId = data.card_id
        if (event === 'error') err.value = data.message
      }
    }
    if (doneCardId) {
      customOpen.value = false
      customAngle.value = ''
      await loadAnalyses()
      current.value = await getInquiryAnalysis(doneCardId)  // 生成完成自动切到新观点
      emit('updated')
    } else if (err.value) {
      ElMessage.error(err.value)
    }
  } catch (e: any) {
    err.value = e.message
    ElMessage.error(e.message)
  } finally {
    generatingAngle.value = ''
    overlay.value = false
  }
}

async function onApprove() {
  if (busy.value || !current.value) return
  busy.value = true
  try {
    await approveInquiryAnalysis(props.lessonId, current.value.card_id)
    ElMessage.success('已通过，该观点对客户端可见')
    await loadAnalyses()
    current.value = await getInquiryAnalysis(current.value.card_id)
    emit('updated')
  } catch (e: any) {
    ElMessage.error(e.message)
  }
  busy.value = false
}

function openNote(kind: 'reject' | 'regen') {
  noteKind.value = kind
  note.value = ''
  noteOpen.value = true
}

async function submitPkgRegen() {
  if (pkgBusy.value) return
  const text = pkgNote.value.trim()  // 选填：不填按默认语义补充新视角
  pkgBusy.value = true
  try {
    await regenerateProduct(props.lessonId, 'inquiry', text)
    ElMessage.success('已提交，正在补充新的视角')
    pkgOpen.value = false
    pkgNote.value = ''
    emit('updated')
  } catch (e: any) {
    ElMessage.error(e.message)
  }
  pkgBusy.value = false
}

async function submitNote() {
  if (!current.value || busy.value) return
  const text = note.value.trim()
  if (noteKind.value === 'reject' && !text) { ElMessage.warning('驳回意见必填'); return }
  busy.value = true
  try {
    if (noteKind.value === 'reject') {
      const wasApproved = current.value.status === 'approved'
      await rejectInquiryAnalysis(props.lessonId, current.value.card_id, text)
      ElMessage.success(wasApproved ? '已驳回，客户端立即不可见' : '已驳回该观点')
      noteOpen.value = false
      await loadAnalyses()
      current.value = await getInquiryAnalysis(current.value.card_id)
      emit('updated')
    } else {
      const card = current.value
      noteOpen.value = false
      busy.value = false  // 生成进度由内联进度条展示，不挂 v-loading 蒙层（用户反馈 2026-12-02）
      // 已通过观点重生成 → 新建待审卡（旧版保持客户端可见）；未通过 → 原地覆盖
      await generate(card.stance, {
        cardId: card.status === 'approved' ? undefined : card.card_id,
        feedback: text,
      })
      return
    }
  } catch (e: any) {
    ElMessage.error(e.message)
  }
  busy.value = false
}
</script>

<template>
  <div class="is" @click="closeMenus">
    <template v-if="pkg">
      <template v-if="!current">
        <div class="is-head">
          <div>
            <h3>选择视角，生成一篇观点</h3>
          </div>
          <div class="is-head-right">
            <button v-if="canRegenPkg" class="is-pkg-regen" type="button" @click="openPkgRegen()">增加视角…</button>
            <span class="is-count">已通过 {{ analyses.filter((a) => a.status === 'approved').length }} / {{ analyses.length }}</span>
          </div>
        </div>

        <div class="is-wall">
          <div v-for="s in stances" :key="s.stance" class="is-stance-wrap">
            <div class="is-stance" role="button" tabindex="0"
              :class="{ active: latestFor(s.stance)?.status === 'approved', busy: generatingAngle === s.stance }"
              @click="onStance(s)" @keydown.enter="onStance(s)">
              <span class="is-stance-name">{{ s.stance }}</span>
              <p class="is-stance-desc" v-if="s.desc">{{ s.desc }}</p>
              <span class="is-stance-foot">
                {{ evidenceCount(s.stance) }} 张证据 ·
                <em :data-status="statusKind(latestFor(s.stance))">{{ statusText(latestFor(s.stance)) }}</em>
              </span>
              <div class="is-stance-cta">
                <button v-if="!latestFor(s.stance)" class="is-go" type="button" :disabled="!!generatingAngle"
                  @click.stop="generate(s.stance)">
                  {{ generatingAngle === s.stance ? '生成中…' : '生成观点' }}
                </button>
                <span v-else class="is-read">阅读 →</span>
              </div>
            </div>
            <button class="is-stance-more" type="button" title="视角操作" :disabled="!!generatingAngle"
              @click.stop="toggleStanceMenu(s.stance)">⋯</button>
            <div class="is-pop" v-if="stanceMenu === s.stance" @click.stop>
              <button class="is-pop-danger" type="button" @click="askDeleteStance(s)">删除视角…</button>
            </div>
          </div>

          <!-- 视角卡之后的自定义视角 -->
          <div class="is-custom">
            <button class="is-custom-open" type="button" :disabled="!!generatingAngle" @click="customOpen = true">
              <span>＋</span> 自定义视角
              <small>写一个你自己的切入角度</small>
            </button>
          </div>
        </div>

        <div v-if="overlay" class="is-inline-progress">
          <p class="is-gen-angle">正在生成观点 · {{ generatingAngle }}</p>
          <ProgressOverlay inline compact collapsible :steps="overlayStepList" />
        </div>

        <p class="is-err" v-if="err">{{ err }}</p>

        <div class="is-list" v-if="analyses.length">
          <div class="is-list-head">已生成观点</div>
          <button v-for="a in analyses" :key="a.card_id" class="is-item" type="button"
            @click="openAnalysis(a)">
            <span class="is-badge" :data-status="a.status">{{ statusText(a) }}</span>
            <b>{{ a.angle }}</b>
            <span class="is-item-title">{{ a.title }}</span>
            <span class="is-item-go">阅读 →</span>
          </button>
        </div>
      </template>

      <!-- 观点全文：审核动作固定在右上角 -->
      <div class="is-detail" v-else v-loading="busy">
        <div class="is-detail-head">
          <button class="is-back" type="button" @click="current = null">← 返回观点列表</button>
          <div class="is-actions">
            <template v-if="current.status === 'pending_review'">
              <el-button size="small" :disabled="busy || !!generatingAngle" @click="openNote('regen')">重新生成…</el-button>
              <el-button size="small" type="primary" :disabled="busy || !!generatingAngle" @click="onApprove">审核通过</el-button>
            </template>
            <template v-else-if="current.status === 'approved'">
              <span class="is-chip ok">✓ 已通过 · 客户端可见</span>
              <el-button size="small" :disabled="busy || !!generatingAngle" @click="openNote('regen')">重新生成…</el-button>
              <el-button size="small" :disabled="busy || !!generatingAngle" @click="openNote('reject')">驳回下线…</el-button>
            </template>
            <template v-else>
              <span class="is-chip bad">已驳回</span>
              <el-button size="small" :disabled="busy || !!generatingAngle" @click="openNote('regen')">重新生成…</el-button>
            </template>
            <span class="is-more">
              <button class="is-more-btn" type="button" title="更多操作" @click.stop="articleMenu = !articleMenu">⋯</button>
              <span class="is-pop right" v-if="articleMenu" @click.stop>
                <button class="is-pop-danger" type="button" @click="askDeleteArticle">删除观点…</button>
              </span>
            </span>
          </div>
        </div>
        <p class="is-fb" v-if="current.feedback_note">审核意见：{{ current.feedback_note }}</p>
        <!-- 重新生成进行中：详情页也要有可见进度（此前只在视角墙分支渲染，详情页重生成全程无反馈） -->
        <div v-if="overlay" class="is-inline-progress is-inline-progress-detail">
          <p class="is-gen-angle">正在重新生成观点 · {{ generatingAngle }}</p>
          <ProgressOverlay inline compact collapsible :steps="overlayStepList" />
        </div>
        <article v-else class="is-art">
          <div class="is-art-kicker">深 度 观 点 · {{ current.stance }}</div>
          <h2>{{ current.claim }}</h2>
          <p class="is-art-regen" v-if="current.regen_feedback">本轮修改指令：{{ current.regen_feedback }}</p>
          <div v-for="(sec, i) in sections" :key="i" class="is-sec">
            <div v-if="sec.title" class="is-sec-title">{{ sec.title }}</div>
            <p class="is-sec-body">{{ sec.body }}</p>
          </div>
        </article>
      </div>
    </template>

    <p class="is-empty" v-else>视角卡片尚未生成，请先完成「深度探究」生成。</p>

    <!-- 自定义视角：大输入区 -->
    <el-dialog v-model="customOpen" title="自定义视角" width="640px" append-to-body>
      <p class="is-custom-tip">写下一个你想让学生思考的切入角度，AI 会基于当前课件的素材生成一篇观点。</p>
      <el-input v-model="customAngle" type="textarea" :rows="7" maxlength="40" show-word-limit
        placeholder="例如：从沿海百姓的生计出发——虎门销烟是否让他们的生活更艰难？&#10;或：从英国商人视角看，销烟是否给了他们发动战争的借口？" />
      <template #footer>
        <el-button @click="customOpen = false; customAngle = ''" :disabled="customBusy">取消</el-button>
        <el-button type="primary" :loading="customBusy" :disabled="!customAngle.trim() || !!generatingAngle"
          @click="onCustom">
          {{ customBusy ? '生成视角卡…' : '生成视角卡' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 删除视角 / 观点 -->
    <el-dialog v-model="delOpen" :title="delTitle" width="520px" append-to-body>
      <p class="is-del">{{ delDetail }}</p>
      <template #footer>
        <el-button @click="delOpen = false" :disabled="delBusy">取消</el-button>
        <el-button type="danger" :loading="delBusy" @click="submitDelete">
          {{ delKind === 'stance' ? '删除视角及观点' : '删除观点' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 视角整体重新生成 -->
    <el-dialog v-model="pkgOpen" title="增加视角" width="520px" append-to-body>
      <p class="pkg-hint" style="margin:0 0 10px">
        保留现有视角与观点，在它们基础上补充新的视角；重复或近义的角度会被自动丢弃。
      </p>
      <el-input v-model="pkgNote" type="textarea" :rows="4" maxlength="300" show-word-limit
        placeholder="补充要求（选填）：例如「增加平民视角」「补充清廷内部反对销烟的一方」；不填则自动补充角度不同的新视角" />
      <template #footer>
        <el-button @click="pkgOpen = false" :disabled="pkgBusy">取消</el-button>
        <el-button type="primary" :loading="pkgBusy" @click="submitPkgRegen">生成</el-button>
      </template>
    </el-dialog>

    <!-- 驳回 / 重新生成意见 -->
    <el-dialog v-model="noteOpen"
      :title="noteKind === 'reject' ? (current?.status === 'approved' ? '驳回并下线该观点' : '驳回该观点') : '重新生成该观点'"
      width="520px" append-to-body>
      <el-input v-model="note" type="textarea" :rows="4" maxlength="300" show-word-limit
        :placeholder="noteKind === 'reject'
          ? (current?.status === 'approved' ? '驳回意见（必填）：说明下线原因，意见会留档供重新生成参考' : '驳回意见（必填）：说明哪里不行，意见会留档供重新生成参考')
          : '修改指令（选填）：例如「压缩篇幅」「增强因果链」「补充反方证据」；不填按默认方式重做'" />
      <template #footer>
        <el-button @click="noteOpen = false" :disabled="busy">取消</el-button>
        <el-button type="primary" :loading="busy" @click="submitNote">
          {{ noteKind === 'reject' ? '确认驳回' : '生成' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.is { color: #2b241a; }
.is-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 12px; }
.is-head h3 { margin: 0; font-size: 15px; font-family: var(--font-content, 'Songti SC', serif); letter-spacing: .06em; }
.is-head-right { display: flex; align-items: center; gap: 12px; }
.is-pkg-regen { border: 1px solid #c9bfa9; background: #fff; color: #6b5d48; border-radius: 4px;
  padding: 4px 10px; font-size: 12px; cursor: pointer; white-space: nowrap; }
.is-pkg-regen:hover { border-color: #a86b1d; color: #a86b1d; }
.is-count { font-size: 12px; color: #8c8278; white-space: nowrap; }

.is-wall { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr)); gap: 12px; }
.is-stance-wrap { position: relative; display: flex; min-width: 0; }
.is-stance { text-align: left; border: 1px solid #ddd2bb; background: #fbf8f1; border-radius: 10px;
  padding: 14px 16px; cursor: pointer; display: flex; flex-direction: column; gap: 6px; min-height: 104px; flex: 1; min-width: 0; }
.is-stance:hover { border-color: #a86b1d; }
.is-stance:focus-visible { outline: 2px solid #a86b1d; outline-offset: 2px; }
.is-stance.active { border-color: #a86b1d; box-shadow: inset 0 0 0 1px #a86b1d; }
.is-stance.busy { opacity: .55; cursor: progress; }
.is-stance-name { font-family: var(--font-content, 'Songti SC', serif); font-size: 15px; font-weight: 700; color: #a86b1d; }
.is-stance-desc { margin: 0; font-size: 12px; color: #6b5d48; line-height: 1.6;
  display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.is-stance-foot { margin-top: auto; font-size: 11px; color: #8c8278; }
.is-stance-foot em { font-style: normal; }
.is-stance-foot em[data-status="approved"] { color: #3f8f4f; }
.is-stance-foot em[data-status="pending_review"] { color: #c07a1a; }
.is-stance-foot em[data-status="rejected"] { color: #a3241c; }
.is-stance-cta { display: flex; justify-content: flex-end; margin-top: 4px; }
.is-read { font-size: 11px; color: #a86b1d; }
.is-stance-more { position: absolute; top: 8px; right: 8px; z-index: 2; border: none; background: transparent;
  color: #8c8278; font-size: 15px; line-height: 1; padding: 2px 4px; border-radius: 4px; cursor: pointer; }
.is-stance-more:hover { background: #f1ebdf; color: #2b241a; }
.is-pop { position: absolute; top: 32px; right: 8px; z-index: 6; min-width: 148px; background: #fff;
  border: 1px solid #ddd2bb; border-radius: 8px; padding: 4px; box-shadow: 0 6px 18px rgba(43, 36, 26, .1); }
.is-pop.right { top: calc(100% + 4px); right: 0; }
.is-pop-danger { display: block; width: 100%; text-align: left; border: none; background: none; color: #a3241c;
  font-size: 12px; padding: 8px 10px; border-radius: 6px; cursor: pointer; white-space: nowrap; }
.is-pop-danger:hover { background: #fbeeee; }
.is-more { position: relative; display: inline-flex; }
.is-more-btn { border: 1px solid #c9bfa9; background: #fff; color: #6b5d48; border-radius: 4px;
  padding: 4px 8px; font-size: 13px; line-height: 1; cursor: pointer; }
.is-more-btn:hover { border-color: #a86b1d; color: #a86b1d; }
.is-del { margin: 0; font-size: 13px; line-height: 1.8; color: #463e37; }

.is-custom { border: 1px dashed #c9bfa9; border-radius: 10px; background: #fdfbf6;
  display: flex; flex-direction: column; justify-content: center; align-items: center; gap: 8px; padding: 14px; }
.is-custom-open { border: none; background: none; color: #8c8278; font-size: 13px; cursor: pointer;
  display: flex; flex-direction: column; align-items: center; gap: 4px; }
.is-custom-open span { color: #a86b1d; font-size: 18px; line-height: 1; }
.is-custom-open small { font-size: 11px; color: #8c8278; }
.is-custom-tip { margin: 0 0 12px; font-size: 12px; color: #8c8278; line-height: 1.7; }
.is-go { border: 1px solid #a86b1d; background: #a86b1d; color: #fff; border-radius: 4px;
  padding: 4px 12px; font-size: 12px; cursor: pointer; }
.is-go:disabled { opacity: .45; cursor: not-allowed; }

.is-list { margin-top: 18px; }
.is-list-head { font-size: 12px; color: #8c8278; letter-spacing: .08em; margin-bottom: 8px; }
.is-item { display: flex; align-items: center; gap: 10px; width: 100%; text-align: left;
  border: 1px solid #e6dcc8; background: #fff; border-radius: 8px; padding: 10px 12px; margin-bottom: 8px; cursor: pointer; }
.is-item:hover { border-color: #a86b1d; }
.is-item b { font-size: 13px; color: #a86b1d; white-space: nowrap; }
.is-item-title { font-size: 13px; color: #2b241a; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.is-item-go { margin-left: auto; font-size: 11px; color: #8c8278; white-space: nowrap; }
.is-badge { font-size: 10px; border-radius: 999px; padding: 1px 8px; white-space: nowrap;
  border: 1px solid #ddd2bb; color: #8c8278; }
.is-badge[data-status="approved"] { border-color: #b8d8bf; background: #eef7f0; color: #3f8f4f; }
.is-badge[data-status="pending_review"] { border-color: #f0d9b0; background: #fdf6ec; color: #c07a1a; }
.is-badge[data-status="rejected"] { border-color: #e8c1bd; background: #fbeeee; color: #a3241c; }

.is-detail-head { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }
.is-back { border: none; background: none; padding: 0; font-size: 12px; color: #8c8278; cursor: pointer; }
.is-back:hover { color: #a86b1d; }
.is-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.is-chip { font-size: 12px; border-radius: 999px; padding: 2px 10px; }
.is-chip.ok { color: #3f8f4f; background: #eef7f0; border: 1px solid #b8d8bf; }
.is-chip.bad { color: #a3241c; background: #fbeeee; border: 1px solid #e8c1bd; }
.is-fb { margin: 10px 0 0; font-size: 12px; color: #c07a1a; line-height: 1.6; }
.is-art { margin-top: 12px; background: #fbf8f1; border: 1px solid #e8e0cf; border-radius: 10px; padding: 26px 30px; }
.is-art-kicker { font-size: 11px; letter-spacing: .24em; color: #a86b1d; }
.is-art h2 { font-family: var(--font-content, 'Songti SC', serif); font-size: 22px; margin: 8px 0 16px; line-height: 1.45; }
.is-art-regen { font-size: 12px; color: #6b5d48; background: #f3edde; border-left: 3px solid #a86b1d; padding: 6px 10px; margin: 0 0 14px; }
.is-sec { margin-bottom: 14px; }
.is-sec-title { font-family: var(--font-content, 'Songti SC', serif); font-size: 15px; font-weight: 700;
  color: #a3241c; letter-spacing: .04em; margin-bottom: 6px; }
.is-sec-body { margin: 0; font-family: var(--font-content, 'Songti SC', serif); font-size: 14px;
  line-height: 2; color: #463e37; white-space: pre-wrap; }

.is-err { color: #a3241c; font-size: 12px; margin: 10px 0 0; }
.is-empty { font-size: 13px; color: #8c8278; padding: 18px 0; }
.is-gen-angle { font-size: 13px; color: #6b5d48; margin: 0 0 8px; }
.is-inline-progress { margin-top: 10px; }
.is-inline-progress-detail { margin: 14px 0; padding: 14px 16px; border: 1px dashed #c9bfa9; background: #faf7ef; }
.is :deep(.el-button--primary) { --el-color-primary: #a86b1d; }
</style>
