import { createRouter, createWebHistory } from 'vue-router'

// URL 与旧版手写 pathname 路由逐字兼容（query 风格不变：?lesson= / ?q= / ?token=）
const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', component: () => import('./pages/Create.vue'), meta: { requiresAuth: true } },
    { path: '/lessons', component: () => import('./pages/Library.vue'), meta: { requiresAuth: true } },
    { path: '/ops-center', component: () => import('./pages/OpsCenter.vue'), meta: { requiresAuth: true } },
    { path: '/workbench', component: () => import('./pages/Workbench.vue'), meta: { requiresAuth: true } },
    { path: '/review', component: () => import('./pages/ReviewProduct.vue'), meta: { requiresAuth: true } },
    { path: '/sandbox', component: () => import('./pages/Sandbox.vue'), meta: { requiresAuth: true } },
    { path: '/script', component: () => import('./pages/Script.vue'), meta: { requiresAuth: true } },
    { path: '/script-editor', component: () => import('./pages/ScriptEditor.vue'), meta: { requiresAuth: true } },
    { path: '/inquiry', component: () => import('./pages/Inquiry.vue'), meta: { requiresAuth: true } },
    { path: '/settings', component: () => import('./pages/Settings.vue'), meta: { requiresAuth: true } },
    { path: '/login', component: () => import('./pages/Login.vue') },
  ],
})

// 管理端登录墙：未登录访问管理页跳 /login?next=<原路径>；/login 与玩家分享页不拦
router.beforeEach((to) => {
  if (to.meta.requiresAuth && !localStorage.getItem('adminToken'))
    return { path: '/login', query: { next: to.fullPath } }
})

export default router
