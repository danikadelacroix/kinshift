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
  "message.worded": "Reply worded by a model",
  "message.draft_refused": "Model’s draft refused",
  "message.not_worded": "Reply not worded by a model",
  "model.limit_reached": "Model calls used up",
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
  "shift.unfilled": "Shift closed without a caregiver",
  "shift.reclaimed": "Original caregiver is back",
  "shift.reminder_sent": "Reminder sent",
  "shift.attendance_confirmed": "Caregiver confirmed they are coming",
  "shift.checked_in": "Caregiver arrived",
  "shift.completed": "Shift completed",
  "owner.notified": "Owner told",
  "case.opened": "Case opened for the owner",
  "case.noted": "Added to an open case",
  "case.closed": "Case settled",
  "owner.search_again": "Owner started a new search",
  "owner.assigned": "Owner assigned a caregiver",
  "owner.closed_unfilled": "Owner closed the shift without a caregiver",
  "owner.accepted_condition": "Owner accepted the condition",
  "owner.turned_down": "Owner turned the condition down",
  "owner.took_over": "Owner took over the chat",
  "owner.wrote": "Owner wrote",
  "owner.handed_back": "Owner handed the chat back",
  "owner.marked_done": "Owner marked the chat as done",
  "enquiry.opened": "Enquiry opened",
  "enquiry.updated": "Details saved",
  "enquiry.quoted": "Price told",
  "enquiry.times_offered": "Callback times offered",
  "enquiry.booked": "Callback booked",
  "enquiry.handed_over": "Enquiry passed to the owner",
  "enquiry.closed": "Enquiry closed",
  "owner.closed_enquiry": "Owner closed the enquiry",
  "application.opened": "Application opened",
  "application.asked": "Question asked",
  "application.answered": "Answer saved",
  "application.gave_up": "Question left unanswered",
  "application.finished": "Interview finished",
  "application.checked": "Answers held against the checklist",
  "application.unchecked": "Answers could not be checked",
  "owner.shortlisted": "Owner shortlisted the applicant",
  "owner.closed_application": "Owner closed the application",
  "owner.asked_to_check": "Owner asked for the answers to be checked again",
  "report.opened": "Visit report opened",
  "report.asked": "Report question asked",
  "report.answered": "Report answer saved",
  "report.problem": "Report passed to the owner",
  "report.finished": "Visit report finished",
  "care.answered_family": "Family answered from the roster",
  "care.family_told": "Family told the coordinator will call",
  "care.family_not_told": "Family not told",
  "care.line_moved": "Family’s line held until morning",
  "care.note_sent": "Family sent the note about the visit",
  "care.note_held": "Note held while a care case is open",
  "care.note_moved": "Note held until morning",
  "care.note_not_sent": "Note not sent",
  "care.weekly_asked": "Family asked the weekly question",
  "care.weekly_not_asked": "Weekly question not asked",
  "care.weekly_answered": "Weekly answer saved",
  "care.weekly_closed": "Weekly question closed, not answered",
  "care.acknowledged": "Family’s thank-you kept",
  "owner.spoke_to_family": "Owner has spoken to the family",
  "owner.nothing_wrong": "Owner found nothing wrong",
  "demo.care_problem": "A visit was added for the demo",
  "demo.weekly_question": "A family was asked the weekly question for the demo",
  "demo.family_writes": "A simulated family is writing in",
  "sim.owner_refused": "A simulated owner’s action was refused",
  "job.failed": "A background step failed",
};

export type Line = {
  title: string;
  who: string | null;
  reason: string | null;
  /** What was said. */
  quote: string | null;
  /** A model's draft that the check refused. It was never said, so it is
   *  never shown as a quote. */
  unsent: string | null;
};

/** One timeline row. An event type this page has never heard of still shows
 *  its reason, so a new kind of step is never hidden. */
export function describe(event: TimelineEvent): Line {
  const { body, draft } = event.data ?? {};
  return {
    title: TITLES[event.type] ?? "Something else happened",
    who: event.who ?? null,
    reason: event.reason,
    quote: typeof body === "string" && body ? body : null,
    unsent: typeof draft === "string" && draft ? draft : null,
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

/** A time on the agency's clock, which is India's: "8:00 pm".
 *  Lowercased here because newer language data (CLDR 49) writes "PM" for en-IN. */
export const timeOf = (iso: string) => clock.format(new Date(iso)).toLowerCase();
export const dayOf = (iso: string) => day.format(new Date(iso));

const dayAndMonth = new Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", day: "numeric", month: "short" });
/** A calendar day: "Tue 6 Jan". */
export const dateOf = (iso: string) => `${dayOf(iso)} ${dayAndMonth.format(new Date(iso))}`;
