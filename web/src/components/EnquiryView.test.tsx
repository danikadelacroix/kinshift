// Spec 005, check 96: each stage renders its words and exactly the actions the
// API lists; the price shows its rate-card line. Rendered to a string: no browser.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, test } from "vitest";
import type { Enquiry, EnquiryInFull } from "@/lib/api";
import { anEnquiry } from "@/lib/fixtures";
import { EnquiryList } from "./EnquiryList";
import { EnquiryView } from "./EnquiryView";

const NOW = "2026-01-05T09:30:00+00:00";
const full = (stage: string, extra: Partial<EnquiryInFull> = {}): EnquiryInFull => ({ ...anEnquiry(stage), trail: [], ...extra });
const draw = (found: EnquiryInFull, problem: string | null = null) =>
  renderToStaticMarkup(<EnquiryView found={found} now={NOW} busy={null} problem={problem} onAct={() => {}} />);
const buttons = (markup: string) => [...markup.matchAll(/data-action="([a-z-]+)"/g)].map((m) => m[1]);
const filled = (markup: string) => markup.split("bg-accent ").length - 1;
const text = (markup: string) => markup.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

describe("check 96: an enquiry on the screen", () => {
  test.each([
    ["collecting", "Asking for details"],
    ["choosing", "Offered callback times"],
    ["booked", "Callback booked"],
    ["handed_over", "With you"],
  ])("%s: its words, and exactly the actions the API lists", (stage, label) => {
    const markup = draw(full(stage));
    expect(markup).toContain(label);
    expect(markup).toContain("New family 1’s enquiry");
    expect(buttons(markup)).toEqual(["won", "lost"]);
    expect(filled(markup)).toBe(1);
  });

  test("the page adds no action of its own, and drops none", () => {
    expect(buttons(draw(full("booked", { actions: ["lost"] })))).toEqual(["lost"]);
    expect(buttons(draw(full("handed_over", { actions: [] })))).toEqual([]);
  });

  test("the price shows its rate-card line, as the API wrote it", () => {
    const markup = text(draw(full("booked")));
    expect(markup).toContain("Price told Night, 12 hours: ₹1,000 a day, from the rate card");
    expect(text(draw(full("collecting", { price: null })))).toContain("Price told Not told yet");
  });

  test("a detail not yet known says so, and the list keeps its length", () => {
    const markup = text(draw(full("collecting")));
    expect(markup).toContain("Care Night, 12 hours");
    expect(markup).toContain("Area Not known yet");
    expect(markup).toContain("Starts Not known yet");
    expect(markup).toContain("For Not known yet");
  });

  test("a booked enquiry shows when to call, and who to call about", () => {
    const markup = text(draw(full("booked")));
    expect(markup).toContain("Callback Mon 6:00 pm");
    expect(markup).toContain("Area Sector 21");
    expect(markup).toContain("Starts Tue 6 Jan");
    expect(markup).toContain("For Their father");
    expect(markup).toContain("Call New family 1 at Mon 6:00 pm, then close the enquiry with how it went.");
  });

  test("times that were offered are listed until one is picked", () => {
    expect(text(draw(full("choosing")))).toContain("Callback Offered Mon 6:00 pm or Mon 6:30 pm");
  });

  test("an enquiry with the owner says why, in the API’s words", () => {
    const markup = text(draw(full("handed_over")));
    expect(markup).toContain("With you");
    expect(markup).toContain("Reason Asked for a different price");
  });

  test("a closed enquiry is headed by how it ended and offers nothing", () => {
    const markup = draw(full("closed"));
    expect(markup).toMatch(/<h3[^>]*>Closed as won<\/h3>/);
    expect(text(markup)).toContain("Was New family 1’s enquiry");
    expect(buttons(markup)).toEqual([]);
    expect(filled(markup)).toBe(0);
  });

  test("a closed enquiry does not say “yet” about what will never be known", () => {
    const markup = text(draw(full("closed", {
      outcome: "not_served", details: { hours: "night", who: "father" }, price: null,
    })));
    expect(markup).not.toContain("yet");
    expect(markup).toContain("Area Outside the areas served");
    expect(markup).toContain("Starts Not known");
    expect(markup).toContain("Price told Not told");
    expect(markup).toContain("Callback Not booked");
    // Closed some other way, an area nobody gave is just not known.
    expect(text(draw(full("closed", { details: { hours: "night" } })))).toContain("Area Not known");
  });

  test("a refused action is shown in the API’s words", () => {
    const markup = draw(full("closed"), "This enquiry is already closed. The enquiry has been reloaded.");
    expect(markup).toContain('role="alert"');
    expect(markup).toContain("This enquiry is already closed. The enquiry has been reloaded.");
  });

  test("the trail is shown newest first, without repeating the family on every step", () => {
    const step = (id: number, type: string, reason: string) => ({
      id, type, subject_type: "enquiry", subject_id: "e1", reason, data: {}, at: NOW, who: null,
    });
    const markup = text(draw(full("booked", {
      trail: [step(1, "enquiry.opened", "Someone new wrote in"), step(2, "enquiry.booked", "They picked a time")],
    })));
    expect(markup.indexOf("Callback booked They picked a time")).toBeGreaterThan(-1);
    expect(markup.indexOf("They picked a time")).toBeLessThan(markup.indexOf("Someone new wrote in"));
  });
});

describe("check 96: enquiries in a list", () => {
  const list = (enquiries: Enquiry[] | null, selected: string | null = null, problem: string | null = null) =>
    renderToStaticMarkup(
      <EnquiryList title="Open" enquiries={enquiries} now={NOW} selected={selected} onPick={() => {}} problem={problem}
        onRetry={() => {}} empty={<p>No enquiries yet.</p>} />,
    );

  test("a row gives the stage, the family, what is known and how long ago", () => {
    const markup = text(list([anEnquiry("booked")]));
    expect(markup).toContain("Callback booked");
    expect(markup).toContain("30 min ago");
    expect(markup).toContain("New family 1");
    expect(markup).toContain("Night, 12 hours, Sector 21, from Tue 6 Jan, for their father");
  });

  test("a closed row says how it ended, and when", () => {
    const markup = text(list([anEnquiry("closed", { outcome: "not_served" })]));
    expect(markup).toContain("Area not served");
    expect(markup).toContain("10 min ago");
  });

  test("the selected row is the filled one", () => {
    const markup = list([anEnquiry("booked"), anEnquiry("collecting", { id: "e2" })], "e2");
    expect(filled(markup)).toBe(1);
    expect(markup).toContain('aria-current="true"');
  });

  test("empty, loading and failed each say so", () => {
    expect(list([])).toContain("No enquiries yet.");
    expect(list(null)).toContain('aria-hidden="true"'); // grey rows of the real height
    const failed = list(null, null, "Could not reach Kinshift. Check your connection and try again.");
    expect(failed).toContain("Could not reach Kinshift.");
    expect(failed).toContain("Try again");
  });

  test("a long name and a long area do not push the row wider", () => {
    const long = anEnquiry("booked", {
      person: { id: "p9", name: "New family with a very long name that goes on and on and on" },
      details: { hours: "full", area: "Greater Kailash Enclave Part Two Extension Block C" },
    });
    const markup = list([long]);
    expect(markup).toContain("truncate");
    expect(markup).toContain("wrap-anywhere");
  });
});
