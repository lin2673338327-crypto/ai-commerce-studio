import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// SPEC-03 §0：端口 5173，/api 代理到 http://127.0.0.1:8000
export default defineConfig({
  plugins: [vue()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
