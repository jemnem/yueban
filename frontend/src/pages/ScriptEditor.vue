<script setup lang="ts">
/** 剧本编辑器（替代画布，spec: add-script-branch-canvas 的 UI 简化版）：
 * 文档式表单——按角色分节，幕=可编辑剧情卡，选择=行内编辑（文字/史料推演标/命运/后果文案/去向）。
 * 校准与播放语义全部复用 shared/engine 与后端校验（goto 契约、正史路径 fail-closed 不变）。
 * 保存 = 整体回写 + 全套校验 + 回到 pending_review 重新过审（D5）。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave, useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { actId, branchIssues, myActsOf, type ScriptAct, type ScriptChoice } from '../shared/engine'
import { draftScriptAct, getScript, listLessonSources, reviewScript, saveScriptCanvas } from '../api'

const route = useRoute()
const router = useRouter()
const lessonId = ref(route.query.lesson as string || '')

const status = ref('')
const script = ref<any>(null)
const baseUpdatedAt = ref('')
const scriptVersion = ref<number | null>(null)  // 画布乐观锁版本号（保存成功后回填，冲突检测持续有效）
const err = ref('')
const dirty = ref(false)
const saveError = ref<string[]>([])
const saving = ref(false)
let rerunTimer: ReturnType<typeof setInterval> | null = null

const sources = ref<any[]>([])  // 引用抽查用：素材标题/权威/链接
const chars = computed(() => script.value?.characters || [])
const endingsOf = (cid: string) => (script.value?.endings || []).filter((e: any) => e.character_id === cid)
const actsOf = (cid: string) => myActsOf(script.value!, cid)
const check = computed(() => (script.value ? branchIssues(script.value) : { issues: [], warnings: [] }))
const draftKey = () => `se_draft_${lessonId.value}`
function clearDraft() { try { localStorage.removeItem(draftKey()) } catch { /* 忽略 */ } }
const markDirty = () => {
  dirty.value = true
  // 本地草稿兜底：401 硬跳转/崩溃/误关页时编辑内容可从 localStorage 恢复（内容 ~10KB，同步写无压力）
  try { if (script.value) localStorage.setItem(draftKey(), JSON.stringify(script.value)) } catch { /* 私密模式静默 */ }
}
const cmpOpen = ref<Record<string, boolean>>({})
const toggleCmp = (cid: string) => { cmpOpen.value = { ...cmpOpen.value, [cid]: !cmpOpen.value[cid] } }

const branchOf = (a: ScriptAct, i: number) => (script.value?.branches || {})[`${a.character_id}:${a.no}:${i}`] || ''
const setBranch = (a: ScriptAct, i: number, v: string) => {
  script.value.branches = { ...(script.value.branches || {}), [`${a.character_id}:${a.no}:${i}`]: v }
  markDirty()
}
const setFate = (o: ScriptChoice, v: number | undefined) => {
  o.deltas = { fate: typeof v === 'number' ? v : 0 }
  markDirty()
}
const setGoto = (o: ScriptChoice, v: string) => {
  if (v) o.goto = v
  else delete o.goto
  markDirty()
}
// 引用抽查：复制素材链接（浏览器自行核验史料真实性——原审核页核心价值）
async function copyLink(url: string) {
  if (!url) return
  try { await navigator.clipboard.writeText(url) } catch {
    const ta = document.createElement('textarea')
    ta.value = url; document.body.appendChild(ta); ta.select()
    document.execCommand('copy'); ta.remove()
  }
  ElMessage.success('链接已复制，可在浏览器打开核验')
}
const srcOf = (si: number) => (sources.value || [])[si]
const authLabel = (n: number) => ['', '低', '中', '高', '超'][n] ?? '低'

