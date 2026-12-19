import type { Message } from "@/lib/api";
import { dayOf, timeOf } from "@/lib/timeline";

/** A chat laid out like a phone's messaging app. The visitor's own messages
 *  sit on the right in the accent colour, the other side's on the left in
 *  grey. Every bubble is a message the system really received or sent. */
export function Thread({ messages }: { messages: Message[] }) {
  return (
    <ol className="flex flex-col gap-1" aria-live="polite">
      {messages.map((message, index) => {
        const mine = message.direction === "in";
        const previous = messages[index - 1];
        const newRun = previous && previous.direction !== message.direction;
        return (
          <li key={message.id} className={`flex animate-arrive flex-col ${mine ? "items-end" : "items-start"} ${newRun ? "mt-2" : ""}`}>
            {index === 0 ? (
              <span className="mb-2 self-center text-xs text-muted tabular-nums">
                {dayOf(message.at)} {timeOf(message.at)}
              </span>
            ) : null}
            <p
              className={`max-w-[80%] rounded-bubble px-3 py-2 text-base leading-snug wrap-anywhere ${
                mine ? "rounded-br-control bg-accent text-accent-foreground" : "rounded-bl-control bg-bubble"
              }`}
            >
              <span className="sr-only">{mine ? "You: " : "Kinshift: "}</span>
              {message.body}
            </p>
          </li>
        );
      })}
    </ol>
  );
}
