import { defineConfig } from "@playwright/test";

// Run through tests/e2e/test_m7a_ui_e2e.py, which starts the real server and passes
// BABELITH_E2E_URL (one-time bootstrap URL) and BABELITH_E2E_ROOT. Uses the installed Chrome;
// never run `playwright install`.
export default defineConfig({
  testDir: "e2e",
  timeout: 6 * 60_000,
  expect: { timeout: 30_000 },
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    channel: "chrome",
    headless: true,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
  },
});
