// Turning a case into words. Pure functions, so they are tested without a
// browser (spec 004, check 60). The page decides nothing: which actions exist
// comes from the API, and this file only gives each one its words.

import type { Case } from "./api";
import { dayOf, timeOf, type Tone } from "./timeline";

const KINDS: Record<string, { label: string; tone: Tone }> = {
  uncovered_shift: { label: "Shift not filled", tone: "danger" },
  condition: { label: "Yes, with a condition", tone: "warning" },
  chat: { label: "Chat needs you", tone: "neutral" },
  care: { label: "Said about a visit", tone: "danger" },
};

/** A kind this page has never heard of still shows, under a plain name. */
export const kindOf = (found: Pick<Case, "kind">): { label: string; tone: Tone } =>
  KINDS[found.kind] ?? { label: "Needs you", tone: "neutral" };

export function headlineOf(found: Case): string {
  if (found.kind === "uncovered_shift" && found.shift) return `Nobody has taken ${found.shift.client}’s shift`;
  if (found.kind === "condition" && found.person) return `${found.person.name} said yes, with a condition`;
  if (found.kind === "chat" && found.person) return `${found.person.name}’s chat needs you`;
  if (found.kind === "care" && found.person && found.shift) return `${found.person.name} wrote about ${found.shift.client}’s visit`;
  return "Something needs you";
}

/** The heading of a case on screen. Once settled, the problem is over, so the
 *  heading is how it ended. */
export const titleOf = (found: Case): string =>
  found.status === "closed" ? (found.outcome ?? "Settled") : headlineOf(found);

/** Who or which shift, for a row in the inbox. */
export function whoOf(found: Case): string {
  const shift = found.shift ? `${found.shift.client}, ${dayOf(found.shift.starts_at)} ${timeOf(found.shift.starts_at)}` : null;
  if (found.person && shift) return `${found.person.name} for ${shift}`;
  return found.person?.name ?? shift ?? "";
}

/** The line under a case in the inbox. A condition's reason only repeats its
 *  kind, so its row shows what the caregiver wrote. A settled case shows how
 *  it ended. */
export function whyOf(found: Case): string {
  if (found.status === "closed") return found.outcome ?? "";
  if (found.kind === "condition" && found.words.length) return `“${found.words.join(" ")}”`;
  return found.reason;
}

/** Ends a sentence. Many names here end in an initial ("Umesh Z."), and a
 *  sentence that ends in one must not get a second full stop. */
export const stop = (sentence: string) => (sentence.endsWith(".") ? sentence : `${sentence}.`);

type Words = {
  label: (found: Case) => string;
  /** What the button says while the action is on its way. */
  doing: string;
  /** "who": a caregiver must be chosen first. "sure": it cannot be taken back. */
  asks?: "who" | "sure";
};

const ACTIONS: Record<string, Words> = {
  assign: { label: () => "Assign someone", doing: "Assigning…", asks: "who" },
  "search-again": { label: () => "Search again", doing: "Starting…" },
  "close-unfilled": { label: () => "Close without a caregiver", doing: "Closing…", asks: "sure" },
  accept: { label: () => "Accept the condition", doing: "Accepting…" },
  "turn-down": { label: () => "Turn it down", doing: "Turning down…" },
  "take-over": { label: () => "Take over the chat", doing: "Taking over…" },
  write: { label: (found) => `Write to ${found.chat?.name ?? "them"}`, doing: "Opening…" },
  // One call, two meanings: the API hands a held chat back, or just closes the case.
  done: { label: (found) => (found.chat?.held ? "Hand back to Kinshift" : "Mark as done"), doing: "Finishing…" },
  // A care case (spec 010): either closes it, and the family's line then does not go.
  "spoke-to-family": { label: () => "I have spoken to the family", doing: "Closing…" },
  "nothing-wrong": { label: () => "Nothing was wrong", doing: "Closing…" },
};

export const knownActions = Object.keys(ACTIONS);

export type Offered = { action: string; label: string; doing: string; first: boolean; asks: "who" | "sure" | null };

/** The buttons for a case: the API's list, in the API's order. The first is the
 *  screen's one filled button. An action this page has no words for is left
 *  out, and a unit test fails as soon as the API can list one. */
export function actionsOf(found: Case): Offered[] {
  return found.actions
    .filter((action) => action in ACTIONS)
    .map((action, index) => ({
      action,
      label: ACTIONS[action].label(found),
      doing: ACTIONS[action].doing,
      first: index === 0,
      asks: ACTIONS[action].asks ?? null,
    }));
}

/** One sentence on what the first action does, shown under the buttons. */
export function hintOf(found: Case): string | null {
  if (found.actions.includes("assign")) return "Assigning books them at once: they are told, and so is the family.";
  if (found.actions.includes("accept")) {
    return `Accepting confirms ${found.person?.name ?? "them"} for the shift as it stands. The times do not change, so settle the condition with them in the chat.`;
  }
  if (found.kind === "uncovered_shift" && found.shift?.ended && found.actions.length) {
    return "This shift has ended, so it can only be closed.";
  }
  if (found.kind === "chat" && found.actions.length) {
    return stop(`While you hold a chat, Kinshift does not answer ${found.chat?.name ?? "them"}`);
  }
  return null;
}

/** How long ago, on the agency's clock. `now` comes from the API a few seconds
 *  late, so something that looks like the future is "just now". */
export function ago(at: string, now: string): string {
  const minutes = Math.floor((Date.parse(now) - Date.parse(at)) / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.floor(hours / 24)} days ago`;
}
