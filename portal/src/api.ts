/** 门户 API：x-user-key = 匿名 uuid（匿名）或派生键（登录态，与服务端 Bearer 解析一致）；
 * 服务端权威解析见 deps.resolve_user_key（spec: add-account-profile-progress D2） */
import { getAnonUuid } from './user'
import { getAccessToken, getPortalToken, getUserKey, loggedIn } from './auth'

// API base：构建期由 VITE_API_BASE 注入（云上=HTTP 网关域名；本地 dev 走 vite proxy 缺省空串）
const API_BASE: string = import.meta.env.VITE_API_BASE ?? ''

async function req(path: string, init?: RequestInit) {
  const headers: Record<string, string> = {
    // 登录态透传派生键（与 beacon 埋点同键），匿名保持匿名 uuid；双保险：服务端按 Bearer 解析覆盖
    'x-user-key': (loggedIn.value && getUserKey()) || getAnonUuid(),
    ...(init?.headers as Record<string, string> | undefined || {}),
  }
  // 登录态下注入 Bearer（spec: email-otp-login 任务 5.1）；匿名请求保持现状不变
  if (loggedIn.value) {
    // Bearer 用门户会话 token（后端 admin_sessions 可校验）；无门户 token 时回落 CloudBase 凭据
    const token = getPortalToken() || (await getAccessToken())
    if (token) headers['Authorization'] = `Bearer ${token}`
  }
  const r = await fetch(API_BASE + path, {
    ...init,
    cache: 'no-store',  // 同 URL 不同匿名身份数据不同（完局进度/折可用性），严禁 HTTP 缓存回放
    headers,
  })
  if (r.status === 404) throw Object.assign(new Error('包不存在或未上架'), { code: 404 })
  if (r.status === 503) throw Object.assign(new Error('知乎 OAuth 申请中，暂未开放登录'), { code: 503 })
  if (r.status === 403) {
    // 体验卷拦截（spec: add-anon-trial-entitlement D2）：结构化 detail，前端据此引导登录
    let code = 'FORBIDDEN'
    let msg = '该卷宗需要登录后解锁'
    try {
      const d = await r.json()
      if (d?.detail?.code) code = d.detail.code
      if (d?.detail?.message) msg = d.detail.message
    } catch { /* 非 JSON 响应走兜底文案 */ }
    throw Object.assign(new Error(msg), { code })
  }
  if (!r.ok) throw Object.assign(new Error(`请求失败（${r.status}）`), { code: r.status })
  return r.json()
}

/** 登录成功后建立绑定 + 换取门户会话（spec: email-otp-login 任务 5.2；端点公开，token 走 body） */
export async function postEmailLogin(anonUuid: string, accessToken: string) {
  const r = await fetch(`${API_BASE}/api/auth/email/login`, {
    method: 'POST',
    cache: 'no-store',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ anon_uuid: anonUuid, access_token: accessToken }),
  })
  if (!r.ok) throw Object.assign(new Error(`登录绑定失败（${r.status}）`), { code: r.status })
  return r.json() as Promise<{ ok: boolean; token: string; kind: string; user_key: string }>
}

export interface PkgCard {
  lesson_id: string
  title: string
  era: string
  dynasty: string
  hook: string
  tags: { subject: string; minutes: number; choices_total: number; infer_density: number }
  folds: { script: boolean; sandbox: boolean; content: boolean; inquiry: boolean }
  price: string
  is_trial: boolean  // 体验卷标记（spec: add-anon-trial-entitlement D2）：匿名仅可达体验卷
}

export interface PlayData {
  lesson_id: string
  title: string
  description?: string
  finished: boolean
  session_nonce?: string
  folds_available: { content: boolean; sandbox: boolean; inquiry: boolean }
  folds: {
    script: any
    reveal?: any
    content?: any
    sandbox?: any
    inquiry?: any
  }
}

export const getCatalog = () => req('/api/catalog') as Promise<{ packages: PkgCard[] }>
export const getPlay = (id: string) => req(`/api/play/${id}`) as Promise<PlayData>

// ---------- 产物级联（spec: portal-product-flow）----------
// 课件不一定四折俱全；产物页的「下一折」跳转按固定顺序找第一个仍上架的产物，没有则回落卷宗页
export const FOLD_ORDER = ['script', 'content', 'sandbox', 'inquiry'] as const
export type FoldKey = typeof FOLD_ORDER[number]
export type FoldAvail = Partial<Record<FoldKey, boolean>>

const FOLD_ROUTE: Record<FoldKey, (id: string) => string> = {
  script: (id) => `/play/${id}`,
  content: (id) => `/lesson/${id}`,
  sandbox: (id) => `/sandbox/${id}`,
  inquiry: (id) => `/inquiry/${id}`,
}
export const foldRoute = (f: FoldKey, id: string) => FOLD_ROUTE[f](id)
export const FOLD_LABEL: Record<FoldKey, string> = {
  script: '进入剧本杀', content: '进入案卷导读', sandbox: '进入沙盘演练', inquiry: '进入深度探究',
}

export function nextFold(avail: FoldAvail | undefined, from: FoldKey): FoldKey | null {
  const a = avail || {}
  for (const f of FOLD_ORDER.slice(FOLD_ORDER.indexOf(from) + 1)) if (a[f]) return f
  return null
}

export const getPlayProgress = () => req('/api/play/progress') as Promise<{ progress: Record<string, boolean> }>
// 「我的」页聚合（spec: add-account-profile-progress）：印记 + 继续游玩 + 昵称资料
export interface MeSummary {
  finished_count: number
  active_count: number
  total_count: number  // 分母：上架且 ≥1 产物 approved 的课件数（与卷宗架目录口径一致）
  recent: { lesson_id: string; title: string; act_no: number; char_id?: string; last_at: string | null } | null
}
export const getMeSummary = () => req('/api/me/summary') as Promise<MeSummary>
export const getProfile = () => req('/api/me/profile') as Promise<{ nickname: string | null }>
export const putProfile = (nickname: string) =>
  req('/api/me/profile', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ nickname }) }) as Promise<{ nickname: string }>
// 折四深度探究（完局门禁在服务端）：已生成分析列表与单卡读取（生成在管理后台完成）
export const getInquiryAnalyses = (id: string) => req(`/api/play/${id}/inquiry/analyses`) as Promise<{ analyses: any[] }>
export const getInquiryCard = (cardId: string) => req(`/api/play/inquiry/cards/${cardId}`) as Promise<any>
