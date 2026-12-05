import { createRouter, createWebHistory } from 'vue-router'

// 门户路由（design D15）：卡片墙 → 详情 → 游玩/结局 → 我的。
// base 取构建 BASE_URL：本地 dev=/，云上静态托管=/portal/（管理端占根路径，路由规则做前缀级 404 回退）
export const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes: [
    { path: '/', name: 'home', component: () => import('./pages/Home.vue') },
    { path: '/all', name: 'all', component: () => import('./pages/AllLessons.vue') },
    { path: '/pkg/:id', name: 'pkg', component: () => import('./pages/Pkg.vue') },
    { path: '/play/:id', name: 'play', component: () => import('./pages/Play.vue') },
    { path: '/end/:id', name: 'end', component: () => import('./pages/End.vue') },
    { path: '/sandbox/:id', name: 'sandbox', component: () => import('./pages/SandboxView.vue') },
    { path: '/inquiry/:id', name: 'inquiry', component: () => import('./pages/InquiryView.vue') },
    { path: '/lesson/:id', name: 'lesson', component: () => import('./pages/LessonView.vue') },
    { path: '/me', name: 'me', component: () => import('./pages/Me.vue') },
    { path: '/login', name: 'login', component: () => import('./pages/LoginPage.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
