import { createRouter, createWebHashHistory } from 'vue-router'

// hash 路由：管理端部署在共享静态托管的 /admin-console/ 子路径下，COS 网站的
// RoutingRule 无法按前缀区分两套 SPA 的 404 回退（实测条件组合为 OR 语义），
// hash 模式让刷新/深链永远命中 /admin-console/index.html，无需目录级回退规则。
// URL 形如 /admin-console/#/lessons?q=x；本地 dev 为 /#/lessons。
const router = createRouter({
  history: createWebHashHistory(import.meta.env.BASE_URL),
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
