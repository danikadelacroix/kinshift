// Spec 004, check 60: each kind of case renders its sentence and its reason,
// and shows exactly the actions the API lists. Rendered to a string: no browser.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import type { CaseInFull } from "@/lib/api";
import { aCase } from "@/lib/fixtures";
import { CaseView } from "./CaseView";

const full = (kind: string, extra: Partial<CaseInFull> = {}): CaseInFull => ({
  ...aCase(kind), trail: [], asked: [], caregivers: [], ...extra,
});
const draw = (found: CaseInFull) =>
  renderToStaticMarkup(<CaseView found={found} now="2026-01-05T09:30:00+00:00" busy={null} problem={null} onAct={() => {}} />);
const buttons = (markup: string) => [...markup.matchAll(/data-action="([a-z-]+)"/g)].map((m) => m[1]);
const filled = (markup: string) => markup.split("bg-accent ").length - 1;

describe("check 60: a case on the screen", () => {
  test("an uncovered shift: its sentence, its reason and its three actions", () => {
    const markup = draw(full("uncovered_shift", {
      actions: ["assign", "search-again", "close-unfilled"],
      asked: [{ id: "p2", name: "Lakshmi N.", said: "Said no", wave: 1, search: 1 }],
    }));
    expect(markup).toContain("Nobody has taken Mr. Rao’s shift");
    expect(markup).toContain("Everyone who was asked has declined");
    expect(markup).toContain("Lakshmi N.");
    expect(markup).toContain("Said no");
    expect(buttons(markup)).toEqual(["assign", "search-again", "close-unfilled"]);
    expect(filled(markup)).toBe(1);
  });

  test("a condition: what they wrote, and accept before turn down", () => {
    const markup = draw(full("condition", {
      reason: "A caregiver said yes, with a condition",
      words: ["Haan, lekin 9 baje ke baad hi aa sakti hoon"],
      actions: ["accept", "turn-down"],
    }));
    expect(markup).toContain("Sunita G. said yes, with a condition");
    expect(markup).toContain("A caregiver said yes, with a condition");
    expect(markup).toContain("Haan, lekin 9 baje ke baad hi aa sakti hoon");
    expect(buttons(markup)).toEqual(["accept", "turn-down"]);
    expect(filled(markup)).toBe(1);
  });

  test("a condition on a shift that can no longer be filled offers only the way out", () => {
    const markup = draw(full("condition", { actions: ["turn-down"] }));
    expect(buttons(markup)).toEqual(["turn-down"]);
  });

  test("a chat: the reason and the two things that can be done", () => {
    const markup = draw(full("chat", {
      reason: "A message could not be understood", words: ["??"], actions: ["take-over", "done"],
    }));
    expect(markup).toContain("Sunita G.’s chat needs you");
    expect(markup).toContain("A message could not be understood");
    expect(buttons(markup)).toEqual(["take-over", "done"]);
  });

  test("the trail says who each step is about", () => {
    const markup = draw(full("uncovered_shift", {
      trail: [{
        id: 7, type: "offer.declined", subject_type: "offer", subject_id: "o1", reason: "The caregiver said no",
        data: {}, at: "2026-01-05T09:10:00+00:00", who: "Lakshmi N.",
      }],
    }));
    expect(markup).toContain("Caregiver said no");
    expect(markup).toContain("Lakshmi N.");
  });

  test("a settled case shows how it ended and offers nothing", () => {
    const markup = draw(full("uncovered_shift", {
      status: "closed", outcome: "The owner assigned Lakshmi N.", closed_at: "2026-01-05T09:20:00+00:00", actions: [],
    }));
    expect(markup).toContain("The owner assigned Lakshmi N.</h3>");
    expect(markup).not.toContain("Nobody has taken");
    expect(markup).toContain("Shift not filled"); // what it was, as a fact, not as an alarm
    expect(buttons(markup)).toEqual([]);
    expect(filled(markup)).toBe(0);
  });

  test("a refusal is shown in the API's own words", () => {
    const markup = renderToStaticMarkup(
      <CaseView found={full("condition", { actions: ["turn-down"] })} now="2026-01-05T09:30:00+00:00" busy={null}
        problem="This case is already closed. The case has been reloaded." onAct={() => {}} />,
    );
    expect(markup).toContain('role="alert"');
    expect(markup).toContain("This case is already closed.");
  });
});
