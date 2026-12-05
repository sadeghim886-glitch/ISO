import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Dev: /api/* is proxied to the FastAPI server (no CORS needed). In production put both behind one
// reverse proxy (e.g. nginx: / → static files, /api/ → uvicorn) so the PFD iframe stays same-origin.
export default defineConfig({
  plugins: [react()],
  server: { proxy: { '/api': { target: 'http://localhost:8000', changeOrigin: true, rewrite: (p) => p.replace(/^\/api/, '') } } },
})
