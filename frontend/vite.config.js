import { readFileSync } from 'node:fs'
import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import { productionApiBase } from './src/utils/apiBase.js'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const config = JSON.parse(readFileSync(new URL('./vercel.json', import.meta.url), 'utf8'))
  const proxy = config.rewrites.find(rule => rule.source === '/api/:path*')
  const apiBase = mode === 'production'
    ? productionApiBase(env.VITE_API_BASE_URL, proxy?.destination, env.VERCEL === '1')
    : env.VITE_API_BASE_URL || '/api'

  return {
    plugins: [react()],
    define: { 'import.meta.env.VITE_API_BASE_URL': JSON.stringify(apiBase) },
    build: {
      target: 'es2022',
      rolldownOptions: {
        output: {
          // Vendor code changes far less often than app code; separate chunks
          // let browsers keep them cached across deploys.
          codeSplitting: {
            groups: [
              { name: 'react', test: /node_modules[\\/](react|react-dom|scheduler)[\\/]/, priority: 30 },
              { name: 'router', test: /node_modules[\\/](react-router|react-router-dom|cookie|set-cookie-parser)[\\/]/, priority: 20 },
              { name: 'http', test: /node_modules[\\/]axios[\\/]/, priority: 10 },
            ],
          },
        },
      },
    },
    server: {
      proxy: {
        '/api': {
          target: 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
  }
})
