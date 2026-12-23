// Screenshots of what the pages show when a model reads and words replies
// (spec 006, checks 127 and 128):   node model.mjs   from web/.
// Writes ../.review/model-<state>-<size>-<theme>.png
//
// It needs the review app, not the ordinary one, on :8767:
//   KINSHIFT_WEB_DIR=web/out uv run uvicorn --app-dir scripts review_app:app --port 8767
// That app stands a careless writer in for the model, so a worded reply, a
// refused draft and a model that could not be reached all turn up from five
// typed messages, with no key and nothing spent.
//
// The enquiry is made through the API first, so each browser only looks (a
// browser started here must finish in under thirty seconds: CLAUDE.md, "Known
// problem on this laptop").
import { chromium } from "@playwright/test";

const BASE = process.env.BASE ?? "http://localhost:8767";
const SIZES = { phone: { width: 390, height: 844 }, laptop: { width: 1280, height: 800 }, desktop: { width: 1440, height: 900 } };
const VIEWS = Object.entries(SIZES).flatMap(([size, viewport]) =>
  ["light", "dark"].map((theme) => ({ name: `${size}-${theme}`, viewport, theme })),
);
const only = process.argv[2]; // a view's name, such as phone-light, to take just that one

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
async function until(what, look, seconds = 60) {
  for (let waited = 0; waited < seconds * 2; waited++) {
    const found = await look();
    if (found) return found;
    await new Promise((done) => setTimeout(done, 500));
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
  const shot = (state) => page.screenshot({ path: `../.review/model-${state}-${view.name}.png`, fullPage: true });
  try {
    await take(page, shot);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    return `${sideways ? "SIDEWAYS SCROLL" : "no sideways scroll"}, ${problems.length ? JSON.stringify(problems) : "console clean"}`;
  } finally {
    await browser.close();
  }
}
const views = VIEWS.filter((view) => !only || view.name === only);

const reading = await call("/api/reading");
if (reading.reader !== "model" || reading.writer !== "model") {
  throw new Error(`${BASE} reports ${JSON.stringify(reading)}: start the review app (see the top of this file).`);
}

// 1. The landing page, before any sandbox: the caution beside the phone.
for (const view of views) {
  const said = await look(view, false, async (page, shot) => {
    await page.goto(BASE + "/");
    await page.getByText(/^What you type is read by a language model/).waitFor({ timeout: 10_000 });
    await shot("landing");
  });
  console.log(view.name, "landing:", said);
}

// 2. One family writes five messages. The careless writer's dice are keyed on
//    what it is asked to word, so these give the same steps every time.
await post("/api/sandbox");
const person = await post("/api/front-desk/visitors");
for (const [index, text] of ["Namaste, papa ke liye care chahiye", "Raat mein", "Sector 45", "kal se", "koi bhi chalega"].entries()) {
  await post("/api/chat/messages", { person_id: person.id, text, client_message_id: crypto.randomUUID() });
  await until(`an answer to “${text}”`, async () =>
    (await call(`/api/chat/messages?person_id=${person.id}`)).filter((m) => m.direction === "out" && m.status === "sent").length > index);
}
const steps = (await call("/api/timeline")).filter((step) => /^(message\.(worded|draft_refused|not_worded)|model\.)/.test(step.type));
console.log("the model's steps:", steps.map((step) => step.type).join(", "));

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/sandbox");
    await page.getByLabel("Write as").selectOption({ label: person.name });
    await page.getByText("koi bhi chalega").first().waitFor({ timeout: 10_000 });
    await page.getByText("Reply worded by a model").first().waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("sandbox");
  });
  console.log(view.name, "sandbox:", said);
}

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/enquiries");
    await page.getByRole("button", { name: new RegExp(person.name) }).first().click();
    await page.getByText("Reply worded by a model").first().waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("enquiry");
  });
  console.log(view.name, "enquiry:", said);
}
