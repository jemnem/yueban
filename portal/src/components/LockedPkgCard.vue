<script setup lang="ts">
/** 封印态卷宗卡（spec: add-anon-trial-entitlement D4）：Home 朝代分区与「体验卡」分区共用。
 * 卡片本体 DOM/类名与原 Home 卡片一致（全局 styles.css 样式零改动），仅追加：
 * 匿名 + 非体验卷 → 内容弱化 + 锁标覆盖层（点击触发引导层）；体验卷徽标仅匿名可见。 */
import type { PkgCard } from '../api'
import { dynastyLabel } from '@xueban/shared'

const props = defineProps<{ pkg: PkgCard; locked: boolean; showFlag: boolean }>()
const emit = defineEmits<{ open: []; guide: [] }>()

function onClick() {
  if (props.locked) emit('guide')
  else emit('open')
}
</script>

<template>
  <article class="card card-click" :class="{ 'trial-locked': locked }" @click="onClick">
    <span v-if="showFlag && !locked" class="trial-flag">体验</span>
    <div class="trial-body">
      <div class="card-top">
        <h3>{{ pkg.title }}</h3>
        <span v-if="pkg.dynasty" class="card-dynasty">{{ dynastyLabel(pkg.dynasty) }}</span>
      </div>
      <div class="era">{{ pkg.era || '历史卷宗' }}</div>
      <p class="hook">{{ pkg.hook || '一段历史，一次抉择。' }}</p>
      <div class="tags">
        <span v-if="pkg.folds.script" class="tag">入局</span>
        <span v-if="pkg.folds.content" class="tag">导读</span>
        <span v-if="pkg.folds.sandbox" class="tag">沙盘</span>
        <span v-if="pkg.folds.inquiry" class="tag">探究</span>
      </div>
    </div>
    <div v-if="locked" class="lock-veil">
      <span class="lock-ico" aria-hidden="true">🔒</span>
      <span class="lock-txt">登录后解锁</span>
    </div>
  </article>
</template>

<style scoped>
/* —— 以下均为本组件新增样式，不触碰 styles.css 既有规则 —— */
.card-click { cursor: pointer; position: relative; }
.trial-locked .trial-body { filter: grayscale(0.9) blur(1.5px) opacity(0.5); pointer-events: none; user-select: none; }
.lock-veil { position: absolute; inset: 0; border-radius: var(--radius); background: rgba(246, 239, 227, 0.15);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; }
.lock-ico { width: 30px; height: 30px; border-radius: 8px; background: var(--ink); color: var(--paper);
  display: flex; align-items: center; justify-content: center; font-size: 15px; }
.lock-txt { font-size: 11px; font-weight: 600; letter-spacing: 1px; color: var(--ink);
  background: rgba(246, 239, 227, 0.9); padding: 3px 10px; border-radius: 8px; }
.trial-flag { position: absolute; top: 8px; right: 8px; z-index: 1; font-family: var(--serif); font-size: 11px;
  color: var(--gold); border: 1px solid rgba(166, 124, 46, 0.5); background: rgba(166, 124, 46, 0.12);
  border-radius: 4px; padding: 2px 8px; letter-spacing: 1px; }
</style>
