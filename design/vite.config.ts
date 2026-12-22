import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The marks live in web/, which has its own packages. Dedupe makes them use the ones installed here.
export default defineConfig({
  plugins: [react()],
  resolve: { dedupe: ['react', 'react-dom', 'lucide-react', 'simple-icons'] },
  server: { fs: { allow: ['..'] } },
})
