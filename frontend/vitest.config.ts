import { defineConfig } from 'vitest/config';
import path from 'node:path';

export default defineConfig({
  resolve: { alias: { '@': path.resolve(__dirname, '.') } },
  oxc: { jsx: { runtime: 'automatic' } },
  test: {
    include: ['tests/**/*.{test,spec}.{js,ts,jsx,tsx}'],
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    css: false,
    clearMocks: true
  }
});
