import { defineConfig } from "@playwright/test";

// Needs the API, the sign-in service (make auth), a seeded database (python -m server.seed) and this app.
export default defineConfig({
  testDir: "e2e",
  workers: 1,
  use: { baseURL: "http://localhost:3000", trace: "retain-on-failure" },
  webServer: { command: "npm run dev", url: "http://localhost:3000/login", reuseExistingServer: true, timeout: 120_000 },
});
