import { createApp } from 'vue'
import App from './App.vue'
import { router } from './router'
import './styles.css'

// 门户标记：共享 beacon.ts 据此将埋点渠道定为 web（而非 admin 路径匹配）
;(globalThis as any).__PORTAL__ = true

createApp(App).use(router).mount('#app')
