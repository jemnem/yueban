<script setup lang="ts">
/** 全部卷宗列表页：无筛选，纯列出所有已上架课件。
 *  同一列表双端两种浏览方式（与卡片墙共用 640px 断点）——
 *  Web（≥640px）经典页码分页；移动端（<640px）分批加载按钮。
 *  匿名权益分层（spec: add-anon-trial-entitlement D4）：非体验卷封印态，点行弹登录引导层。 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getCatalog } from '../api'
import type { PkgCard } from '../api'
import { loggedIn } from '../auth'
import { dynastyLabel } from '@xueban/shared'
import LoginGuideSheet from '../components/LoginGuideSheet.vue'

const PAGE_WEB = 10    // Web 每页条数
const PAGE_MOBILE = 8  // 移动端每批条数

const router = useRouter()
const route = useRoute()
const pkgs = ref<PkgCard[] | null>(null)
const err = ref('')

// 双端模式：≥640px 分页器，否则分批加载
const mq = window.matchMedia('(min-width: 640px)')
const isWide = ref(mq.matches)
const onMq = (e: MediaQueryListEvent) => (isWide.value = e.matches)
mq.addEventListener('change', onMq)
onBeforeUnmount(() => mq.removeEventListener('change', onMq))

const list = computed(() => pkgs.value || [])
// 匿名视角（spec: add-anon-trial-entitlement D4）：非体验卷封印态
const anon = computed(() => !loggedIn.value)
const guideLesson = ref<PkgCard | null>(null)
function onRow(p: PkgCard) {
  if (anon.value && !p.is_trial) guideLesson.value = p
  else open(p)
}
function goLogin() {
  guideLesson.value = null
  router.push({ path: '/login', query: { redirect: route.fullPath } })
}

// Web 分页 / 移动端分批两套状态；模式切换时重置，避免越界
const page = ref(1)
const shown = ref(PAGE_MOBILE)
watch(isWide, (w) => {
  if (w) page.value = 1
  else shown.value = PAGE_MOBILE
})

const totalPages = computed(() => Math.max(1, Math.ceil(list.value.length / PAGE_WEB)))
const webRows = computed(() => list.value.slice((page.value - 1) * PAGE_WEB, page.value * PAGE_WEB))
const mobileRows = computed(() => list.value.slice(0, shown.value))
const remainMobile = computed(() => list.value.length - shown.value)

function setPage(p: number) {
  page.value = Math.min(Math.max(1, p), totalPages.value)
}
function loadMore() {
  if (remainMobile.value > 0) shown.value += PAGE_MOBILE
  else shown.value = PAGE_MOBILE // 全部加载后按钮变「收起」
}
// 返回上一页：站内跳转进来的走历史记录；直接打开/分享链接进入时兜底回首页
function goBack() {
  if (window.history.state?.back != null) router.back()
  else router.push('/')
}
onMounted(async () => {
  try {
    pkgs.value = (await getCatalog()).packages
  } catch (e: any) {
    err.value = e.message
  }
})
const open = (p: PkgCard) => router.push(`/pkg/${p.lesson_id}`)
</script>

<template>
  <main class="page page-wide">
    <section class="hero">
      <button class="back-btn" @click="goBack">← 返回</button>
      <h1>全部卷宗</h1>
      <p>已上架 {{ list.length }} 卷，点击进入详情。</p>
    </section>
    <div v-if="err" class="err">{{ err }}</div>
    <div v-else-if="!pkgs" class="loading">开启卷宗架…</div>
    <template v-else>
      <div v-if="!list.length" class="empty-dyn">卷宗架上暂无已上架的剧本杀，请稍后再来。</div>
      <div v-else class="ls-list">
        <button v-for="p in (isWide ? webRows : mobileRows)" :key="p.lesson_id" class="ls-row"
          :class="{ 'trial-locked': anon && !p.is_trial }" @click="onRow(p)">
          <span class="ls-title">{{ p.title }}<span v-if="anon && p.is_trial" class="trial-flag">体验</span></span>
          <span v-if="anon && !p.is_trial" class="ls-dyn lock-txt">🔒 登录后解锁</span>
          <span v-else class="ls-dyn">{{ p.dynasty ? dynastyLabel(p.dynasty) : p.era || '历史卷宗' }}</span>
        </button>
      </div>
      <!-- Web：经典页码分页 -->
      <div v-if="isWide && list.length" class="pager">
        <button class="pg-btn" :disabled="page === 1" aria-label="上一页" @click="setPage(page - 1)">‹</button>
        <button v-for="n in totalPages" :key="n" class="pg-btn" :class="{ on: page === n }" @click="setPage(n)">
          {{ n }}
        </button>
        <button class="pg-btn" :disabled="page === totalPages" aria-label="下一页" @click="setPage(page + 1)">›</button>
      </div>
      <!-- 移动端：分批加载 -->
      <button v-else-if="list.length" class="load-more" @click="loadMore">
        {{ remainMobile > 0 ? `加载更多 · 还剩 ${remainMobile} 卷` : `已全部加载 ${list.length} 卷 · 收起` }}
      </button>
    </template>
    <LoginGuideSheet :open="!!guideLesson" :title="guideLesson?.title"
      @close="guideLesson = null" @go-login="goLogin" />
  </main>
</template>

<style scoped>
/* 封印态列表行（spec: add-anon-trial-entitlement D4）：追加样式，不动既有 .ls-row 规则 */
.ls-row.trial-locked { opacity: 0.55; }
.ls-row.trial-locked .ls-title { filter: blur(1px); }
.trial-flag { display: inline-block; margin-left: 8px; font-family: var(--serif); font-size: 11px;
  color: var(--gold); border: 1px solid rgba(166, 124, 46, 0.5); background: rgba(166, 124, 46, 0.12);
  border-radius: 4px; padding: 1px 7px; letter-spacing: 1px; vertical-align: middle; }
.lock-txt { color: var(--gold); }
</style>
