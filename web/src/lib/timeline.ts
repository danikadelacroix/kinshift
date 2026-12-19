// Turning what the API returns into words. Pure functions, so they are tested
// without a browser (spec 003, checks 22 and 23).

import type { Shift, TimelineEvent } from "./api";

const TITLES: Record<string, string> = {
  "sandbox.created": "Sandbox started",
  "demo.shift_added": "A shift was added for the demo",
  "demo.visitor_plays": "You are answering this offer",
  "message.received": "Message received",
  "message.queued": "Reply written",
  "message.sent": "Reply sent",
  "message.cancelled": "Reply cancelled before sending",
  "message.duplicate": "Duplicate message ignored",
  "conversation.read": "Messages read",
  "shift.cancelled": "Caregiver cancelled",
  "shift.opened": "Shift opened up",
  "shift.search_started": "Search started",
  "offer.sent": "Caregiver asked",
  "offer.accepted": "Caregiver said yes",
  "offer.declined": "Caregiver said no",
  "offer.conditional": "Caregiver said yes, with a condition",
  "offer.expired": "Offer ran out of time",
  "offer.withdrawn": "Offer withdrawn",
  "shift.confirmed": "Replacement confirmed",
  "shift.escalated": "Passed to the owner",
  "shift.reclaimed": "Original caregiver is back",
  "shift.reminder_sent": "Reminder sent",
  "shift.attendance_confirmed": "Caregiver confirmed they are coming",
  "shift.checked_in": "Caregiver arrived",
  "shift.completed": "Shift completed",
  "owner.notified": "Owner told",
  "job.failed": "A background step failed",
};

export type Line = { title: string; reason: string | null; quote: string | null };

/** One timeline row. An event type this page has never heard of still shows
 *  its reason, so a new kind of step is never hidden. */
export function describe(event: TimelineEvent): Line {
  const body = event.data?.body;
  return {
    title: TITLES[event.type] ?? "Something else happened",
    reason: event.reason,
    quote: typeof body === "string" && body ? body : null,
  };
}

/** Delivery bookkeeping: true, but it buries the decisions, so the timeline
 *  leaves these out until the visitor asks for them. */
export const isDelivery = (event: TimelineEvent) =>
  event.type === "message.sent" || event.type === "conversation.read";

export const knownEventTypes = Object.keys(TITLES);

export type Tone = "neutral" | "success" | "warning" | "danger";

const STATUSES: Record<string, { label: string; tone: Tone }> = {
  scheduled: { label: "Booked", tone: "neutral" },
  open: { label: "Needs cover", tone: "warning" },
  searching: { label: "Asking caregivers", tone: "warning" },
  confirmed: { label: "Confirmed", tone: "success" },
  checked_in: { label: "Caregiver arrived", tone: "success" },
  completed: { label: "Completed", tone: "neutral" },
  escalated: { label: "With the owner", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
  unfilled: { label: "Not filled", tone: "danger" },
};

export function statusOf(shift: Pick<Shift, "status" | "reminded">): { label: string; tone: Tone } {
  if (shift.status === "scheduled" && shift.reminded) {
    return { label: "Reminded, no answer yet", tone: "warning" };
  }
  return STATUSES[shift.status] ?? { label: shift.status, tone: "neutral" };
}

export const knownStatuses = Object.keys(STATUSES);

const clock = new Intl.DateTimeFormat("en-IN", {
  timeZone: "Asia/Kolkata",
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
});
const day = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", weekday: "short" });

/** A time on the agency's clock, which is India's: "8:00 pm". */
export const timeOf = (iso: string) => clock.format(new Date(iso));
export const dayOf = (iso: string) => day.format(new Date(iso));
