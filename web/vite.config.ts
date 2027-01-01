import react from '@vitejs/plugin-react';
import { defineConfig } from 'vitest/config';

const server = process.env.CALCIFY_SERVER_URL ?? 'http://localhost:8000';

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': server,
      '/auth': server,
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: './src/test-setup.ts',
  },
});
