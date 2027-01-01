import react from '@vitejs/plugin-react';
import { configDefaults, defineConfig } from 'vitest/config';

const server = process.env.CALCIFY_SERVER_URL ?? 'http://localhost:8000';

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': server,
      '/auth': server,
      '/sign-in-failed.html': server,
    },
  },
  build: {
    // The server's package serves it from here. The folder holds tracked files, so Vite must not empty it.
    outDir: '../src/calcify/web',
    emptyOutDir: false,
  },
  test: {
    environment: 'jsdom',
    setupFiles: './src/test-setup.ts',
    // Playwright runs these.
    exclude: [...configDefaults.exclude, 'browser-tests/**'],
  },
});
