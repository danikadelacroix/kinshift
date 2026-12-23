// Turning an enquiry into words. Pure functions, so they are tested without a
// browser (spec 005, check 96). The page decides nothing: the stage, the price
// line and which actions exist come from the API, and this file only gives
// each one its words.

import type { Enquiry } from "./api";
import type { Offered } from "./cases";
import { dateOf, dayOf, timeOf, type Tone } from "./timeline";

const STAGES: Record<string, { label: string; tone: Tone }> = {
  collecting: { label: "Asking for details", tone: "warning" },
  choosing: { label: "Offered callback times", tone: "warning" },
  booked: { label: "Callback booked", tone: "success" },
  handed_over: { label: "With you", tone: "danger" },
  closed: { label: "Closed", tone: "neutral" },
};

export const knownStages = Object.keys(STAGES);

/** A stage this page has never heard of still shows, under a plain name. */
export const stageOf = (found: Pick<Enquiry, "stage">): { label: string; tone: Tone } =>
  STAGES[found.stage] ?? { label: "Open", tone: "neutral" };

const ENDED: Record<string, string> = {
  won: "Closed as won",
  lost: "Closed as lost",
  not_served: "Area not served",
};

/** How a closed enquiry ended. */
export const endedOf = (found: Pick<Enquiry, "outcome">): string => ENDED[found.outcome ?? ""] ?? "Closed";

/** The heading of an enquiry on screen: whose it is, or once closed, how it ended. */
export const enquiryTitleOf = (found: Enquiry): string =>
  found.stage === "closed" ? endedOf(found) : `${found.person.name}’s enquiry`;

const WORDS: Record<string, Record<string, string>> = {
  // The same words as the rate card's lines (a test compares them).
  hours: { day: "Day, 12 hours", night: "Night, 12 hours", full: "24 hours" },
  who: {
    father: "Their father", mother: "Their mother", spouse: "Their husband or wife",
    self: "Themselves", child: "Their child", other: "Someone else",
  },
  preference: { any: "No preference", female: "A woman", male: "A man" },
};

/** A saved value in words. One this page has never heard of is shown as it came. */
export const wordsFor = (detail: string, value: string): string => WORDS[detail]?.[value] ?? value;

function valueOf(found: Enquiry, detail: string): string | null {
  const value = found.details[detail];
  // An area the agency does not serve is never saved, so the ending says it.
  if (!value && detail === "area" && found.outcome === "not_served") return "Outside the areas served";
  if (!value) return null;
  return detail === "start" ? dateOf(value) : wordsFor(detail, value);
}

// In the order the front desk asks for them.
const FACTS = [
  ["hours", "Care"],
  ["area", "Area"],
  ["start", "Starts"],
  ["who", "For"],
  ["preference", "Caregiver"],
] as const;

/** The details as rows. One not known yet is `null`: the list keeps its
 *  length while an enquiry fills in. */
export const factsOf = (found: Enquiry): { label: string; value: string | null }[] =>
  FACTS.map(([detail, label]) => ({ label, value: valueOf(found, detail) }));

const lower = (words: string) => words.charAt(0).toLowerCase() + words.slice(1);

/** What is known so far, in one line, for a row in a list. */
export function knownOf(found: Enquiry): string {
  const { hours, area, start, who, preference } = found.details;
  const parts = [
    hours ? wordsFor("hours", hours) : null,
    area || null,
    start ? `from ${dateOf(start)}` : null,
    who ? `for ${lower(wordsFor("who", who))}` : null,
    preference && preference !== "any" ? `${lower(wordsFor("preference", preference))} as caregiver` : null,
  ].filter((part): part is string => part !== null);
  return parts.length ? parts.join(", ") : "Nothing known yet";
}

/** A moment on the agency's clock: "Mon 6:00 pm". */
export const whenOf = (iso: string) => `${dayOf(iso)} ${timeOf(iso)}`;

/** The callback: when it is, which times are on offer, or neither yet. */
export function callbackOf(found: Enquiry): string | null {
  if (found.callback_at) return whenOf(found.callback_at);
  if (found.offered.length) return `Offered ${found.offered.map(whenOf).join(" or ")}`;
  return null;
}

// Closing cannot be taken back, so both ask first.
const ACTIONS: Record<string, { label: string; doing: string }> = {
  won: { label: "Close as won", doing: "Closing…" },
  lost: { label: "Close as lost", doing: "Closing…" },
};

export const knownEnquiryActions = Object.keys(ACTIONS);

/** The buttons for an enquiry: the API's list, in the API's order. The first
 *  is the screen's one filled button. An action this page has no words for is
 *  left out, and a unit test fails as soon as the API can list one. */
export function enquiryActionsOf(found: Enquiry): Offered[] {
  return found.actions
    .filter((action) => action in ACTIONS)
    .map((action, index) => ({ action, ...ACTIONS[action], first: index === 0, asks: "sure" as const }));
}

/** What the owner is asked before an enquiry is closed. A callback time is
 *  mentioned only when one is held or on offer. */
export function closingQuestionOf(found: Enquiry, action: string): { title: string; description: string } {
  const held = found.callback_at || found.offered.length;
  return {
    title: action === "lost" ? "Close this enquiry as lost?" : "Close this enquiry as won?",
    description: `It moves to Closed${held ? " and its callback time is freed" : ""}. ${found.person.name} is not told. This cannot be taken back here.`,
  };
}

/** One sentence under the actions: what Kinshift is doing, or what is the owner's to do. */
export function enquiryHintOf(found: Enquiry): string | null {
  const name = found.person.name;
  if (found.stage === "collecting") return `Kinshift is still asking ${name} for details.`;
  if (found.stage === "choosing") {
    return `Kinshift has offered ${name} two callback times and is waiting for one to be picked.`;
  }
  if (found.stage === "booked") {
    const at = found.callback_at ? ` at ${whenOf(found.callback_at)}` : "";
    return `Call ${name}${at}, then close the enquiry with how it went.`;
  }
  if (found.stage === "handed_over") {
    return `Kinshift has stopped asking ${name} questions. Read the chat and take it over to reply.`;
  }
  return null;
}
