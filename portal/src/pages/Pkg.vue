<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getPlay } from '../api'
import type { PlayData } from '../api'
import LoginGuideSheet from '../components/LoginGuideSheet.vue'

const route = useRoute()
const router = useRouter()
const data = ref<PlayData | null>(null)
const err = ref('')
// 体验卷兜底（spec: add-anon-trial-entitlement）：匿名直达非体验卷 URL → 登录引导（不透出技术错误）
const trialLocked = ref(false)

onMounted(async () => {
  try {
    data.value = await getPlay(route.params.id as string)
  } catch (e: any) {
    if (e?.code === 403 || e?.code === 'TRIAL_LOCKED') trialLocked.value = true
    else err.value = e.message
  }
})
function goLogin() {
  trialLocked.value = false
  router.push({ path: '/login', query: { redirect: route.fullPath } })
}

const script = computed(() => data.value?.folds?.script)


// 折卡显示规则：产物存在 → 显示（全折开锁，仅审核闸门；完局只作统计不影响入口）；产物不存在 → 整卡隐藏（管理后台未生成的折不出现）
const avail = computed<{ content: boolean; sandbox: boolean; inquiry: boolean }>(() => data.value?.folds_available || { content: false, sandbox: false, inquiry: false })
const folds = computed(() => {
  const scriptOk = !!script.value
  const list = [
    { no: '壹', title: '入局 · 剧本杀', desc: '扮演历史人物，用抉择走出你的结局', show: scriptOk, on: scriptOk, go: () => router.push(`/play/${data.value!.lesson_id}`) },
    {
      title: '案卷导读', desc: '通读案卷，看清这段历史的大势与细节',
      show: !!avail.value.content, on: !!avail.value.content, go: () => router.push(`/lesson/${data.value!.lesson_id}`),
    },
    {
      title: '沙盘演练', desc: '在交互沙盘上重走这段历史',
      show: !!avail.value.sandbox, on: !!avail.value.sandbox, go: () => router.push(`/sandbox/${data.value!.lesson_id}`),
    },
    {
      title: '深度探究', desc: '阅读已生成的多视角分析',
      show: !!avail.value.inquiry, on: !!avail.value.inquiry,
      go: () => router.push(`/inquiry/${data.value!.lesson_id}`),
    },
  ]
  const nums = ['壹', '贰', '叁', '肆']
  let i = 0
  return list.filter((f) => f.show).map((f) => ({ ...f, no: nums[i++] }))
})
</script>

<template>
  <main class="page page-wide">
    <div v-if="trialLocked" class="trial-hold">
      <p class="trial-note">该卷宗需登录后解锁，看看其他已开放的卷宗吧。</p>
      <button class="ghost" @click="router.push('/')">返回卷宗架</button>
    </div>
    <div v-else-if="err" class="err">{{ err }}<br /><button class="ghost" @click="router.push('/')">返回卷宗架</button></div>
    <div v-else-if="!data" class="loading">展开卷宗…</div>
    <template v-else>
      <section class="detail-hero">
        <h1>{{ data.title }}</h1>
        <div class="era">{{ script?.meta?.era_note || '' }}</div>
        <p v-if="data?.description" class="hook">{{ data.description }}</p>  <!-- 主题级描述（门户介绍）；剧本杀 intro 仅游玩页使用 -->
      </section>
      <section class="folds">
        <button v-for="f in folds" :key="f.no" class="fold" @click="f.go()">
          <span class="no">{{ f.no }}</span>
          <span class="t"><b>{{ f.title }}</b><span>{{ f.desc }}</span></span>
          <span class="go">进入 →</span>
        </button>
      </section>
    </template>
    <LoginGuideSheet :open="trialLocked" @close="router.push('/')" @go-login="goLogin" />
  </main>
</template>

<style scoped>
/* 体验卷兜底占位（add-anon-trial-entitlement）：追加样式，不改既有规则 */
.trial-hold { padding: 64px 0; text-align: center; }
.trial-note { color: var(--paper); opacity: 0.85; font-size: 14px; margin-bottom: 16px; }
</style>
