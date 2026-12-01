import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

// 渲染共享层经 workspace 包 @xueban/shared 引用（pnpm-workspace.yaml），无 alias、无跨树源码引用
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5174,
    proxy: { '/api': 'http://localhost:8001' },
  },
})
