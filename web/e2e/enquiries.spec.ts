import { expect, test, type Page } from "@playwright/test";

// The front desk (spec 005, checks 97 to 99). Messages are read by keyword
// matching here: these tests need no model key.

/** A panel of a sandbox screen, by its title. */
const panel = (page: Page, title: string) =>
  page.locator("section").filter({ has: page.getByRole("heading", { name: title, exact: true, level: 2 }) });

async function writeAsANewFamily(page: Page) {
  await page.goto("/sandbox");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await page.getByRole("button", { name: "Write as a new family" }).click();
  const chat = panel(page, "Chat");
  await expect(chat.getByLabel("Write as").locator("option:checked")).toHaveText("New family 1", { timeout: 15_000 });
  const say = async (text: string) => {
    await chat.getByLabel(/^Message/).fill(text);
    await chat.getByRole("button", { name: "Send" }).click();
  };
  return { chat, say };
}

// Check 97.
test("a new family enquires in Hinglish: the missing detail is asked, the price told, two times offered, one booked", async ({ page }) => {
  const { chat, say } = await writeAsANewFamily(page);
  // The page says the prices are invented, and what they are.
  await expect(chat.getByText(/Its prices are invented: Day, 12 hours: ₹900 a day;/)).toBeVisible();

  // Three exchanges, not five: a browser started here lasts thirty seconds on
  // the owner's laptop (CLAUDE.md, "Known problem"), and each answer waits
  // three seconds for a follow-up message first.
  await say("Papa ke liye raat ki care chahiye, Sector 45 mein. Mahila caregiver ho to achha");
  // Four details in one message. The price for those hours is told, and the
  // one detail still missing is asked for: not one we already have.
  await expect(chat.getByText(/Raat ke 12 ghante ka rate ₹1,000 roz ka hai\./)).toBeVisible({ timeout: 15_000 });
  await expect(chat.getByText(/Kis tareekh se shuru karna hai\?/)).toBeVisible();
  await expect(chat.getByText(/kis ilaake mein|mahila ya purush/)).toHaveCount(0);

  await say("kal se");
  await expect(chat.getByText(/Kaun sa samay theek/)).toBeVisible({ timeout: 15_000 });

  await say("pehla wala");
  await expect(chat.getByText(/Dhanyavaad\. Coordinator aapko .+ par call karenge\./)).toBeVisible({ timeout: 15_000 });
});

// Check 98. The enquiry is made through the API, as a family writing in, so
// the browser only has to look. (A browser started by these tests on the
// owner's laptop is closed after thirty seconds: CLAUDE.md, "Known problem".)
test("a booked enquiry is on /enquiries with its details and time; closing it as won moves it to Closed", async ({ page }) => {
  await page.goto("/enquiries");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await expect(panel(page, "Open").getByText(/^No enquiries yet\./)).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("button", { name: "A new family writes in" })).toBeVisible();

  const family = await (await page.request.post("/api/front-desk/visitors")).json();
  const replies = async () => {
    const messages = await (await page.request.get(`/api/chat/messages?person_id=${family.id}`)).json();
    return messages.filter((message: { direction: string }) => message.direction === "out").length;
  };
  const said = ["Papa ke liye raat ki care chahiye, Sector 45 mein, kal se", "koi bhi chalega", "pehla wala"];
  for (const [index, text] of said.entries()) {
    await page.request.post("/api/chat/messages", {
      data: { person_id: family.id, text, client_message_id: `check-98-${index}` },
    });
    await expect.poll(replies, { timeout: 15_000 }).toBe(index + 1);
  }

  // The newest enquiry is opened without a press.
  await expect(panel(page, "Open").getByText("Callback booked")).toBeVisible({ timeout: 10_000 });
  const enquiry = panel(page, "Enquiry");
  await expect(enquiry.getByRole("heading", { name: "New family 1’s enquiry" })).toBeVisible();
  for (const fact of ["Night, 12 hours", "Sector 45", "Their father", "No preference"]) {
    await expect(enquiry.getByText(fact, { exact: true })).toBeVisible();
  }
  await expect(enquiry.getByText("Night, 12 hours: ₹1,000 a day, from the rate card")).toBeVisible();
  const row = (label: string) => enquiry.locator("dt", { hasText: new RegExp(`^${label}$`) }).locator("+ dd");
  await expect(row("Callback")).toHaveText(/^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2}:\d\d (am|pm)$/);
  await expect(row("Starts")).toHaveText(/^(Mon|Tue|Wed|Thu|Fri|Sat|Sun) \d{1,2} [A-Z][a-z]{2}$/);
  await expect(panel(page, "Chat").getByText("pehla wala")).toBeVisible();

  // On a wide screen it is one screenful: the panels scroll, the page does not.
  const taller = await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);
  expect(taller).toBeLessThanOrEqual(0);

  await enquiry.getByRole("button", { name: "Close as won" }).click();
  const dialog = page.getByRole("alertdialog");
  await expect(dialog.getByText("New family 1 is not told.", { exact: false })).toBeVisible();
  await dialog.getByRole("button", { name: "Close as won" }).click();

  await expect(panel(page, "Closed").getByText("Closed as won")).toBeVisible({ timeout: 10_000 });
  await expect(panel(page, "Open").getByText(/^No enquiries yet\./)).toBeVisible();
  await expect(enquiry.getByRole("heading", { name: "Closed as won" })).toBeVisible();
  await expect(enquiry.getByRole("button", { name: /^Close as/ })).toHaveCount(0);
});

