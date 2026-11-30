import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'
import { defineConfig } from 'vite'

// 共享渲染层单一来源（design D1）：@shared → frontend/src/shared，不复制代码
const sharedDir = fileURLToPath(new URL('../frontend/src/shared', import.meta.url))

export default defineConfig({
  plugins: [vue()],
  resolve: {
    alias: { '@shared': sharedDir },
  },
  server: {
    port: 5174,
    proxy: { '/api': 'http://localhost:8001' },
  },
})
