import { expect, test } from "@playwright/test";

// Spec 003, check 24.
test("one press brings an offer; saying yes confirms the visitor and the family is told", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Cancel the next shift" }).click();

  await expect(page.getByText(/^You are .+, a caregiver\. This is your phone\.$/)).toBeVisible({ timeout: 30_000 });
  const bubbles = page.locator(".device ol li");
  await expect(bubbles).toHaveCount(1, { timeout: 30_000 }); // the real offer

  await page.locator(".device form button[type=button]").first().click(); // the one-tap yes
  await expect(page.getByText("The shift is yours. The family was told:")).toBeVisible({ timeout: 60_000 });
  await expect(bubbles).toHaveCount(3); // offer, yes, confirmation
  await expect(page.getByRole("link", { name: "See every step" })).toHaveAttribute("href", "/sandbox");
});

// Spec 003, check 25, and the first of the cases in 3.2.
test("with no sandbox, the sandbox page offers to start one, and then shows the agency", async ({ page }) => {
  await page.goto("/sandbox");
  await expect(page.getByRole("heading", { name: "You have no sandbox yet" })).toBeVisible();

  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await expect(page.getByText("Sandbox started")).toBeVisible({ timeout: 30_000 });
  await expect(page.locator("section", { hasText: "Shifts" }).first().locator("li").first()).toBeVisible();
});

test("a cancelled shift is refilled on the sandbox screen, with the reason shown", async ({ page }) => {
  await page.goto("/sandbox");
  await page.getByRole("button", { name: "Start a new sandbox" }).click();
  await page.getByRole("button", { name: "A caregiver cancels" }).click();

  await expect(page.getByText("Replacement confirmed").first()).toBeVisible({ timeout: 80_000 });
  await expect(page.getByText("Confirmed", { exact: true })).toHaveCount(1);
});

test("at phone width neither page scrolls sideways", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  for (const path of ["/", "/sandbox"]) {
    await page.goto(path);
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(sideways, path).toBe(false);
  }
});

test("a long unbroken message does not stretch the page", async ({ page }) => {
  for (const width of [390, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/sandbox");
    if (width === 390) await page.getByRole("button", { name: "Start a new sandbox" }).click();
    await page.getByLabel(/^Message from/).fill("https://example.com/" + "unbrokenword".repeat(20));
    await page.getByRole("button", { name: "Send" }).click();
    await expect(page.locator("section", { hasText: "Chat" }).last().locator("ol li")).not.toHaveCount(0);
    await expect(page.getByText("Message received").first()).toBeVisible();
    const sideways = await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth);
    expect(sideways, `at ${width}px`).toBe(false);
  }
});
