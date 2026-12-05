<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getCatalog } from '../api'
import type { PkgCard } from '../api'
import { loggedIn } from '../auth'
import { DYNASTIES } from '@xueban/shared'
import DynastySheet from '../components/DynastySheet.vue'
import LockedPkgCard from '../components/LockedPkgCard.vue'
import LoginGuideSheet from '../components/LoginGuideSheet.vue'

const route = useRoute()
const router = useRouter()
const pkgs = ref<PkgCard[] | null>(null)
const err = ref('')
const sheetOpen = ref(false)

// 匿名权益分层（spec: add-anon-trial-entitlement D3）：匿名视角页签最前置「体验卡」分区
const TRIAL = '__trial__'
const anon = computed(() => !loggedIn.value)

// 朝代页签（单选）：era 空串 = 默认显示第一个有卷宗的朝代分区；首页一次只看一个朝代
const era = ref(typeof route.query.era === 'string' ? route.query.era : '')
watch(era, (v) => router.replace({ query: v ? { era: v } : {} })) // URL 同步：刷新/分享保持筛选态

const counts = computed<Record<string, number>>(() => {
  const out: Record<string, number> = {}
  for (const p of pkgs.value || []) if (p.dynasty) out[p.dynasty] = (out[p.dynasty] || 0) + 1
  return out
})
const trialItems = computed(() => (pkgs.value || []).filter((p) => p.is_trial))
const activeDyns = computed(() => {
  const set = new Set(Object.keys(counts.value))
  if (era.value) set.add(era.value) // 弹层选中的空朝代也要在胶囊条可见（选中态不消失）
  return DYNASTIES.filter((d) => set.has(d.id)).map((d) => ({ ...d, count: counts.value[d.id] || 0 }))
})

// 匿名默认选中「体验卡」分区（体验卷可能不在首朝代分区，保证首屏曝光）；
// 登录后「体验卡」页签消失，回落首个有卷朝代
const effEra = computed(() => {
  if (anon.value && trialItems.value.length && (!era.value || era.value === TRIAL)) return TRIAL
  if (era.value && era.value !== TRIAL) return era.value
  return DYNASTIES.find((d) => (counts.value[d.id] || 0) > 0)?.id || ''
})
watch(anon, (a) => { if (!a && era.value === TRIAL) era.value = '' }) // 登录瞬间退出体验卡分区

const dynGroups = computed(() => {
  const list = pkgs.value || []
  if (effEra.value === TRIAL) {
    return [{ id: TRIAL, label: '体验卡', hint: '免登录畅玩', items: trialItems.value }]
  }
  const groups: { id: string; label: string; hint?: string; items: PkgCard[] }[] = []
  for (const d of DYNASTIES) {
    const items = list.filter((p) => p.dynasty === d.id)
    if (items.length) groups.push({ id: d.id, label: d.label, items })
  }
  const others = list.filter((p) => !p.dynasty || !DYNASTIES.some((d) => d.id === p.dynasty))
  if (others.length) groups.push({ id: 'other', label: '其他', items: others })
  return effEra.value ? groups.filter((g) => g.id === effEra.value) : groups
})

function pick(id: string) {
  era.value = id // 页签切换：不设「全部」态，看全部走「查看全部 →」列表页
}
function goAll() {
  router.push({ path: '/all' })
}

// 登录引导层（D4）：封印卡 → 引导 → 登录回跳来源页恢复意图
const guideLesson = ref<PkgCard | null>(null)
function goLogin() {
  guideLesson.value = null
  router.push({ path: '/login', query: { redirect: route.fullPath } })
}

onMounted(async () => {
  try {
    pkgs.value = (await getCatalog()).packages
    if (!pkgs.value.length) err.value = '卷宗架上暂无已上架的剧本杀，请稍后再来。'
  } catch (e: any) {
    err.value = e.message
  }
})
const open = (p: PkgCard) => router.push(`/pkg/${p.lesson_id}`)
</script>

<template>
  <main class="page page-wide">
    <section class="hero">
      <h1>不同的视角，体验一段真实的历史</h1>
    </section>
    <div v-if="err" class="err">{{ err }}</div>
    <div v-else-if="!pkgs" class="loading">开启卷宗架…</div>
    <template v-else>
      <div class="filterbar">
        <button v-if="anon && trialItems.length" class="pill" :class="{ on: effEra === TRIAL }" @click="pick(TRIAL)">
          体验卡 {{ trialItems.length }}
        </button>
        <button v-for="d in activeDyns" :key="d.id" class="pill" :class="{ on: effEra === d.id }" @click="pick(d.id)">
          {{ d.label }} {{ d.count }}
        </button>
        <button class="pill more" @click="sheetOpen = true">更多朝代 ▾</button>
      </div>
      <div v-if="!dynGroups.length" class="empty-dyn">该朝代暂无卷宗，去看看其他时代吧</div>
      <template v-else>
        <section v-for="g in dynGroups" :key="g.id" class="dyn-sec">
          <div class="sec-head">
            <span class="sec-name">{{ g.label }}<span class="sec-cnt">{{ g.items.length }} 卷{{ g.hint ? ` · ${g.hint}` : '' }}</span></span>
            <button class="sec-link" @click="goAll()">查看全部 →</button>
          </div>
          <div class="wall">
            <LockedPkgCard v-for="p in g.items" :key="p.lesson_id" :pkg="p"
              :locked="anon && !p.is_trial" :show-flag="anon && g.id !== TRIAL"
              @open="open(p)" @guide="guideLesson = p" />
          </div>
        </section>
      </template>
      <DynastySheet v-model:open="sheetOpen" :model-value="era" :counts="counts"
        @select="(id: string) => (era = id)" />
      <LoginGuideSheet :open="!!guideLesson" :title="guideLesson?.title"
        @close="guideLesson = null" @go-login="goLogin" />
    </template>
  </main>
</template>
