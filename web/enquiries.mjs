// Screenshots of the enquiries screen and the changed sandbox chat for the
// design review (DESIGN.md, "Verification"):   node enquiries.mjs   from web/,
// with the app running on :8765. Writes ../.review/enquiries-<state>-<size>-<theme>.png
//
// The enquiries are made through the API first, by writing as new families, so
// each browser only looks: it opens with the sandbox's cookie, takes its
// pictures and closes (a browser started here must finish in under thirty
// seconds: CLAUDE.md, "Known problem on this laptop"). Refusals are faked in
// the browser, using the API's real wording.
import { chromium } from "@playwright/test";

const BASE = process.env.BASE ?? "http://localhost:8765";
const SIZES = { phone: { width: 390, height: 844 }, laptop: { width: 1280, height: 800 }, desktop: { width: 1440, height: 900 } };
const VIEWS = Object.entries(SIZES).flatMap(([size, viewport]) =>
  ["light", "dark"].map((theme) => ({ name: `${size}-${theme}`, viewport, theme })),
);
const only = process.argv[2]; // a view's name, such as phone-light, to take just that one

// --- the API, as the visitor of one sandbox ---------------------------------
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

/** A new family writes these messages, waiting for each answer. */
async function family(...said) {
  const person = await post("/api/front-desk/visitors");
  for (const [index, text] of said.entries()) {
    await post("/api/chat/messages", { person_id: person.id, text, client_message_id: crypto.randomUUID() });
    await until(`an answer to “${text.slice(0, 30)}”`, async () =>
      (await call(`/api/chat/messages?person_id=${person.id}`)).filter((m) => m.direction === "out").length > index);
  }
  return person;
}
const enquiryOf = async (person, state = "open") =>
  (await call(`/api/enquiries?state=${state}`)).find((found) => found.person.id === person.id);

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
  const shot = (state) => page.screenshot({ path: `../.review/enquiries-${state}-${view.name}.png`, fullPage: true });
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
const panel = (page, title) =>
  page.locator("section").filter({ has: page.getByRole("heading", { name: title, exact: true, level: 2 }) });
const row = (page, list, words) => panel(page, list).getByRole("button", { name: words });

// 1. An empty list. Each view starts its own sandbox.
for (const view of views) {
  const said = await look(view, false, async (page, shot) => {
    await page.goto(BASE + "/enquiries");
    await page.getByRole("button", { name: "Start a new sandbox" }).click();
    await page.getByText(/^No enquiries yet\./).waitFor({ timeout: 15_000 });
    await page.waitForTimeout(500);
    await shot("empty");
  });
  console.log(view.name, "empty:", said);
}

// 2. One sandbox with an enquiry at every stage, long words in a chat, and two
//    that are closed. The five families write at the same time.
await post("/api/sandbox");
const [booked, , long, won] = await Promise.all([
  family("Papa ke liye raat ki care chahiye, Sector 45 mein, kal se", "koi bhi chalega", "pehla wala"),
  family("Mummy ke liye din mein caregiver chahiye, Palam Vihar", "Rate thoda kam kar dijiye"),
  family(
    "नमस्ते, मेरी माताजी के लिए चौबीस घंटे की देखभाल चाहिए। वे अस्सी साल की हैं, पिछले महीने उनका ऑपरेशन हुआ था और अब उन्हें उठने-बैठने में मदद चाहिए, इसलिए कोई अनुभवी महिला हो तो बेहतर रहेगा।",
    "https://example.com/" + "averyveryverylongunbrokenword".repeat(6),
  ),
  family("Need someone for my wife in the daytime, DLF Phase 2, from tomorrow"),
  family("Papa ke liye raat mein chahiye, Noida mein"),
]);
await post(`/api/enquiries/${(await enquiryOf(won)).id}/won`);
await until("the booked enquiry", async () => (await enquiryOf(booked))?.stage === "booked");
await new Promise((done) => setTimeout(done, 2000)); // the last replies settle
console.log("stages:", (await call("/api/enquiries?state=open")).map((found) => `${found.person.name} ${found.stage}`).join(", "),
  "| closed:", (await call("/api/enquiries?state=closed")).map((found) => `${found.person.name} ${found.outcome}`).join(", "));

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/enquiries");
    await row(page, "Open", /Callback booked/).click();
    await page.locator('[data-action="won"]').waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("booked");

    await page.locator('[data-action="lost"]').click();
    await page.getByRole("alertdialog").waitFor();
    await shot("close");
    await page.getByRole("button", { name: "Keep it open" }).click();

    await page.route("**/api/enquiries/*/won", refuse(409, "This enquiry is already closed."));
    await page.locator('[data-action="won"]').click();
    await page.getByRole("alertdialog").getByRole("button", { name: "Close as won" }).click();
    await page.getByText("The enquiry has been reloaded.").waitFor({ timeout: 10_000 });
    await shot("refused");
    await page.unroute("**/api/enquiries/*/won");

    await row(page, "Open", /With you/).click();
    await page.getByText("Asked for a different price").first().waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("with-you");
  });
  console.log(view.name, "booked, close, refused, with-you:", said);
}

for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/enquiries");
    await row(page, "Open", new RegExp(long.name)).click();
    await page.getByText("averyvery", { exact: false }).first().waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("long");

    await row(page, "Closed", /Area not served/).click();
    await page.getByRole("heading", { name: "Area not served" }).waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("closed");

    await page.route("**/api/enquiries?state=*", refuse(500, "Internal Server Error"));
    await page.reload();
    await panel(page, "Open").locator(".text-danger").waitFor({ timeout: 10_000 });
    await shot("lists-failed");
  });
  console.log(view.name, "long, closed, lists-failed:", said);
}

// 3. The changed chat on the sandbox screen: a new family chosen, with its
//    conversation and the note about the invented prices, and the refusal when
//    the sandbox already has its five.
for (const view of views) {
  const said = await look(view, true, async (page, shot) => {
    await page.goto(BASE + "/sandbox");
    const chat = panel(page, "Chat");
    await chat.getByLabel("Write as").selectOption({ label: booked.name });
    await chat.getByText("pehla wala").waitFor({ timeout: 10_000 });
    await page.waitForTimeout(500);
    await shot("sandbox-chat");

    await chat.getByRole("button", { name: "Write as a new family" }).click();
    await chat.getByText(/already has its 5 new families/).waitFor({ timeout: 10_000 });
    await shot("sandbox-chat-full");
  });
  console.log(view.name, "sandbox-chat, sandbox-chat-full:", said);
}
