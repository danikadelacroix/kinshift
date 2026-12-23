"use client";

import { useEffect, useState } from "react";
import { ApiError, api, type DeskFacts, type Message, type Person, type Reading } from "@/lib/api";
import { useNewestInView } from "@/lib/useNewestInView";
import { grouped } from "@/lib/useSandbox";
import { useReloadOn } from "@/lib/useTimeline";
import { Button } from "./Button";
import { Panel } from "./Panel";
import { Caution } from "./ReadingNote";
import { Thread } from "./Thread";

type Props = {
  people: Person[] | null;
  signal: number;
  /** Loads the people again, after a new family was added. */
  onAdded: () => Promise<unknown>;
  /** Who reads what is typed here, as the server reports it. */
  reader: Reading["reader"] | undefined;
};

/** Write as anyone in the sandbox and read what Kinshift says back. A visitor
 *  can also add a new family: someone the agency has never heard from, who is
 *  answered by the front desk (spec 005). */
export function Chat({ people, signal, onAdded, reader }: Props) {
  const [personId, setPersonId] = useState("");
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [adding, setAdding] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  // Why a new family could not be added. Shown under that button, not under
  // the message field: on a phone the two are a screen apart.
  const [notAdded, setNotAdded] = useState<string | null>(null);
  const [facts, setFacts] = useState<DeskFacts | null>(null);

  const chosen = personId || people?.[0]?.id || "";
  const person = people?.find((p) => p.id === chosen);
  const stranger = person?.role === "enquirer";

  const load = () => {
    if (chosen) api.messages(chosen).then(setMessages).catch(() => {});
  };
  useReloadOn(`${chosen}:${signal}`, load, Boolean(chosen));
  const thread = useNewestInView<HTMLDivElement>(`${chosen}:${messages?.length}`);

  // What the front desk may say comes from the agency's facts. They are shown
  // beside a new family's chat, so a price it tells can be checked.
  useEffect(() => {
    if (stranger && !facts) api.deskFacts().then(setFacts).catch(() => {});
  }, [stranger, facts]);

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

  async function addFamily() {
    setAdding(true);
    setNotAdded(null);
    try {
      const family = await api.newFamily();
      await onAdded();
      setMessages(null);
      setPersonId(family.id);
    } catch (error) {
      setNotAdded((error as ApiError).message);
    } finally {
      setAdding(false);
    }
  }

  return (
    <Panel title="Chat">
      <div className="flex h-full min-h-80 flex-col">
        <div className="flex flex-col gap-2 border-b border-border p-4">
          <div className="flex items-end gap-2">
            <label className="flex min-w-0 flex-1 flex-col gap-1 text-muted">
              Write as
              <select
                value={chosen}
                onChange={(event) => {
                  setPersonId(event.target.value);
                  setMessages(null);
                  setProblem(null);
                }}
                disabled={!people}
                className="h-11 rounded-control border border-border bg-surface px-2 text-base text-foreground sm:h-9 sm:text-sm"
              >
                {grouped(people).map(([label, members]) => members.length === 0 ? null : (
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
            <Button onClick={addFamily} busy={adding && "Adding…"} disabled={!people}>
              Write as a new family
            </Button>
          </div>
          {notAdded ? (
            <p role="alert" className="text-danger">
              {notAdded}
            </p>
          ) : null}
          {stranger ? (
            <p className="text-muted">
              New families are answered by the front desk.
              {facts
                ? ` Its prices are invented: ${facts.rate_card.join("; ")}. Callbacks are booked in office hours, ${facts.office_hours}.`
                : " Its prices are invented."}
            </p>
          ) : null}
        </div>

        <div ref={thread} className="relative min-h-0 flex-1 overflow-y-auto p-4">
          {messages?.length ? <Thread messages={messages} /> : null}
          {messages?.length === 0 ? (
            <p className="text-muted">
              No messages with {person?.name} yet. Write as them below, for example{" "}
              {stranger ? "“Papa ke liye raat ki care chahiye, Sector 45 mein”" : "“Kal nahi aa paungi”"}.
            </p>
          ) : null}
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
          <Caution reader={reader} />
        </form>
      </div>
    </Panel>
  );
}
