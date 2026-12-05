<script setup lang="ts">
// 剧本杀阅读态（玩家端与管理端审核预览共用）：选角色 → 逐幕选择 → 结局。
// 不碰埋点/路由：完局只 emit，由调用方决定上报与跳转；预览场景自行展示结局并允许重开。
import { computed, ref } from 'vue'
import {
  advance, branchText, settleEnding,
  type ScriptAct, type ScriptData, type ScriptEnding,
} from './engine'
import { trackDecision } from './beacon'

const props = defineProps<{ script: ScriptData; initialChar?: string }>()
const emit = defineEmits<{
  (e: 'end', payload: {
    ending: ScriptEnding; fate: number; charName: string
    decisions: { no: number; title: string }[]
  }): void
  (e: 'progress', actNo: number): void
  (e: 'character', id: string): void  // 选角/重开时暴露当前角色 id（埋点上报用；重开为空串）
}>()

const phase = ref<'role' | 'act' | 'verdict' | 'ending'>('role')
const charId = ref('')
const fate = ref(50)
const pickedIdx = ref(-1)
const pending = ref<ReturnType<typeof advance> | null>(null)
const ended = ref<ScriptEnding | null>(null)
const curAct = ref<ScriptAct | null>(null)
const actNo = ref(1)
const actEnterAt = ref(0) // 本幕进入时间戳：决策停留时长埋点用（与 SandboxBoard 同口径）

const meta = computed(() => (props.script?.meta || {}) as Record<string, string>)
const characters = computed(() => props.script?.characters || [])
const myActs = computed(() =>
  (props.script?.acts || []).filter((a) => a.character_id === charId.value)
    .sort((a, b) => a.no - b.no))
const char = computed(() => characters.value.find((c) => c.id === charId.value))

// 续读直达（spec: me 继续游玩卡）：外部指定上次角色时跳过选角页，直接进入第 1 幕
if (props.initialChar && characters.value.some((c) => c.id === props.initialChar)) {
  pickChar(props.initialChar)
}

function pickChar(id: string) {
  charId.value = id
  fate.value = 50
  pickedIdx.value = -1
  pending.value = null
  ended.value = null
  phase.value = 'act'
  actNo.value = 1
  curAct.value = myActs.value[0] || null
  actEnterAt.value = Date.now()
  emit('character', id)
  emit('progress', 1)
}

function choose(i: number) {
  if (pickedIdx.value >= 0 || !curAct.value) return
  const idx = Number(i)
  pickedIdx.value = idx
  // 决策埋点（折内幕号 + 选项 + 本幕停留）：beacon 未开局（审核预览）时静默不入账
  trackDecision(curAct.value.no, idx, Date.now() - actEnterAt.value)
  const c = curAct.value.choices[idx]
  fate.value += (c?.deltas?.fate as number) || 0
  // 推进语义只在引擎里算一次（goto 跳转/提前终局/缺省后继），下一幕按钮应用
  pending.value = advance(props.script, charId.value, curAct.value, idx)
  phase.value = 'verdict'
}

function nextAct() {
  if (!pending.value) return settle()
  const p = pending.value
  pending.value = null
  if (p.kind === 'ending') return finish(p.ending)
  if (p.kind === 'settle') return settle()
  curAct.value = p.act
  if (p.index > 0) { actNo.value = p.index; emit('progress', p.index) }
  actEnterAt.value = Date.now()
  pickedIdx.value = -1
  phase.value = 'act'
}

function settle() {
  finish(settleEnding(props.script, charId.value, fate.value))
}

function finish(e: ScriptEnding | null) {
  if (!e) { phase.value = 'act'; return }
  ended.value = e
  emit('end', {
    ending: e,
    fate: fate.value,
    charName: char.value?.name || '',
    decisions: myActs.value.map((a) => ({ no: a.no, title: a.title || '' })),
  })
  phase.value = 'ending'
}

function restart() {
  phase.value = 'role'
  charId.value = ''
  emit('character', '')
  fate.value = 50
  pickedIdx.value = -1
  pending.value = null
  ended.value = null
  curAct.value = null
  actNo.value = 1
}
defineExpose({ restart })

const costText = (d: any) => {
  const v = d?.fate
  return v ? (v > 0 ? `命运▲${v}` : `命运▼${-v}`) : ''
}
</script>

