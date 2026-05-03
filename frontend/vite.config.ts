import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const frontendPort = Number(process.env.FRONTEND_PORT || 5174)
const previewPort = Number(process.env.FRONTEND_PREVIEW_PORT || 4174)

// https://vite.dev/config/
export default defineConfig({
  root: process.cwd(),
  plugins: [react()],
  resolve: {
    preserveSymlinks: true,
  },
  server: {
    host: '0.0.0.0',
    port: frontendPort,
  },
  preview: {
    host: '0.0.0.0',
    port: previewPort,
  },
})
