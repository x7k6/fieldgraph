import { defineConfig } from '@playwright/test';

const port = Number(process.env.KG_UI_TEST_PORT || 44171);
export default defineConfig({
  testDir: './tests',
  outputDir: './node_modules/.cache/fieldgraph-tests',
  reporter: 'list',
  fullyParallel: true,
  workers: 3,
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    viewport: { width: 1440, height: 960 },
    reducedMotion: 'reduce',
    launchOptions: { executablePath: process.env.KG_CHROMIUM_EXECUTABLE || undefined },
    screenshot: 'only-on-failure',
  },
  webServer: { command: `npm run dev -- --port ${port} --strictPort`, url: `http://127.0.0.1:${port}`, reuseExistingServer: false },
});
