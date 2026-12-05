<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getAnonUuid } from '../user'
import { sendOtp, verifyOtp, markLoggedIn } from '../auth'
import { postEmailLogin } from '../api'

const route = useRoute()
const router = useRouter()

// ---------- 步骤一：邮箱 + 发码（60s 倒计时，重发独立呈现） ----------
const email = ref('')
const EMAIL_RE = /^\S+@\S+\.\S+$/
const emailValid = computed(() => EMAIL_RE.test(email.value.trim()))
const sending = ref(false)
const sentOk = ref(false)
const countdown = ref(0)
let timer: ReturnType<typeof setInterval> | undefined
const otpError = ref('')
const verifyOtpFn = ref<((params: { token: string | number }) => any) | null>(null)

async function onSendCode() {
  if (!emailValid.value || sending.value || countdown.value > 0) return
  sending.value = true
  otpError.value = ''
  sentOk.value = false
  try {
    verifyOtpFn.value = await sendOtp(email.value.trim())
    // 重发/首次发码统一清空旧验证码，从第一格重新输入
    digits.value = Array(6).fill('')
    sentOk.value = true
    countdown.value = 60
    timer = setInterval(() => {
      countdown.value -= 1
      if (countdown.value <= 0 && timer) { clearInterval(timer); timer = undefined }
    }, 1000)
    focusAt(0)
  } catch (e: any) {
    const raw = String(e?.message ?? '')
    otpError.value = /failed to fetch|networkerror|load failed|connection/i.test(raw)
      ? '网络开小差了，检查一下网络再试一次'
      : (e?.message || '验证码发送失败')
  } finally {
    sending.value = false
  }
}

// ---------- 步骤二：6 位分段验证码（覆盖式输入：聚焦即全选，重打直接覆盖） ----------
const digits = ref<string[]>(Array(6).fill(''))
const inputs = ref<HTMLInputElement[]>([])
const code = computed(() => digits.value.join(''))
const verifying = ref(false)

function onFocus(ev: Event) {
  (ev.target as HTMLInputElement).select()  // 全选已有字符：再输入即覆盖
}

function onDigit(i: number, ev: InputEvent) {
  const el = ev.target as HTMLInputElement
  if (ev.data && /\d/.test(ev.data)) {
    digits.value[i] = ev.data
    el.value = ev.data
    if (i < 5) focusAt(i + 1)
    else if (code.value.length === 6) onVerify()  // 填满自动提交
  }
  // 删除（data 为空）交给 onBackspace/v-model 同步，不干预
}

function onPaste(ev: ClipboardEvent) {
  const text = ev.clipboardData?.getData('text') ?? ''
  const v = text.replace(/\D/g, '').slice(0, 6)
  if (!v) return
  ev.preventDefault()
  for (let k = 0; k < 6; k++) digits.value[k] = v[k] ?? ''
  if (v.length === 6) onVerify()
  else focusAt(Math.min(5, v.length - 1))
}

function onBackspace(i: number, ev: KeyboardEvent) {
  if (digits.value[i]) { digits.value[i] = ''; return }
  if (i > 0) {
    focusAt(i - 1)
    digits.value[i - 1] = ''
    ev.preventDefault()
  }
}

function focusAt(i: number) {
  inputs.value[i]?.focus()
}

// ---------- 成功态：朱印落章 → 回来源页（design D4） ----------
const done = ref(false)
const doneTitle = ref<HTMLHeadingElement | null>(null)

async function onVerify() {
  if (code.value.length !== 6 || verifying.value || !verifyOtpFn.value) return
  verifying.value = true
  otpError.value = ''
  try {
    // 1. CloudBase 验码登录（验证码生成/校验托管，本端不自建）
    const { accessToken, email: loginEmail } = await verifyOtp(verifyOtpFn.value as any, code.value)
    // 2. 后端绑定 + 换取门户会话（服务端同事务把本机匿名进度并入账号派生键档案）
    const bind = await postEmailLogin(getAnonUuid(), accessToken)
    markLoggedIn(loginEmail || email.value.trim(), bind.user_key, bind.token)
    // 3. 页内朱印成功反馈（取代 toast），随后回跳来源页恢复意图
    done.value = true
    await nextTick()
    doneTitle.value?.focus()
    const reduced = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    setTimeout(() => {
      const back = typeof history.state?.back === 'string' ? history.state.back : ''
      router.push((route.query.redirect as string) || back || '/me')
    }, reduced ? 0 : 1100)
  } catch (e: any) {
    const raw = String(e?.message ?? '')
    if (/failed to fetch|networkerror|load failed|connection/i.test(raw)) {
      otpError.value = '网络开小差了，检查一下网络再试一次'
    } else {
      otpError.value = e?.message || '登录失败，请重试'
    }
  } finally {
    verifying.value = false
  }
}

