<script setup lang="ts">
// App 壳：顶部导航 + router-view（页面逻辑已拆至 pages/，全局样式保留于此）
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { sandboxReady, scriptReady } from './pageState'
import { logout as logoutApi } from './api'

const route = useRoute()
const router = useRouter()
// 沙盘/剧本杀页数据就绪时隐藏导航（对应旧版 masthead 显示条件 page !== 'sandbox' || !sandboxData）
const showMasthead = computed(() => {
  if (route.path === '/login') return false
  if (route.path === '/sandbox') return !sandboxReady.value
  if (route.path === '/script') return !scriptReady.value
  return true
})
const isCreate = computed(() => route.path === '/')
const isLibrary = computed(() => route.path === '/lessons' || route.path === '/workbench')
// 退出：先撤销服务端会话（失败静默），再清本地凭证回登录页
async function logout() {
  try {
    await logoutApi()
  } catch {
    // 忽略网络错误，本地清理照常
  }
  localStorage.removeItem('adminToken')
  router.push('/login')
}
</script>

<template>
  <main class="page">
    <header v-if="showMasthead" class="masthead">
      <div class="mastrow">
        <span class="brand">知乎学伴</span><span class="issue">探究历史</span>
        <nav class="nav">
          <router-link to="/" :data-on="isCreate ? '' : undefined">创作</router-link>
          <router-link to="/lessons" :data-on="isLibrary ? '' : undefined">课件库</router-link>
          <router-link to="/ops-center" :data-on="route.path === '/ops-center' ? '' : undefined">运营中心</router-link>
          <router-link to="/settings" :data-on="route.path === '/settings' ? '' : undefined">系统配置</router-link>
          <a class="logout" @click="logout">退出</a>
        </nav>
      </div>
      <hr class="rule" />
    </header>
    <router-view />
  </main>
</template>

<style>
@import './design-system/tokens.css';

* { box-sizing: border-box; }
body { margin: 0; }
.page { min-height: 100vh; background: var(--bg); color: var(--ink); font-family: var(--font-ui); }
.step { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 88vh; gap: var(--space-4); }
.step.wide { justify-content: flex-start; padding-top: var(--space-6); }
.masthead { max-width: var(--content-max); margin: 0 auto; padding: var(--space-5) var(--space-4) 0; }
.mastrow { display: flex; align-items: baseline; }
.brand { font-family: var(--font-content); font-size: var(--text-xl); font-weight: 700; color: var(--primary); letter-spacing: 0.2em; }
.issue { margin-left: var(--space-3); font-size: var(--text-sm); opacity: 0.6; }
.nav { margin-left: auto; display: flex; gap: var(--space-4); }
.nav a { color: var(--ink); text-decoration: none; font-size: var(--text-sm); opacity: 0.5; padding-bottom: 2px; border-bottom: 2px solid transparent; transition: opacity var(--transition-fast); }
.nav a[data-on] { opacity: 1; color: var(--primary); border-bottom-color: var(--primary); font-weight: 600; }
.nav a:hover { opacity: 1; }
.nav .logout { cursor: pointer; }
.nav .logout:hover { opacity: 1; }
.rule { border: none; border-top: var(--stroke) solid var(--ink); margin: var(--space-2) 0 0; }

.q { font-family: var(--font-content); font-size: var(--text-2xl); margin: 0; }
.topic { width: 340px; }
.err { color: var(--primary); font-size: var(--text-sm); }
.step-title { font-family: var(--font-content); font-size: var(--text-xl); margin: 0 0 var(--space-4); }

