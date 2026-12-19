// Screenshots of the states that are hard to reach by hand (DESIGN.md,
// verification step 7):   node states.mjs   from web/, app running on :8765.
// Error replies are faked in the browser, using the API's real wording.
import { chromium } from "@playwright/test";

const BASE = process.env.BASE ?? "http://localhost:8765";
const VIEWS = [
  ["phone-light", { width: 390, height: 844 }, "light"],
  ["desktop-dark", { width: 1440, height: 900 }, "dark"],
];
const refuse = (status, detail) => (route) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ detail }) });

for (const [view, viewport, colorScheme] of VIEWS) {
  // A browser per state: each one is short, and one stuck state cannot spoil the rest.
  const fresh = async () => {
    const browser = await chromium.launch({ channel: process.env.CI ? undefined : "chrome" });
    const context = await browser.newContext({ viewport, colorScheme });
    const page = await context.newPage();
    return { page, shot: (name) => page.screenshot({ path: `../.review/state-${name}-${view}.png`, fullPage: true }), done: () => browser.close() };
  };

  { // landing: refused because of too many sandboxes
    const { page, shot, done } = await fresh();
    await page.route("**/api/sandbox", refuse(429, "You have started several sandboxes in a few minutes. Try again shortly."));
    await page.goto(BASE + "/");
    await page.getByRole("button", { name: "Cancel the next shift" }).click();
    await page.getByRole("alert").waitFor();
    await shot("landing-refused");
    await done();
  }
  { // landing: the server cannot be reached
    const { page, shot, done } = await fresh();
    await page.goto(BASE + "/");
    await page.route("**/api/**", (route) => route.abort());
    await page.getByRole("button", { name: "Cancel the next shift" }).click();
    await page.getByRole("alert").waitFor();
    await shot("landing-unreachable");
    await done();
  }
  { // sandbox: long messages, a refused demo button, and a board that fails to load
    const { page, shot, done } = await fresh();
    await page.goto(BASE + "/sandbox");
    await page.getByRole("button", { name: "Start a new sandbox" }).click();
    await page.getByText("Sandbox started").waitFor();
    const say = async (text) => {
      await page.getByLabel(/^Message from/).fill(text);
      await page.getByRole("button", { name: "Send" }).click();
      await page.waitForTimeout(600);
    };
    await say("नमस्ते, मुझे कल सुबह की शिफ्ट के बारे में पूछना था। क्या मैं थोड़ी देर से आ सकती हूँ, क्योंकि मेरी बेटी का स्कूल में कार्यक्रम है और मुझे उसे छोड़ने जाना है? कृपया बताइए।");
    await say("https://example.com/" + "averyveryverylongunbrokenword".repeat(6));
    await page.waitForTimeout(4000);
    await page.route("**/api/demo/cancel", refuse(409, "No scheduled shift is left to cancel."));
    await page.getByRole("button", { name: "A caregiver cancels" }).click();
    await page.getByRole("alert").first().waitFor();
    await shot("sandbox-long-and-refused");
    await page.unroute("**/api/demo/cancel");
    await page.route("**/api/shifts", refuse(500, "Internal Server Error"));
    await page.getByRole("button", { name: "A caregiver does not turn up" }).click();
    await page.getByText("The board will try again").waitFor({ timeout: 8000 }).catch(() => {});
    await shot("sandbox-board-failed");
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    console.log(view, sideways ? "SIDEWAYS SCROLL" : "no sideways scroll");
    await done();
  }
}
