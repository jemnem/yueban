import vue from '@vitejs/plugin-vue'
import { defineConfig } from 'vite'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: { '/api': 'http://localhost:8001' }, // dev 代理到受管 FastAPI（ctl.sh backend :8001，管理端与门户共用）
  },
})
