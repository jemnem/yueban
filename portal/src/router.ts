import { createRouter, createWebHistory } from 'vue-router'

// 门户路由（design D15）：卡片墙 → 详情 → 游玩/结局 → 我的；base=/（与 admin /admin 分域）
export const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'home', component: () => import('./pages/Home.vue') },
    { path: '/pkg/:id', name: 'pkg', component: () => import('./pages/Pkg.vue') },
    { path: '/play/:id', name: 'play', component: () => import('./pages/Play.vue') },
    { path: '/end/:id', name: 'end', component: () => import('./pages/End.vue') },
    { path: '/sandbox/:id', name: 'sandbox', component: () => import('./pages/SandboxView.vue') },
    { path: '/inquiry/:id', name: 'inquiry', component: () => import('./pages/InquiryView.vue') },
    { path: '/lesson/:id', name: 'lesson', component: () => import('./pages/LessonView.vue') },
    { path: '/me', name: 'me', component: () => import('./pages/Me.vue') },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
  scrollBehavior: () => ({ top: 0 }),
})
