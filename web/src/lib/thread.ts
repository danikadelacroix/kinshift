// Words under a chat message. Pure, so they are tested without a browser.

import type { Message } from "./api";

/** The line under one message of a thread, or nothing.
 *
 *  A message that arrived while the owner held the chat was not read by
 *  Kinshift. It says so until someone on the agency's side writes after it,
 *  and only the last of a run says it. `held` is whether the owner holds the
 *  chat now: once it is handed back the message is no longer waiting for them. */
export function noteOf(messages: Message[], index: number, as: "person" | "owner", held: boolean): string | null {
  const message = messages[index];
  if (message.status === "held") {
    const later = messages.slice(index + 1);
    if (later.some((other) => other.direction === "out" || other.status === "held")) return null;
    if (as === "person") return "Not answered by Kinshift: the owner took over this chat";
    return held ? "Waiting for you" : "Kinshift did not answer this";
  }
  if (as === "person" && message.direction === "out" && message.by_owner) return "From the owner";
  return null;
}
