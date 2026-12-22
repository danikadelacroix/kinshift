// Screenshots for the design review (DESIGN.md, "Verification"):
//   node review.mjs            from web/, with the app running on :8765
// Writes ../.review/<page>-<state>-<width>-<theme>.png
import { chromium } from "@playwright/test";

const BASE = process.env.BASE ?? "http://localhost:8765";
const SIZES = { phone: { width: 390, height: 844 }, laptop: { width: 1280, height: 800 }, desktop: { width: 1440, height: 900 } };
const only = process.argv[2];

const browser = await chromium.launch({ channel: "chrome" });
for (const [size, viewport] of Object.entries(SIZES)) {
  for (const theme of ["light", "dark"]) {
    const context = await browser.newContext({ viewport, colorScheme: theme, deviceScaleFactor: 1 });
    const page = await context.newPage();
    const problems = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
    const shot = (name) =>
      page.screenshot({ path: `../.review/${name}-${size}-${theme}.png`, fullPage: true });

    if (!only || only === "landing") {
      await page.goto(BASE + "/");
      await shot("landing-idle");
      await page.getByRole("button", { name: "Cancel the next shift" }).click();
      await page.getByText(/^You are /).waitFor({ timeout: 20000 });
      await page.locator("ol li").first().waitFor({ timeout: 20000 });
      await page.waitForTimeout(400);
      await shot("landing-asked");
      await page.locator("form button[type=button]").first().click();
      await page.getByText("See every step").waitFor({ timeout: 30000 });
      await page.waitForTimeout(1500);
      await shot("landing-confirmed");
    }
    if (!only || only === "sandbox") {
      await context.clearCookies();
      await page.goto(BASE + "/sandbox");
      const start = page.getByRole("button", { name: "Start a new sandbox" });
      await start.waitFor({ timeout: 10000 });
      await shot("sandbox-none");
      await start.click();
      await page.getByText("Sandbox started").waitFor({ timeout: 20000 });
      await page.waitForTimeout(800);
      await shot("sandbox-fresh");
      await page.getByRole("button", { name: "A caregiver cancels" }).click();
      await page.getByText("Replacement confirmed").first().waitFor({ timeout: 60000 }).catch(() => {});
      await page.waitForTimeout(1500);
      await shot("sandbox-refilled");
    }
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    console.log(size, theme, sideways ? "SIDEWAYS SCROLL" : "no sideways scroll", problems.length ? problems : "console clean");
    await context.close();
  }
}
await browser.close();
