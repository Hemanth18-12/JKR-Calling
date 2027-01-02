import { defineConfig, devices } from "@playwright/test";

// Run with tests/e2e/local_api.py and a local Next.js production build.
// See JKR_V5_FINAL_VERIFICATION_REPORT.md for the fixture setup.
export default defineConfig({
  testDir: "./specs",
  timeout: 30_000,
  fullyParallel: false,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://localhost:3000",
    // A trace could include a pending signup code.
    trace: "off",
    launchOptions: process.env.CHROME_BIN ? { executablePath: process.env.CHROME_BIN } : {},
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
