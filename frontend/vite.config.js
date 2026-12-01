import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The browser calls /api/... on port 5173; Vite forwards it to Flask on 5001.
// That avoids CORS problems. (It only works with `npm run dev`.)
export default defineConfig({
  // '/' on your computer. The GitHub Pages workflow sets BASE_PATH to '/<repo name>/'.
  base: process.env.BASE_PATH || '/',
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://127.0.0.1:5001',
    },
  },
})