// 去向下拉：同角色线内各幕 + 本角色结局池（教学剧本不需要跨线跳转，UI 不提供）
const gotoOptions = (cid: string) => [
  { group: '进入某幕', items: actsOf(cid).map((a) => ({ v: actId(a), t: `第${a.no}幕 ${a.title || a.scene?.slice(0, 10) || ''}` })) },
  { group: '提前进入结局', items: endingsOf(cid).map((e: any) => ({ v: `ending:${e.id}`, t: `${e.title}${e.real ? '（史实）' : ''}` })) },
]
const gotoLabel = (o: ScriptChoice, cid: string): string => {
  const g = (o.goto || '').trim()
  if (!g) return '下一幕（缺省）'
  if (g.startsWith('ending:')) {
    const e = endingsOf(cid).find((x: any) => x.id === g.slice(7))
    return `提前终局「${e?.title || g.slice(7)}」`
  }
  const t = actsOf(cid).find((x) => actId(x) === g)
  return `跳到第${t?.no ?? '?'}幕`
}

// 走向总览（文字版流程图）：主干 + 显式分支一览
function flowSummary(cid: string): string {
  const s = script.value!
  const seq = actsOf(cid)
  if (!seq.length) return ''
  const hasDefault = (a: ScriptAct) => (a.choices || []).some((o) => !(o.goto || '').trim())
  const parts: string[] = []
  const seen = new Set<string>()
  let cur: ScriptAct | undefined = seq[0]
  while (cur) {
    const a: ScriptAct = cur
    if (seen.has(actId(a))) break
    seen.add(actId(a))
    parts.push(`第${a.no}幕`)
    const k = seq.findIndex((x) => actId(x) === actId(a))
    const next: ScriptAct | undefined = hasDefault(a) && k + 1 < seq.length ? seq[k + 1] : undefined
    if (!next) { parts.push(' → 命运结算'); break }
    const seals = (a.choices || []).filter((o) => !(o.goto || '').trim()).map((o) => o.seal).filter(Boolean)
    parts.push(` ─(${seals.join('/')})→ `)
    cur = next
  }
  const gotos: string[] = []
  for (const a of seq) for (const o of a.choices || []) {
    const g = (o.goto || '').trim()
    if (!g) continue
    if (g.startsWith('ending:')) {
      const e = (s.endings || []).find((x: any) => x.id === g.slice(7))
      gotos.push(`${o.seal ? o.seal + '→' : ''}提前终局「${e?.title || g.slice(7)}」`)
    } else {
      const t = seq.find((x) => actId(x) === g)
      if (t) gotos.push(`${o.seal ? o.seal + '→' : ''}跳第${t.no}幕`)
    }
  }
  return parts.join('') + (gotos.length ? '　｜　分支：' + gotos.join('　') : '')
}

// 幕是否在默认主干上（主干幕不可删除，分支幕可删）
function isSpine(a: ScriptAct): boolean {
  const seq = actsOf(a.character_id)
  const hasDefault = (x: ScriptAct) => (x.choices || []).some((o) => !(o.goto || '').trim())
  const seen = new Set<string>()
  let cur: ScriptAct | undefined = seq[0]
  while (cur) {
    const x: ScriptAct = cur
    if (seen.has(actId(x))) break
    seen.add(actId(x))
    if (actId(x) === actId(a)) return true
    const k = seq.findIndex((y) => actId(y) === actId(x))
    cur = hasDefault(x) && k + 1 < seq.length ? seq[k + 1] : undefined
  }
  return false
}

