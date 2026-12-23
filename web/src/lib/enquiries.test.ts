// Spec 005, check 96: the words for an enquiry, and the rule that the page
// offers exactly the actions the API lists for it.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, test } from "vitest";
import {
  closingQuestionOf, endedOf, enquiryActionsOf, enquiryHintOf, enquiryTitleOf, factsOf, knownEnquiryActions,
  knownOf, knownStages, stageOf, wordsFor,
} from "./enquiries";
import { anEnquiry } from "./fixtures";

const python = (file: string) => readFileSync(join(__dirname, "../../../src/kinshift", file), "utf8");
/** The values of a tuple constant in the Python source: `NAME = ("a", "b")`. */
function tuple(source: string, name: string): string[] {
  const found = new RegExp(`^${name} = \\(([^)]*)\\)`, "m").exec(source);
  return [...(found?.[1] ?? "").matchAll(/"([a-z_]+)"/g)].map((match) => match[1]);
}
const ENQUIRIES = python("enquiries.py");

describe("check 96: the words for each stage", () => {
  test.each([
    ["collecting", "Asking for details", "warning"],
    ["choosing", "Offered callback times", "warning"],
    ["booked", "Callback booked", "success"],
    ["handed_over", "With you", "danger"],
    ["closed", "Closed", "neutral"],
  ])("%s is shown as “%s”", (stage, label, tone) => {
    expect(stageOf(anEnquiry(stage))).toEqual({ label, tone });
  });

  test("every stage the API can send has words", () => {
    const stages = [...tuple(ENQUIRIES, "OPEN_STAGES"), "closed"];
    expect(stages).toHaveLength(5);
    expect([...knownStages].sort()).toEqual([...stages].sort());
  });

  test("a stage this page has never heard of still gets a plain name", () => {
    expect(stageOf(anEnquiry("visiting"))).toEqual({ label: "Open", tone: "neutral" });
  });
});

describe("how an enquiry ended", () => {
  test.each([
    ["won", "Closed as won"],
    ["lost", "Closed as lost"],
    ["not_served", "Area not served"],
  ])("%s is “%s”", (outcome, words) => {
    expect(endedOf(anEnquiry("closed", { outcome }))).toBe(words);
    expect(enquiryTitleOf(anEnquiry("closed", { outcome }))).toBe(words);
  });

  test("an ending this page has never heard of is still closed", () => {
    expect(endedOf(anEnquiry("closed", { outcome: "merged" }))).toBe("Closed");
    expect(endedOf(anEnquiry("closed", { outcome: null }))).toBe("Closed");
  });

  test("an open enquiry is headed by whose it is", () => {
    expect(enquiryTitleOf(anEnquiry("booked"))).toBe("New family 1’s enquiry");
  });
});

describe("the facts of an enquiry", () => {
  test("every detail the front desk asks for is listed, known or not", () => {
    expect(factsOf(anEnquiry("collecting"))).toEqual([
      { label: "Care", value: "Night, 12 hours" },
      { label: "Area", value: null },
      { label: "Starts", value: null },
      { label: "For", value: null },
      { label: "Caregiver", value: null },
    ]);
    expect(factsOf(anEnquiry("booked"))).toEqual([
      { label: "Care", value: "Night, 12 hours" },
      { label: "Area", value: "Sector 21" },
      { label: "Starts", value: "Tue 6 Jan" },
      { label: "For", value: "Their father" },
      { label: "Caregiver", value: "No preference" },
    ]);
  });

  test("a row says what is known in one line", () => {
    expect(knownOf(anEnquiry("booked"))).toBe("Night, 12 hours, Sector 21, from Tue 6 Jan, for their father");
    expect(knownOf(anEnquiry("collecting"))).toBe("Night, 12 hours");
    expect(knownOf(anEnquiry("collecting", { details: {} }))).toBe("Nothing known yet");
    expect(knownOf(anEnquiry("booked", { details: { hours: "day", who: "self", preference: "female" } })))
      .toBe("Day, 12 hours, for themselves, a woman as caregiver");
  });

  test.each([
    ["hours", "HOURS"],
    ["who", "WHO"],
    ["preference", "PREFERENCE"],
  ])("every value of %s the API can save has words", (detail, constant) => {
    const values = tuple(ENQUIRIES, constant);
    expect(values.length).toBeGreaterThan(2);
    for (const value of values) expect(wordsFor(detail, value), `${detail} ${value}`).not.toBe(value);
  });

  test("the words for hours are the rate card’s own", () => {
    const card = /HOURS_WORDS = \{([^}]*)\}/.exec(ENQUIRIES)?.[1] ?? "";
    const lines = [...card.matchAll(/"([a-z]+)": "([^"]+)"/g)];
    expect(lines).toHaveLength(3);
    for (const [, hours, words] of lines) expect(wordsFor("hours", hours)).toBe(words);
  });

  test("a value this page has never heard of is shown as it came", () => {
    expect(wordsFor("who", "neighbour")).toBe("neighbour");
    expect(wordsFor("area", "Sector 21")).toBe("Sector 21");
  });
});

