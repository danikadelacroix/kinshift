// Screenshots of the landing page and the sandbox for the design review
// (DESIGN.md, "Verification"):   node review.mjs   from web/, app on :8765.
// Writes ../.review/<page>-<state>-<size>-<theme>.png
//
// A browser started here must finish in under thirty seconds (CLAUDE.md,
// "Known problem on this laptop"), so each view and stage gets its own short
// browser, and the sandbox's refill is made through the API first.
import { chromium } from "@playwright/test";

const BASE = process.env.BASE ?? "http://localhost:8765";
const SIZES = { phone: { width: 390, height: 844 }, laptop: { width: 1280, height: 800 }, desktop: { width: 1440, height: 900 } };
const VIEWS = Object.entries(SIZES).flatMap(([size, viewport]) =>
  ["light", "dark"].map((theme) => ({ name: `${size}-${theme}`, viewport, theme })),
);
const only = process.argv[2]; // a view's name, such as phone-light, to take just that one
const views = VIEWS.filter((view) => !only || view.name === only);

let cookie = "";
async function call(path, body, method = body === undefined ? "GET" : "POST") {
  const response = await fetch(BASE + path, {
    method,
    headers: { cookie, ...(body ? { "content-type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const set = response.headers.getSetCookie?.()[0];
  if (set) cookie = set.split(";")[0];
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status} ${await response.text()}`);
  return response.json();
}
const post = (path, body = null) => call(path, body, "POST");
async function until(what, look, seconds = 90) {
  for (let waited = 0; waited < seconds; waited++) {
    const found = await look();
    if (found) return found;
    await new Promise((done) => setTimeout(done, 1000));
  }
  throw new Error(`gave up waiting for ${what}`);
}

async function look(view, withCookie, take) {
  const browser = await chromium.launch({ channel: process.env.CI ? undefined : "chrome" });
  const context = await browser.newContext({ viewport: view.viewport, colorScheme: view.theme, deviceScaleFactor: 1 });
  if (withCookie) {
    const [name, value] = cookie.split("=");
    await context.addCookies([{ name, value, url: BASE }]);
  }
  const page = await context.newPage();
  const problems = [];
  page.on("console", (message) => message.type() === "error" && problems.push(message.text()));
  const shot = (state) => page.screenshot({ path: `../.review/${state}-${view.name}.png`, fullPage: true });
  try {
    await take(page, shot);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    return `${sideways ? "SIDEWAYS SCROLL" : "no sideways scroll"}, ${problems.length ? JSON.stringify(problems) : "console clean"}`;
  } catch (error) {
    return `FAILED: ${String(error).split("\n")[0]}`;
  } finally {
    await browser.close();
  }
}

// 1. The landing page: before anything, once asked, and once confirmed. The
//    visitor's own sandbox is started by the page, so this one is all browser.
for (const view of views) {
  const said = await look(view, false, async (page, shot) => {
    await page.goto(BASE + "/");
    await page.getByRole("button", { name: "Cancel the next shift" }).waitFor({ timeout: 10_000 });
    await page.waitForTimeout(400); // how a message is read arrives from the server
    await shot("landing-idle");
    await page.getByRole("button", { name: "Cancel the next shift" }).click();
    await page.getByText(/^You are /).waitFor({ timeout: 12_000 });
    await page.locator("ol li").first().waitFor({ timeout: 8_000 });
    await page.waitForTimeout(400);
    await shot("landing-asked");
    await page.locator("form button[type=button]").first().click();
    await page.getByText("See every step").waitFor({ timeout: 8_000 });
    await page.waitForTimeout(1000);
    await shot("landing-confirmed");
  });
  console.log(view.name, "landing:", said);
}

// 2. No sandbox, and a new one.
for (const view of views) {
  const said = await look(view, false, async (page, shot) => {
    await page.goto(BASE + "/sandbox");
    const start = page.getByRole("button", { name: "Start a new sandbox" });
    await start.waitFor({ timeout: 10_000 });
    await shot("sandbox-none");
    await start.click();
    await page.getByText("Sandbox started").waitFor({ timeout: 12_000 });
    await page.waitForTimeout(800);
    await shot("sandbox-fresh");
  });
  console.log(view.name, "sandbox none, fresh:", said);
}

// 3. One sandbox where a cancelled shift has been refilled.
await post("/api/sandbox");
await post("/api/demo/cancel");
await until("a replacement", async () => (await call("/api/timeline")).some((step) => step.type === "shift.confirmed"));
await new Promise((done) => setTimeout(done, 2000)); // the family is told

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/sandbox");
    await page.getByText("Replacement confirmed").first().waitFor({ timeout: 10_000 });
    await page.waitForTimeout(800);
    await shot("sandbox-refilled");
  });
  console.log(view.name, "sandbox refilled:", said);
}
