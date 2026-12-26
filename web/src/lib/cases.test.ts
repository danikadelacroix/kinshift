// Spec 004, check 60: the words for a case, and the rule that the page offers
// exactly the actions the API lists for it.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import { actionsOf, ago, headlineOf, hintOf, kindOf, knownActions, stop, titleOf, whoOf, whyOf } from "./cases";
import { aCase, SHIFT } from "./fixtures";

/** Every action `owner.allowed` can list, read from the Python source, so this
 *  test fails when the API starts offering something the page has no words for. */
function actionsTheApiCanList(): string[] {
  const source = readFileSync(join(__dirname, "../../../src/kinshift/owner.py"), "utf8");
  const rule = source.slice(source.indexOf("def allowed("), source.indexOf("# --- an uncovered shift"));
  const found = new Set<string>();
  for (const line of rule.split("\n").filter((l) => l.trimStart().startsWith("return"))) {
    for (const match of line.matchAll(/"([a-z]+(?:-[a-z]+)*)"/g)) found.add(match[1]);
  }
  return [...found].sort();
}

describe("check 60: the words for each kind of case", () => {
  test("an uncovered shift is named for the client", () => {
    const found = aCase("uncovered_shift");
    expect(kindOf(found).label).toBe("Shift not filled");
    expect(headlineOf(found)).toBe("Nobody has taken Mr. Rao’s shift");
    expect(whoOf(found)).toBe("Mr. Rao, Mon 8:00 pm");
  });

  test("a condition is named for the caregiver and the shift", () => {
    const found = aCase("condition");
    expect(kindOf(found).label).toBe("Yes, with a condition");
    expect(headlineOf(found)).toBe("Sunita G. said yes, with a condition");
    expect(whoOf(found)).toBe("Sunita G. for Mr. Rao, Mon 8:00 pm");
  });

  test("a chat is named for the person", () => {
    const found = aCase("chat");
    expect(kindOf(found).label).toBe("Chat needs you");
    expect(headlineOf(found)).toBe("Sunita G.’s chat needs you");
    expect(whoOf(found)).toBe("Sunita G.");
  });

  test("a care case is named for who wrote and whose visit", () => {
    const found = aCase("care");
    expect(kindOf(found).label).toBe("Said about a visit");
    expect(headlineOf(found)).toBe("Sunita G. wrote about Mr. Rao’s visit");
    const offered = actionsOf(aCase("care", { actions: ["spoke-to-family", "nothing-wrong"] }));
    expect(offered.map((a) => a.label)).toEqual(["I have spoken to the family", "Nothing was wrong"]);
  });

  test("a kind this page has never heard of still gets a plain name", () => {
    const found = aCase("invoice_dispute");
    expect(kindOf(found).label).toBe("Needs you");
    expect(headlineOf(found)).toBe("Something needs you");
  });
});

describe("the heading of a case", () => {
  test("an open case is headed by what is wrong", () => {
    expect(titleOf(aCase("uncovered_shift"))).toBe("Nobody has taken Mr. Rao’s shift");
  });

  test("a settled case is headed by how it ended, not by a problem that is over", () => {
    const settled = aCase("uncovered_shift", { status: "closed", outcome: "The owner assigned Lakshmi N." });
    expect(titleOf(settled)).toBe("The owner assigned Lakshmi N.");
    expect(titleOf(aCase("chat", { status: "closed", outcome: null }))).toBe("Settled");
  });
});

describe("the line under a case in the inbox", () => {
  test("a condition shows what they wrote, since its reason only repeats its kind", () => {
    const found = aCase("condition", { reason: "Said yes, but with a condition", words: ["Haan", "par 9 baje ke baad"] });
    expect(whyOf(found)).toBe("“Haan par 9 baje ke baad”");
  });

  test("anything else shows the reason, and a settled case shows how it ended", () => {
    expect(whyOf(aCase("uncovered_shift"))).toBe("Everyone who was asked has declined");
    expect(whyOf(aCase("condition", { reason: "Said yes, but with a condition" }))).toBe("Said yes, but with a condition");
    expect(whyOf(aCase("condition", { status: "closed", outcome: "The owner accepted", words: ["Haan"] }))).toBe("The owner accepted");
  });
});

