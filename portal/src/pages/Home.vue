<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getCatalog } from '../api'
import type { PkgCard } from '../api'
import { DYNASTIES, dynastyLabel } from '@xueban/shared'
import DynastySheet from '../components/DynastySheet.vue'

const route = useRoute()
const router = useRouter()
const pkgs = ref<PkgCard[] | null>(null)
const err = ref('')
const sheetOpen = ref(false)

// 朝代页签（单选）：era 空串 = 默认显示第一个有卷宗的朝代分区；首页一次只看一个朝代
const era = ref(typeof route.query.era === 'string' ? route.query.era : '')
watch(era, (v) => router.replace({ query: v ? { era: v } : {} })) // URL 同步：刷新/分享保持筛选态

const counts = computed<Record<string, number>>(() => {
  const out: Record<string, number> = {}
  for (const p of pkgs.value || []) if (p.dynasty) out[p.dynasty] = (out[p.dynasty] || 0) + 1
  return out
})
const activeDyns = computed(() => {
  const set = new Set(Object.keys(counts.value))
  if (era.value) set.add(era.value) // 弹层选中的空朝代也要在胶囊条可见（选中态不消失）
  return DYNASTIES.filter((d) => set.has(d.id)).map((d) => ({ ...d, count: counts.value[d.id] || 0 }))
})

// 页签语义：未显式选择时默认落到第一个有卷宗的朝代；分区保持 DYNASTIES 时间序，
// 未匹配朝代的卷宗归入「其他」兜底组，一次只渲染当前页签对应的分区
const effEra = computed(() => era.value || DYNASTIES.find((d) => (counts.value[d.id] || 0) > 0)?.id || '')
const dynGroups = computed(() => {
  const list = pkgs.value || []
  const groups: { id: string; label: string; items: PkgCard[] }[] = []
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
        <button v-for="d in activeDyns" :key="d.id" class="pill" :class="{ on: effEra === d.id }" @click="pick(d.id)">
          {{ d.label }} {{ d.count }}
        </button>
        <button class="pill more" @click="sheetOpen = true">更多朝代 ▾</button>
      </div>
      <div v-if="!dynGroups.length" class="empty-dyn">该朝代暂无卷宗，去看看其他时代吧</div>
      <template v-else>
        <section v-for="g in dynGroups" :key="g.id" class="dyn-sec">
          <div class="sec-head">
            <span class="sec-name">{{ g.label }}<span class="sec-cnt">{{ g.items.length }} 卷</span></span>
            <button class="sec-link" @click="goAll()">查看全部 →</button>
          </div>
          <div class="wall">
            <article v-for="p in g.items" :key="p.lesson_id" class="card" @click="open(p)">
              <div class="card-top">
                <h3>{{ p.title }}</h3>
                <span v-if="p.dynasty" class="card-dynasty">{{ dynastyLabel(p.dynasty) }}</span>
              </div>
              <div class="era">{{ p.era || '历史卷宗' }}</div>
              <p class="hook">{{ p.hook || '一段历史，一次抉择。' }}</p>
              <div class="tags">
                <span v-if="p.folds.script" class="tag">入局</span>
                <span v-if="p.folds.content" class="tag">导读</span>
                <span v-if="p.folds.sandbox" class="tag">沙盘</span>
                <span v-if="p.folds.inquiry" class="tag">探究</span>
              </div>
            </article>
          </div>
        </section>
      </template>
      <DynastySheet v-model:open="sheetOpen" :model-value="era" :counts="counts"
        @select="(id: string) => (era = id)" />
    </template>
  </main>
</template>