/* 选题卡：杂志署名栏式 */
.cards { display: flex; flex-direction: column; gap: var(--space-2); width: min(760px, 92%); }
.card {
  display: grid; grid-template-columns: auto 1fr auto auto; align-items: center; gap: var(--space-3);
  border-bottom: 1px solid color-mix(in srgb, var(--ink) 18%, transparent);
  padding: var(--space-2) var(--space-2); cursor: pointer; transition: background var(--transition-fast);
}
.card:hover { background: color-mix(in srgb, var(--primary) 6%, transparent); }
.card.on .c-title { color: var(--primary); }
.c-title { font-family: var(--font-content); font-size: var(--text-base); }
.byline { font-size: var(--text-xs); opacity: 0.6; }
.badge { font-size: var(--text-xs); border: 1px solid var(--secondary); color: var(--secondary); border-radius: 999px; padding: 1px 10px; }
.badge[data-lv="4"] { background: var(--primary); color: var(--bg); border-color: var(--primary); }
.badge[data-lv="3"] { border-color: var(--primary); color: var(--primary); }
/* 门户上架：免费标识（数据期权益，spec: player-entitlements） */
.badge.pub { border-color: var(--primary); color: var(--primary); margin-left: 6px; }
.regen.pub-btn { color: var(--primary); font-weight: 600; }
.actions { display: flex; gap: var(--space-3); margin-top: var(--space-4); }

/* 排印工序 */
.done-note { font-size: var(--text-sm); opacity: 0.6; }

/* 课件库卡片 */
.lib { display: flex; flex-direction: column; width: min(880px, 94%); }
.lib-table { width: 100%; border-collapse: collapse; font-size: var(--text-sm); }
.lib-table th { text-align: left; font-family: var(--font-ui); font-weight: 600; font-size: var(--text-xs); letter-spacing: .08em; opacity: .6; padding: var(--space-2); border-bottom: 2px solid color-mix(in srgb, var(--ink) 25%, transparent); }
.lib-table td { padding: var(--space-3) var(--space-2); border-bottom: 1px solid color-mix(in srgb, var(--ink) 15%, transparent); vertical-align: middle; }
.lib-table td.lib-ops { white-space: nowrap; }
.lib-table td.lib-ops .regen { margin-right: 6px; }
.lib-pager { display: flex; justify-content: center; padding: var(--space-3) 0; }
.ac-item { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 2px 0; line-height: 1.6; }
.ac-title { font-family: var(--font-content); font-size: 14px; color: var(--ink); }
.ac-view { color: var(--primary); cursor: pointer; text-decoration: underline; white-space: nowrap; font-size: 12px; }
.lib-toolbar { display: flex; align-items: center; gap: 10px; width: min(880px, 94%); margin-bottom: var(--space-2); flex-wrap: wrap; }
.lib-filter { width: 200px; }
.lib-status { width: 120px; }
.lib-range { width: 260px; }
.lib-topic { display: block; font-family: var(--font-content); font-size: var(--text-lg); cursor: pointer; }
.lib-dynasty { display: inline-block; margin: 4px 0 2px; padding: 1px 8px; border-radius: 999px; font-size: var(--text-xs); color: var(--primary); border: 0.5px solid var(--primary); }
.lib-desc-text { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 2; overflow: hidden;
  margin-top: 2px; max-width: 420px; font-size: 12px; line-height: 1.5; color: var(--ink3); }
.lib-desc-text.empty { opacity: .55; }
.lib-table td:first-child { min-width: 96px; }
span.lib-topic:hover { color: var(--primary); }
.lib-meta { display: flex; align-items: center; gap: var(--space-3); font-size: var(--text-xs); opacity: 0.75; }
.lib-time { opacity: 0.8; }
.badge[data-status="ready"] { border-color: var(--primary); color: var(--primary); }
.badge[data-status="failed"] { border-color: var(--primary); color: var(--primary); background: color-mix(in srgb, var(--primary) 8%, transparent); }
.badge[data-status="generating"] { border-color: var(--gold, #b8860b); color: var(--gold, #b8860b); }
.badge[data-status="draft"] { opacity: 0.6; }

/* 预览：全屏纯渲染 */
.preview { height: 100vh; }
.regen { border: none; background: transparent; color: var(--secondary); font-size: var(--text-xs); cursor: pointer; padding: 2px 4px; transition: color var(--transition-fast); }
.regen:hover { color: var(--primary); }
.regen:disabled { opacity: 0.5; cursor: wait; }
</style>
