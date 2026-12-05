<script setup lang="ts">
/** 登录引导层（spec: add-anon-trial-entitlement D4，Home / AllLessons / Pkg 共用）：
 * 点封印卡或 403 兜底时弹出；权益三行口径固定，不出现超出实际的承诺表述。
 * 双端形态（design D5，640px 断点纯 CSS 切换）：<640px 底部弹层 / ≥640px 居中模态卡。 */
defineProps<{ open: boolean; title?: string }>()
const emit = defineEmits<{ close: []; goLogin: [] }>()
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="g-mask" @click.self="emit('close')">
      <div class="g-sheet" role="dialog" aria-modal="true" aria-label="登录引导">
        <span class="g-grab" aria-hidden="true"></span>
        <div class="g-lock" aria-hidden="true">🔒</div>
        <h3>{{ title ? `登录后解锁「${title}」` : '登录后解锁全部卷宗' }}</h3>
        <div class="g-perks">
          <div><b>解锁</b> 全部已上架卷宗，不限体验期</div>
          <div><b>漫游</b> 游玩进度跨设备保存，不丢失</div>
          <div><b>继承</b> 当前匿名身份的进度自动并入账号</div>
        </div>
        <button class="g-btn" @click="emit('goLogin')">立即解锁 · 邮箱验证码登录</button>
        <button class="g-skip" @click="emit('close')">先逛逛</button>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.g-mask { position: fixed; inset: 0; z-index: 80; background: rgba(10, 8, 5, 0.55);
  display: flex; align-items: flex-end; justify-content: center; }
.g-sheet { width: 100%; max-width: 520px; background: var(--paper); border-radius: 20px 20px 0 0;
  padding: 14px 18px calc(20px + env(safe-area-inset-bottom)); animation: g-up 0.25s ease; }
@keyframes g-up { from { transform: translateY(60px); opacity: 0.5; } to { transform: none; opacity: 1; } }
.g-grab { display: block; width: 40px; height: 4px; border-radius: 2px; background: var(--line); margin: 0 auto 14px; }
.g-lock { width: 50px; height: 50px; margin: 0 auto 10px; border-radius: 14px; background: var(--accent-soft);
  display: flex; align-items: center; justify-content: center; font-size: 22px; }
.g-sheet h3 { font-family: var(--serif); font-size: 18px; text-align: center; color: var(--ink); letter-spacing: 1px; }
.g-perks { margin: 14px 0; background: var(--paper-2); border-radius: 12px; padding: 10px 14px; }
.g-perks div { font-size: 12.5px; color: var(--ink); line-height: 2; }
.g-perks b { color: var(--accent); margin-right: 2px; }
.g-btn { display: block; width: 100%; border: none; border-radius: 12px; padding: 13px; cursor: pointer;
  font-size: 15px; font-weight: 600; letter-spacing: 1px; color: var(--paper); background: var(--accent); }
.g-skip { display: block; width: 100%; margin-top: 6px; padding: 8px; background: none; border: none;
  font-size: 13px; color: var(--ink-2); cursor: pointer; }
/* Web（≥640px）：居中模态卡（design D5） */
@media (min-width: 640px) {
  .g-mask { align-items: center; }
  .g-sheet { max-width: 420px; border-radius: 16px; padding: 24px 24px 20px; box-shadow: var(--shadow); }
  .g-grab { display: none; }
}
@media (prefers-reduced-motion: reduce) { .g-sheet { animation: none; } }
</style>
