<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { getPlay } from '../api'
import type { PlayData } from '../api'
import { notify } from '../ui'

const route = useRoute()
const router = useRouter()
const data = ref<PlayData | null>(null)
const err = ref('')

onMounted(async () => {
  try {
    data.value = await getPlay(route.params.id as string)
  } catch (e: any) {
    err.value = e.message
  }
})

const finished = computed(() => data.value?.finished ?? false)
const script = computed(() => data.value?.folds?.script)


// 折卡显示规则：产物存在 → 显示（完局解锁 / 未完局锁住引导完局）；产物不存在 → 整卡隐藏（管理后台未生成的折不出现）
const avail = computed<{ content: boolean; sandbox: boolean; inquiry: boolean }>(() => data.value?.folds_available || { content: false, sandbox: false, inquiry: false })
const folds = computed(() => {
  const scriptOk = !!script.value
  const list = [
    { no: '壹', title: '入局 · 剧本杀', desc: '扮演历史人物，用抉择走出你的结局', show: scriptOk, on: scriptOk, go: () => router.push(`/play/${data.value!.lesson_id}`) },
    {
      title: '案卷导读', desc: finished.value ? '通读案卷，看清这段历史的大势与细节' : '完局后解锁',
      show: !!avail.value.content, on: finished.value && !!avail.value.content, go: () => router.push(`/lesson/${data.value!.lesson_id}`),
    },
    {
      title: '沙盘演练', desc: finished.value ? '在交互沙盘上重走这段历史' : '完局后解锁',
      show: !!avail.value.sandbox, on: finished.value && !!avail.value.sandbox, go: () => router.push(`/sandbox/${data.value!.lesson_id}`),
    },
    {
      title: '深度探究', desc: finished.value ? '阅读已生成的多视角分析' : '完局后解锁',
      show: !!avail.value.inquiry, on: finished.value && !!avail.value.inquiry,
      go: () => router.push(`/inquiry/${data.value!.lesson_id}`),
    },
  ]
  const nums = ['壹', '贰', '叁', '肆']
  let i = 0
  return list.filter((f) => f.show).map((f) => ({ ...f, no: nums[i++] }))
})

const gate = (f: { on: boolean }) => {
  if (!f.on) notify('先完局第一折，后续折页才会解锁')
}
</script>

<template>
  <main class="page page-wide">
    <div v-if="err" class="err">{{ err }}<br /><button class="ghost" @click="router.push('/')">返回卷宗架</button></div>
    <div v-else-if="!data" class="loading">展开卷宗…</div>
    <template v-else>
      <section class="detail-hero">
        <h1>{{ data.title }}</h1>
        <div class="era">{{ script?.meta?.era_note || '' }}</div>
        <p v-if="data?.description" class="hook">{{ data.description }}</p>  <!-- 主题级描述（门户介绍）；剧本杀 intro 仅游玩页使用 -->
      </section>
      <section class="folds">
        <button v-for="f in folds" :key="f.no" class="fold" :class="{ locked: !f.on }" @click="f.on ? f.go() : gate(f)">
          <span class="no">{{ f.no }}</span>
          <span class="t"><b>{{ f.title }}</b><span>{{ f.desc }}</span></span>
          <span class="go">{{ f.on ? '进入 →' : '未解锁' }}</span>
        </button>
      </section>
    </template>
  </main>
</template>
