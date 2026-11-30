<script setup lang="ts">
// 通用生成进度：横向步进器（圆点连线，当前步脉冲）。浮层与内嵌共用一套视觉与三态交互：
// 运行中可收起、失败节点停在原位并打叉、错误原因独立显示在进度条下方、完成由父级隐藏。
import { computed, ref } from 'vue'

const props = defineProps<{
  steps: { label: string; status?: string }[]
  note?: string
  /** 内嵌到页面（不遮挡内容）；默认浮层 */
  inline?: boolean
  /** 紧凑版：用于卡片内等小空间 */
  compact?: boolean
  /** 失败原因：独立显示在进度条下方，不挤在节点下 */
  error?: string
  /** 失败位置，如「第 2 步 · 角色与幕次 生成失败」 */
  errorTitle?: string
  /** 失败时显示关闭按钮 */
  closable?: boolean
  /** 失败时显示重试按钮，传入按钮文案 */
  retryLabel?: string
  /** 运行中允许收起为一条细栏 */
  collapsible?: boolean
}>()

defineEmits<{ retry: []; close: [] }>()

const collapsed = ref(false)
const expanded = ref(false)
const isRunning = computed(() => props.steps.some((s) => s.status === 'running'))
const errorLong = computed(() => (props.error || '').length > 120)
</script>

<template>
  <div :class="[inline ? 'po-inline' : 'po-overlay', compact ? 'po-compact' : '']">
    <div v-if="inline && collapsible && isRunning && collapsed" class="po-slim">
      <span class="po-pulse po-pulse-sm" />
      <span>正在生成{{ note ? ` · ${note}` : '…' }}</span>
      <button type="button" class="po-plain" @click="collapsed = false">展开</button>
    </div>
    <div v-else class="po-card">
      <div class="po-track">
        <template v-for="(s, i) in steps" :key="i">
          <div class="po-node" :data-status="s.status || 'pending'">
            <div class="po-circle">
              <span v-if="s.status === 'done'">✓</span>
              <span v-else-if="s.status === 'failed'">✕</span>
              <span v-else-if="s.status === 'running'" class="po-pulse"></span>
            </div>
            <div class="po-label">
              {{ s.label }}<span v-if="s.status === 'failed'" class="po-fail-text">失败</span>
            </div>
          </div>
          <div v-if="i < steps.length - 1" class="po-link" :data-on="s.status === 'done' ? '' : undefined"></div>
        </template>
      </div>

      <div v-if="note" class="po-note">{{ note }}</div>

      <!-- 失败：节点行保持整洁，原因与操作独立成块 -->
      <div v-if="error" class="po-error">
        <div class="po-error-title">{{ errorTitle || '生成失败' }}</div>
        <p class="po-error-msg" :class="{ 'is-open': expanded }">{{ error }}</p>
        <button v-if="errorLong" type="button" class="po-plain po-more" @click="expanded = !expanded">
          {{ expanded ? '收起' : '展开全部' }}
        </button>
        <div class="po-error-actions">
          <button v-if="retryLabel" type="button" class="po-btn po-btn-primary" @click="$emit('retry')">{{ retryLabel }}</button>
          <button v-if="closable" type="button" class="po-btn" @click="$emit('close')">关闭</button>
        </div>
      </div>
      <div v-else-if="inline && collapsible && isRunning" class="po-actions">
        <button type="button" class="po-plain" @click="collapsed = true">收起</button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.po-overlay { position: fixed; inset: 0; z-index: 30; background: rgba(32, 24, 16, .4); display: flex; align-items: center; justify-content: center; }
