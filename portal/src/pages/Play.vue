<script setup lang="ts">
/** 折一游玩页（竖屏纪律，design D7/D15）：阅读态统一由 shared/ScriptPlayer 渲染（与审核预览同一份）；
 * 本页只负责取数、埋点会话与结局交接（session store + end 页）。 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ScriptPlayer } from '@xueban/shared'
import { abandonSession, endSession, setCharacter, startSession } from '@xueban/shared'
import type { ScriptEnding } from '@xueban/shared'
import { getPlay } from '../api'
import { setLastEnding } from '../session'

const route = useRoute()
const router = useRouter()
const data = ref<Awaited<ReturnType<typeof getPlay>> | null>(null)
const err = ref('')
const actNo = ref(1) // 弃坑埋点用：当前幕序（ScriptPlayer 通过 progress 同步）
// 续读直达（我的页继续游玩卡）：带 ?char= 上次角色时跳过选角页直接入局
const resumeChar = (route.query.char as string) || ''

onMounted(async () => {
  try {
    data.value = await getPlay(route.params.id as string)
    startSession('script', data.value.lesson_id) // 埋点开局（channel=web）
  } catch (e: any) {
    err.value = e.message
  }
})
onBeforeUnmount(() => abandonSession(actNo.value)) // 键须与 decision_seq 的 act_no 对齐

const script = computed(() => data.value?.folds?.script)

function onEnd(p: {
  ending: ScriptEnding; fate: number; charName: string
  decisions: { no: number; title: string }[]
}) {
  if (!data.value) return
  // 交给结局页（同页会话内存 + 本地兜底），并上报完局
  setLastEnding({
    lessonId: data.value.lesson_id, title: data.value.title, charName: p.charName,
    endingId: p.ending.id, endingTitle: p.ending.title, endingSub: p.ending.sub || '',
    tone: p.ending.tone || '', real: !!p.ending.real, fate: p.fate, decisions: p.decisions,
  })
  // 同步上报完局（动态 import 是微任务，会被 onBeforeUnmount 的 abandonSession 抢先置 ended）
  endSession(p.ending.id, false, data.value?.session_nonce || '')
  router.push(`/end/${data.value.lesson_id}`)
}
</script>

<template>
  <main class="play-wrap">
    <div v-if="err" class="err">{{ err }}<br /><button class="ghost" @click="router.push('/')">返回卷宗架</button></div>
    <div v-else-if="!script" class="loading">入局准备…</div>
    <ScriptPlayer v-else :script="script" :initial-char="resumeChar" @end="onEnd" @progress="(n) => (actNo = n)"
      @character="(id: string) => setCharacter(id)" />
  </main>
</template>