// 校验问题点击 → 滚动到对应幕（issue 文本里含幕 id，反查定位）
function jumpTo(issue: string) {
  const acts = script.value?.acts || []
  const hit = acts.find((a: ScriptAct) => issue.includes(actId(a)))
  if (!hit) return
  document.getElementById(`act-${actId(hit)}`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

// 删除分支幕（仅限不在主干上的幕）：指向它的选择恢复缺省
function removeAct(a: ScriptAct) {
  ElMessageBox.confirm(`删除分支幕「${a.title || `第${a.no}幕`}」？指向它的选择将恢复缺省去向。`, '删除分支幕', { type: 'warning' })
    .then(() => {
      const aid = actId(a)
      script.value.acts = (script.value.acts || []).filter((x: ScriptAct) => actId(x) !== aid)
      for (const x of script.value.acts || []) for (const o of x.choices || []) if ((o.goto || '').trim() === aid) delete o.goto
      const br = { ...(script.value.branches || {}) }
      for (const k of Object.keys(br)) if (k.startsWith(`${a.character_id}:${a.no}:`)) delete br[k]
      script.value.branches = br
      markDirty()
    }).catch(() => {})
}

// ---------- AI 分支幕草案（D2）：挂在某选择后 ----------
const draftFor = ref<{ actId: string; idx: number } | null>(null)
const draftOpen = ref(false)
const draftIntent = ref('')
const drafting = ref(false)
const draft = ref<any>(null)
const draftNo = ref(0)
const draftId = ref('')
const draftForLabel = computed(() => {
  if (!draftFor.value) return ''
  const a = (script.value?.acts || []).find((x: ScriptAct) => actId(x) === draftFor.value!.actId)
  return a ? `第${a.no}幕「${a.choices?.[draftFor.value.idx]?.label || ''}」` : ''
})

function openDraft(act: ScriptAct, idx: number) {
  draftFor.value = { actId: actId(act), idx }
  draftIntent.value = ''
  draft.value = null
  draftOpen.value = true
}
async function genDraft() {
  if (!draftFor.value || !draftIntent.value.trim()) return
  drafting.value = true
  try {
    const r = await draftScriptAct(lessonId.value, draftFor.value.actId, draftIntent.value.trim())
    draft.value = r.draft
    draftNo.value = r.suggested_no
    draftId.value = r.suggested_id
  } catch (e: any) { ElMessage.error(e.message) }
  drafting.value = false
}
function insertDraft() {
  if (!script.value || !draft.value || !draftFor.value) return
  const src = (script.value.acts || []).find((x: ScriptAct) => actId(x) === draftFor.value!.actId)
  if (!src) return
  const cid = src.character_id
  const act: ScriptAct = {
    id: draftId.value, character_id: cid, no: draftNo.value,
    title: draft.value.title, scene: draft.value.scene, anchor_year: draft.value.anchor_year,
    choices: draft.value.choices,
  }
  script.value.acts = [...(script.value.acts || []), act]
  const br = { ...(script.value.branches || {}) }
  draft.value.choices.forEach((_: ScriptChoice, i: number) => { br[`${cid}:${draftNo.value}:${i}`] = draft.value.branches[String(i)] })
  script.value.branches = br
  src.choices[draftFor.value.idx].goto = draftId.value
  draftOpen.value = false
  markDirty()
  ElMessage.success('分支幕已插入——记得点「保存并送审」才会真正生效')
}

// ---------- 打回 AI 重跑（仅 AI 初稿；带整改意见回喂，重跑期间轮询） ----------
const rerunning = ref(false)
async function rerun() {
  if (status.value !== 'pending_review') return
  if (dirty.value) {  // 打回会触发 load() 整稿覆盖——未保存修改必须先确认（P1：此前绕过路由守卫静默丢弃）
    try {
      await ElMessageBox.confirm('有未保存的修改，打回重跑将丢弃。确定继续？', '未保存的修改', { type: 'warning', confirmButtonText: '丢弃并打回', cancelButtonText: '取消' })
    } catch { return }
  }
  try {
    const { value } = await ElMessageBox.prompt('打回时必填整改意见（将回喂 AI 重新生成，仅一次机会）', '打回 AI 重跑', {
      inputPlaceholder: '如：第2幕推演选项不符合当时史境；台词不要现代化', inputValidator: (v: string) => !!v.trim() || '整改意见不能为空',
      type: 'warning',
    })
    rerunning.value = true
    const r = await reviewScript(lessonId.value, 'reject', value.trim())  // 统一走 api.ts（凭证注入 + 401 处理 + r.ok 检查）
    if (r.status !== 'generating') { ElMessage.error('打回失败：' + (r.detail || r.status)); rerunning.value = false; return }
    ElMessage.success('AI 重跑中…（完成后回到编辑器，通读后再发布）')
    // 轮询到 pending_review/failed（重跑约 2 分钟）；定时器入 ref，卸载必清
    rerunTimer = setInterval(async () => {
      const d = await getScript(lessonId.value).catch(() => null)
      if (!d) return
      if (d.status === 'generating') return
      stopRerunPolling()
      rerunning.value = false
      if (d.status === 'pending_review') { ElMessage.success('AI 重跑完成，请通读后发布'); await load() }
      else { status.value = d.status; err.value = d.status === 'failed' ? 'AI 重跑失败：请查看生成错误' : err.value }
    }, 3000)
  } catch (e: any) {
    if (e?.message && e.message !== 'cancel') { ElMessage.error('打回失败：' + e.message) }  // reviewScript 抛错（含 401 踢回登录）
    /* 取消输入静默 */
  }
}
function stopRerunPolling() {
  if (rerunTimer) { clearInterval(rerunTimer); rerunTimer = null }
}

// ---------- 加载 + 保存（D5）----------
async function load() {
  try {
    const d = await getScript(lessonId.value)
    status.value = d.status
    script.value = d.script
    baseUpdatedAt.value = d.updated_at || ''
    scriptVersion.value = typeof d.script_version === 'number' ? d.script_version : null
    try { sources.value = (await listLessonSources(lessonId.value)).candidates } catch { /* 引用抽查缺失不阻塞 */ }
    dirty.value = false
    saveError.value = []
    // 本地草稿恢复（401 硬跳转/崩溃后重进页面的兜底）
    let draft: string | null = null
    try { draft = localStorage.getItem(draftKey()) } catch { /* 私密模式 */ }
    if (draft && d.script && !dirty.value) {
      ElMessageBox.confirm('检测到未保存的本地草稿（可能来自上次会话中断），是否恢复？', '本地草稿', { type: 'warning', confirmButtonText: '恢复草稿', cancelButtonText: '丢弃' })
        .then(() => { script.value = JSON.parse(draft!); dirty.value = true })
        .catch(clearDraft)
    }
    if (!d.script || !['ready', 'pending_review', 'failed'].includes(d.status)) {
      err.value = '剧本编辑器仅可编辑 ready / pending_review 的剧本'
    } else if (d.status === 'failed') {
      status.value = 'failed'  // 上次定稿可编辑恢复；保存即发布
    }
  } catch (e: any) { err.value = e.message }
}
onMounted(load)

// 未保存守卫：返回/路由离开/刷新关页三路都不静默丢稿（P1 修复批次）
onBeforeRouteLeave(async () => {
  if (!dirty.value) return true
  try {
    await ElMessageBox.confirm('有未保存的修改，离开将全部丢弃。确定离开？', '未保存的修改', { type: 'warning', confirmButtonText: '丢弃并离开', cancelButtonText: '留在此页' })
    clearDraft()  // 用户明确放弃：本地草稿一并清除
    return true
  } catch { return false }
})
const onUnload = (e: BeforeUnloadEvent) => {
  if (dirty.value) { e.preventDefault(); e.returnValue = '' }
}
window.addEventListener('beforeunload', onUnload)
onBeforeUnmount(() => {
  window.removeEventListener('beforeunload', onUnload)
  stopRerunPolling()
})

function back() { router.push({ path: '/script', query: { lesson: lessonId.value } }) }

async function save() {
  if (!script.value) return
  const c = branchIssues(script.value)
  if (c.issues.length) { ElMessage.error(`校验未通过：${c.issues[0]}`); return }
  saving.value = true
  const snapshot = JSON.stringify(script.value)  // 保存开始时的内容快照
  try {
    const r = await saveScriptCanvas(lessonId.value, JSON.parse(JSON.stringify(script.value)), baseUpdatedAt.value || undefined, scriptVersion.value)
    status.value = r.status
    // 版本号回填：冲突检测在后续每次保存持续有效（旧实现清空后第二次保存起静默 last-write-wins）
    scriptVersion.value = typeof r.script_version === 'number' ? r.script_version : scriptVersion.value
    baseUpdatedAt.value = ''
    // 仅当请求在途期间内容未再变化才清 dirty（P1 时序洞：在途打字的新编辑必须保持"未保存"标记）
    if (JSON.stringify(script.value) === snapshot) { dirty.value = false; clearDraft() }
    saveError.value = []
    ElMessage.success('已发布：剧本定稿为可游玩状态' + (r.warnings?.length ? `（警告：${r.warnings[0]}）` : ''))
  } catch (e: any) {
    if (e.conflict) {
      await ElMessageBox.confirm('剧本已被其他操作更新，刷新将丢弃当前未保存的修改。', '并发冲突', { type: 'warning' })
        .then(load).catch(() => {})
    } else {
      saveError.value = e.issues?.length ? e.issues : [e.message || '保存失败']
      ElMessage.error('保存未生效：' + saveError.value[0])
    }
  }
  saving.value = false
}
</script>

<template>
  <div class="se">
    <header class="se-head">
      <h2>剧本编辑 <small>{{ script?.meta?.title }} · {{ status === 'pending_review' ? 'AI 初稿待过目（通读修改后保存并发布）' : status }}</small></h2>
      <div class="se-spacer"></div>
      <span v-if="dirty" class="se-dirty">● 有未保存的修改（不保存不会生效）</span>
      <span class="se-check" :data-ok="!check.issues.length">
        {{ check.issues.length ? `✗ ${check.issues.length} 项问题` : '✓ 结构校验通过' }}<template v-if="check.warnings.length"> · ⚠ {{ check.warnings.length }} 警告</template>
      </span>
      <el-button v-if="status === 'pending_review'" size="small" :loading="rerunning" @click="rerun">打回 AI 重跑</el-button>
      <button class="ghost" @click="back">← 返回剧本</button>
      <el-button type="primary" :disabled="!!check.issues.length" :loading="saving" @click="save">保存并发布</el-button>
    </header>

    <div v-if="err" class="se-err">{{ err }}<br /><button class="ghost" @click="back">返回剧本页</button></div>
    <div v-else class="se-body">
      <!-- 校验面板：问题可点击，直达对应幕 -->
      <div v-if="script?.gate_issues?.length" class="se-issues se-gate">
        <b>⚠ AI 适宜性审核未通过（{{ script.gate_issues.length }} 项）</b>——内容已保留待你人工定夺：修改情节后「保存并发布」，或确认属教学需要后直接发布。
        <ul><li v-for="gi in script.gate_issues" :key="gi">{{ gi }}</li></ul>
      </div>
      <div class="se-issues">
        <div v-if="saveError.length" class="se-save-error">
          <b>上次保存未生效：</b>
          <p v-for="i in saveError" :key="i" class="se-issue" @click="jumpTo(i)">{{ i }}</p>
        </div>
        <p v-for="i in check.issues" :key="i" class="se-issue" @click="jumpTo(i)">✗ {{ i }}（点击定位）</p>
        <p v-for="w in check.warnings" :key="w" class="se-warn" @click="jumpTo(w)">⚠ {{ w }}（点击定位）</p>
        <p v-if="!check.issues.length && !check.warnings.length && !saveError.length" class="se-ok">✓ 无死路、无悬空指针，每条路径均可抵达结局；正史路径已校准。</p>
      </div>

      <!-- 按角色分节 -->
      <section v-for="c in chars" :key="c.id" class="se-char">
        <div class="se-char-head">
          <h3>{{ c.name }} <small>{{ c.identity }}</small></h3>
          <div class="se-spacer"></div>
          <el-button size="small" text type="primary" @click="toggleCmp(c.id)">{{ cmpOpen[c.id] ? '收起史实对照' : '史实对照' }}</el-button>
        </div>
        <p class="se-flow">{{ flowSummary(c.id) }}</p>
        <div v-if="cmpOpen[c.id]" class="se-cmp">
          <div class="se-cmp-row"><span class="k">真实选择</span><span class="v real">{{ c.real_choice }}</span></div>
          <div class="se-cmp-row"><span class="k">信息差</span><span class="v">{{ c.knows }}</span></div>
          <div class="se-cmp-row"><span class="k">剧情线</span><span class="v">
            <span v-for="a in actsOf(c.id)" :key="actId(a)" class="se-cmp-act">第{{ a.no }}幕：
              <em class="mini real" v-for="o in (a.choices || []).filter((x) => !x.plausible)" :key="'r' + o.label">史料·{{ o.label }}</em>
              <em class="mini alt" v-for="o in (a.choices || []).filter((x) => x.plausible)" :key="'i' + o.label">推演·{{ o.label }}</em>
            </span>
          </span></div>
          <div class="se-cmp-row"><span class="k">引用抽查</span><span class="v">
            <button v-for="si in (c.source_idx || [])" :key="si" class="se-src-btn" @click="copyLink(srcOf(si)?.url || '')">
              {{ srcOf(si)?.title || `素材${si + 1}` }} · 权威{{ authLabel(srcOf(si)?.authority_level ?? 0) }} · 复制链接
            </button>
          </span></div>
          <div class="se-cmp-row" v-if="script?.review_marks?.length"><span class="k">生成标注</span><span class="v">{{ (script.review_marks || []).join('；') }}</span></div>
        </div>

        <div v-for="a in actsOf(c.id)" :key="actId(a)" :id="`act-${actId(a)}`" class="se-act">
          <div class="se-act-head">
            <b>第{{ a.no }}幕 · {{ a.anchor_year }}</b>
            <el-input v-model="a.title" size="small" placeholder="幕标题" style="width: 200px" @input="markDirty" />
            <span class="se-act-tag" v-if="!isSpine(a)">分支幕</span>
            <div class="se-spacer"></div>
            <el-button v-if="!isSpine(a)" size="small" text type="danger" @click="removeAct(a)">删除此幕</el-button>
          </div>
          <el-input v-model="a.scene" type="textarea" :rows="2" autosize class="se-scene" @input="markDirty" />

          <div v-for="(o, i) in a.choices" :key="i" class="se-choice-block" :class="{ infer: o.plausible, picked: o.goto }">
            <div class="se-choice">
              <span class="se-tag" :class="{ infer: o.plausible }">{{ o.plausible ? '推演' : '史料' }}</span>
              <el-input v-model="o.seal" size="small" style="width: 52px" @input="markDirty" />
              <el-input v-model="o.label" size="small" style="width: 230px" @input="markDirty" />
              <el-input-number :model-value="o.deltas?.fate ?? 0" size="small" style="width: 110px"
                @update:model-value="(v: number | undefined) => setFate(o, v)" />
              <el-select :model-value="o.goto || ''" size="small" style="width: 190px"
                :placeholder="gotoLabel(o, c.id)" @update:model-value="(v: string) => setGoto(o, v || '')">
                <el-option label="下一幕（缺省）" value="" />
                <el-option-group v-for="g in gotoOptions(c.id)" :key="g.group" :label="g.group">
                  <el-option v-for="opt in g.items" :key="opt.v" :label="opt.t" :value="opt.v" />
                </el-option-group>
              </el-select>
              <el-button size="small" text type="primary" @click="openDraft(a, i)">＋后插一幕</el-button>
            </div>
            <div class="se-choice-detail">
              <span v-if="o.outcome_hint" class="se-hint">依据：{{ o.outcome_hint }}</span>
              <button v-for="si in (o.source_idx || [])" :key="si" class="se-src-btn" @click="copyLink(srcOf(si)?.url || '')">
                来源{{ si + 1 }} · {{ srcOf(si)?.title || '?' }} · 权威{{ authLabel(srcOf(si)?.authority_level ?? 0) }} · 复制链接
              </button>
              <span v-if="!o.outcome_hint && !(o.source_idx || []).length" class="se-hint">（无依据/引用）</span>
            </div>
            <div class="se-branch-line">
              <span class="se-cap">后果</span>
              <el-input :model-value="branchOf(a, i)" size="small" placeholder="玩家选后浮现的演变后果文案"
                @update:model-value="(v: string) => setBranch(a, i, v)" />
            </div>
          </div>
        </div>

        <div class="se-endings">
          <span class="se-endings-cap">结局池</span>
          <span v-for="e in endingsOf(c.id)" :key="e.id" class="se-ending" :class="{ real: e.real }">
            {{ e.title }}{{ e.real ? '（史实）' : '' }} · {{ e.rule }}
          </span>
        </div>
      </section>
    </div>

    <!-- AI 分支幕草案弹层（复用） -->
    <el-dialog v-model="draftOpen" :title="`AI 分支幕草案 · 接在 ${draftForLabel} 之后`" width="620px" align-center>
      <div v-if="!draft">
        <p class="se-tip">描述这条分支要呈现的走向（≤50 字），AI 基于起点幕与角色处境起草一幕，确认后插入。</p>
        <el-input v-model="draftIntent" maxlength="50" placeholder="如：林则徐亲赴舒城拜访，田溥权衡后出山" @keyup.enter="genDraft" />
        <div style="text-align: center; margin-top: 12px">
          <el-button type="primary" :loading="drafting" :disabled="!draftIntent.trim()" @click="genDraft">生成草案</el-button>
        </div>
      </div>
      <div v-else class="se-draft">
        <el-input v-model="draft.title" style="margin-bottom: 8px" />
        <el-input v-model="draft.scene" type="textarea" :rows="3" style="margin-bottom: 8px" />
        <p class="se-tip">锚点：{{ draft.anchor_year }} · {{ draft.choices.length }} 个选项（可改后插入）</p>
        <div v-for="(c, i) in draft.choices" :key="i" class="se-draft-opt">
          <el-input v-model="c.label" style="width: 220px" />
          <span>{{ c.plausible ? '推演' : '史料' }} · 命运 {{ (c.deltas?.fate ?? 0) > 0 ? '▲' : '▼' }}{{ Math.abs(c.deltas?.fate ?? 0) }}</span>
          <span class="se-tip">{{ draft.branches[String(i)] }}</span>
        </div>
      </div>
      <template #footer>
        <template v-if="draft">
          <el-button @click="draft = null">重新生成</el-button>
          <el-button type="primary" @click="insertDraft">插入剧本</el-button>
        </template>
        <el-button v-else @click="draftOpen = false">取 消</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.se { min-height: 100vh; background: var(--bg); color: var(--ink); font-family: var(--font-ui); }
.se-head { position: sticky; top: 0; z-index: 10; display: flex; align-items: center; gap: 14px; padding: 10px 18px; background: var(--bg); border-bottom: 1px solid var(--line, #dcd3c1); }
.se-head h2 { margin: 0; font-size: 16px; letter-spacing: .06em; }
.se-head h2 small { font-size: 11px; color: var(--ink3, #8c8278); margin-left: 8px; }
.se-spacer { flex: 1; }
.se-dirty { font-size: 12px; color: #a86b00; font-weight: 700; }
.se-check { font-size: 12px; }
.se-check[data-ok="true"] { color: #3d7a3f; }
.se-check[data-ok="false"] { color: var(--primary); font-weight: 700; }
.se-err { padding: 40px; text-align: center; }
.se-body { max-width: 1080px; margin: 0 auto; padding: 16px 20px 60px; }

.se-issues { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); padding: 10px 14px; margin-bottom: 16px; font-size: 12px; }
.se-gate { border-color: #b8860b; background: color-mix(in srgb, #b8860b 6%, var(--paper2, #faf7ef)); }
.se-gate ul { margin: 6px 0 0; padding-left: 18px; }
.se-gate li { margin-top: 4px; line-height: 1.6; }
.se-issue { color: var(--primary); margin: 4px 0; cursor: pointer; }
.se-issue:hover { text-decoration: underline; }
.se-warn { color: #a86b00; margin: 4px 0; cursor: pointer; }
.se-ok { color: #3d7a3f; margin: 4px 0; }
.se-save-error { border: 1px solid var(--primary); background: #fdf1ef; padding: 8px 10px; margin-bottom: 8px; }
.se-save-error b { font-size: 12px; color: var(--primary); }

.se-char { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); margin-bottom: 24px; }
.se-char-head { padding: 12px 16px; border-bottom: 1px dashed var(--line, #dcd3c1); }
.se-char-head h3 { margin: 0; font-size: 15px; font-family: var(--font-content); letter-spacing: .06em; }
.se-char-head h3 small { font-size: 11px; color: var(--ink3, #8c8278); margin-left: 8px; font-family: var(--font-ui); }
.se-flow { margin: 6px 0 0; font-size: 12px; color: var(--ink2, #463e37); font-family: monospace; }

.se-act { padding: 12px 16px 14px; border-bottom: 1px dashed var(--line, #dcd3c1); }
.se-act-head { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.se-act-head > b { font-size: 13px; color: var(--primary); white-space: nowrap; }
.se-act-tag { font-size: 10px; color: #a86b00; border: 1px solid #a86b00; border-radius: 999px; padding: 0 8px; }
.se-scene { margin-bottom: 10px; }

.se-choice { display: flex; align-items: center; gap: 8px; padding: 6px 8px; margin: 6px 0; background: #fff; border: 1px solid var(--line2, #c9bfa9); }
.se-choice.infer { border-style: dashed; background: #fdf9ee; }
.se-choice.picked { border-color: #8e2321; }
.se-tag { flex-shrink: 0; font-size: 10px; border: 1px solid var(--secondary); color: var(--secondary); border-radius: 999px; padding: 1px 7px; }
.se-tag.infer { color: #a86b00; border-color: #a86b00; }

.se-endings { padding: 10px 16px; display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.se-endings-cap { font-size: 11px; color: var(--ink3, #8c8278); letter-spacing: .1em; }
.se-ending { font-size: 11px; border: 1px solid var(--line2, #c9bfa9); background: #f5efe0; border-radius: 999px; padding: 2px 10px; }
.se-ending.real { border-color: #3d7a3f; color: #3d7a3f; background: #e7f0e4; }
.se-tip { font-size: 11px; color: var(--ink3, #8c8278); margin: 8px 0 0; }
.se-draft-opt { display: flex; align-items: center; gap: 10px; margin: 6px 0; font-size: 12px; }
</style>

<style scoped>
/* 追加：史实对照 + 选择详情 */
.se-cmp { border: 1px dashed var(--line2, #c9bfa9); background: #fff; margin: 8px 16px 0; padding: 10px 12px; font-size: 12px; }
.se-cmp-row { display: flex; gap: 10px; margin: 6px 0; align-items: flex-start; }
.se-cmp-row .k { flex-shrink: 0; width: 60px; color: var(--ink3, #8c8278); }
.se-cmp-row .v { color: var(--ink2, #463e37); line-height: 1.6; }
.se-cmp-row .v.real { color: var(--primary); }
.se-cmp-act { display: inline-block; margin-right: 14px; }
.mini { font-style: normal; font-size: 11px; border-radius: 999px; padding: 0 7px; margin-right: 5px; white-space: nowrap; }
.mini.real { border: 1px solid var(--secondary); color: var(--secondary); }
.mini.alt { border: 1px solid #a86b00; color: #a86b00; }
.se-src-btn { font-size: 11px; border: 1px solid var(--secondary); color: var(--secondary); background: transparent; border-radius: 999px; padding: 1px 8px; cursor: pointer; margin-right: 6px; }
.se-src-btn:hover { background: var(--secondary); color: #fff; }
.se-choice-block { border: 1px solid var(--line2, #c9bfa9); background: #fff; margin: 8px 0; padding: 8px 10px; }
.se-choice-block.infer { border-style: dashed; background: #fdf9ee; }
.se-choice-block.picked { border-color: #8e2321; }
.se-choice { display: flex; align-items: center; gap: 8px; }
.se-choice-detail { display: flex; align-items: center; gap: 8px; margin-top: 6px; flex-wrap: wrap; }
.se-hint { font-size: 11px; color: var(--ink3, #8c8278); }
.se-branch-line { display: flex; align-items: center; gap: 8px; margin-top: 6px; }
.se-cap { flex-shrink: 0; font-size: 11px; color: var(--ink3, #8c8278); letter-spacing: .1em; }
</style>
