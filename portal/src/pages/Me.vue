<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { loggedIn, loginEmail, signOut, authAvailable, getUserKey } from '../auth'
import { getMeSummary, getProfile, putProfile, type MeSummary } from '../api'
import { notify } from '../ui'

const router = useRouter()

/** 视觉与交互事实来源：prototypes/me-profile.html（spec: add-account-profile-progress） */

const summary = ref<MeSummary | null>(null)
const nickname = ref<string | null>(null)
const loading = ref(true)

const hasProgress = computed(() =>
  (summary.value?.finished_count ?? 0) > 0)
// 续读卡（spec: portal-progress-stats D1）：服务端档案里的「上次玩的课件」，跨设备可续
const recent = computed(() => summary.value?.recent ?? null)
// 空状态判定：「书架还是空的」只对真正没动过书架的用户展示——
// 有完局印记 / 有上次读到 / 有进行中的课件，任一存在都不算空（匿名 active_count 同样计入）
const hasActivity = computed(() =>
  hasProgress.value || !!recent.value || (summary.value?.active_count ?? 0) > 0)
const lastAtText = computed(() => {
  const iso = recent.value?.last_at
  if (!iso) return ''
  const d = new Date(iso)
  if (isNaN(d.getTime())) return ''
  const p = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())} 读过`
})
function onResume() {
  const r = recent.value
  if (!r) return
  // 回到课件首页（上次读到的是「课件」粒度，四个产物任选；直达剧本杀的旧口径已废弃）
  router.push(`/pkg/${r.lesson_id}`)
}
// 昵称兜底：未设置时展示邮箱前缀（spec account-profile 登录态布局）
const displayName = computed(() =>
  nickname.value || loginEmail.value.split('@')[0] || '已登录')

onMounted(async () => {
  try {
    summary.value = await getMeSummary()
    if (loggedIn.value && getUserKey()) {
      nickname.value = (await getProfile()).nickname
    }
  } catch { /* 概览失败静默：页面仍可用 */ }
  loading.value = false
})

function onLogin() {
  // 知乎 OAuth 未批准前不展示（spec: email-otp-login 任务 6.1），登录入口走邮箱验证码
  // 携带来源页：登录成功后回跳「我的」恢复意图（optimize-email-login-flow design D4）
  router.push({ path: '/login', query: { redirect: '/me' } })
}

async function onLogout() {
  await signOut()
  // SIGNED_OUT 事件会把 loggedIn 归零（auth.ts onAuthStateChange）；本机匿名进度不受影响
  notify('已退出登录，本机进度保留')
  router.go(0)
}

// ---------- 昵称编辑弹层 ----------
const showNick = ref(false)
const nickInput = ref('')
const nickBusy = ref(false)

function openNick() {
  nickInput.value = nickname.value || ''
  showNick.value = true
}

async function saveNick() {
  const v = nickInput.value.trim()
  if (!v) { notify('先起个名字（1–12 字）'); return }
  if (v.length > 12) { notify('昵称最长 12 字'); return }
  nickBusy.value = true
  try {
    nickname.value = (await putProfile(v)).nickname
    showNick.value = false
    notify('名字已保存')
  } catch (e: any) {
    notify(e?.message === '请求失败（422）' ? '昵称须为 1–12 字' : '保存失败，稍后再试')
  } finally {
    nickBusy.value = false
  }
}
</script>

<template>
  <main class="page">
    <section class="hero">
      <h1>我的卷宗</h1>
      <p v-if="!loggedIn">登录后解锁全部历史档案，进度与资料归到邮箱名下</p>
    </section>
    <div class="me-grid">

      <!-- 账号卡（昵称 + 改昵称） -->
      <div v-if="loggedIn" class="me-card me-acct">
        <p class="kicker">我的账号</p>
        <div class="me-nick-row">
          <b class="me-nick">{{ displayName }}</b>
          <button class="me-nick-edit" @click="openNick">改昵称</button>
        </div>
        <div class="me-mail">{{ loginEmail || '已登录' }}</div>
        <div class="me-acct-foot">
          <span class="me-motto">以史为卷 · 以你为名</span>
          <span style="flex: 1"></span>
          <button class="me-foot-btn me-quiet" @click="onLogout">退出登录</button>
        </div>
      </div>

      <!-- 匿名态：登录引导卡（知乎入口在其能力启用前不展示） -->
      <div v-else class="me-card me-acct">
        <p class="kicker">我的账号</p>
        <h3>未登录</h3>
        <p class="me-sub">登录后可解锁全部历史档案，还能起一个属于自己的名字。</p>
        <button v-if="authAvailable" class="primary me-block-btn" style="font-size: 15px; padding: 13px"
                @click="onLogin">使用邮箱验证码登录</button>
        <p v-else class="me-sub" style="margin-top: 14px">登录暂未开放</p>
      </div>

      <!-- 继续阅读卡（合并「上次读到」+「已读完 N/M 卷」进度；分母=上架课件数，仅登录态展示） -->
      <div v-if="loggedIn && (recent || hasProgress)" class="me-card me-recent">
        <!-- 续读按钮提右上角：标题行一行放下，卡片更矮 -->
        <div class="me-recent-head">
          <p class="kicker">继续阅读</p>
          <button v-if="recent" class="me-resume-btn" @click="onResume">续读 →</button>
          <button v-else class="me-resume-btn" @click="router.push('/')">去书架 →</button>
        </div>
        <template v-if="recent">
          <b class="me-nick">{{ recent.title }}</b>
          <div class="me-mail">{{ lastAtText }}</div>
        </template>
        <!-- 进度双格收在卡片底部：已读完（含分母）/ 进行中 -->
        <div v-if="(summary?.total_count ?? 0) > 0" class="me-prog-row">
          <div class="me-prog-cell">
            <b class="done">{{ summary?.finished_count ?? 0 }}<span class="denom">/{{ summary?.total_count }}</span></b>
            <span>已读完</span>
          </div>
          <div class="me-prog-cell">
            <b class="doing">{{ summary?.active_count ?? 0 }}</b>
            <span>进行中</span>
          </div>
        </div>
      </div>

      <!-- 空状态仪式感（无任何游玩记录时）：待启朱印 -->
      <div v-if="!loading && !hasActivity" class="me-empty">
        <div class="me-vseal"><span>待启</span></div>
        <h3>书架还是空的</h3>
        <p>四折一路走完，才能在这枚印记上落章。<br>挑一卷历史，从「入局」开始。</p>
        <button class="primary" style="font-size: 15px; padding: 13px 22px"
                @click="router.push('/')">去卷宗架看看</button>
      </div>
    </div>

    <!-- 昵称编辑弹层 -->
    <div v-if="showNick" class="me-overlay" @click.self="showNick = false">
      <div class="me-modal" role="dialog" aria-modal="true" aria-label="修改昵称">
        <h4>起个名字</h4>
        <p class="me-sub">会出现在卷宗对话里，最长 12 字。</p>
        <input v-model="nickInput" maxlength="12" placeholder="输入昵称" aria-label="昵称输入"
               @keyup.enter="saveNick">
        <div class="me-modal-row">
          <button class="me-modal-cancel" @click="showNick = false">取消</button>
          <button class="primary" style="font-size: 14px; padding: 11px" :disabled="nickBusy"
                  @click="saveNick">保存</button>
        </div>
      </div>
    </div>
  </main>
</template>