describe("check 96: the page offers exactly the actions the API lists", () => {
  /** Every action `owner.allowed_for_enquiry` can list, read from the source. */
  function actionsTheApiCanList(): string[] {
    const source = python("owner.py");
    const rule = source.slice(source.indexOf("def allowed_for_enquiry("));
    const body = rule.slice(0, rule.indexOf("\n\n\n"));
    // Only what is inside a returned list: `"closed"` in the condition is a stage.
    const lists = [...body.matchAll(/\[([^\]]*)\]/g)].map((match) => match[1]).join(",");
    return [...new Set([...lists.matchAll(/"([a-z]+(?:-[a-z]+)*)"/g)].map((match) => match[1]))].sort();
  }

  test("the page has words for every action the API can list", () => {
    expect(actionsTheApiCanList()).toEqual(["lost", "won"]);
    expect([...knownEnquiryActions].sort()).toEqual(actionsTheApiCanList());
  });

  test("the buttons are the API’s list, in the API’s order, the first one filled", () => {
    expect(enquiryActionsOf(anEnquiry("booked")).map((a) => [a.action, a.label, a.first])).toEqual([
      ["won", "Close as won", true],
      ["lost", "Close as lost", false],
    ]);
    expect(enquiryActionsOf(anEnquiry("booked", { actions: ["lost"] })).map((a) => [a.action, a.first]))
      .toEqual([["lost", true]]);
  });

  test("a closed enquiry has none, whatever its stage looks like", () => {
    expect(enquiryActionsOf(anEnquiry("closed"))).toEqual([]);
    expect(enquiryActionsOf(anEnquiry("booked", { actions: [] }))).toEqual([]);
  });

  test("an action this page has no words for is left out", () => {
    expect(enquiryActionsOf(anEnquiry("booked", { actions: ["won", "reopen"] })).map((a) => a.action)).toEqual(["won"]);
  });
});

describe("one sentence under the actions", () => {
  test("each open stage says what Kinshift is doing, or what the owner should", () => {
    expect(enquiryHintOf(anEnquiry("collecting"))).toBe("Kinshift is still asking New family 1 for details.");
    expect(enquiryHintOf(anEnquiry("choosing")))
      .toBe("Kinshift has offered New family 1 two callback times and is waiting for one to be picked.");
    expect(enquiryHintOf(anEnquiry("booked")))
      .toBe("Call New family 1 at Mon 6:00 pm, then close the enquiry with how it went.");
    expect(enquiryHintOf(anEnquiry("handed_over")))
      .toBe("Kinshift has stopped asking New family 1 questions. Read the chat and take it over to reply.");
  });

  test("a closed enquiry needs no hint", () => {
    expect(enquiryHintOf(anEnquiry("closed"))).toBeNull();
  });

  test("the question before closing mentions a callback time only when one is held", () => {
    expect(closingQuestionOf(anEnquiry("booked"), "won")).toEqual({
      title: "Close this enquiry as won?",
      description: "It moves to Closed and its callback time is freed. New family 1 is not told. This cannot be taken back here.",
    });
    expect(closingQuestionOf(anEnquiry("collecting"), "lost")).toEqual({
      title: "Close this enquiry as lost?",
      description: "It moves to Closed. New family 1 is not told. This cannot be taken back here.",
    });
  });

  test("a closed enquiry does not say “yet”: not served names the area as the reason", () => {
    const elsewhere = anEnquiry("closed", { outcome: "not_served", details: { hours: "night" } });
    expect(factsOf(elsewhere).find((fact) => fact.label === "Area")?.value).toBe("Outside the areas served");
    const won = anEnquiry("closed", { details: { hours: "night" } });
    expect(factsOf(won).find((fact) => fact.label === "Area")?.value).toBeNull();
  });

  test("a name that ends in a full stop does not get a second one", () => {
    const named = anEnquiry("collecting", { person: { id: "p9", name: "Meera R." } });
    expect(enquiryHintOf(named)).toBe("Kinshift is still asking Meera R. for details.");
  });
});
