<script setup lang="ts">
// 可复用产物审核面板（spec: product-review-gate，design W2/W3）：
// 四产物 tab + 正式版/草稿版只读预览（按产物类型人类可读渲染）+ 通过/驳回 + 课题级上架按钮。
// 课件库与运营中心共用同一组件与 API——一份数据，两个视图（design D10）。
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { approveProduct, getReviewProducts, patchPublish, regenerateProduct, rejectProduct, restoreProduct, withdrawProduct } from '../api'
import LessonRenderer from '../shared/LessonRenderer.vue'
import SandboxBoard from '../shared/SandboxBoard.vue'
import ScriptPlayer from '../shared/ScriptPlayer.vue'
import InquiryStudio from './InquiryStudio.vue'

const props = defineProps<{ lessonId: string; product?: string }>()
const emit = defineEmits<{ (e: 'updated'): void; (e: 'retry'): void }>()

const loading = ref(true)
const data = ref<any>(null)
const active = ref('script')
const view = ref<'formal' | 'draft'>('formal')
const rejectNote = ref('')
const busy = ref(false)
const actionOpen = ref(false)
const actionKind = ref<'reject' | 'regen'>('reject')
const regenMode = ref<'patch' | 'rewrite'>('patch')
// 导读正文由已核验史料自动组装，没有可被提示词改写的段落，因此只保留整篇重新生成
const patchable = computed(() => active.value !== 'content')
const REGEN_HINTS: Record<string, { patch: string; rewrite: string }> = {
  script: { patch: '以当前剧本为基底，只改提示词点名的部分，其余结构尽量保持原样。',
            rewrite: '丢弃当前剧本结构，基于素材底座整篇重写。' },
  sandbox: { patch: '以当前沙盘为基底，只改提示词点名的关口与数值，其余尽量保持原样。',
             rewrite: '丢弃当前沙盘结构，基于素材底座重新推演全部关口。' },
  inquiry: { patch: '以当前视角与证据卡为基底，只改提示词点名的部分，其余尽量保持原样。',
             rewrite: '丢弃当前视角结构，基于素材底座重新生成。' },
}
const regenHint = computed(() => (REGEN_HINTS[active.value] || REGEN_HINTS.script)[regenMode.value])

const PRODUCT_LABELS: Record<string, string> = { script: '🎭 剧本杀', content: '📖 导读', sandbox: '⚔ 沙盘', inquiry: '🔍 深度探究' }

async function load(preserve = false) {
  loading.value = true
  const prev = active.value
  try {
    data.value = await getReviewProducts(props.lessonId)
    const products = data.value.products
    if (preserve && products.some((p: any) => p.product === prev)) {
      active.value = prev  // 审核动作后留在当前产物页，不被其他待审产物抢焦点
    } else {
      const pending = products.find((p: any) => p.status === 'pending_review')
      active.value = props.product || pending?.product || products[0]?.product || 'script'
    }
  } catch (e: any) { ElMessage.error(e.message) }
  loading.value = false
}
onMounted(() => load())
watch(() => props.lessonId, () => load())
defineExpose({ reload: () => load(true), viewDraft: () => { if (draftHasContent.value) view.value = 'draft' } })

async function onUpdated() {
  await load(true)
  emit('updated')
}

function openAction(kind: 'reject' | 'regen') {
  actionKind.value = kind
  rejectNote.value = ''
  regenMode.value = 'patch'
  actionOpen.value = true
}
// 右上角「⋯」收纳的次要操作
function onActionMenu(cmd: string) {
  if (cmd === 'regen') openAction('regen')
}

const single = computed(() => !!props.product)
const current = computed(() => data.value?.products.find((p: any) => p.product === active.value))
const draftAvailable = computed(() => current.value?.draft?.status === 'pending_review')
// 草稿有正文才算「可审核的新版本」：预约占位（draft_json=None）期间不算
const draftHasContent = computed(() => draftAvailable.value && !!current.value?.draft?.draft_json)
watch([active], () => { view.value = draftHasContent.value ? 'draft' : 'formal' })
// 新版本生成完成（占位 → 有内容）或草稿被处理时，自动切到对应视图
watch([draftAvailable, draftHasContent], ([avail, has]) => {
  if (avail && has) view.value = 'draft'
  else if (!avail) view.value = 'formal'
}, { immediate: true })

