/** 门户 API（匿名可达；x-user-key = 匿名 uuid，服务端据此判定完局与权益） */
import { getAnonUuid } from './user'
import { getAccessToken, loggedIn } from './auth'

// API base：构建期由 VITE_API_BASE 注入（云上=HTTP 网关域名；本地 dev 走 vite proxy 缺省空串）
const API_BASE: string = import.meta.env.VITE_API_BASE ?? ''

async function req(path: string, init?: RequestInit) {
  const headers: Record<string, string> = {
    'x-user-key': getAnonUuid(),
    ...(init?.headers as Record<string, string> | undefined || {}),
  }
  // 登录态下注入 Bearer（spec: email-otp-login 任务 5.1）；匿名请求保持现状不变
  if (loggedIn.value) {
    const token = await getAccessToken()
    if (token) headers['Authorization'] = `Bearer ${token}`
  }
  const r = await fetch(API_BASE + path, {
    ...init,
    cache: 'no-store',  // 同 URL 不同匿名身份数据不同（完局进度/折可用性），严禁 HTTP 缓存回放
    headers,
  })
  if (r.status === 404) throw Object.assign(new Error('包不存在或未上架'), { code: 404 })
  if (r.status === 503) throw Object.assign(new Error('知乎 OAuth 申请中，暂未开放登录'), { code: 503 })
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
  return r.json() as Promise<{ ok: boolean; token: string; kind: string }>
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
export const getPlayProgress = () => req('/api/play/progress') as Promise<{ progress: Record<string, boolean> }>
// 折四深度探究（完局门禁在服务端）：已生成分析列表与单卡读取（生成在管理后台完成）
export const getInquiryAnalyses = (id: string) => req(`/api/play/${id}/inquiry/analyses`) as Promise<{ analyses: any[] }>
export const getInquiryCard = (cardId: string) => req(`/api/play/inquiry/cards/${cardId}`) as Promise<any>
