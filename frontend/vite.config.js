import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  if (mode === 'production') {
    const apiUrl = env.VITE_API_BASE_URL
    if (!apiUrl) {
      throw new Error('Set VITE_API_BASE_URL to the deployed HTTPS API URL (including /api) before building for production.')
    }
    if (!apiUrl.startsWith('https://')) {
      throw new Error('VITE_API_BASE_URL must use HTTPS in production.')
    }
  }

  return {
    plugins: [react()],
    server: {
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
        '/media': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        }
      }
    }
  }
})
