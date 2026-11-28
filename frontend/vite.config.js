import { defineConfig, loadEnv } from 'vite';

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'KG_');
  const target = process.env.KG_API_URL || env.KG_API_URL || 'http://127.0.0.1:8000';
  // Keep the browser-visible Host so the backend can compare Origin/Referer
  // against it on writes. Do not strip or rewrite either security header.
  const proxy = { '/api': { target, changeOrigin: false } };
  return {
    server: { host: '127.0.0.1', proxy },
    preview: { host: '127.0.0.1', proxy },
  };
});
