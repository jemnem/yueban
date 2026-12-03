// 后端 API 封装（前端唯一与后端通信的出口）

// API base：构建期由 VITE_API_BASE 注入（云上部署=HTTP 网关域名，前端静态托管与
// API 不同源）；不设置时为空串，全部走同源相对路径（本地 dev / 同域部署不变）
export const API_BASE: string = import.meta.env.VITE_API_BASE ?? ''

// 统一请求：自动带管理端 Bearer 凭证；401 清凭证回登录页（?next= 原路径）
// 导出：组件内裸 fetch 会漏带凭证（InquiryBoard/Create 曾因此被登录墙 401 拦截），一律走 req
export async function req(url: string, init?: RequestInit): Promise<Response> {
  const token = localStorage.getItem('adminToken')
  const headers = token ? { ...init?.headers, Authorization: `Bearer ${token}` } : init?.headers
  const r = await fetch(API_BASE + url, { ...init, headers })
  if (r.status === 401) {
    localStorage.removeItem('adminToken')
    // hash 路由：当前路径在 location.hash 内（#/lessons?q=x），login 也走 hash
    const current = location.hash.startsWith('#') && location.hash.length > 1 ? location.hash.slice(1) : '/'
    location.hash = `#/login?next=${encodeURIComponent(current)}`
    throw new Error('登录已失效，请重新登录')
  }
  return r
}

// 错误响应统一解析：500/502/504 常为空体（PG 后反代超时/进程崩溃），
// 裸 r.json() 会抛 "Unexpected end of JSON input" 吞掉真实状态码——先 text 再 try-parse
export async function errDetail(r: Response): Promise<string> {
  let detail: unknown = null
  try {
    const body = await r.text()
    if (body) detail = JSON.parse(body).detail
  } catch { /* 非 JSON 体忽略，走状态码兜底 */ }
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail === 'object') return JSON.stringify(detail)
  return `服务器错误（HTTP ${r.status}）`
}

const H = { 'Content-Type': 'application/json' }

// 登录：不走 req()——登录失败 401 不应触发「清凭证踢回登录页」逻辑（登录页本身就是终点）
export async function login(username: string, password: string) {
  const r = await fetch(`${API_BASE}/api/auth/login`, { method: 'POST', headers: H, body: JSON.stringify({ username, password }) })
  if (!r.ok) throw new Error('用户名或密码错误')
  return r.json() // { token, expires_at }
}

// 登出：撤销服务端会话（失败静默，本地凭证总会清）
export async function logout() {
  const token = localStorage.getItem('adminToken')
  if (token) await fetch(`${API_BASE}/api/auth/logout`, { method: 'POST', headers: { Authorization: `Bearer ${token}` } })
}

