"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Button } from "@/components/Button";
import { EnquiryList } from "@/components/EnquiryList";
import { EnquiryView } from "@/components/EnquiryView";
import { Wordmark } from "@/components/Logo";
import { NoSandbox, Screens } from "@/components/NoSandbox";
import { OwnerChat } from "@/components/OwnerChat";
import { Panel, Rows } from "@/components/Panel";
import { ApiError, api, type Enquiry, type EnquiryInFull } from "@/lib/api";
import { enquiryActionsOf } from "@/lib/enquiries";
import { dayOf, timeOf } from "@/lib/timeline";
import { useSandbox } from "@/lib/useSandbox";
import { useReloadOn, useTimeline } from "@/lib/useTimeline";

/** The front desk's enquiries (spec 005, 3.10): who has written in, what is
 *  known about each, and the chat. In a sandbox the visitor is the owner. The
 *  page decides nothing: it shows what the API returns, offers the actions the
 *  API lists for an enquiry, and sends what the owner pressed. */
export default function Enquiries() {
  const { stage, live, me, people, reloadPeople, problem: startProblem, start } = useSandbox();
  const { events, expired } = useTimeline(live);

  const [open, setOpen] = useState<Enquiry[] | null>(null);
  const [closed, setClosed] = useState<Enquiry[] | null>(null);
  const [listProblem, setListProblem] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const [found, setFound] = useState<EnquiryInFull | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [chatWith, setChatWith] = useState("");
  const [demo, setDemo] = useState<"idle" | "busy">("idle");
  const [writing, setWriting] = useState<string | null>(null);
  const [demoProblem, setDemoProblem] = useState<string | null>(null);
  // Bumped after each thing the owner does, so the lists do not wait for the
  // timeline to say so.
  const [nudge, setNudge] = useState(0);
  const composer = useRef<HTMLInputElement>(null);
  const showing = useRef<string | null>(null);

  const enquirySignal = events.filter((event) => /^(enquiry|owner)\./.test(event.type)).length;
  const chatSignal = events.filter((event) => /^(message|owner)\./.test(event.type)).length;
  // Someone new wrote in: the chat's list must be able to name them.
  useReloadOn(events.filter((event) => event.type === "enquiry.opened").length, reloadPeople, live);

  function pick(next: Enquiry) {
    showing.current = next.id;
    setPicked(next.id);
    setFound(null);
    setProblem(null);
    setChatWith(next.person.id);
  }

  const loadLists = () =>
    Promise.all([api.enquiries("open"), api.enquiries("closed")]).then(
      ([waiting, done]) => {
        setOpen(waiting);
        setClosed(done);
        setListProblem(null);
        // Nothing chosen yet: open the newest enquiry, so there is something
        // to read as soon as one arrives.
        if (showing.current === null && waiting.length) pick(waiting[0]);
      },
      (error: ApiError) => setListProblem(error.message),
    );
  useReloadOn(`${enquirySignal}:${nudge}`, loadLists, live);

  const loadEnquiry = () => {
    const id = picked;
    if (!id) return;
    api.oneEnquiry(id).then(
      (full) => {
        if (showing.current === id) setFound(full); // an answer for an enquiry since left is dropped
      },
      (error: ApiError) => {
        if (showing.current === id) setProblem(error.message);
      },
    );
  };
  useReloadOn(`${picked}:${enquirySignal}:${nudge}`, loadEnquiry, live && picked !== null);

  async function act(outcome: string) {
    if (!found) return;
    setBusy(outcome);
    setProblem(null);
    try {
      await api.closeEnquiry(found.id, outcome);
    } catch (error) {
      const refused = error as ApiError;
      // 409: the enquiry changed since this screen was drawn. Say so in the
      // API's words, and show the enquiry as it is now.
      setProblem(refused.status === 409 ? `${refused.message} The enquiry has been reloaded.` : refused.message);
    } finally {
      setBusy(null);
      setNudge((n) => n + 1);
    }
  }

  async function newFamily() {
    setDemo("busy");
    setDemoProblem(null);
    try {
      setWriting((await api.demoEnquiry()).name);
    } catch (error) {
      setDemoProblem((error as ApiError).message);
    } finally {
      setDemo("idle");
    }
  }

  if (!live || expired) return <NoSandbox stage={stage} expired={expired} problem={startProblem} onStart={start} />;

  // One filled button per screen: the first action of the selected enquiry.
  // With none on screen, it is the demo button.
  const enquiryHasAction = found !== null && enquiryActionsOf(found).length > 0;
  const demoButton = (
    <Button kind={enquiryHasAction ? "secondary" : "primary"} onClick={newFamily} busy={demo === "busy" && "Starting…"}>
      A new family writes in
    </Button>
  );

  return (
    <div className="mx-auto flex max-w-[1440px] flex-col gap-4 px-4 pb-8 text-sm sm:px-6 lg:h-dvh lg:px-8 lg:pb-6">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 py-3">
        <Link href="/" className="flex h-11 items-center"><Wordmark /></Link>
        <p className="text-muted">
          <span className="font-medium text-foreground">{me?.agency}</span>
          {me ? (
            <>
              {" "}
              <span className="tabular-nums">
                {dayOf(me.now)} {timeOf(me.now)}
              </span>
            </>
          ) : null}
        </p>
        <div className="mr-auto">
          <Screens on="enquiries" />
        </div>
        {open?.length ? demoButton : null}
        {demoProblem && open?.length ? (
          <p role="alert" className="w-full text-danger">
            {demoProblem}
          </p>
        ) : null}
      </header>

      <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,4fr)_minmax(0,5fr)_minmax(0,4fr)] lg:grid-rows-[minmax(0,3fr)_minmax(0,2fr)]">
        <h1 className="sr-only">Enquiries: {me?.agency}</h1>

        <EnquiryList
          title="Open"
          className="lg:col-start-1 lg:row-start-1"
          enquiries={open}
          now={me?.now ?? null}
          selected={picked}
          onPick={pick}
          problem={listProblem}
          onRetry={() => setNudge((n) => n + 1)}
          empty={
            <>
              <p className="text-muted">
                {writing
                  ? `${writing} is writing in. Their enquiry appears here in a few seconds.`
                  : "No enquiries yet. One opens when someone who is not a client writes in."}
              </p>
              {writing ? null : (
                <>
                  <div>{demoButton}</div>
                  <p className="text-muted">
                    A simulated family writes in and answers each question, so you can watch an enquiry reach a booked
                    callback.
                  </p>
                </>
              )}
              {demoProblem ? (
                <p role="alert" className="text-danger">
                  {demoProblem}
                </p>
              ) : null}
            </>
          }
        />

        <Panel title="Enquiry" className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
          {picked === null ? (
            <p className="p-4 text-muted">Pick an enquiry from the list to see what is known and what was said.</p>
          ) : found ? (
            <EnquiryView key={found.id} found={found} now={me?.now ?? found.opened_at} busy={busy} problem={problem} onAct={act} />
          ) : problem ? (
            <p role="alert" className="p-4 text-danger">
              {problem}
            </p>
          ) : (
            <Rows count={6} />
          )}
        </Panel>

        <OwnerChat
          people={people}
          personId={chatWith}
          onPick={setChatWith}
          signal={`${chatSignal}:${nudge}`}
          onChanged={() => setNudge((n) => n + 1)}
          composer={composer}
        />

        <EnquiryList
          title="Closed"
          className="lg:col-start-1 lg:row-start-2"
          // Both lists load together. When that failed, the panel above says
          // so; this one must not look as if it were still loading.
          enquiries={closed ?? (listProblem ? [] : null)}
          now={me?.now ?? null}
          selected={picked}
          onPick={pick}
          empty={
            <p className="text-muted">
              {closed
                ? "Nothing closed yet. An enquiry moves here when you close it, or when the family lives where the agency does not work."
                : "This list was not loaded."}
            </p>
          }
        />
      </main>

      <p className="text-xs text-muted">
        Everyone here is invented, and so are the prices. In a sandbox you are the owner, so there is no sign-in.
      </p>
    </div>
  );
}
