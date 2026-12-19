"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, api, type Message, type Person } from "@/lib/api";
import { useReloadOn } from "@/lib/useTimeline";
import { Button } from "./Button";
import { Panel } from "./Panel";
import { Thread } from "./Thread";

/** Write as anyone in the sandbox and read what Kinshift says back. */
export function Chat({ people, signal }: { people: Person[] | null; signal: number }) {
  const [personId, setPersonId] = useState("");
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  const chosen = personId || people?.[0]?.id || "";
  const person = people?.find((p) => p.id === chosen);

  const load = () => {
    if (chosen) api.messages(chosen).then(setMessages).catch(() => {});
  };
  useReloadOn(`${chosen}:${signal}`, load, Boolean(chosen));
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest" });
  }, [messages?.length]);

  async function send(event: React.FormEvent) {
    event.preventDefault();
    if (!chosen || !draft.trim()) return;
    setSending(true);
    setProblem(null);
    try {
      await api.say(chosen, draft.trim());
      setDraft("");
      load();
    } catch (error) {
      setProblem((error as ApiError).message); // what they typed stays in the field
    } finally {
      setSending(false);
    }
  }

  const groups = [
    ["Caregivers", people?.filter((p) => p.role === "caregiver") ?? []],
    ["Families", people?.filter((p) => p.role !== "caregiver") ?? []],
  ] as const;

  return (
    <Panel title="Chat">
      <div className="flex h-full min-h-80 flex-col">
        <label className="flex flex-col gap-1 border-b border-border p-4 text-muted">
          Write as
          <select
            value={chosen}
            onChange={(event) => {
              setPersonId(event.target.value);
              setMessages(null);
            }}
            disabled={!people}
            className="h-11 rounded-control border border-border bg-surface px-2 text-base text-foreground sm:h-9 sm:text-sm"
          >
            {groups.map(([label, members]) => (
              <optgroup key={label} label={label}>
                {members.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>

        <div className="min-h-0 flex-1 overflow-y-auto p-4">
          {messages?.length ? <Thread messages={messages} /> : null}
          {messages?.length === 0 ? (
            <p className="text-muted">
              No messages with {person?.name} yet. Write as them below, for example “Kal nahi aa paungi”.
            </p>
          ) : null}
          <div ref={end} />
        </div>

        <form onSubmit={send} className="flex flex-col gap-2 border-t border-border p-4">
          <label className="flex flex-col gap-1 text-muted">
            Message{person ? ` from ${person.name}` : ""}
            <span className="flex gap-2">
              <input
                value={draft}
                onChange={(event) => setDraft(event.target.value)}
                maxLength={1000}
                disabled={!chosen}
                className="h-11 min-w-0 flex-1 rounded-control border border-border bg-surface px-3 text-base text-foreground sm:h-9"
              />
              <Button type="submit" busy={sending && "Sending…"} disabled={!draft.trim()}>
                Send
              </Button>
            </span>
          </label>
          {problem ? (
            <p role="alert" className="text-danger">
              {problem}
            </p>
          ) : null}
        </form>
      </div>
    </Panel>
  );
}