// ---------- 玩家端同款预览（shared 渲染器单一来源：审核所见即学生所见） ----------

// 当前视图内容：有在途草稿内容时看草稿，否则看正式版
const src = computed<any>(() => {
  const c = current.value
  if (!c) return null
  return view.value === 'draft' && draftAvailable.value ? (c.draft?.draft_json ?? null) : c.formal_json
})
const showIssues = computed(() => view.value === 'draft' && draftAvailable.value)
const viewHint = computed(() => {
  const c = current.value
  if (!c || draftAvailable.value) return ''
  if (c.status === 'approved') return '当前为正式版（用户可见）'
  if (c.status === 'generating') return '生成中，完成后进入待审核'
  if (c.status === 'pending_review') return c.formal_json ? '待审核：通过后对玩家可见' : '待审核'
  if (c.status === 'failed') return '生成失败，可重试'
  if (c.status === 'draft' && c.formal_json) return '已撤回，用户不可见；可恢复发布或发起重生成'
  return ''
})
const issues = computed<string[]>(() => {
  const s: any = src.value
  if (!s || !showIssues.value) return []
  // 技术性自动校准说明（如「指标 ban 自动校准 65→75」）审核人无需理解，不展示
  return [...(s.gate_issues || []), ...(s.review_marks || [])]
    .filter((m: string) => !String(m).includes('自动校准'))
})