// Check 99.
test("emergency wording in the chat gets the 112 sentence, and a case on the console", async ({ page }) => {
  const { chat, say } = await writeAsANewFamily(page);

  await say("Papa gir gaye hain, saans nahi aa rahi");
  await expect(chat.getByText(/Kripya abhi 112 par call kijiye\./)).toBeVisible({ timeout: 20_000 });
  // Nothing is asked of them after it.
  await expect(chat.getByText(/\?/)).toHaveCount(0);

  await page.goto("/console");
  const inbox = panel(page, "Waiting for you");
  await expect(inbox.getByText("Chat needs you")).toBeVisible({ timeout: 15_000 });
  await expect(inbox.getByText("Emergency wording in an enquiry")).toBeVisible();
  await expect(panel(page, "Case").getByRole("heading", { name: "New family 1’s chat needs you" })).toBeVisible();
  // The console's chat can name someone who was not there when the sandbox began.
  await expect(panel(page, "Chat").getByLabel("Chat with").locator("option:checked")).toHaveText("New family 1");
});

// Section 3.10's other cases: a refused action and phone width. The enquiry is
// made up here (the sandbox is real), so nothing waits for a conversation.
const BOOKED = {
  id: "00000000-0000-4000-8000-000000000101",
  person: { id: "00000000-0000-4000-8000-000000000102", name: "New family 1" },
  stage: "booked",
  details: { hours: "night", area: "Sector 45", start: "2026-01-06", who: "father", preference: "any" },
  missing: [],
  price: { hours: "night", amount: 1000, line: "Night, 12 hours: ₹1,000 a day" },
  offered: [], callback_at: "2026-01-05T12:30:00+00:00", handed_over_because: null, outcome: null,
  opened_at: "2026-01-05T09:00:00+00:00", closed_at: null,
  chat: {
    person_id: "00000000-0000-4000-8000-000000000102", name: "New family 1",
    held: false, can_take_over: true, can_write: false,
  },
  actions: ["won", "lost"],
};

async function withABookedEnquiry(page: Page) {
  await page.route("**/api/enquiries?state=open", (route) => route.fulfill({ json: [BOOKED] }));
  await page.route("**/api/enquiries?state=closed", (route) => route.fulfill({ json: [] }));
  await page.route(`**/api/enquiries/${BOOKED.id}`, (route) => route.fulfill({ json: { ...BOOKED, trail: [] } }));
  await page.goto("/enquiries");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await expect(page.getByRole("button", { name: "Close as won" })).toBeVisible({ timeout: 15_000 });
}

test("an action the API refuses is shown in the API's words, and the way out of the dialog comes first", async ({ page }) => {
  await withABookedEnquiry(page);
  await page.route(`**/api/enquiries/${BOOKED.id}/lost`, (route) =>
    route.fulfill({ status: 409, json: { detail: "This enquiry is already closed." } }));

  const lost = page.getByRole("button", { name: "Close as lost" });
  await lost.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alertdialog").getByRole("heading", { name: "Close this enquiry as lost?" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Keep it open" })).toBeFocused(); // the way out first
  await page.keyboard.press("Escape");
  await expect(page.getByRole("alertdialog")).toBeHidden();
  await expect(lost).toBeFocused();

  await lost.click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Close as lost" }).click();
  await expect(page.getByText("This enquiry is already closed. The enquiry has been reloaded.")).toBeVisible();
  // One filled button on the screen: the first action the API lists. (The
  // selected row of a list is filled too; it is a place, not an action.)
  const filled = page.locator("button.bg-accent:not([aria-current])");
  await expect(filled).toHaveCount(1);
  await expect(filled).toHaveText("Close as won");
});

test("at phone width the enquiries screen is one column and does not scroll sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await withABookedEnquiry(page);

  const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(sideways).toBe(false);
  const [open, enquiry] = await Promise.all(
    ["Open", "Enquiry"].map((title) => panel(page, title).boundingBox()));
  expect(enquiry!.y).toBeGreaterThan(open!.y + open!.height - 1); // stacked, not side by side
  expect(Math.round(enquiry!.width)).toBe(Math.round(open!.width));
});
