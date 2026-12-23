// What is said under a message that arrived while the owner held the chat.
// Seen in the console: "Waiting for you" stayed after the owner had answered,
// and after the chat had been handed back.
import { describe, expect, test } from "vitest";
import type { Message } from "./api";
import { noteOf } from "./thread";

let next = 1;
const message = (direction: "in" | "out", extra: Partial<Message> = {}): Message => ({
  id: next++, direction, body: "Haan", status: direction === "in" ? "processed" : "sent",
  at: "2026-01-05T09:00:00+00:00", by_owner: false, ...extra,
});
const held = () => message("in", { status: "held" });

describe("a message that arrived while the owner held the chat", () => {
  test("waits for the owner while they hold the chat", () => {
    const thread = [message("out"), held()];
    expect(noteOf(thread, 1, "owner", true)).toBe("Waiting for you");
    expect(noteOf(thread, 1, "person", true)).toBe("Not answered by Kinshift: the owner took over this chat");
  });

  test("stops waiting once someone on the agency's side writes after it", () => {
    const thread = [held(), held(), message("out", { by_owner: true })];
    expect(noteOf(thread, 0, "owner", true)).toBeNull();
    expect(noteOf(thread, 1, "owner", true)).toBeNull();
    expect(noteOf(thread, 1, "person", true)).toBeNull();
  });

  test("is not waiting for the owner once the chat is handed back", () => {
    const thread = [message("out"), held()];
    expect(noteOf(thread, 1, "owner", false)).toBe("Kinshift did not answer this");
  });

  test("only the last of several says so", () => {
    const thread = [held(), held()];
    expect(noteOf(thread, 0, "owner", true)).toBeNull();
    expect(noteOf(thread, 1, "owner", true)).toBe("Waiting for you");
  });
});

describe("other messages", () => {
  test("the owner's own message is marked for the person reading it", () => {
    const thread = [message("out", { by_owner: true })];
    expect(noteOf(thread, 0, "person", false)).toBe("From the owner");
    expect(noteOf(thread, 0, "owner", true)).toBeNull();
  });

  test("an ordinary message has nothing under it", () => {
    const thread = [message("in"), message("out")];
    expect(noteOf(thread, 0, "owner", false)).toBeNull();
    expect(noteOf(thread, 1, "person", false)).toBeNull();
  });
});
