import { defineConfig, devices } from "@playwright/test";

// Browser tests against a running Bag (scripts/e2e.sh --browser starts a disposable one).
// E2E_BASE_URL, E2E_USER and E2E_PASSWORD point them at it. The iPhone project uses WebKit
// with an iPhone viewport, touch and user agent, but not `isMobile`: mobile emulation widens
// the layout viewport to fit overflowing content and would hide the overflow (ADR-0024).
const iPhone = devices["iPhone 13"];

export default defineConfig({
  testDir: "e2e",
  testMatch: "*.e2e.ts",
  fullyParallel: true,
  workers: 3,
  retries: 0,
  reporter: [["list"]],
  timeout: 30_000,
  expect: { timeout: 10_000 },
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:18080",
    locale: "de-DE",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "firefox", use: { ...devices["Desktop Firefox"] } },
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    {
      name: "iphone",
      use: {
        browserName: "webkit",
        viewport: iPhone.viewport,
        deviceScaleFactor: iPhone.deviceScaleFactor,
        hasTouch: true,
        userAgent: iPhone.userAgent,
      },
    },
  ],
});
