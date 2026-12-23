// Made-up cases for the unit tests. Nobody here is real.
import type { Case, Enquiry } from "./api";

export const SHIFT = {
  id: "s1", client: "Mr. Rao", area: "Indiranagar", starts_at: "2026-01-05T14:30:00+00:00",
  ends_at: "2026-01-05T18:30:00+00:00", status: "escalated", ended: false, caregiver: null,
};
export const SUNITA = { id: "p1", name: "Sunita G.", role: "caregiver" };

export function aCase(kind: string, extra: Partial<Case> = {}): Case {
  const person = kind === "uncovered_shift" ? null : SUNITA;
  return {
    id: "c1", kind, status: "open", reason: "Everyone who was asked has declined", outcome: null,
    opened_at: "2026-01-05T09:00:00+00:00", closed_at: null,
    shift: kind === "chat" ? null : SHIFT, person, words: [], notes: [],
    chat: person && { person_id: person.id, name: person.name, held: false, can_take_over: true, can_write: false },
    actions: [], ...extra,
  };
}

/** A made-up enquiry at a stage, with what the front desk would know by then. */
export function anEnquiry(stage: string, extra: Partial<Enquiry> = {}): Enquiry {
  const all = { hours: "night", area: "Sector 21", start: "2026-01-06", who: "father", preference: "any" };
  const details: Record<string, string> = stage === "collecting" ? { hours: "night" } : all;
  const closed = stage === "closed";
  return {
    id: "e1", person: { id: "p9", name: "New family 1" }, stage, details,
    missing: ["hours", "area", "start", "who"].filter((detail) => !(detail in details)),
    price: { hours: "night", amount: 1000, line: "Night, 12 hours: ₹1,000 a day" },
    offered: stage === "choosing" ? ["2026-01-05T12:30:00+00:00", "2026-01-05T13:00:00+00:00"] : [],
    callback_at: stage === "booked" ? "2026-01-05T12:30:00+00:00" : null,
    handed_over_because: stage === "handed_over" ? "Asked for a different price" : null,
    outcome: closed ? "won" : null,
    opened_at: "2026-01-05T09:00:00+00:00", closed_at: closed ? "2026-01-05T09:20:00+00:00" : null,
    chat: { person_id: "p9", name: "New family 1", held: false, can_take_over: true, can_write: false },
    actions: closed ? [] : ["won", "lost"], ...extra,
  };
}
