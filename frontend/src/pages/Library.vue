<script setup lang="ts">
// 课件库页：/lessons?q=<查询>
// 列表只做「状态总览」——四产物点阵 + 通过计数 + 上架开关 + 进入工作台；
// 生成/审核/撤回/重新生成等全部操作收敛到课件工作台（/workbench?lesson=）。
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { deleteLesson, listLessons, patchLesson, patchPublish } from '../api'
import { DYNASTIES, dynastyLabel } from '@xueban/shared'

const route = useRoute()
const router = useRouter()

const error = ref('')
const libMsg = ref('')
const lessons = ref<any[]>([])
const libLoading = ref(true)
const libTruncated = ref(false)

// 前端切片分页 + 标准查询：标题 / 时间范围
const libPage = ref(1)
const libSize = ref(10)
const libFilter = ref('')
const libRange = ref<[string, string] | null>(null)
const filteredLessons = computed(() => {
  const q = libFilter.value.trim()
  const [start, end] = libRange.value || ['', '']
  return lessons.value.filter((l) => {
    if (q && !l.topic.includes(q)) return false
    const d = localDate(l.created_at || '')
    if (start && d < start) return false
    if (end && d > end) return false
    return true
  })
})
const pagedLessons = computed(() => filteredLessons.value.slice((libPage.value - 1) * libSize.value, libPage.value * libSize.value))
watch([libSize, libFilter, libRange], () => { libPage.value = 1 })
const resetLibQuery = () => { libFilter.value = ''; libRange.value = null; libPage.value = 1 }

async function loadLibrary() {
  libLoading.value = true
  error.value = ''
  try {
    const r = await listLessons()
    lessons.value = r.lessons
    libTruncated.value = r.truncated
    libPage.value = 1
  } catch (e: any) { error.value = e.message }
  libLoading.value = false
}

// timestamptz 返回 UTC ISO——必须按本地时区渲染
const fmtTime = (iso: string) => iso
  ? new Date(iso).toLocaleString('zh-CN', { year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false })
  : ''
const localDate = (iso: string) => iso ? new Date(iso).toLocaleDateString('sv-SE') : ''
const openWorkbench = (id: string) => router.push({ path: '/workbench', query: { lesson: id } })

// 四产物状态点阵（状态 → 点色，与工作台徽标同源）
const P_DOTS: [string, string][] = [
  ['课前导读', 'status'], ['沙盘演练', 'sandbox_status'], ['剧本杀', 'script_status'], ['深度探究', 'inquiry_status'],
]
function dotKind(v: string) {
  if (v === 'approved') return 'ok'
  if (v === 'pending_review') return 'pend'
  if (v === 'generating') return 'gen'
  if (v === 'failed') return 'fail'
  return 'none'
}
const approvedCount = (l: any) =>
  typeof l.approved_count === 'number' ? l.approved_count
    : P_DOTS.filter(([, f]) => (l[f] || '') === 'approved').length

// 编辑课件：名称 + 描述 + 朝代归类一次保存
const editOpen = ref(false)
const editId = ref('')
const editTopic = ref('')
const editDesc = ref('')
const editDynasty = ref('')
function onEdit(l: { id: string; topic: string; description?: string; dynasty?: string }) {
  editId.value = l.id
  editTopic.value = l.topic
  editDesc.value = l.description || ''
  editDynasty.value = l.dynasty || ''
  editOpen.value = true
}
async function saveEdit() {
  if (!editTopic.value.trim()) { ElMessage.warning('课题名不能为空'); return }
  try {
    await patchLesson(editId.value, { topic: editTopic.value.trim(), description: editDesc.value.trim(), dynasty: editDynasty.value })
    editOpen.value = false
    await loadLibrary()
    libMsg.value = '已保存'
  } catch (e: any) { error.value = e.message }
}

