import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// Unit tests only. The browser tests in e2e/ are run by Playwright.
// A .test.tsx file renders a component to a string, with no browser.
export default defineConfig({
  resolve: { alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) } },
  test: { include: ["src/**/*.test.{ts,tsx}"] },
});
