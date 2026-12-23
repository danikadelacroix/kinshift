import { expect, test } from "@playwright/test";

// Spec 004, check 62.
test("with no sandbox, the console offers to start one, and then shows an empty inbox", async ({ page }) => {
  await page.goto("/console");
  await expect(page.getByRole("heading", { name: "You have no sandbox yet" })).toBeVisible();

  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await expect(page.getByText(/^Nothing is waiting\./)).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("button", { name: "Cancel a hard-to-fill shift" })).toBeVisible();
});

// Spec 004, check 61.
test("the demo brings a case; accepting the condition confirms the shift and shows what the family was told", async ({ page }) => {
  await page.goto("/console");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await page.getByRole("button", { name: "Cancel a hard-to-fill shift" }).click();

  // The newest case is opened without a press: a caregiver said yes, with a condition.
  const inbox = page.locator("section", { hasText: "Waiting for you" }).first();
  await expect(inbox.getByText("Yes, with a condition")).toBeVisible({ timeout: 60_000 });
  const accept = page.getByRole("button", { name: "Accept the condition" });
  await expect(accept).toBeVisible({ timeout: 10_000 });
  await accept.click();

  const found = page.locator("section", { hasText: "Who was asked" }).first();
  await expect(found.getByRole("heading", { name: "The owner accepted it" })).toBeVisible({ timeout: 20_000 });
  await expect(found.getByText("Confirmed", { exact: true })).toBeVisible();
  await expect(found.getByText("Telling the family who is coming")).toBeVisible();
  await expect(page.locator("section", { hasText: "Settled" }).last().getByText("The owner accepted it")).toBeVisible();

  // On a wide screen the console is one screenful: the panels scroll, the
  // page does not. (A long chat once stretched the page by its own length.)
  const taller = await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);
  expect(taller).toBeLessThanOrEqual(0);
});

test("at phone width the console does not scroll sideways, with a case open", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/console");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await page.getByRole("button", { name: "Cancel a hard-to-fill shift" }).click();
  await expect(page.getByRole("button", { name: "Accept the condition" })).toBeVisible({ timeout: 60_000 });

  const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
  expect(sideways).toBe(false);

  // Seen at phone width: when the chat loaded, the whole page jumped down to
  // its last message. The chat keeps its newest message in view inside its own
  // panel; the page stays where the owner left it.
  await expect(page.getByText("Kinshift is answering")).toBeVisible();
  await page.waitForTimeout(500);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

// Seen in the keyboard pass: after Escape, focus was left on nothing, so the
// next Tab started again from the top of the page. The cases are made up here
// (the sandbox is real) so the test does not wait for a search to run out.
test("a dialog opened from the keyboard gives focus back to the button that opened it", async ({ page }) => {
  const found = {
    id: "00000000-0000-4000-8000-000000000001", kind: "uncovered_shift", status: "open",
    reason: "Everyone who was asked has declined", outcome: null,
    opened_at: "2026-01-05T09:00:00+00:00", closed_at: null,
    shift: {
      id: "00000000-0000-4000-8000-000000000002", client: "Mr. Rao", area: "Indiranagar",
      starts_at: "2026-01-05T14:30:00+00:00", ends_at: "2026-01-05T18:30:00+00:00",
      status: "escalated", ended: false, caregiver: null,
    },
    person: null, words: [], notes: [], chat: null, actions: ["assign", "search-again", "close-unfilled"],
  };
  await page.route("**/api/cases?state=open", (route) => route.fulfill({ json: [found] }));
  await page.route("**/api/cases?state=closed", (route) => route.fulfill({ json: [] }));
  await page.route(`**/api/cases/${found.id}`, (route) =>
    route.fulfill({ json: { ...found, trail: [], asked: [], caregivers: [] } }));

  await page.goto("/console");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();

  const close = page.getByRole("button", { name: "Close without a caregiver" });
  await close.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("alertdialog")).toBeVisible();
  await expect(page.getByRole("button", { name: "Keep it open" })).toBeFocused(); // the way out first
  await page.keyboard.press("Escape");
  await expect(page.getByRole("alertdialog")).toBeHidden();
  await expect(close).toBeFocused();

  const assign = page.getByRole("button", { name: "Assign someone" });
  await assign.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
  await expect(assign).toBeFocused();
});
