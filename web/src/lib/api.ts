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
export type Message = { id: number; direction: "in" | "out"; body: string; status: string; at: string };
export type Me = { agency: string; clock_scale: number; now: string; reader: "model" | "keywords" };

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
  shifts: () => call<Shift[]>("/api/shifts"),
  people: (role: "caregiver" | "family") => call<Person[]>(`/api/people?role=${role}`),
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
};