async function onDelete(id: string, topic: string) {
  error.value = ''; libMsg.value = ''
  try {
    await ElMessageBox.confirm(`确定删除「${topic}」？删除后不可恢复。`, '删除课件', { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
  } catch { return }
  try {
    await deleteLesson(id)
    await loadLibrary()
  } catch (e: any) { error.value = e.message }
}

// 上架/下架（≥1 产物 approved 才可上架，服务端同守卫）
async function onTogglePublish(l: { id: string; is_published?: boolean; topic: string }) {
  const want = !l.is_published
  if (!want) {
    try {
      await ElMessageBox.confirm('下架后玩家门户立即不可见，确认下架？', '下架课件',
        { type: 'warning', confirmButtonText: '下架', cancelButtonText: '取消' })
    } catch { return }
  }
  error.value = ''; libMsg.value = ''
  try {
    await patchPublish(l.id, want)
    const row = lessons.value.find((x) => x.id === l.id)
    if (row) row.is_published = want
    libMsg.value = want ? `「${l.topic}」已上架，玩家门户可见` : `「${l.topic}」已下架，门户立即不可见`
  } catch (e: any) { error.value = e.message }
}

// 体验卷标记（spec: add-anon-trial-entitlement D1）：匿名仅可玩体验卷，其余课件封印；
// 仅已上架课件可设（服务端同守卫）；建议每期勾选 2 卷（仅提示，不强制，后端无数量限制）。
// 注意：el-switch 必须用受控 :model-value（不能用 v-model）——v-model 会先翻转本地值，
// 导致 @change 里算出的目标态取反、开关总被还原（无法勾选也无法反勾选）
async function onToggleTrial(l: any) {
  const want = !l.is_trial // 以服务端真实值为基准
  error.value = ''; libMsg.value = ''
  try {
    await patchLesson(l.id, { is_trial: want })
    l.is_trial = want
    libMsg.value = want
      ? `「${l.topic}」已设为本期体验卷，匿名用户可免登录游玩（建议每期 2 卷）`
      : `「${l.topic}」已取消体验卷，匿名用户将不可进入`
  } catch (e: any) {
    error.value = e.message
    l.is_trial = !want  // 回滚开关视觉态
  }
}

onMounted(() => {
  libFilter.value = (route.query.q as string) || ''
  void loadLibrary()
})
watch(() => route.query.q, (q) => { if (route.path === '/lessons') libFilter.value = (q as string) || '' })
</script>

<template>
  <section class="step wide">
    <h2 class="step-title">课件库 <small>（{{ filteredLessons.length }} 篇）</small></h2>

    <div class="lib-toolbar">
      <el-input v-model="libFilter" size="default" placeholder="按标题查询…" clearable class="lib-filter" @input="libPage = 1" />
      <el-date-picker v-model="libRange" size="default" type="daterange" value-format="YYYY-MM-DD"
        start-placeholder="开始日期" end-placeholder="结束日期" class="lib-range" @change="libPage = 1" />
      <el-button size="default" @click="resetLibQuery">重置</el-button>
    </div>
    <p class="done-note" v-if="libLoading">加载中…</p>

    <div class="lib">
      <table class="lib-table" v-if="!libLoading">
        <thead>
          <tr><th>课题</th><th>状态</th><th>创建时间</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="l in pagedLessons" :key="l.id" :data-status="l.status">
            <td class="lib-main">
              <span class="lib-topic" @click="openWorkbench(l.id)">{{ l.topic }}</span>
              <span v-if="l.dynasty" class="lib-dynasty">{{ dynastyLabel(l.dynasty) }}</span>
              <span class="lib-desc-text" :class="{ empty: !l.description }" :title="l.description || ''">
                {{ l.description || '未填写描述' }}
              </span>
            </td>
            <td>
              <div class="dots">
                <span class="dot-item" v-for="[label, field] in P_DOTS" :key="field"
                  :title="`${label}：${dotKind(l[field] || '') === 'ok' ? '已通过' : dotKind(l[field] || '') === 'pend' ? '待审核' : dotKind(l[field] || '') === 'gen' ? '生成中' : dotKind(l[field] || '') === 'fail' ? '生成失败' : '未生成'}`">
                  <i class="dot" :data-k="dotKind(l[field] || '')"></i>{{ label.replace('课前导读', '导读').replace('沙盘演练', '沙盘').replace('剧本杀', '剧本').replace('深度探究', '探究') }}
                </span>
              </div>
              <span class="dots-count" :class="{ zero: !approvedCount(l) }">{{ approvedCount(l) }}/4 已通过</span>
            </td>
            <td class="lib-time">{{ fmtTime(l.created_at) }}</td>
            <td class="lib-ops">
              <span class="trial-cell" :title="l.is_published ? '匿名用户可免登录游玩该课件；建议每期勾选 2 卷' : '仅已上架课件可设为体验卷'">
                <el-switch :model-value="l.is_trial" :disabled="!l.is_published" size="small" @change="onToggleTrial(l)" />
                <span class="trial-label">体验卷</span>
              </span>
              <span :title="approvedCount(l) ? '' : '尚无任何产物通过审核，不可上架'">
                <button class="regen pub-btn" :disabled="!approvedCount(l)" @click="onTogglePublish(l)">
                  {{ l.is_published ? '下架' : '上架' }}
                </button>
              </span>
              <button class="regen" @click="openWorkbench(l.id)">工作台</button>
              <button class="regen" @click="onEdit(l)">编辑</button>
              <button v-if="l.status !== 'generating'" class="regen del" @click="onDelete(l.id, l.topic)">删除</button>
            </td>
          </tr>
        </tbody>
      </table>
      <p class="done-note" v-if="!libLoading && !filteredLessons.length">没有匹配「{{ libFilter.trim() }}」的课件</p>
      <p class="done-note" v-if="libTruncated">仅显示最近 50 条</p>
      <div class="lib-pager" v-if="filteredLessons.length">
        <el-pagination v-model:current-page="libPage" v-model:page-size="libSize" :page-sizes="[5, 10, 20, 50]"
          :total="filteredLessons.length" layout="total, sizes, prev, pager, next" background />
      </div>

      <!-- 编辑课件：名称 + 描述 + 朝代归类一次保存 -->
      <el-dialog v-model="editOpen" title="编辑课件" width="480px">
        <el-input v-model="editTopic" placeholder="课题名" />
        <el-input v-model="editDesc" type="textarea" :rows="3" maxlength="300" show-word-limit
          placeholder="主题描述（门户卡片与详情页的介绍文字，留空清除）" style="margin-top: 10px" />
        <el-select v-model="editDynasty" placeholder="自动归类" clearable style="margin-top: 10px; width: 100%">
          <template #header>
            <span style="font-size: 12px; color: var(--ink3)">所属朝代（门户筛选轴；不选则按时代信息自动归类）</span>
          </template>
          <el-option v-for="d in DYNASTIES" :key="d.id" :label="`${d.group} · ${d.label}`" :value="d.id" />
        </el-select>
        <template #footer>
          <el-button @click="editOpen = false">取消</el-button>
          <el-button type="primary" @click="saveEdit">保存</el-button>
        </template>
      </el-dialog>
      <p class="err" v-if="error">{{ error }}</p>
      <p class="done-note" v-if="libMsg">{{ libMsg }}</p>
    </div>
  </section>
</template>

<style scoped>
/* 体验卷开关列（add-anon-trial-entitlement）：追加项，不动既有单元格样式 */
.trial-cell { display: inline-flex; align-items: center; gap: 4px; margin-right: 10px; vertical-align: middle; }
.trial-label { font-size: var(--text-xs); color: var(--ink3); white-space: nowrap; }
.dots { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 2px; }
.dot-item { display: inline-flex; align-items: center; gap: 4px; font-size: var(--text-xs); color: var(--ink3); }
.dot { width: 7px; height: 7px; border-radius: 999px; display: inline-block; background: var(--line2); }
.dot[data-k="ok"] { background: var(--success, #2f7a4f); }
.dot[data-k="pend"] { background: var(--gold); }
.dot[data-k="gen"] { background: var(--primary); animation: blink 1.2s ease-in-out infinite alternate; }
.dot[data-k="fail"] { background: var(--primary); }
@keyframes blink { from { opacity: .35; } to { opacity: 1; } }
.dots-count { font-size: var(--text-xs); color: var(--success, #2f7a4f); }
.dots-count.zero { color: var(--ink3); }
</style>