<template>
  <div class="sp">
    <!-- 选角色 -->
    <template v-if="phase === 'role'">
      <div class="sp-meta"><span>{{ meta.era_note }}</span><span>第壹折 · 入局</span></div>
      <div class="sp-paper">
        <div class="sp-kicker">选择你的化身</div>
        <h2>{{ meta.title }}</h2>
        <p class="sp-scene">{{ meta.intro }}</p>
        <div class="sp-roles">
          <button v-for="c in characters" :key="c.id" class="sp-role" @click="pickChar(c.id)">
            <b>{{ c.name }}</b>
            <span>{{ c.identity }} · {{ c.situation }}</span>
          </button>
        </div>
      </div>
    </template>

    <!-- 剧情幕 -->
    <template v-else-if="phase !== 'ending'">
      <div class="sp-meta">
        <span>{{ char?.name }}｜{{ char?.identity }}</span>
        <span class="sp-fate">命运 <b>{{ fate }}</b></span>
      </div>
      <div v-if="curAct" class="sp-paper">
        <div class="sp-kicker">{{ curAct.anchor_year }} · 第{{ curAct.no }}幕</div>
        <h2>{{ curAct.title }}</h2>
        <p class="sp-scene">{{ curAct.scene }}</p>
        <div class="sp-choices">
          <button v-for="(c, i) in curAct.choices" :key="i" class="sp-choice"
                  :class="{ picked: pickedIdx === i, dim: pickedIdx >= 0 && pickedIdx !== i }"
                  @click="choose(i)">
            <b>{{ c.seal }}</b>{{ c.label }}
          </button>
        </div>
        <div v-if="phase === 'verdict' && pickedIdx >= 0" class="sp-verdict">
          {{ branchText(script, curAct, pickedIdx) || '局势未定，且看下幕。' }}
          <span class="cost">{{ costText(curAct.choices[pickedIdx].deltas) }}</span>
        </div>
      </div>
      <div class="sp-foot">
        <button v-if="phase === 'verdict'" class="sp-primary" @click="nextAct">
          {{ pending?.kind === 'ending' || pending?.kind === 'settle' ? '见证终局' : '下一幕 →' }}
        </button>
      </div>
    </template>

    <!-- 结局（预览态；玩家端由调用方跳转结局页） -->
    <template v-else>
      <div class="sp-meta"><span>{{ char?.name }}｜{{ char?.identity }}</span><span class="sp-fate">命运 <b>{{ fate }}</b></span></div>
      <div class="sp-paper sp-ending">
        <div class="sp-kicker">{{ ended?.real ? '史实结局' : '推演结局' }}</div>
        <h2>{{ ended?.title }}</h2>
        <p v-if="ended?.sub" class="sp-scene">{{ ended?.sub }}</p>
        <p class="sp-scene">走完 {{ myActs.length }} 幕，命运值 {{ fate }}。</p>
        <div class="sp-foot">
          <button class="sp-primary" @click="restart">重新开始</button>
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
/* 玩家端视觉：暗底 + 纸面卡片（与管理端浅色编辑器解耦，保证审核所见即玩家所见） */
.sp {
  --p-bg: #17140f; --p-paper: #f6efe3; --p-paper2: #efe5d2; --p-ink: #2b241a;
  --p-ink2: #6b5d48; --p-line: rgba(43, 36, 26, 0.16); --p-accent: #9a2c2c;
  --p-accent-soft: rgba(154, 44, 44, 0.12); --p-gold: #a67c2e;
  --p-serif: 'Noto Serif SC', 'Songti SC', serif; --p-sans: 'Noto Sans SC', 'PingFang SC', sans-serif;
  flex: 1; display: flex; flex-direction: column; min-height: 0;
  background: var(--p-bg); color: var(--p-ink); font-family: var(--p-sans);
}
.sp-meta { display: flex; justify-content: space-between; color: rgba(246, 239, 227, .6); font-size: 12px; padding: 10px 2px; }
.sp-meta .sp-fate b { color: var(--p-gold); }
.sp-paper {
  background: var(--p-paper); border-radius: 14px; box-shadow: 0 10px 30px rgba(0, 0, 0, .35);
  padding: 22px 20px; position: relative; border: 1px solid rgba(166, 124, 46, .22);
}
.sp-paper h2 { font-family: var(--p-serif); font-size: 21px; margin: 6px 0 0; line-height: 1.45; }
.sp-kicker { font-size: 12px; color: var(--p-gold); letter-spacing: 2px; font-family: var(--p-serif); }
.sp-scene { margin-top: 14px; font-size: 14px; line-height: 1.9; white-space: pre-wrap; color: var(--p-ink); }
.sp-roles { display: grid; gap: 10px; margin-top: 16px; }
.sp-role {
  width: 100%; text-align: left; background: var(--p-paper); border: 1px solid rgba(166, 124, 46, .25);
  border-radius: 12px; padding: 14px 16px; cursor: pointer; font-family: var(--p-sans); color: var(--p-ink);
}
.sp-role:hover { border-color: var(--p-gold); }
.sp-role b { font-family: var(--p-serif); font-size: 16px; }
.sp-role span { display: block; margin-top: 4px; font-size: 12px; color: var(--p-ink2); }
.sp-choices { margin-top: 18px; display: grid; gap: 10px; }
.sp-choice {
  width: 100%; text-align: left; font-family: var(--p-sans); font-size: 14px; line-height: 1.7;
  background: var(--p-paper2); border: 1.5px solid var(--p-line); border-radius: 12px;
  padding: 13px 14px; cursor: pointer; color: var(--p-ink);
  transition: transform .12s ease, border-color .12s;
}
.sp-choice:active { transform: scale(.98); }
.sp-choice b { display: inline-block; font-family: var(--p-serif); color: var(--p-accent); margin-right: 8px; }
.sp-choice.picked { border-color: var(--p-accent); background: var(--p-accent-soft); }
.sp-choice.dim { opacity: .45; }
.sp-verdict { margin-top: 14px; padding: 12px 14px; border-radius: 10px; background: var(--p-paper2); border: 1px dashed rgba(154, 44, 44, .4); font-size: 13px; line-height: 1.8; }
.sp-verdict .cost { color: var(--p-accent); font-weight: 600; margin-left: 8px; }
.sp-foot { margin-top: auto; padding-top: 18px; display: grid; }
.sp-primary {
  font-family: var(--p-serif); font-size: 16px; letter-spacing: 2px; cursor: pointer;
  background: var(--p-accent); color: #f6efe3; border: none; border-radius: 12px; padding: 15px;
}
.sp-primary:hover { filter: brightness(1.08); }
.sp-ending h2 { color: var(--p-accent); }
</style>
