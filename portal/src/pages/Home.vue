<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { getCatalog } from '../api'
import type { PkgCard } from '../api'

const router = useRouter()
const pkgs = ref<PkgCard[] | null>(null)
const err = ref('')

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
    <div v-else class="wall">
      <article v-for="p in pkgs" :key="p.lesson_id" class="card" @click="open(p)">
        <h3>{{ p.title }}</h3>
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
  </main>
</template>
