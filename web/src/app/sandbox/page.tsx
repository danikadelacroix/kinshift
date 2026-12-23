"use client";

import Link from "next/link";
import { useState } from "react";
import { Board } from "@/components/Board";
import { Button } from "@/components/Button";
import { Chat } from "@/components/Chat";
import { Wordmark } from "@/components/Logo";
import { NoSandbox, Screens } from "@/components/NoSandbox";
import { HowItIsRead } from "@/components/ReadingNote";
import { Timeline } from "@/components/Timeline";
import { ApiError, api, type Shift } from "@/lib/api";
import { dayOf, timeOf } from "@/lib/timeline";
import { useSandbox } from "@/lib/useSandbox";
import { useReloadOn, useTimeline } from "@/lib/useTimeline";

export default function Sandbox() {
  const { stage, live, me, people, reloadPeople, problem: startProblem, start } = useSandbox();
  const [shifts, setShifts] = useState<Shift[] | null>(null);
  const [boardProblem, setBoardProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<"cancel" | "noShow" | null>(null);
  const [demoProblem, setDemoProblem] = useState<string | null>(null);
  const { events, expired } = useTimeline(live);

  const boardSignal = events.filter((e) => /^(shift|offer|demo)\./.test(e.type)).length;
  useReloadOn(
    boardSignal,
    () =>
      api.shifts().then(
        (found) => {
          setShifts(found);
          setBoardProblem(null);
        },
        (error: ApiError) => setBoardProblem(`${error.message} The board will try again at the next step.`),
      ),
    live,
  );
  const chatSignal = events.filter((e) => e.type.startsWith("message.")).length;
  // A simulated family, started from the enquiries screen, is new to the list.
  useReloadOn(events.filter((e) => e.type === "demo.family_writes").length, reloadPeople, live);

  async function demo(which: "cancel" | "noShow") {
    setBusy(which);
    setDemoProblem(null);
    try {
      await api[which]();
    } catch (error) {
      setDemoProblem((error as ApiError).message);
    } finally {
      setBusy(null);
    }
  }

  if (!live || expired) return <NoSandbox stage={stage} expired={expired} problem={startProblem} onStart={start} />;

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
              , time runs {me.clock_scale} times fast
            </>
          ) : null}
        </p>
        <div className="mr-auto">
          <Screens on="sandbox" />
        </div>
        <div className="flex flex-wrap gap-2">
          <Button kind="primary" onClick={() => demo("cancel")} busy={busy === "cancel" && "Cancelling…"} disabled={busy !== null}>
            A caregiver cancels
          </Button>
          <Button onClick={() => demo("noShow")} busy={busy === "noShow" && "Waiting…"} disabled={busy !== null}>
            A caregiver does not turn up
          </Button>
        </div>
        {demoProblem ? (
          <p role="alert" className="w-full text-danger">
            {demoProblem}
          </p>
        ) : null}
      </header>

      <main className="grid min-h-0 flex-1 grid-cols-1 gap-4 lg:grid-cols-[minmax(0,5fr)_minmax(0,4fr)_minmax(0,4fr)]">
        <h1 className="sr-only">Sandbox: {me?.agency}</h1>
        <Board shifts={shifts} problem={boardProblem} />
        <Timeline events={events} />
        <Chat people={people} signal={chatSignal} onAdded={reloadPeople} reader={me?.reader} />
      </main>

      <p className="text-xs text-muted">
        Everyone here is invented, and so are the prices.
        <HowItIsRead reader={me?.reader} />
      </p>
    </div>
  );
}