describe("a sentence that ends in a name", () => {
  test("gets one full stop, even when the name brings its own", () => {
    expect(stop("Kinshift is answering Umesh Z.")).toBe("Kinshift is answering Umesh Z.");
    expect(stop("Kinshift is answering Mrs Gupta")).toBe("Kinshift is answering Mrs Gupta.");
    const held = aCase("chat", { actions: ["take-over", "done"] });
    expect(hintOf(held)).toBe("While you hold a chat, Kinshift does not answer Sunita G.");
  });

  test("a shift that has ended says why closing is all that is left", () => {
    const ended = aCase("uncovered_shift", { actions: ["close-unfilled"], shift: { ...SHIFT, ended: true } });
    expect(hintOf(ended)).toBe("This shift has ended, so it can only be closed.");
    expect(hintOf(aCase("uncovered_shift", { actions: [], status: "closed", shift: { ...SHIFT, ended: true } }))).toBeNull();
  });
});

describe("check 60: exactly the actions the API lists", () => {
  test("the rule in owner.py really was read", () => {
    expect(actionsTheApiCanList()).toHaveLength(10);
  });

  test.each(actionsTheApiCanList())("%s has words", (action) => {
    expect(knownActions).toContain(action);
  });

  test("they are offered in the API's order, and only the first is filled", () => {
    const offered = actionsOf(aCase("uncovered_shift", { actions: ["assign", "search-again", "close-unfilled"] }));
    expect(offered.map((a) => a.action)).toEqual(["assign", "search-again", "close-unfilled"]);
    expect(offered.map((a) => a.label)).toEqual(["Assign someone", "Search again", "Close without a caregiver"]);
    expect(offered.map((a) => a.first)).toEqual([true, false, false]);
  });

  test("nothing is offered that the API did not list", () => {
    expect(actionsOf(aCase("condition", { actions: ["turn-down"] })).map((a) => a.label)).toEqual(["Turn it down"]);
    expect(actionsOf(aCase("condition", { status: "closed", actions: [] }))).toEqual([]);
  });

  test("an action this page has never heard of is not turned into a button", () => {
    expect(actionsOf(aCase("chat", { actions: ["escalate-to-police", "done"] })).map((a) => a.action)).toEqual(["done"]);
  });

  test("finishing a chat says what it does: hand back if held, otherwise mark done", () => {
    const free = aCase("chat", { actions: ["take-over", "done"] });
    expect(actionsOf(free).map((a) => a.label)).toEqual(["Take over the chat", "Mark as done"]);
    const held = aCase("chat", {
      actions: ["write", "done"],
      chat: { person_id: "p1", name: "Sunita G.", held: true, can_take_over: false, can_write: true },
    });
    expect(actionsOf(held).map((a) => a.label)).toEqual(["Write to Sunita G.", "Hand back to Kinshift"]);
  });

  test("the two that need a dialog say so", () => {
    const offered = actionsOf(aCase("uncovered_shift", { actions: ["assign", "search-again", "close-unfilled"] }));
    expect(offered.map((a) => a.asks)).toEqual(["who", null, "sure"]);
  });
});

describe("how long ago, on the agency's clock", () => {
  const at = "2026-01-05T09:00:00+00:00";
  test.each([
    ["2026-01-05T09:00:20+00:00", "just now"],
    ["2026-01-05T09:07:00+00:00", "7 min ago"],
    ["2026-01-05T11:40:00+00:00", "2 h ago"],
    ["2026-01-07T10:00:00+00:00", "2 days ago"],
    ["2026-01-05T08:59:00+00:00", "just now"], // the page's clock is a few seconds behind
  ])("at %s it reads %s", (now, words) => {
    expect(ago(at, now)).toBe(words);
  });
});
