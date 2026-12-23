import type { Message } from "@/lib/api";
import { noteOf } from "@/lib/thread";
import { dayOf, timeOf } from "@/lib/timeline";

type Writer = "person" | "agent" | "owner";
const writerOf = (message: Message): Writer =>
  message.direction === "in" ? "person" : message.by_owner ? "owner" : "agent";

/** A chat laid out like a phone's messaging app. Every bubble is a message the
 *  system really received or sent.
 *
 *  Seen as the person (the landing page and the sandbox, where the visitor
 *  writes as a caregiver): their own messages are on the right in the accent
 *  colour and the agency's on the left in grey.
 *
 *  Seen as the owner (the console): the person is on the left and the agency
 *  on the right, Kinshift's messages in grey and the owner's own in the accent
 *  colour. Three people write here, so each run is headed by who wrote it.
 *  `held` is whether the owner holds the chat now. */
export function Thread({ messages, as = "person", name, held = false }: { messages: Message[]; as?: "person" | "owner"; name?: string; held?: boolean }) {
  const owner = as === "owner";
  const heading: Record<Writer, string> = { person: name ?? "Them", agent: "Kinshift", owner: "You" };
  const spoken: Record<Writer, string> = owner
    ? { person: `${name ?? "They"}: `, agent: "Kinshift: ", owner: "You: " }
    : { person: "You: ", agent: "Kinshift: ", owner: "The owner: " };
  return (
    <ol className="flex flex-col gap-1" aria-live="polite">
      {messages.map((message, index) => {
        const writer = writerOf(message);
        const right = owner ? writer !== "person" : writer === "person";
        const mine = owner ? writer === "owner" : writer === "person";
        const previous = messages[index - 1];
        const newRun = !previous || writerOf(previous) !== writer;
        // Said in words, because colour and side alone do not say who wrote it.
        const note = noteOf(messages, index, as, held);
        return (
          <li key={message.id} className={`flex animate-arrive flex-col ${right ? "items-end" : "items-start"} ${newRun && previous ? "mt-2" : ""}`}>
            {index === 0 ? (
              <span className="mb-2 self-center text-xs text-muted tabular-nums">
                {dayOf(message.at)} {timeOf(message.at)}
              </span>
            ) : null}
            {owner && newRun ? <span className="px-1 text-xs text-muted">{heading[writer]}</span> : null}
            <p
              className={`max-w-[80%] rounded-bubble px-3 py-2 text-base leading-snug wrap-anywhere ${
                right ? "rounded-br-control" : "rounded-bl-control"
              } ${mine ? "bg-accent text-accent-foreground" : "bg-bubble"}`}
            >
              <span className="sr-only">{spoken[writer]}</span>
              {message.body}
            </p>
            {note ? <span className="px-1 text-xs text-muted">{note}</span> : null}
          </li>
        );
      })}
    </ol>
  );
}
