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

// 朝代筛选（单选）：era 空串 = 全部；胶囊条只展示有内容的朝代（全量 taxonomy 在弹层里）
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
const shown = computed(() =>
  !pkgs.value ? [] : era.value ? pkgs.value.filter((p) => p.dynasty === era.value) : pkgs.value)

function pick(id: string) {
  era.value = era.value === id ? '' : id // 单选：再点已选中项复位为全部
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
      <h1>一课四折 · 走进一段真实的历史</h1>
      <p>每份卷宗以真实史料为底：入局推演 → 案卷导读 → 沙盘演练 → 深度探究，四折层层展开。</p>
    </section>
    <div v-if="err" class="err">{{ err }}</div>
    <div v-else-if="!pkgs" class="loading">开启卷宗架…</div>
    <template v-else>
      <div class="filterbar">
        <button class="pill" :class="{ on: !era }" @click="era = ''">全部 {{ pkgs.length }}</button>
        <button v-for="d in activeDyns" :key="d.id" class="pill" :class="{ on: era === d.id }" @click="pick(d.id)">
          {{ d.label }} {{ d.count }}
        </button>
        <button class="pill more" @click="sheetOpen = true">更多朝代 ▾</button>
      </div>
      <div v-if="era && !shown.length" class="empty-dyn">该朝代暂无卷宗，去看看其他时代吧</div>
      <div v-else class="wall">
        <article v-for="p in shown" :key="p.lesson_id" class="card" @click="open(p)">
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
      <DynastySheet v-model:open="sheetOpen" :model-value="era" :counts="counts"
        @select="(id: string) => (era = id)" />
    </template>
  </main>
</template>
