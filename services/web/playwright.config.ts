import { defineConfig, devices } from "@playwright/test";

// Slice 1d acceptance against an owner-started `make stack-b` (spec eval-ui-acceptance D1).
// Run with `make web-acceptance`; never part of `make test` or vitest.
const baseURL = process.env.EVAL_UI_BASE_URL ?? "http://localhost:8080";

export default defineConfig({
  testDir: "e2e",
  // Playwright's default testMatch also takes *.test.ts; e2e/support/checks.test.ts is vitest's.
  testMatch: "**/*.spec.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  // Two live runs on cold indexes (about 5 min each) plus the analytics restart.
  timeout: 40 * 60 * 1000,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } }],
});
