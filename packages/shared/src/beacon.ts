// 游玩埋点 beacon（任务 2）：sendBeacon 上报，失败静默（不影响游玩）
// V0.1 只算：弃坑节点分布 / 分享率 / 完局率；其余指标后置（schema 先存数）

// API base：与 api.ts 同款构建期注入（云上部署时静态站点与 API 不同源）
const API_BASE: string = import.meta.env.VITE_API_BASE ?? ''

// 会话内状态：一次游玩 = 一次 start → end/abandon 上报
let cur = {
  lessonId: '',
  type: '' as 'script' | 'sandbox',
  character: '',      // 剧本杀选角 id（ops-mvp1 角色完局率维度；未选角为空）
  decisions: [] as Record<string, unknown>[],
  startedAt: 0,       // 本局开始时间戳
  nodeEnterAt: 0,     // 进入当前幕/节点的时间戳（算 dwell）
  lastNode: '' as string | number,  // 最近到达的幕/节点（pagehide 兜底弃坑上报用）
  ended: false,       // 完局/已上报，防止重复与弃坑误报
}

const ADMIN_PATHS = ['/', '/lessons', '/sandbox', '/script', '/inquiry', '/stats']

// 渠道：门户 SPA（main.ts 置 __PORTAL__ 标记）=web；管理端路径=admin
function getChannel(): string {
  if ((globalThis as any).__PORTAL__) return 'web'
  return ADMIN_PATHS.includes(location.pathname) ? 'admin' : 'web'
}

// admin 渠道固定 "admin"；其他渠道：登录用户=进度派生键（sb_user_key，与服务端 nonce 签名键一致），
// 匿名=localStorage 匿名 uuid（spec: add-account-profile-progress，beacon 无 header 通道）
function getUserId(): string {
  if (getChannel() === 'admin') return 'admin'
  try {
    const uk = localStorage.getItem('sb_user_key')
    if (uk) return uk
  } catch { /* 私密模式回落 uuid */ }
  let u = localStorage.getItem('sb_uuid')
  if (!u) {
    u = crypto.randomUUID().replace(/-/g, '')
    localStorage.setItem('sb_uuid', u)
  }
  return u
}

// 上报通道：fetch + keepalive（语义同 sendBeacon：页面卸载后请求仍可完成）。
// 不用 sendBeacon——2026-12-05 实测 cbrgw 网关会静默丢弃 beacon POST（预检 200、
// POST 不达 origin，curl/fetch 同 payload 均 200 落库），致看板多日无游玩记录。
function post(payload: Record<string, unknown>) {
  try {
    fetch(`${API_BASE}/api/stats/session`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
      keepalive: true,
    }).catch(() => { /* 埋点失败静默 */ })
  } catch { /* 埋点失败静默，绝不影响游玩 */ }
}

function send(payload: Record<string, unknown>) {
  post(payload)
}

function base() {
  return { lesson_id: cur.lessonId, session_type: cur.type, channel: getChannel(), user_id: getUserId(), character_id: cur.character }
}

// 开局：type='script'|'sandbox'
export function startSession(type: 'script' | 'sandbox', lessonId: string) {
  cur = { lessonId, type, character: '', decisions: [], startedAt: Date.now(), nodeEnterAt: Date.now(), lastNode: '', ended: false }
}

// 选角：剧本杀开局后调用（弃坑局也能带上角色；startSession 不依赖它）
export function setCharacter(id: string) {
  if (cur.ended) return
  cur.character = id
}

// 每次选择：node=act_no(剧本杀) 或 node_id(沙盘)，dwellMs=在该幕/节点的停留
export function trackDecision(node: string | number, optIdx: number, dwellMs?: number) {
  if (cur.ended) return
  cur.lastNode = node
  const d: Record<string, unknown> = cur.type === 'script'
    ? { act_no: node, choice_idx: optIdx }
    : { node_id: node, opt_idx: optIdx }
  d.dwell_ms = dwellMs ?? Math.max(0, Date.now() - cur.nodeEnterAt)
  cur.decisions.push(d)
}

// 完局：endingId 有值；shareClicked=结局页点过分享/复制链接；nonce=play_data 签发的完局凭据（服务端 verified 判定）
export function endSession(endingId: string, shareClicked = false, nonce = '') {
  if (cur.ended || !cur.type || !cur.lessonId) return
  cur.ended = true
  send({ ...base(), decision_seq: cur.decisions, abandon_node: '', ending_id: endingId, share_clicked: shareClicked, dwell_total_ms: Date.now() - cur.startedAt, nonce })
}

// 弃坑：关页/路由离开且未完局
export function abandonSession(node: string | number) {
  if (cur.ended || !cur.type || !cur.lessonId) return
  cur.ended = true
  send({ ...base(), decision_seq: cur.decisions, abandon_node: String(node), ending_id: '', share_clicked: false, dwell_total_ms: Date.now() - cur.startedAt })
}

// 一次性访问上报（导读/探究等无完局/弃坑概念的模块）：挂载时上报一次，只计访问数（V1 埋点最小集）
export function trackVisit(lessonId: string, type: 'inquiry' | 'guide' = 'inquiry') {
  post({
    lesson_id: lessonId, session_type: type, channel: getChannel(), user_id: getUserId(),
    decision_seq: [], abandon_node: '', ending_id: '', share_clicked: false, dwell_total_ms: 0,
  })
}

// 分享事件（V0.2 结局卡出来前用「复制链接」代替）：轻量上报，服务端归并到最近一局（不重发整局，防完局率虚高）
export function reportShare(endingId: string) {
  if (!cur.type || !cur.lessonId) return
  send({ ...base(), share_event: true, ending_id: endingId })
}

// pagehide 兜底（spec: portal-progress-stats D2）：直接关标签页/刷新/切后台被杀时，
// Vue 的 onBeforeUnmount 弃坑上报不会执行，这里补一次；路由内跳转不触发 pagehide（SPA 不卸载文档）。
// abandon_node 空串语义=完局，兜底弃坑必须带非空节点：优先最近决策节点，无决策回落 'pageclose'
if (typeof window !== 'undefined') {
  window.addEventListener('pagehide', () => {
    if (cur.ended || !cur.type || !cur.lessonId) return
    abandonSession(cur.lastNode || 'pageclose')
  })
}