onMounted(() => document.getElementById('login-email')?.focus())
onBeforeUnmount(() => { if (timer) clearInterval(timer) })
</script>

<template>
  <main class="login-stage">
    <!-- 桌面（≥640px）：墨色卷宗封面 -->
    <aside class="login-cover" aria-hidden="true">
      <div class="lc-frame"></div>
      <div class="lc-vtitle">翻开一卷历史</div>
      <div class="lc-vsub">入局 · 揭底 · 沙盘 · 议史</div>
      <div class="lc-line"></div>
      <div class="lc-seal"><span>学伴</span></div>
      <div class="lc-foot">知乎学伴 · 玩家门户</div>
    </aside>

    <section class="login-main">
      <!-- 移动（<640px）：题签页眉 + 序章面包屑 -->
      <header class="login-head">
        <div class="lh-seal" aria-hidden="true"><b>学</b></div>
        <div class="lh-brand">知乎学伴<b>玩家门户 · 登录序章</b></div>
        <p class="lh-crumb">入局 · 揭底 · 沙盘 · 议史 —— <em>第零折</em></p>
      </header>

      <div v-if="!done" class="paper login-card">
        <p class="kicker">登录序章</p>
        <h1>登录 / 注册</h1>
        <p class="login-lede">一封邮件的事：验证通过即创建账号。</p>

        <label class="login-label" for="login-email">邮箱地址</label>
        <div class="login-row">
          <input
            id="login-email"
            v-model="email"
            class="login-input"
            type="email"
            inputmode="email"
            autocomplete="email"
            placeholder="you@example.com"
            @input="otpError = ''"
            @keyup.enter="onSendCode"
          />
          <button
            class="primary login-send login-send-web"
            :disabled="!emailValid || sending || countdown > 0"
            @click="onSendCode"
          >
            {{ sending ? '发送中…' : '获取验证码' }}
          </button>
        </div>
        <button
          class="primary login-send login-send-m"
          :disabled="!emailValid || sending || countdown > 0"
          @click="onSendCode"
        >
          {{ sending ? '发送中…' : countdown > 0 ? '已发送' : '向这个邮箱发送验证码' }}
        </button>

        <template v-if="verifyOtpFn">
          <label class="login-label" style="margin-top: 18px" for="login-code-0">验证码（6 位，邮件里找）</label>
          <div class="login-codes">
            <input
              v-for="(_, i) in 6"
              :key="i"
              :id="i === 0 ? 'login-code-0' : undefined"
              :ref="(el) => { if (el) inputs[i] = el as HTMLInputElement }"
              :value="digits[i]"
              :class="{ filled: !!digits[i] }"
              class="login-code"
              type="text"
              inputmode="numeric"
              maxlength="1"
              autocomplete="one-time-code"
              :disabled="verifying"
              @input="onDigit(i, $event)"
              @focus="onFocus"
              @paste="onPaste"
              @keydown.backspace="onBackspace(i, $event)"
              @keyup.enter="onVerify"
            />
          </div>
          <div class="login-meta">
            <span>已发送至邮箱，注意查收</span>
            <button class="login-resend" :disabled="countdown > 0" @click="onSendCode">
              {{ countdown > 0 ? `${countdown}s 后重发` : '重新发送' }}
            </button>
          </div>
          <button
            class="primary login-go"
            :disabled="code.length !== 6 || verifying"
            @click="onVerify"
          >
            {{ verifying ? '验证中…' : '验证并进入' }}
          </button>
        </template>

        <p v-if="otpError" class="login-note err" role="alert">{{ otpError }}</p>
        <p v-if="sentOk && !otpError" class="login-note ok" role="status">
          验证码已发出，去邮箱翻一下（可能躺在新邮件或垃圾箱）
        </p>
      </div>

      <div v-else class="login-done">
        <div class="login-stamp"><span>已进入</span></div>
        <h2 ref="doneTitle" tabindex="-1">欢迎回到卷宗房</h2>
        <p>正在打开你的进度……</p>
      </div>
    </section>
  </main>
</template>
