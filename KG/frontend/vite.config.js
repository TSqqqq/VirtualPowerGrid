import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    // Override this during local validation when another service owns 8000:
    // VITE_API_PROXY_TARGET=http://127.0.0.1:8010 npm run dev
    proxyTarget: process.env.VITE_API_PROXY_TARGET || 'http://localhost:8000',
    proxy: {
      '/api': process.env.VITE_API_PROXY_TARGET || 'http://localhost:8000',
      '/ws': {
        target: (process.env.VITE_API_PROXY_TARGET || 'http://localhost:8000').replace(/^http/, 'ws'),
        ws: true,
      },
    },
  },
})
