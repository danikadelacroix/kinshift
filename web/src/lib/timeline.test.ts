import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe as suite, expect, test } from "vitest";
import { describe, isDelivery, knownEventTypes, knownStatuses, statusOf, timeOf } from "./timeline";

const event = (type: string, extra: object = {}) => ({
  id: 1, type, subject_type: null, subject_id: null, reason: "Because", data: {},
  at: "2026-01-05T14:30:00+00:00", ...extra,
});

/** Every event type named in the Python source, so this test fails when the
 *  system starts recording a step the timeline has no words for. */
function recordedEventTypes(): string[] {
  const root = join(__dirname, "../../../src/kinshift");
  const files = [...readdirSync(root), ...readdirSync(join(root, "api")).map((f) => `api/${f}`)]
    .filter((f) => f.endsWith(".py"));
  const found = new Set<string>();
  for (const file of files) {
    const source = readFileSync(join(root, file), "utf8");
    const pattern = /"((?:shift|offer|message|owner|demo|sandbox|job|conversation)\.[a-z_]+)"/g;
    for (const match of source.matchAll(pattern)) found.add(match[1]);
  }
  // Written in the source as f"offer.{status}".
  for (const status of ["accepted", "declined", "conditional", "expired"]) found.add(`offer.${status}`);
  return [...found].sort();
}

suite("check 22: every recorded step has words", () => {
  test("the source really was scanned", () => {
    expect(recordedEventTypes().length).toBeGreaterThan(20);
  });

  test.each(recordedEventTypes())("%s has a title", (type) => {
    expect(knownEventTypes).toContain(type);
    expect(describe(event(type)).title).not.toBe("Something else happened");
    expect(describe(event(type)).reason).toBe("Because");
  });

  test("an unknown step still shows its reason", () => {
    const line = describe(event("shift.teleported", { reason: "Nobody knows why" }));
    expect(line.title).toBe("Something else happened");
    expect(line.reason).toBe("Nobody knows why");
  });

  test("a message shows what was said", () => {
    expect(describe(event("message.queued", { data: { body: "Haan" } })).quote).toBe("Haan");
    expect(describe(event("shift.confirmed")).quote).toBeNull();
  });
});

suite("check 23: every shift status has a label", () => {
  test("the statuses the database allows", () => {
    const migrations = join(__dirname, "../../../migrations/versions");
    const source = readdirSync(migrations)
      .filter((f) => f.endsWith(".py"))
      .map((f) => readFileSync(join(migrations, f), "utf8"))
      .join("\n");
    const allowed = /CREATE TABLE shifts[\s\S]*?status IN \(([\s\S]*?)\)\)/.exec(source);
    expect(allowed).not.toBeNull();
    const statuses = [...allowed![1].matchAll(/'([a-z_]+)'/g)].map((m) => m[1]);
    expect(statuses.length).toBeGreaterThan(5);
    for (const status of statuses) expect(knownStatuses).toContain(status);
  });

  test("a reminded caregiver who has not answered is shown as such", () => {
    expect(statusOf({ status: "scheduled", reminded: true }).label).toBe("Reminded, no answer yet");
    expect(statusOf({ status: "scheduled", reminded: false }).label).toBe("Booked");
    expect(statusOf({ status: "confirmed", reminded: true }).label).toBe("Confirmed");
  });
});

test("only delivery bookkeeping is left out of the short timeline", () => {
  expect(isDelivery(event("message.sent"))).toBe(true);
  expect(isDelivery(event("conversation.read"))).toBe(true);
  for (const type of ["message.queued", "message.received", "offer.sent", "shift.confirmed", "shift.escalated"]) {
    expect(isDelivery(event(type))).toBe(false);
  }
});

test("times are shown on the agency's clock, not the visitor's", () => {
  expect(timeOf("2026-01-05T14:30:00+00:00")).toMatch(/8:00\s?pm/i);
});