.po-inline { display: block; }
.po-slim { display: flex; align-items: center; gap: 8px; padding: 8px 12px; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); border-radius: 8px; font-size: 12px; color: var(--ink2, #463e37); }
.po-slim .po-plain { margin-left: auto; }
.po-card { width: min(560px, 92vw); margin: 0 auto; background: var(--paper2, #faf7ef); border: 1px solid var(--line2, #c9bfa9); padding: 26px 30px 18px; box-shadow: 0 10px 40px rgba(32, 24, 16, .25); text-align: center; }
.po-inline .po-card { width: 100%; box-shadow: none; border-radius: 10px; }
.po-compact .po-card { padding: 14px 16px 10px; }
.po-track { display: flex; align-items: flex-start; margin-bottom: 4px; overflow-x: auto; }
.po-node { display: flex; flex-direction: column; align-items: center; width: 96px; flex-shrink: 0; }
.po-compact .po-node { width: 72px; }
.po-compact .po-circle { width: 26px; height: 26px; font-size: 12px; }
.po-compact .po-link { margin-top: 12px; }
.po-compact .po-label { margin-top: 6px; font-size: 11px; }
.po-circle { width: 34px; height: 34px; border-radius: 50%; border: 2px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); display: flex; align-items: center; justify-content: center; font-size: 15px; color: var(--ink3, #8c8278); transition: all .3s; }
.po-node[data-status="done"] .po-circle { background: var(--primary, #8e2321); border-color: var(--primary, #8e2321); color: #fff; }
.po-node[data-status="running"] .po-circle { border-color: var(--primary, #8e2321); color: var(--primary, #8e2321); }
.po-node[data-status="failed"] .po-circle { border-color: #b3261e; background: #fbe9e7; color: #b3261e; font-weight: 700; }
.po-pulse { width: 10px; height: 10px; border-radius: 50%; background: var(--primary, #8e2321); animation: po-pulse 1.1s ease-in-out infinite; display: inline-block; }
.po-pulse-sm { width: 8px; height: 8px; }
@keyframes po-pulse { 0%, 100% { transform: scale(.6); opacity: .5; } 50% { transform: scale(1.15); opacity: 1; } }
.po-label { margin-top: 10px; font-family: var(--font-ui); font-size: 12px; color: var(--ink3, #8c8278); line-height: 1.4; }
.po-node[data-status="running"] .po-label { color: var(--primary, #8e2321); font-weight: 700; }
.po-node[data-status="done"] .po-label { color: var(--ink2, #463e37); }
.po-node[data-status="failed"] .po-label { color: #b3261e; font-weight: 700; }
.po-fail-text { margin-left: 4px; font-size: 11px; }
.po-link { flex: 1; height: 2px; background: var(--line2, #c9bfa9); margin-top: 16px; min-width: 12px; position: relative; overflow: hidden; }
.po-link[data-on] { background: var(--primary, #8e2321); }
.po-note { font-size: 11px; color: var(--ink3, #8c8278); margin-top: 10px; }
.po-error { margin-top: 16px; padding-top: 12px; border-top: 1px dashed var(--line2, #c9bfa9); text-align: left; }
.po-error-title { font-size: 12px; font-weight: 700; color: #b3261e; }
.po-error-msg { margin: 6px 0 0; font-size: 12px; line-height: 1.6; color: var(--ink2, #463e37); white-space: pre-wrap; word-break: break-word; max-height: 58px; overflow: hidden; }
.po-error-msg.is-open { max-height: none; }
.po-more { margin-top: 4px; }
.po-error-actions { display: flex; gap: 8px; margin-top: 10px; }
.po-btn { border: 1px solid var(--line2, #c9bfa9); background: var(--paper2, #faf7ef); color: var(--ink2, #463e37); font-size: 12px; padding: 5px 14px; border-radius: 4px; cursor: pointer; }
.po-btn-primary { background: var(--primary, #8e2321); border-color: var(--primary, #8e2321); color: #fff; }
.po-plain { border: 0; background: none; padding: 0; color: var(--ink3, #8c8278); font-size: 12px; cursor: pointer; text-decoration: underline; }
.po-actions { margin-top: 10px; text-align: right; }
</style>