// 当前视图内容：有在途草稿内容时看草稿，否则看正式版
const onApprove = async () => {
  if (busy.value) return
  busy.value = true
  try {
    await approveProduct(props.lessonId, active.value)
    ElMessage.success(`${PRODUCT_LABELS[active.value]} 已通过，草稿切换为正式版`)
    await onUpdated()
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}

const onReject = async () => {
  if (busy.value) return
  const note = rejectNote.value.trim()
  if (!note) { ElMessage.warning('驳回意见必填（将作为 AI 重写要求）'); return }
  busy.value = true
  try {
    const r = await rejectProduct(props.lessonId, active.value, note)
    ElMessage.success(`已驳回，意见回喂 AI 重新生成全新草稿（${r.engine}）`)
    rejectNote.value = ''
    actionOpen.value = false
    await onUpdated()
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}

const onRegenerate = async () => {
  if (busy.value) return
  const note = rejectNote.value.trim()  // 选填：不填按默认语义重做
  busy.value = true
  try {
    const r = await regenerateProduct(props.lessonId, active.value, note,
      active.value === 'content' ? 'rewrite' : regenMode.value)
    ElMessage.success(`已发起重生成（${r.engine}），旧版保持对用户可见`)
    rejectNote.value = ''
    actionOpen.value = false
    await onUpdated()
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}

const onWithdraw = async () => {
  if (busy.value) return
  try {
    await ElMessageBox.confirm('确认撤回？该产物将对用户立即隐藏（内容保留，可随时恢复）。', '撤回产物',
      { confirmButtonText: '撤回', cancelButtonText: '取消', type: 'warning' })
  } catch { return }
  busy.value = true
  try {
    await withdrawProduct(props.lessonId, active.value)
    ElMessage.success('已撤回，用户端立即不可见')
    await onUpdated()
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}

const onRestore = async () => {
  if (busy.value) return
  busy.value = true
  try {
    await restoreProduct(props.lessonId, active.value)
    ElMessage.success('已恢复发布，用户端重新可见')
    await onUpdated()
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}

const onTogglePublish = async () => {
  if (busy.value || !data.value?.any_approved) return
  const want = !data.value.is_published
  try {
    await ElMessageBox.confirm(
      want ? '确认上架？玩家门户将可见所有已通过审核的产物。' : '确认下架？门户立即不可见。', '上架/下架',
      { confirmButtonText: '确认', cancelButtonText: '取消' })
  } catch { return }
  busy.value = true
  try {
    await patchPublish(props.lessonId, want)
    data.value.is_published = want
    ElMessage.success(want ? '已上架，玩家门户可见（仅 approved 产物）' : '已下架，门户立即不可见')
    emit('updated')
  } catch (e: any) { ElMessage.error(e.message) }
  busy.value = false
}
</script>

<template>
  <div class="review-panel" v-loading="loading && !!data">
    <!-- 首次进入（无数据可显示）：骨架屏占位，替代「一块白色影子」式的空膜；
         已有内容时的刷新才走 v-loading 纸色薄遮罩 -->
    <div v-if="loading && !data" class="rp-skeleton" aria-hidden="true">
      <div class="sk-row">
        <span class="sk sk-tab"></span><span class="sk sk-tab"></span>
        <span class="sk sk-tab grow"></span>
      </div>
      <div class="sk-row">
        <span class="sk sk-bar"></span>
        <span class="sk sk-bar grow end"></span>
      </div>
      <div class="sk sk-block"></div>
      <span class="sk sk-line" style="width: 92%"></span>
      <span class="sk sk-line" style="width: 84%"></span>
      <span class="sk sk-line" style="width: 68%"></span>
    </div>
    <template v-else-if="data">
      <!-- 单产物嵌入模式：状态行（审核操作内嵌在产物自己的页面；深度探究状态下沉到观点，不显示产物级状态） -->
      <template v-if="single">
        <div class="rp-tabs" v-if="active !== 'inquiry'">
          <span class="rp-dot" :data-status="current?.status" style="font-size:13px">
            {{ PRODUCT_LABELS[active] }} ·
            {{ current?.status === 'pending_review' ? '待审核' : current?.status === 'approved' ? '已通过审核（用户可见）' : current?.status === 'generating' ? '生成中' : current?.status === 'failed' ? '生成失败（可重试）' : current?.status === 'draft' && current?.formal_json ? '已撤回（用户不可见）' : '未生成' }}
          </span>
        </div>
      </template>
      <!-- 聚合模式：产物 tab + 状态徽标 + 课题级上架单按钮（仅总览使用，产物独立页不出现） -->
      <div class="rp-tabs" v-else>
        <button v-for="p in data.products" :key="p.product" class="rp-tab"
          :class="{ active: active === p.product }" @click="active = p.product">
          {{ PRODUCT_LABELS[p.product] }}
          <span class="rp-dot" :data-status="p.status">
            {{ p.status === 'pending_review' ? '待审核' : p.status === 'approved' ? '✓' : p.status === 'generating' ? '生成中' : '—' }}
          </span>
        </button>
        <!-- 课题级上架单按钮：无任何产物 approved 时置灰（design D4） -->
        <button class="rp-pub" :disabled="!data.any_approved" :title="data.any_approved ? '' : '尚无任何产物通过审核，不可上架'"
          @click="onTogglePublish">
          {{ data.is_published ? '下架' : '上架' }}
        </button>
      </div>

      <!-- 顶部工具条：左侧内容视图切换，右上角统一放审核动作（四产物一致） -->
      <div class="rp-topbar" v-if="current && (active !== 'inquiry' || !src)">
        <div class="rp-viewbar">
          <template v-if="draftAvailable">
            <button :class="{ on: view === 'formal' }" @click="view = 'formal'">正式版（用户可见）</button>
            <button :class="{ on: view === 'draft' }" @click="view = 'draft'">● 草稿版（待审核）</button>
          </template>
          <span v-else-if="viewHint" class="rp-hint">{{ viewHint }}</span>
        </div>
        <div class="rp-actions">
          <template v-if="draftAvailable && current.draft.draft_json">
            <el-button size="small" :disabled="busy" @click="openAction('reject')">驳回…</el-button>
            <el-button size="small" type="primary" :disabled="busy" title="通过并切换为正式版" @click="onApprove">通过</el-button>
            <el-dropdown trigger="click" :disabled="busy" @command="onActionMenu">
              <button type="button" class="rp-more" :disabled="busy" aria-label="更多操作">⋯</button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="regen">重新生成…</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
          </template>
          <template v-else-if="current.status === 'pending_review' && current.formal_json">
            <el-button size="small" :disabled="busy" @click="openAction('regen')">重新生成…</el-button>
            <el-button size="small" type="primary" :disabled="busy" @click="onApprove">恢复发布</el-button>
          </template>
          <template v-else-if="current.status === 'approved'">
            <el-button size="small" plain :disabled="busy" @click="onWithdraw">撤回</el-button>
            <el-button size="small" :disabled="busy" @click="openAction('regen')">重新生成…</el-button>
          </template>
          <template v-else-if="current.status === 'draft' && current.formal_json">
            <el-button size="small" :disabled="busy" @click="openAction('regen')">重新生成…</el-button>
            <el-button size="small" type="primary" :disabled="busy" @click="onRestore">恢复发布</el-button>
          </template>
          <!-- 生成失败：重试入口统一在进度条内，顶部不再放第二个按钮 -->
        </div>
      </div>
      <p class="rp-feedback" v-if="current?.draft?.feedback_note">上次驳回意见：{{ current.draft.feedback_note }}</p>

      <!-- AI 审核意见（仅草稿）：人工定夺参考 -->
      <div class="rp-issues" v-if="issues.length && active !== 'inquiry'">⚠ AI 审核意见：{{ issues.join('；') }}</div>

      <!-- 玩家端同款预览（shared 渲染器单一来源：审核所见即学生所见） -->
      <div class="rp-preview-tip" v-if="active !== 'inquiry' && src">
        玩家端预览 ·
        {{ active === 'content' ? '点击左右区域翻屏'
          : active === 'sandbox' ? '点击选项推演，可重开看多结局'
          : '选择角色后逐幕推演' }}
      </div>
      <div class="rp-player" :class="`rp-player-${active}`" v-if="active === 'inquiry' || src">
        <template v-if="active === 'inquiry'">
          <InquiryStudio :lesson-id="lessonId" :pkg="src" :status="current?.status" @updated="onUpdated" />
        </template>
        <template v-else-if="active === 'content' && src">
          <LessonRenderer :lesson="src" :keyboard="false" />
        </template>
        <template v-else-if="active === 'sandbox' && src">
          <SandboxBoard :data="src" :keyboard="false" preview />
        </template>
        <template v-else-if="active === 'script' && src">
          <ScriptPlayer :script="src" />
        </template>
      </div>

      <el-dialog v-model="actionOpen"
        :title="actionKind === 'reject' ? '驳回并重新生成' : '重新生成'"
        width="520px" append-to-body>
        <el-radio-group v-if="patchable && actionKind === 'regen'" v-model="regenMode"
          style="margin-bottom:12px">
          <el-radio value="patch">局部调整</el-radio>
          <el-radio value="rewrite">重新生成</el-radio>
        </el-radio-group>
        <p v-if="patchable && actionKind === 'regen'" class="rp-hint" style="margin:0 0 10px">
          {{ regenHint }}
        </p>
        <el-input v-model="rejectNote" type="textarea" :rows="5" maxlength="300" show-word-limit
          :placeholder="actionKind === 'reject'
            ? '驳回意见（必填）：说明哪里不行、希望怎么改，将作为最高优先级指令回喂 AI'
            : '修改指令（选填）：填了会作为全局提示词贯穿本次生成的每个环节；不填按默认方式重做'" />
        <p class="rs" style="margin-top:10px">
          本次指令将作为全局约束贯穿整条流水线；史实、安全、引用与格式红线不变。
        </p>
        <template #footer>
          <el-button @click="actionOpen = false" :disabled="busy">取消</el-button>
          <el-button type="primary" :loading="busy" @click="actionKind === 'reject' ? onReject() : onRegenerate()">
            {{ actionKind === 'reject' ? '确认驳回' : '生成' }}
          </el-button>
        </template>
      </el-dialog>
    </template>
  </div>
</template>

<style scoped>
.review-panel { min-height: 320px }
/* 首载骨架屏：纸面质感占位（shimmer），替代 Element 白膜盖空板的「白色影子」 */
.rp-skeleton { display: flex; flex-direction: column; gap: 14px; padding: 18px 4px; }
.sk-row { display: flex; gap: 10px; align-items: center; }
.sk { display: inline-block; border-radius: 6px; background: linear-gradient(100deg, #efeadd 40%, #f7f3ea 50%, #efeadd 60%); background-size: 200% 100%; animation: sk-shimmer 1.4s ease-in-out infinite; }
.sk-tab { width: 88px; height: 28px; }
.sk-tab.grow { flex: none; width: 120px; margin-left: auto; }
.sk-bar { width: 140px; height: 24px; }
.sk-bar.grow { flex: 1; max-width: 46%; }
.sk-bar.end { margin-left: auto; }
.sk-block { height: 180px; border-radius: 8px; }
.sk-line { height: 14px; }
@keyframes sk-shimmer { 0% { background-position: 120% 0; } 100% { background-position: -80% 0; } }
@media (prefers-reduced-motion: reduce) { .sk { animation: none; } }
.rp-tabs { display: flex; gap: 8px; align-items: center; flex-wrap: wrap }
.rp-tab { border: 1px solid #dcdfe6; background: #fff; border-radius: 6px; padding: 6px 10px; cursor: pointer }
.rp-tab.active { border-color: var(--el-color-primary); color: var(--el-color-primary) }
.rp-dot { font-size: 12px; margin-left: 4px; color: #909399 }
.rp-dot[data-status="pending_review"] { color: #e6a23c }
.rp-dot[data-status="approved"] { color: #67c23a }
.rp-pub { margin-left: auto; border: 1px solid #dcdfe6; background: #f5f7fa; border-radius: 6px; padding: 6px 14px; cursor: pointer }
.rp-pub:disabled { opacity: .45; cursor: not-allowed }
.rp-viewbar { display: flex; gap: 8px; align-items: center; margin: 12px 0 8px; flex-wrap: wrap }
.rp-viewbar button { border: 1px solid #dcdfe6; background: #fff; border-radius: 4px; padding: 3px 8px; font-size: 12px; cursor: pointer }
.rp-viewbar button.on { border-color: var(--el-color-primary); color: var(--el-color-primary) }
.rp-hint { font-size: 12px; color: #909399 }
.rp-topbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px;
  flex-wrap: wrap; margin: 10px 0 4px }
.rp-topbar .rp-viewbar { margin: 0; flex: 1; min-width: 0 }
.rp-feedback { font-size: 12px; color: #e6a23c; margin: 2px 0 6px; line-height: 1.6 }
.rp-issues { background: #fdf6ec; border: 1px solid #faecd8; color: #b88230; border-radius: 4px;
  padding: 8px 12px; margin: 8px 0; font-size: 13px; line-height: 1.7 }
.rp-preview-tip { font-size: 12px; color: #909399; margin: 10px 0 4px }
.rp-player { border: 1px solid #2a241c; border-radius: 8px; overflow: hidden; margin: 8px 0 14px; background: #17140f }
.rp-player-content { height: 72vh }
.rp-player-content :deep(.deck) { height: 100% }
.rp-player-sandbox { height: auto; background: var(--bg, #f4f0e6) }
/* 预览内让地图按画布比例撑满宽度、不再被下方选项卡挤压（否则等比缩小后文字过小） */
.rp-player-sandbox :deep(.sb) { height: auto }
.rp-player-sandbox :deep(.sb-main) { min-height: 0 }
.rp-player-sandbox :deep(.sb-board svg) { width: 100%; height: auto; flex: none }
.rp-player-script { height: 72vh; overflow-y: auto; padding: 4px 16px 24px }
.rp-player-script :deep(.sp) { min-height: 100% }
.rp-player-inquiry { border: none; background: transparent; display: grid; gap: 12px; overflow: visible }
.rp-pkg { background: #f8f9fb; border: 1px solid #ebeef5; border-radius: 6px; padding: 14px 16px; line-height: 1.7 }
.rp-pkg :deep(h3.rh) { margin: 0 0 6px; font-size: 16px; color: #303133 }
.rp-pkg :deep(.rs) { margin: 4px 0; font-size: 12px; color: #909399 }
.rp-pkg :deep(.rsec) { margin: 14px 0; padding-top: 10px; border-top: 1px dashed #ebeef5 }
.rp-pkg :deep(.rsec-t) { font-weight: 600; color: #303133; margin-bottom: 6px; font-size: 14px }
.rp-pkg :deep(.rli) { margin: 4px 0; font-size: 13px; color: #606266 }
.rp-pkg :deep(.rtag) { display: inline-block; font-size: 11px; color: #909399; background: #f0f2f5;
  border-radius: 3px; padding: 0 6px; margin-right: 8px; vertical-align: 1px }
.rp-pkg :deep(.rtag:empty) { display: none }
.rp-actions { display: flex; gap: 8px; align-items: center; justify-content: flex-end; flex-wrap: wrap }
.rp-more { width: 32px; height: 32px; border: 1px solid #dcdfe6; background: #fff; border-radius: 4px;
  color: #606266; font-size: 16px; line-height: 1; cursor: pointer; display: inline-flex;
  align-items: center; justify-content: center; }
.rp-more:hover:not(:disabled) { border-color: var(--el-color-primary); color: var(--el-color-primary); }
.rp-more:disabled { opacity: .5; cursor: not-allowed; }
.rp-note-input { margin-bottom: 8px }
</style>
