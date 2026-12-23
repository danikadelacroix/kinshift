"use client";

import { useRef, useState, type RefObject } from "react";
import { ApiError, api, type ChatState, type Message, type Person } from "@/lib/api";
import { stop } from "@/lib/cases";
import { useNewestInView } from "@/lib/useNewestInView";
import { grouped } from "@/lib/useSandbox";
import { useReloadOn } from "@/lib/useTimeline";
import { Button } from "./Button";
import { Panel } from "./Panel";
import { Thread } from "./Thread";

type Props = {
  people: Person[] | null;
  /** Whose chat is open; "" for nobody yet. */
  personId: string;
  onPick: (personId: string) => void;
  /** Changes whenever the chat may have: a message, or an owner action. */
  signal: unknown;
  /** Called after the owner took a chat over or handed it back. */
  onChanged: () => void;
  /** The message box, so "Write to ..." on a case can put the cursor in it. */
  composer: RefObject<HTMLInputElement | null>;
};

/** Anyone's chat, read as the owner. While Kinshift is answering, the owner
 *  can only read and take over. Once they hold it, they write and Kinshift
 *  stays out until the chat is handed back. Which of the two is possible comes
 *  from the API (`can_take_over`, `can_write`). */
export function OwnerChat({ people, personId, onPick, signal, onChanged, composer }: Props) {
  const [state, setState] = useState<ChatState | null>(null);
  const [messages, setMessages] = useState<Message[] | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState<"take" | "send" | "back" | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  // One id per message, kept across a failed try, so a retry is saved once.
  const sendingAs = useRef<string | null>(null);
  const showing = useRef(personId);

  const load = () => {
    if (!personId) return;
    showing.current = personId;
    // An answer for a chat the owner has since left is dropped.
    const current = <T,>(set: (value: T) => void) => (value: T) => {
      if (showing.current === personId) set(value);
    };
    api.chat(personId).then(current(setState), () => {});
    api.messages(personId).then(current(setMessages), () => {});
  };
  useReloadOn(`${personId}:${String(signal)}`, load, Boolean(personId));
  // The composer under the thread comes and goes with who holds the chat, and
  // each time the thread's box changes height.
  const thread = useNewestInView<HTMLDivElement>(`${personId}:${messages?.length}:${state?.person.id}:${state?.held}`);

  const here = state?.person.id === personId ? state : null;
  const name = here?.person.name ?? people?.find((person) => person.id === personId)?.name ?? "them";

  async function run(what: "take" | "send" | "back", call: () => Promise<unknown>) {
    setBusy(what);
    setProblem(null);
    try {
      await call();
      if (what === "send") {
        setDraft("");
        sendingAs.current = null;
      } else {
        onChanged();
      }
    } catch (error) {
      setProblem((error as ApiError).message); // what they typed stays in the field
    } finally {
      setBusy(null);
      load();
    }
  }

  function send(event: React.FormEvent) {
    event.preventDefault();
    const text = draft.trim();
    if (!text) return;
    sendingAs.current ??= crypto.randomUUID();
    const id = sendingAs.current;
    void run("send", () => api.write(personId, text, id));
  }

  return (
    <Panel title="Chat" className="lg:col-start-3 lg:row-span-2 lg:row-start-1">
      <div className="flex h-full min-h-80 flex-col">
        <label className="flex flex-col gap-1 border-b border-border p-4 text-muted">
          Chat with
          <select
            value={personId}
            onChange={(event) => {
              setMessages(null);
              setProblem(null);
              onPick(event.target.value);
            }}
            disabled={!people}
            className="h-11 rounded-control border border-border bg-surface px-2 text-base text-foreground sm:h-9 sm:text-sm"
          >
            <option value="" disabled>
              Choose a person
            </option>
            {grouped(people).map(([label, members]) => members.length === 0 ? null : (
              <optgroup key={label} label={label}>
                {members.map((person) => (
                  <option key={person.id} value={person.id}>
                    {person.name}
                  </option>
                ))}
              </optgroup>
            ))}
          </select>
        </label>

        <div ref={thread} className="relative min-h-0 flex-1 overflow-y-auto p-4">
          {!personId ? <p className="text-muted">Choose a person to read their chat with Kinshift.</p> : null}
          {personId && messages?.length ? <Thread messages={messages} as="owner" name={name} held={Boolean(here?.held)} /> : null}
          {personId && messages?.length === 0 ? <p className="text-muted">No messages with {name} yet.</p> : null}
        </div>

        {here ? (
          <div className="flex flex-col gap-2 border-t border-border p-4">
            <p className="text-muted">
              {stop(here.held ? `You hold this chat. Kinshift is not answering ${name}` : `Kinshift is answering ${name}`)}
            </p>
            {here.can_write ? (
              <form onSubmit={send}>
                <label className="flex flex-col gap-1 text-muted">
                  Message to {name}
                  <span className="flex gap-2">
                    <input
                      ref={composer}
                      value={draft}
                      onChange={(event) => {
                        setDraft(event.target.value);
                        sendingAs.current = null; // a changed message is a new message
                      }}
                      maxLength={1000}
                      className="h-11 min-w-0 flex-1 rounded-control border border-border bg-surface px-3 text-base text-foreground sm:h-9"
                    />
                    <Button type="submit" busy={busy === "send" && "Sending…"} disabled={!draft.trim() || busy !== null}>
                      Send
                    </Button>
                  </span>
                </label>
              </form>
            ) : null}
            <div className="flex flex-wrap gap-2">
              {here.can_take_over ? (
                <Button busy={busy === "take" && "Taking over…"} disabled={busy !== null} onClick={() => run("take", () => api.takeOver(personId))}>
                  Take over the chat
                </Button>
              ) : null}
              {here.held && here.case_id ? (
                <Button
                  busy={busy === "back" && "Handing back…"}
                  disabled={busy !== null}
                  onClick={() => run("back", () => api.act(here.case_id as string, "done"))}
                >
                  Hand back to Kinshift
                </Button>
              ) : null}
            </div>
            {problem ? (
              <p role="alert" className="text-danger">
                {problem}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </Panel>
  );
}
