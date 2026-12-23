"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { ApiError, api, type Message, type Reading, type Shift } from "@/lib/api";
import { useTimeline } from "@/lib/useTimeline";
import { Button } from "./Button";
import { Logo } from "./Logo";
import { Caution, HowItIsRead } from "./ReadingNote";
import { Thread } from "./Thread";

type Stage =
  | { kind: "idle" }
  | { kind: "starting" }
  | { kind: "live"; shiftId: string }
  | { kind: "error"; message: string };

type Who = { person_id: string; name: string; replies: string[] };

/** The landing page's demo. The visitor cancels tonight's shift and then
 *  answers, as a caregiver, the offer the system really sends. */
export function Hero() {
  const [stage, setStage] = useState<Stage>({ kind: "idle" });
  const shiftId = stage.kind === "live" ? stage.shiftId : null;
  const { events, expired } = useTimeline(stage.kind === "live");
  const [messages, setMessages] = useState<Message[]>([]);
  const [shift, setShift] = useState<Shift | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // How a typed message is read. The server says; this page shows its sentence.
  const [reading, setReading] = useState<Reading | null>(null);
  useEffect(() => {
    api.reading().then(setReading).catch(() => {});
  }, []);

  const who = useMemo(() => {
    const event = events.find((e) => e.type === "demo.visitor_plays" && e.data.shift_id === shiftId);
    return (event?.data as Who | undefined) ?? null;
  }, [events, shiftId]);

  // Any new message event means the thread may have changed.
  const messageEvents = events.filter((e) => e.type.startsWith("message.")).length;
  useEffect(() => {
    if (who) api.messages(who.person_id).then(setMessages).catch(() => {});
  }, [who, messageEvents]);

  // The shift's fate is whatever the board says; the page does not work it out.
  const settled = events.filter(
    (e) => e.subject_id === shiftId && (e.type === "shift.confirmed" || e.type === "shift.escalated"),
  ).length;
  useEffect(() => {
    if (shiftId && settled) {
      api.shifts().then((all) => setShift(all.find((s) => s.id === shiftId) ?? null)).catch(() => {});
    }
  }, [shiftId, settled]);

  const confirmedAt = events.find((e) => e.type === "shift.confirmed" && e.subject_id === shiftId)?.id;
  const toFamily = confirmedAt
    ? events.find((e) => e.id > confirmedAt && e.type === "message.queued" && /family/i.test(e.reason ?? ""))
    : null;
  const mine = Boolean(shift && who && shift.status === "confirmed" && shift.caregiver === who.name);

  async function start() {
    setStage({ kind: "starting" });
    // On a narrow screen the phone is below the button: bring it into view.
    phone.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    try {
      await api.startSandbox();
      const played = await api.play();
      setMessages([]);
      setShift(null);
      setStage({ kind: "live", shiftId: played.shift_id });
    } catch (error) {
      setStage({ kind: "error", message: (error as ApiError).message });
    }
  }

  async function say(text: string) {
    if (!who || !text.trim()) return;
    setSending(true);
    setProblem(null);
    try {
      await api.say(who.person_id, text.trim());
      setDraft("");
      setMessages(await api.messages(who.person_id));
    } catch (error) {
      setProblem((error as ApiError).message); // what they typed stays in the field
    } finally {
      setSending(false);
    }
  }

  // Keep the newest message in view, as a phone does.
  const screen = useRef<HTMLDivElement>(null);
  const phone = useRef<HTMLDivElement>(null);
  useEffect(() => {
    screen.current?.scrollTo({ top: screen.current.scrollHeight });
  }, [messages.length, who]);

  const live = stage.kind === "live" && !expired;
  const answered = messages.some((m) => m.direction === "in");

  return (
    <section className="grid gap-12 py-12 lg:grid-cols-[6fr_5fr] lg:gap-16 lg:py-16">
      <div className="flex flex-col gap-6 lg:pt-16">
        <h1 className="max-w-[12ch] text-4xl leading-[1.1] lg:text-6xl lg:leading-[1.05]">
          Cancelled shifts, refilled over chat.
        </h1>
        <p className="max-w-[46ch] text-lg text-muted">
          Kinshift messages the caregivers who are free and suitable, a few at a time, confirms exactly one,
          and tells the family who is coming. Try it on a made-up agency.
        </p>
        <div className="flex flex-col gap-3">
          <p className="max-w-[46ch] text-base">
            {expired
              ? "This sandbox has ended. They last two hours. Start a new one to carry on."
              : "A caregiver is booked for the next shift. Cancel for them, then answer as the person Kinshift asks to step in."}
          </p>
          <div>
            <Button kind="primary" size="large" onClick={start} busy={stage.kind === "starting" && "Cancelling…"}>
              {live ? "Cancel another shift" : "Cancel the next shift"}
            </Button>
          </div>
          {stage.kind === "error" ? (
            <p role="alert" className="text-sm text-danger">
              {stage.message}
            </p>
          ) : null}
        </div>
        <div className="flex max-w-[46ch] flex-col gap-2 text-sm">
          <p className="text-muted">
            Everyone here is invented. An hour passes in a minute.
            <HowItIsRead reader={reading?.reader} />
          </p>
          <Caution reader={reading?.reader} />
        </div>
      </div>

      <div className="device-column flex flex-col items-center gap-4 justify-self-center lg:items-start lg:justify-self-end">
        <p className="min-h-6 text-sm text-muted" aria-live="polite">
          {live && who ? `You are ${who.name}, a caregiver. This is your phone.` : null}
          {live && !who ? "Asking the caregivers who are free…" : null}
          {!live ? "A caregiver’s phone" : null}
        </p>

        <div ref={phone} className="device">
          <div className="device-screen">
            <div className="flex flex-col items-center gap-1 border-b border-border px-4 pt-4 pb-2">
              <Logo size={36} />
              <span className="text-xs font-medium">Kinshift</span>
            </div>

            <div ref={screen} className="relative flex-1 overflow-y-auto px-3 py-4">
              {live && who ? <Thread messages={messages} /> : null}
              {live && !who ? <ThreadSkeleton /> : null}
              {!live ? (
                <p className="px-4 pt-24 text-center text-sm text-muted">
                  No messages yet. When a shift needs cover, Kinshift writes here.
                </p>
              ) : null}
            </div>

            <form
              className="flex flex-col gap-2 border-t border-border px-3 pt-2 pb-4"
              onSubmit={(event) => {
                event.preventDefault();
                say(draft);
              }}
            >
              {live && who && !answered && !settled ? (
                <div className="flex flex-wrap gap-2">
                  {who.replies.map((reply) => (
                    <button
                      key={reply}
                      type="button"
                      onClick={() => say(reply)}
                      disabled={sending}
                      className="h-11 rounded-pill border border-border px-4 text-sm font-medium hover:border-muted disabled:opacity-60"
                    >
                      {reply}
                    </button>
                  ))}
                </div>
              ) : null}
              <div className="flex items-center gap-2">
                <label className="sr-only" htmlFor="reply">
                  {who ? `Reply as ${who.name}` : "Reply"}
                </label>
                <input
                  id="reply"
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  maxLength={1000}
                  disabled={!live || !who}
                  placeholder="Message"
                  className="h-11 min-w-0 flex-1 rounded-pill border border-border bg-surface px-4 text-base text-foreground placeholder:text-muted disabled:opacity-60"
                />
                <button
                  type="submit"
                  aria-label="Send"
                  aria-busy={sending}
                  disabled={!draft.trim() || sending}
                  className="grid h-11 w-11 shrink-0 place-items-center rounded-pill bg-accent text-lg font-semibold text-accent-foreground disabled:bg-bubble disabled:text-muted"
                >
                  <span aria-hidden="true">↑</span>
                </button>
              </div>
              {problem ? (
                <p role="alert" className="text-sm text-danger">
                  {problem}
                </p>
              ) : null}
            </form>
          </div>
        </div>

        {live && shift && settled ? (
          <div className="flex max-w-[44ch] flex-col gap-2 text-sm">
            {mine && toFamily ? (
              <p>
                <span className="text-muted">The shift is yours. The family was told: </span>“
                {String(toFamily.data.body)}”
              </p>
            ) : null}
            {!mine && shift.status === "confirmed" ? (
              <p className="text-muted">{shift.caregiver} answered first and has the shift.</p>
            ) : null}
            {shift.status === "escalated" ? (
              <p className="text-muted">Nobody took it in time, so the owner was told: {shift.escalation_reason}.</p>
            ) : null}
            <Link href="/sandbox" className="font-medium text-accent-text underline underline-offset-4 hover:no-underline">
              See every step
            </Link>
          </div>
        ) : null}
      </div>
    </section>
  );
}

/** A grey bubble of the real size, so the thread does not jump when it arrives. */
function ThreadSkeleton() {
  return <span aria-hidden="true" className="block h-24 w-4/5 rounded-bubble rounded-bl-control bg-bubble" />;
}
