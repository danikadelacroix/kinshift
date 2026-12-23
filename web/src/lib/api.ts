// Everything the pages know about the API. The pages decide nothing (spec 003,
// rule 14): they show what these calls return and send what the visitor did.

export type TimelineEvent = {
  id: number;
  type: string;
  subject_type: string | null;
  subject_id: string | null;
  reason: string | null;
  data: Record<string, unknown>;
  at: string;
  /** In a case's trail: the person the step is about, when it is about one. */
  who?: string | null;
};

export type Shift = {
  id: string;
  client: string;
  starts_at: string;
  status: string;
  caregiver: string | null;
  open_offers: number;
  reminded: boolean;
  escalation_reason: string | null;
};

export type Person = { id: string; name: string; role: string; language: string };
export type Message = {
  id: number;
  direction: "in" | "out";
  body: string;
  /** "held" is a message that arrived while the owner holds the chat. */
  status: string;
  at: string;
  /** Written by the owner in the console, not by the agent. */
  by_owner: boolean;
};

/** Something waiting for the owner (spec 004). `actions` is what may be done to
 *  it right now, most useful first: the page offers exactly that list. */
export type Case = {
  id: string;
  kind: string; // uncovered_shift, condition or chat
  status: "open" | "closed";
  reason: string;
  outcome: string | null;
  opened_at: string;
  closed_at: string | null;
  shift: {
    id: string; client: string; area: string; starts_at: string; ends_at: string;
    status: string; ended: boolean; caregiver: string | null;
  } | null;
  person: { id: string; name: string; role: string } | null;
  /** What the person wrote that brought the case here. */
  words: string[];
  notes: { reason?: string; messages: string[] }[];
  chat: { person_id: string; name: string; held: boolean; can_take_over: boolean; can_write: boolean } | null;
  actions: string[];
};
export type Asked = { id: string; name: string; said: string; wave: number; search: number };
/** A caregiver the owner could assign: where they stand ("The agent would not
 *  ask them") and one line on why. The list comes grouped by standing. */
export type Candidate = { id: string; name: string; can_assign: boolean; standing: string; line: string };
export type CaseInFull = Case & { trail: TimelineEvent[]; asked: Asked[]; caregivers: Candidate[] };
export type ChatState = {
  person: { id: string; name: string; role: string };
  held: boolean;
  can_take_over: boolean;
  can_write: boolean;
  case_id: string | null;
};
/** Someone who is not a client yet, and what the front desk has learned from
 *  them (spec 005). `actions` is what the owner may do to it right now. */
export type Enquiry = {
  id: string;
  person: { id: string; name: string };
  stage: string; // collecting, choosing, booked, handed_over or closed
  /** hours, area, start, who and preference, each only once it is known. */
  details: Record<string, string>;
  /** The needed details not known yet, in the order they are asked for. */
  missing: string[];
  /** The price told, with the rate card's own line for it. */
  price: { hours: string; amount: number; line: string } | null;
  /** Callback times offered and not yet picked. */
  offered: string[];
  callback_at: string | null;
  handed_over_because: string | null;
  outcome: string | null; // won, lost or not_served, once closed
  opened_at: string;
  closed_at: string | null;
  chat: { person_id: string; name: string; held: boolean; can_take_over: boolean; can_write: boolean };
  actions: string[];
};
export type EnquiryInFull = Enquiry & { trail: TimelineEvent[] };
/** The agency's facts, already in words: the page formats none of them. */
export type DeskFacts = { rate_card: string[]; office_hours: string; areas: string[] };
/** Who reads a typed message and who words a reply. Two words each, and
 *  nothing about which company or which model. */
export type Reading = { reader: "model" | "keywords"; writer: "model" | "fixed" };
export type Me = { agency: string; clock_scale: number; now: string } & Reading;

/** A refusal from the API, in words meant for the visitor. */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, { credentials: "same-origin", ...init });
  } catch {
    throw new ApiError(0, "Could not reach Kinshift. Check your connection and try again.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    // The API writes its refusals (4xx) for the visitor. A failure on its own
    // side (5xx) carries nothing worth showing.
    const refusal = response.status < 500 && typeof body?.detail === "string";
    const detail = refusal ? (body.detail as string) : null;
    throw new ApiError(response.status, detail ?? "Something went wrong on our side. Try again.");
  }
  return response.json() as Promise<T>;
}

const post = <T>(path: string, body?: unknown) =>
  call<T>(path, {
    method: "POST",
    headers: body ? { "content-type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });

export const api = {
  startSandbox: () => post<{ tenant_id: string }>("/api/sandbox"),
  me: () => call<Me>("/api/me"),
  /** Open to anyone: the landing page asks before a sandbox exists. */
  reading: () => call<Reading>("/api/reading"),
  shifts: () => call<Shift[]>("/api/shifts"),
  people: (role: "caregiver" | "family" | "enquirer") => call<Person[]>(`/api/people?role=${role}`),
  messages: (personId: string) => call<Message[]>(`/api/chat/messages?person_id=${personId}`),
  say: (personId: string, text: string) =>
    post<{ message_id: number | null }>("/api/chat/messages", {
      person_id: personId,
      text,
      client_message_id: crypto.randomUUID(),
    }),
  timeline: () => call<TimelineEvent[]>("/api/timeline"),
  cancel: () => post<{ shift_id: string }>("/api/demo/cancel"),
  noShow: () => post<{ shift_id: string }>("/api/demo/no-show"),
  play: () => post<{ shift_id: string }>("/api/demo/play"),
  hardCase: () => post<{ shift_id: string }>("/api/demo/hard-case"),

  // The owner's console (spec 004). An action answers with the case as it left it.
  cases: (state: "open" | "closed") => call<Case[]>(`/api/cases?state=${state}`),
  oneCase: (caseId: string) => call<CaseInFull>(`/api/cases/${caseId}`),
  act: (caseId: string, action: string, body?: { caregiver_id: string }) =>
    post<Case>(`/api/cases/${caseId}/${action}`, body),
  chat: (personId: string) => call<ChatState>(`/api/chats/${personId}`),
  takeOver: (personId: string) => post<{ case_id: string }>(`/api/chats/${personId}/take-over`),
  // The front desk (spec 005).
  newFamily: () => post<{ id: string; name: string }>("/api/front-desk/visitors"),
  deskFacts: () => call<DeskFacts>("/api/front-desk/facts"),
  enquiries: (state: "open" | "closed") => call<Enquiry[]>(`/api/enquiries?state=${state}`),
  oneEnquiry: (enquiryId: string) => call<EnquiryInFull>(`/api/enquiries/${enquiryId}`),
  closeEnquiry: (enquiryId: string, outcome: string) => post<Enquiry>(`/api/enquiries/${enquiryId}/${outcome}`),
  demoEnquiry: () => post<{ person_id: string; name: string }>("/api/demo/enquiry"),
  /** `clientMessageId` is made up once per message, so a retry is saved once. */
  write: (personId: string, text: string, clientMessageId: string) =>
    post<{ duplicate: boolean }>(`/api/chats/${personId}/messages`, { text, client_message_id: clientMessageId }),
};
