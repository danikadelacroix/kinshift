import { defineConfig } from "@playwright/test";

// The browser tests run against the real app: the API serving the built site
// (run `npm run build` first) and a real Postgres. Locally that is the dev
// database (`./scripts/dev-db.sh start`); CI sets KINSHIFT_DATABASE_URL.
// Set KINSHIFT_BASE_URL to test something already running instead, such as
// the container or the public link.
const PORT = 8766;
const elsewhere = process.env.KINSHIFT_BASE_URL;

export default defineConfig({
  testDir: "e2e",
  timeout: 90_000,
  workers: 1,
  use: {
    baseURL: elsewhere ?? `http://localhost:${PORT}`,
    // Locally, use the Chrome already installed; CI installs Playwright's own.
    channel: process.env.CI ? undefined : "chrome",
    trace: "retain-on-failure", // a failed run leaves a recording in test-results/
  },
  webServer: elsewhere ? undefined : {
    command: `uv run uvicorn kinshift.api.main:app --port ${PORT}`,
    cwd: "..",
    url: `http://localhost:${PORT}/api/health`,
    reuseExistingServer: false,
    env: {
      KINSHIFT_WEB_DIR: "web/out",
      KINSHIFT_SANDBOX_PER_ADDRESS: "1000",
      // These tests are about keywords and fixed sentences (spec 006, check
      // 129). Empty values here win over `.env`, so a key kept there is never
      // used, and a browser test never spends money.
      KINSHIFT_LLM_API_KEY: "",
      KINSHIFT_LLM_MODEL: "",
      KINSHIFT_LLM_WRITER_MODEL: "",
      KINSHIFT_LLM_BASE_URL: "",
    },
  },
});
