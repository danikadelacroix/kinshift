// Screenshots of the owner's console for the design review (DESIGN.md,
// "Verification"):   node console.mjs   from web/, with the app running on :8765.
// Writes ../.review/console-<state>-<size>-<theme>.png
//
// A hard case takes about a minute to become two cases, and a browser started
// here must finish in under thirty seconds (CLAUDE.md, "Known problem on this
// laptop"). So the cases are made through the API first, and each browser only
// looks: it opens with the sandbox's cookie, takes its pictures and closes.
// Refusals are faked in the browser, using the API's real wording.
import { chromium } from "@playwright/test";

const BASE = process.env.BASE ?? "http://localhost:8765";
const SIZES = { phone: { width: 390, height: 844 }, laptop: { width: 1280, height: 800 }, desktop: { width: 1440, height: 900 } };
const VIEWS = Object.entries(SIZES).flatMap(([size, viewport]) =>
  ["light", "dark"].map((theme) => ({ name: `${size}-${theme}`, viewport, theme })),
);
const only = process.argv[2]; // a view's name, such as phone-light, to take just that one

// --- the API, as the owner of one sandbox -----------------------------------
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
async function until(what, look, seconds = 150) {
  for (let waited = 0; waited < seconds; waited++) {
    const found = await look();
    if (found) return found;
    await new Promise((done) => setTimeout(done, 1000));
  }
  throw new Error(`gave up waiting for ${what}`);
}
const open = (kind) => async () => (await call("/api/cases?state=open")).find((found) => found.kind === kind);
const say = (person_id, text) => post("/api/chat/messages", { person_id, text, client_message_id: crypto.randomUUID() });

// --- one short browser per view and stage ----------------------------------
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
  const shot = (state) => page.screenshot({ path: `../.review/console-${state}-${view.name}.png`, fullPage: true });
  try {
    await take(page, shot);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    return `${sideways ? "SIDEWAYS SCROLL" : "no sideways scroll"}, ${problems.length ? JSON.stringify(problems) : "console clean"}`;
  } finally {
    await browser.close();
  }
}
const views = VIEWS.filter((view) => !only || view.name === only);
const refuse = (status, detail) => (route) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify({ detail }) });
const row = (page, list, words) => page.locator("section", { hasText: list }).first().getByRole("button", { name: words });

// 1. No sandbox, then an empty inbox. Each view starts its own sandbox.
for (const view of views) {
  const said = await look(view, false, async (page, shot) => {
    await page.goto(BASE + "/console");
    const start = page.getByRole("button", { name: "Start a new sandbox" });
    await start.waitFor({ timeout: 10_000 });
    await shot("none");
    await start.click();
    await page.getByText(/^Nothing is waiting\./).waitFor({ timeout: 15_000 });
    await page.waitForTimeout(500);
    await shot("empty");
  });
  console.log(view.name, "none, empty:", said);
}

// 2. One sandbox with every kind of case open, and a held chat with long words in it.
await post("/api/sandbox");
await post("/api/demo/hard-case");
const condition = await until("a yes with a condition", open("condition"));
const person = condition.person.id;
await post(`/api/chats/${person}/take-over`);
await post(`/api/chats/${person}/messages`, {
  text: "Ji, 9 baje aana theek hai. Subah 8 se 9 ke beech ka kaam parivaar khud sambhal lega, maine unse baat kar li hai. Aap pahunch kar mujhe yahin likh dijiye.",
  client_message_id: crypto.randomUUID(),
});
await say(person, "ठीक है जी, मैं नौ बजे तक पहुँच जाऊँगा। अगर रास्ते में देर हुई तो मैं पहले से बता दूँगा, क्योंकि सुबह बस अक्सर देर से आती है और मुझे दो बसें बदलनी पड़ती हैं।");
await say(person, "https://example.com/" + "averyveryverylongunbrokenword".repeat(6));
await until("nobody to take the shift", open("uncovered_shift"));
await new Promise((done) => setTimeout(done, 3000)); // the last replies settle

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/console");
    await row(page, "Waiting for you", /Shift not filled/).click();
    await page.locator('[data-action="assign"]').waitFor({ timeout: 10_000 });
    await page.waitForTimeout(400);
    await shot("uncovered");

    await page.locator('[data-action="assign"]').click();
    await page.getByRole("dialog").getByRole("radio").first().waitFor();
    await shot("assign");
    await page.keyboard.press("Escape");

    await page.locator('[data-action="close-unfilled"]').click();
    await page.getByRole("alertdialog").waitFor();
    await shot("close");
    await page.getByRole("button", { name: "Keep it open" }).click();

    await page.route("**/api/cases/*/search-again", refuse(409, "This case is already closed."));
    await page.locator('[data-action="search-again"]').click();
    // Not "any alert": the page's route announcer is one, and is always there.
    await page.getByText("The case has been reloaded.").waitFor({ timeout: 10_000 });
    await shot("refused");
    await page.unroute("**/api/cases/*/search-again");

    await row(page, "Waiting for you", /Yes, with a condition/).click();
    await page.locator('[data-action="accept"]').waitFor({ timeout: 10_000 });
    await page.waitForTimeout(600);
    await shot("condition");
  });
  console.log(view.name, "uncovered, assign, close, refused, condition:", said);
}

// 3. The same sandbox with everything settled, and a list that fails to load.
await post(`/api/cases/${condition.id}/accept`);
const chat = await until("the chat case", open("chat"), 10);
await post(`/api/cases/${chat.id}/done`);
await new Promise((done) => setTimeout(done, 2000));

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/console");
    await row(page, "Settled", /The owner accepted it/).click();
    await page.getByRole("heading", { name: "The owner accepted it" }).waitFor({ timeout: 10_000 });
    await page.waitForTimeout(600);
    await shot("settled");

    await page.route("**/api/cases?state=*", refuse(500, "Internal Server Error"));
    await page.reload();
    await page.locator("section", { hasText: "Waiting for you" }).first().locator(".text-danger").waitFor({ timeout: 10_000 });
    await shot("lists-failed");
  });
  console.log(view.name, "settled, lists-failed:", said);
}
