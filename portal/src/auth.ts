/** CloudBase auth 接入（spec: email-otp-login，design D1/D3）：
 * - 验证码生成/发信/验码全部托管在 CloudBase，本文件只封装 SDK 调用与响应式登录态；
 * - publishable key 属公开凭据，可进前端构建产物（design 安全节）；
 * - 方法名已按 @cloudbase/js-sdk v3 实际 API 核实：signInWithOtp 发码 → 返回值上
 *   data.verifyOtp({ token }) 完成登录（verifyOtp 是回调，不可独立调用）；
 * - 登录态判定用 getSession().data.session（禁用 getLoginState，见 tasks 4.1）。
 */
import cloudbase from '@cloudbase/js-sdk'
import type { SignInRes } from '@cloudbase/js-sdk/auth'
import { ref } from 'vue'

const ENV = (import.meta.env.VITE_CB_ENV ?? '') as string
const REGION = (import.meta.env.VITE_CB_REGION ?? '') as string
const ACCESS_KEY = (import.meta.env.VITE_PUBLISHABLE_KEY ?? '') as string

// 缺配置时 SDK 置为不可用：登录入口隐藏、请求层不注入 Bearer（渐进式登录，不阻塞匿名功能）
export const authAvailable = Boolean(ENV && REGION && ACCESS_KEY)

const app = authAvailable
  ? cloudbase.init({ env: ENV, region: REGION, accessKey: ACCESS_KEY, auth: { detectSessionInUrl: false } })
  : null

function requireAuth() {
  if (!app) throw Object.assign(new Error('登录未配置'), { code: 503 })
  return app.auth({ persistence: 'local' })
}

/** 发码：成功返回 verifyOtp 回调（LoginPage 保存，回填验证码后调用）；失败抛 SDK error（message 直接透出） */
export async function sendOtp(email: string) {
  const auth = requireAuth()
  const { data, error } = await auth.signInWithOtp({ email, options: { shouldCreateUser: true } })
  if (error) throw error
  if (!data.verifyOtp) throw new Error('验证码发送失败，请稍后重试')
  return data.verifyOtp
}

/** 验码登录：成功返回 session（含 access_token），失败抛 SDK error */
export async function verifyOtp(
  verifyOtp: (params: { token: string | number }) => Promise<SignInRes>,
  token: string,
) {
  const { data, error } = await verifyOtp({ token })
  if (error) {
    // CloudBase 返回的 error 文案过于技术化（如「无效的验证码%!(EXTRA string=rpc error: ...」），
    // 不透出给玩家：转成口语提示，原始信息仅进控制台备查
    console.warn('[auth] verifyOtp failed:', error)
    const raw = String((error as any)?.message ?? '')
    if (/does not match|无效的验证码|expired|invalid/i.test(raw)) {
      throw new Error('验证码不正确或已过期，检查一下再试，或点击「重新发送」')
    }
    throw new Error('验证没通过，请稍后重试，或重新发送验证码')
  }
  const accessToken = data.session?.access_token
  if (!accessToken) throw new Error('登录未完成，请重试')
  return { accessToken, email: data.session?.user?.email ?? '' }
}

/** 当前 CloudBase access_token（请求层注入 Bearer 用；无登录态返回空串） */
export async function getAccessToken(): Promise<string> {
  if (!authAvailable) return ''
  try {
    const { data } = await requireAuth().getSession()
    return data.session?.access_token ?? ''
  } catch {
    return ''
  }
}

/** 退出登录（进度保留：只清 CloudBase 会话，不动本机匿名 uuid） */
export async function signOut() {
  if (!authAvailable) return
  try {
    await requireAuth().signOut()
  } catch { /* 会话已失效视为已退出 */ }
}

// ---------- 响应式登录态（Me 页 / api.ts 注入共用） ----------
const EMAIL_KEY = 'sb_login_email'

export const loggedIn = ref(false)
export const loginEmail = ref('')

export function markLoggedIn(email: string) {
  loggedIn.value = true
  loginEmail.value = email
  try { localStorage.setItem(EMAIL_KEY, email) } catch { /* 私密模式 */ }
}

function markLoggedOut() {
  loggedIn.value = false
  loginEmail.value = ''
  try { localStorage.removeItem(EMAIL_KEY) } catch { /* 私密模式 */ }
}

/** 启动时恢复登录态 + 监听 SIGNED_OUT（App.vue 调一次，tasks 4.3） */
export function initAuthState() {
  if (!authAvailable) return
  requireAuth().onAuthStateChange((event) => {
    if (event === 'SIGNED_OUT') markLoggedOut()
  })
  requireAuth()
    .getSession()
    .then(({ data }) => {
      if (data.session?.access_token) {
        const email =
          (data.session as any).user?.email ||
          (data.session as any).user?.user_metadata?.email ||
          localStorage.getItem(EMAIL_KEY) ||
          ''
        markLoggedIn(email)
      } else {
        markLoggedOut()
      }
    })
    .catch(() => markLoggedOut())
}