export async function createLesson(topic: string) {
  const r = await req('/api/lessons', { method: 'POST', headers: H, body: JSON.stringify({ topic }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function listLessons() {
  const r = await req('/api/lessons')
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { lessons, truncated }
}

export async function deleteLesson(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}`, { method: 'DELETE' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function generate(lessonId: string, sourceIds?: number[] | null) {
  const r = await req(`/api/lessons/${lessonId}/generate`, { method: 'POST', headers: H, body: JSON.stringify(sourceIds ? { source_ids: sourceIds } : {}) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function getLesson(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { status, content, ... }
}

// 主题描述（门户卡片/详情介绍）：AI 生成（客观史实向，覆盖后可再编辑）
export const generateLessonDescription = async (lessonId: string) => {
  const r = await req(`/api/lessons/${lessonId}/description/generate`, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<{ description: string }>
}

export async function patchLesson(lessonId: string, body: Record<string, unknown>) {
  const r = await req(`/api/lessons/${lessonId}`, { method: 'PATCH', headers: H, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// 上架/下架（玩家门户可见性；上架校验 script_status=ready）
export async function patchPublish(lessonId: string, isPublished: boolean) {
  const r = await req(`/api/lessons/${lessonId}/publish`, { method: 'PATCH', headers: H, body: JSON.stringify({ is_published: isPublished }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { lesson_id, is_published, published_at }
}

export async function patchSection(lessonId: string, no: string, body: Record<string, unknown>) {
  const r = await req(`/api/lessons/${lessonId}/sections/${no}`, { method: 'PATCH', headers: H, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function regenerateSection(lessonId: string, no: string) {
  return patchSection(lessonId, no, { regenerate: true })
}

// 沙盘演练：触发生成 / 状态+数据轮询
export async function generateSandbox(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/sandbox`, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function getSandbox(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/sandbox`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { status: draft|generating|ready|failed, sandbox, stages }
}

// 剧本杀：生成 / 状态+数据 / 人工审核（D3 状态机：pending_review 仅老师可见）
export async function startScript(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/script`, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function getScript(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/script`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { status: draft|generating|pending_review|ready|failed, script, stages }
}

export async function reviewScript(lessonId: string, action: 'approve' | 'reject', note?: string) {
  const r = await req(`/api/lessons/${lessonId}/script/review`, { method: 'POST', headers: H, body: JSON.stringify({ action, note }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// 深度探究：生成 / 状态 / 学生提交
export async function generateInquiry(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry`, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function getInquiry(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { status, inquiry, stages }
}

export async function submitInquiryCard(lessonId: string, body: Record<string, unknown>) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/cards`, { method: 'POST', headers: H, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { card_id }
}

// 深度观点：逐篇独立审核（管理端）
export interface InquiryAnalysisItem {
  card_id: string
  angle: string
  title: string
  status: 'pending_review' | 'approved' | 'rejected'
  feedback_note: string
  created_at: string
  decided_at: string | null
}

export async function listInquiryAnalyses(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/analyses`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<{ analyses: InquiryAnalysisItem[] }>
}

export async function getInquiryAnalysis(cardId: string) {
  const r = await req(`/api/inquiry/cards/${cardId}`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function approveInquiryAnalysis(lessonId: string, cardId: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/analyses/${cardId}/approve`, { method: 'POST', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function rejectInquiryAnalysis(lessonId: string, cardId: string, note: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/analyses/${cardId}/reject`, {
    method: 'POST', headers: H, body: JSON.stringify({ note }),
  })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function deleteInquiryAnalysis(lessonId: string, cardId: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/analyses/${cardId}`, { method: 'DELETE', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function deleteInquiryStance(lessonId: string, stance: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/stances/${encodeURIComponent(stance)}`,
    { method: 'DELETE', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function createInquiryStance(lessonId: string, stance: string) {
  const r = await req(`/api/lessons/${lessonId}/inquiry/stances`, {
    method: 'POST', headers: H, body: JSON.stringify({ stance }),
  })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function listLessonSources(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/sources`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { candidates }
}

// 已剔除素材列表（审阅中心「已剔除」折叠用，可恢复）
export async function listExcludedSources(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/sources/excluded`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { excluded: [{id,title,author,authority_level,url}] }
}

export async function createCustomSource(lessonId: string, body: { title: string; text: string; authority_level: number }) {
  const r = await req(`/api/lessons/${lessonId}/sources/custom`, { method: 'POST', headers: H, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { id, title, author, url, excerpt, voteup, authority_level }
}

export async function fetchSourceFulltext(lessonId: string, sourceId: number) {
  const r = await req(`/api/lessons/${lessonId}/sources/${sourceId}/fulltext`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { content, fallback }
}

// 素材采集编排（design D5）：直答研读 → 引用反查 → 覆盖度检查 → 补采，前端轮询进度
export async function startAcquisition(lessonId: string, model: 'fast' | 'thinking', focusDims?: string[]) {
  const r = await req(`/api/lessons/${lessonId}/acquire`, {
    method: 'POST', headers: H, body: JSON.stringify({ model, focus_dims: focusDims || [] }),
  })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// 事实抽取（与素材采集解耦）：仅从现有素材重抽 7 维事实，不重新检索
export async function extractFacts(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/facts/extract`, { method: 'POST', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function getAcquisition(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/acquire`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { stages, brief, coverage, refs_verified, refs_unverified, degraded, dims_basic_missing, candidates_count }
}

// 重新核查（spec 7.2）：对未剔除素材重跑覆盖度检查，返回与 GET acquire 同构的报告
export async function recheckAcquisition(lessonId: string) {
  const r = await req(`/api/lessons/${lessonId}/acquire/recheck`, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// 剔除/恢复素材（spec 7：Source.excluded 标记，仅剔除不删行）
export async function excludeSource(lessonId: string, sourceId: number, excluded: boolean) {
  const r = await req(`/api/lessons/${lessonId}/sources/${sourceId}/exclude`, { method: 'PATCH', headers: H, body: JSON.stringify({ excluded }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { id, excluded }
}

// 数据看板（任务 2）：聚合指标 + 弃坑分布 + 近 14 天趋势
export async function getStatsDashboard(params: { lesson_id?: string; days?: string; start?: string; end?: string }) {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][])
  const r = await req(`/api/stats/dashboard?${qs}`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { by_lesson, opening, finished, completion_rate, share_rate, avg_dwell_ms, abandon_by_node, daily }
}

// 配置中心（任务 3）：按组读配置（密钥掩码）/ 单项写入（value=null 删行回落 env）
export async function getSettings() {
  const r = await req('/api/settings')
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() // { groups: { llm: { [key]: {value, is_secret, db_override, masked, has_value} } } }
}

export async function updateSetting(key: string, value: string | number | null) {
  const r = await req('/api/settings', { method: 'PUT', headers: H, body: JSON.stringify({ key, value }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// 连通性测试（系统配置页）：用生效配置（env 或 DB）发最小请求
export interface TestResult { ok: boolean; message: string; latency_ms?: number }
async function runConfigTest(path: string): Promise<TestResult> {
  const r = await req(path, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}
export const testLlmConfig = () => runConfigTest('/api/settings/test/llm')
export const testZhihuConfig = () => runConfigTest('/api/settings/test/zhihu')

// 分支画布（spec: add-script-branch-canvas）：整体回写（保存后回到 pending_review 重新过审）
export async function saveScriptCanvas(lessonId: string, script: Record<string, unknown>, baseUpdatedAt?: string, baseVersion?: number | null) {
  const r = await req(`/api/lessons/${lessonId}/script/canvas`, {
    method: 'PUT', headers: H, body: JSON.stringify({ script, base_updated_at: baseUpdatedAt, base_version: baseVersion ?? undefined }),
  })
  if (!r.ok) {
    const detail: any = await (async () => { try { return JSON.parse(await r.text()).detail } catch { return null } })()
    const err: any = new Error(typeof detail === 'string' ? detail : (detail?.issues || []).join('；') || '校验未通过')
    err.issues = typeof detail === 'object' ? detail?.issues : []
    err.warnings = typeof detail === 'object' ? detail?.warnings : []
    err.conflict = r.status === 409
    throw err
  }
  return r.json() as Promise<{ status: string; warnings: string[]; script_version: number }> // 409 冲突在 throw 内带 conflict 标记
}

// AI 分支幕草案：起点幕 + 一句意图 → 单幕可编辑草案（已过适宜性闸门）
export async function draftScriptAct(lessonId: string, fromActId: string, intent: string) {
  const r = await req(`/api/lessons/${lessonId}/script/canvas/draft-act`, {
    method: 'POST', headers: H, body: JSON.stringify({ from_act_id: fromActId, intent }),
  })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<{ draft: any; suggested_no: number; suggested_id: string }>
}

// ---------- 产物级审核（spec: product-review-gate） ----------
export async function getReviewProducts(lessonId: string) {
  const r = await req(`/api/review/${lessonId}/products`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<{
    lesson_id: string; topic: string; is_published: boolean; any_approved: boolean
    products: { product: string; status: string; formal_json: any; approved: boolean
                draft: { id: number; status: string; draft_json: any; feedback_note: string } | null
                latest: any }[]
  }>
}

export interface ProductProgress {
  product: string
  done: number
  total: number
  has_content: boolean
  current_label: string
  failed: boolean
  running: boolean
  stages: { stage: number; label: string; status: string; output: any; error: string }[]
}

export async function getProductProgress(lessonId: string, product: string) {
  const r = await req(`/api/review/${lessonId}/progress?product=${encodeURIComponent(product)}`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<ProductProgress>
}

export async function approveProduct(lessonId: string, product: string) {
  const r = await req(`/api/review/${lessonId}/${product}/approve`, { method: 'POST', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function rejectProduct(lessonId: string, product: string, note: string) {
  const r = await req(`/api/review/${lessonId}/${product}/reject`, { method: 'POST', headers: H, body: JSON.stringify({ note }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function regenerateProduct(lessonId: string, product: string, note: string,
                                        mode: 'patch' | 'rewrite' = 'rewrite') {
  const r = await req(`/api/review/${lessonId}/${product}/regenerate`,
    { method: 'POST', headers: H, body: JSON.stringify({ note, mode }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function withdrawProduct(lessonId: string, product: string) {
  const r = await req(`/api/review/${lessonId}/${product}/withdraw`, { method: 'POST', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function restoreProduct(lessonId: string, product: string) {
  const r = await req(`/api/review/${lessonId}/${product}/restore`, { method: 'POST', headers: H })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// ---------- 课件工作台（素材底座 + 四产物） ----------
export interface WorkbenchProduct {
  product: string
  status: string
  approved: boolean
  new_version_ready: boolean
  generating: boolean
  stale: boolean
  approved_rev: string
  can_generate: boolean
  block_reason: string
}
export interface FactRow {
  text: string
  track: string
  refs: number[]
  checked: boolean
}
export interface FactDim {
  dim: string
  count: number
  status: 'ok' | 'missing'
  facts: FactRow[]
}
export interface FactsSummary {
  dims: FactDim[]
  total: number
  checked: number
  gaps: string[]
  rev: string
  has_facts: boolean
}
export interface Workbench {
  lesson: { id: string; topic: string; description: string; is_published: boolean; status: string }
  materials: {
    count: number; total_chars: number; sufficient: boolean
    rev: string; min_sources: number; min_chars: number
    coverage_total: number; coverage_satisfied: number; coverage_degraded: boolean
    dims_basic_missing: boolean; degraded: boolean
    acquired_at: string | null; has_report: boolean
    global_supplement: { triggered: boolean; fetched: number; saved: number; total_after?: number } | null
    facts: FactsSummary
  }
  collection: { collecting: boolean; facts_extracting: boolean; stages: { stage: number; status: string; error?: string; output?: any }[] }
  busy: { any_generating: boolean }
  approved_count: number
  any_approved: boolean
  products: WorkbenchProduct[]
}

export async function getWorkbench(lessonId: string) {
  const r = await req(`/api/review/${lessonId}/workbench`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<Workbench>
}

// 素材更新后的批量重建（已通过产物会先撤回，生成期间对玩家暂时不可见）
export async function regenerateAllProducts(lessonId: string, note: string, products?: string[]) {
  const r = await req(`/api/review/${lessonId}/regenerate-all`, {
    method: 'POST', headers: H, body: JSON.stringify({ note, products }),
  })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<{ dispatched: string[]; skipped: { product: string; reason: string }[] }>
}

// ---------- 运营中心（ops-mvp1） ----------
export interface OpsEvidence {
  lesson_rate: number
  median?: number
  lesson_n: number
  char_rate?: number
  char_n?: number
  char_finished?: number
  siblings?: { id: string; name: string; rate: number; n: number }[]
  gap_pp?: number
  window: { start: string; end: string; days: number }
  first_attempt: boolean
  verified_finished: number
}

export interface OpsInsight {
  id: number
  rule_key: string
  lesson_id: string
  lesson_topic: string
  character_id: string
  insight_type: 'action' | 'observation'
  window_days: number
  evidence: OpsEvidence
  llm_card: { title: string; diagnosis: string; revision_brief: string; expected_effect: string } | null
  llm_used: boolean
  status: 'pending' | 'adopted' | 'rejected' | 'archived'
  rejected_reason: string
  created_at: string
}

export interface OpsReceipt {
  baseline_rate: number
  current_rate: number
  delta_pp: number
  n: number
  window_days: number
  verdict: 'valid' | 'invalid'
  computed_at: string
}

export interface OpsAction {
  id: number
  insight_id: number
  lesson_id: string
  lesson_topic: string
  character_id: string
  character_name: string  // 剧本内角色中文名（后端 _char_names 映射；缺失回退 character_id）
  product: string
  revision_brief: string
  status: 'generating' | 'reviewing' | 'published' | 'done_valid' | 'done_invalid' | 'failed' | 'abandoned'
  review_round: number
  published_at: string | null
  verify_at: string | null
  baseline_rate: number
  receipt: OpsReceipt | null
  error: string
  created_at: string
}

export interface OpsOverview {
  last_run: { id: number; trigger: string; status: string; window_days: number
              started_at: string; finished_at: string | null
              insights_created: number; llm_calls: number } | null
  auto_due: boolean
  counts: { pending: number; adopted: number; rejected: number; archived: number }
  active_actions: number
}

export async function getOpsOverview() {
  const r = await req('/api/ops/overview')
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<OpsOverview>
}

export async function runOpsInsights(body: { trigger: 'auto' | 'manual'; window_days?: number;
                                              window_start?: string; window_end?: string }) {
  const r = await req('/api/ops/run', { method: 'POST', headers: H, body: JSON.stringify(body) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<{ run_id: number; insights_created: number; llm_calls: number;
                                window_days: number; lessons_scanned: number; notes: string[] }>
}

export async function listOpsInsights(status: 'pending' | 'rejected') {
  const r = await req(`/api/ops/insights?status=${status}`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<OpsInsight[]>
}

export const adoptOpsInsight = (id: number) =>
  req(`/api/ops/insights/${id}/adopt`, { method: 'POST' })

export async function rejectOpsInsight(id: number, reason: string) {
  const r = await req(`/api/ops/insights/${id}/reject`, { method: 'POST', headers: H, body: JSON.stringify({ reason }) })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function dismissOpsInsight(id: number) {
  const r = await req(`/api/ops/insights/${id}/dismiss`, { method: 'POST' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

// 删除洞察卡（pending/rejected 可删；adopted 挂有任务卡 → 409）
export async function deleteOpsInsight(id: number) {
  const r = await req(`/api/ops/insights/${id}`, { method: 'DELETE' })
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json()
}

export async function listOpsActions() {
  const r = await req('/api/ops/actions')
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<OpsAction[]>
}

export const retryOpsAction = (id: number) =>
  req(`/api/ops/actions/${id}/retry`, { method: 'POST' })

export const abandonOpsAction = (id: number) =>
  req(`/api/ops/actions/${id}/abandon`, { method: 'POST' })

// 数据看板（原型 pane-board）：只呈现原始数据，不做判断
export interface OpsBoardChar {
  id: string
  name: string
  n: number
  finished: number
  rate: number
  low_sample: boolean
}

export interface OpsBoardRow {
  lesson_id: string
  topic: string
  script_opens: number
  script_finished: number
  script_rate: number
  chars: OpsBoardChar[]
  guide_opens: number
  sandbox_opens: number
  inquiry_opens: number
}

export interface OpsBoard {
  window: { start: string; end: string; days: number }
  min_sample: number
  lessons: OpsBoardRow[]
}

export async function fetchOpsBoard(body: { days?: number; window_start?: string; window_end?: string }) {
  const q = body.window_start
    ? `window_start=${encodeURIComponent(body.window_start)}&window_end=${encodeURIComponent(body.window_end ?? '')}`
    : `days=${body.days ?? 7}`
  const r = await req(`/api/ops/board?${q}`)
  if (!r.ok) throw new Error(await errDetail(r))
  return r.json() as Promise<OpsBoard>
}
