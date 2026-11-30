<script setup lang="ts">
/** 结局页（design D8）：结局卡 + 真实历史对照 + 行动钩子（进导读/再走一次/回卷宗） */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getPlay } from '../api'
import { takeLastEnding } from '../session'

const route = useRoute()
const router = useRouter()
const info = ref(takeLastEnding(route.params.id as string))
const reveal = ref<any>(null)

onMounted(async () => {
  if (!info.value) {
    // 兜底：完局数据在服务端（本页可达 = 有完局记录）→ 用揭底折还原角色真实结局
    try {
      const d = await getPlay(route.params.id as string)
      reveal.value = d.folds?.reveal || null
    } catch { /* 404 由 err 显示 */ }
  }
})

const realEnd = computed(() => {
  // 真实结局：该角色 real=true 的结局文案（游玩页存了就用，否则从揭底折拿）
  return info.value?.real ? info.value : null
})
const toGuide = () => router.push(`/lesson/${route.params.id}`)
const again = () => router.push(`/play/${route.params.id}`)
const toReplay = () => router.push(`/pkg/${route.params.id}`)
</script>

<template>
  <main class="page">
    <div v-if="!info && !reveal" class="loading">展开结局…</div>
    <template v-else>
      <div class="end-hero">
        <div class="cap">终 局</div>
      </div>
      <div class="end-layout">
        <section v-if="info" class="end-card">
        <h2>{{ info.endingTitle }}</h2>
        <div class="sub">{{ info.charName }} · {{ info.tone }}</div>
        <div class="body">{{ info.endingSub }}</div>
        <div class="end-stats">
          <span class="tag">命运 {{ info.fate }}</span>
          <span class="tag">{{ info.decisions.length }} 次抉择</span>
          <span class="tag" :style="info.real ? 'color: var(--accent)' : ''">{{ info.real ? '史实之路' : '推演之路' }}</span>
        </div>
        <!-- 真实历史对照（D9 复盘全揭） -->
        <div class="real-box">
          <b>史实里</b>：{{ info.real ? '你走的正是历史的原路。当事人的每一次落子，都和你此刻一样重若千钧。' : '历史的当事人没有走这条路。回「揭底」看看，哪一步开始分岔？' }}
        </div>
      </section>
      <section v-else-if="reveal?.characters?.length" class="end-card">
        <h2>复盘揭底</h2>
        <div class="body" style="font-size: 13px">
          <div v-for="c in reveal.characters" :key="c.id" class="reveal-item">
            <b>{{ c.name }}</b>（{{ c.identity }}）· 真实选择：{{ c.real_choice || '——' }}
          </div>
        </div>
      </section>
      <div class="end-actions play-foot">
        <button class="primary" @click="toGuide">进入案卷导读 →</button>
        <button class="ghost" @click="again">再走一次</button>
        <button class="ghost" @click="toReplay">回到卷宗</button>
      </div>
      </div>
    </template>
  </main>
</template>
