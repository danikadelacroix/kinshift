"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Board } from "@/components/Board";
import { Button } from "@/components/Button";
import { Chat } from "@/components/Chat";
import { Wordmark } from "@/components/Logo";
import { Timeline } from "@/components/Timeline";
import { ApiError, api, type Me, type Person, type Shift } from "@/lib/api";
import { dayOf, timeOf } from "@/lib/timeline";
import { useReloadOn, useTimeline } from "@/lib/useTimeline";

type Stage = "checking" | "none" | "starting" | "live";

export default function Sandbox() {
  const [stage, setStage] = useState<Stage>("checking");
  const [startProblem, setStartProblem] = useState<string | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [people, setPeople] = useState<Person[] | null>(null);
  const [shifts, setShifts] = useState<Shift[] | null>(null);
  const [boardProblem, setBoardProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState<"cancel" | "noShow" | null>(null);
  const [demoProblem, setDemoProblem] = useState<string | null>(null);
  const live = stage === "live";
  const { events, expired } = useTimeline(live);

  const enter = (found: Me) => {
    setMe(found);
    setStage("live");
    Promise.all([api.people("caregiver"), api.people("family")])
      .then(([caregivers, families]) => setPeople([...caregivers, ...families]))
      .catch(() => {});
  };

  useEffect(() => {
    api.me().then(enter, (error: ApiError) => {
      setStage("none");
      if (error.status !== 401) setStartProblem(error.message);
    });
  }, []);

  // The sandbox clock is the API's; keep it fresh while the tab is open.
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => api.me().then(setMe).catch(() => {}), 5000);
    return () => window.clearInterval(timer);
  }, [live]);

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

  async function start() {
    setStage("starting");
    setStartProblem(null);
    try {
      await api.startSandbox();
      enter(await api.me());
    } catch (error) {
      setStartProblem((error as ApiError).message);
      setStage("none");
    }
  }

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

  if (!live || expired) {
    return (
      <div className="mx-auto max-w-[1440px] px-4 sm:px-6 lg:px-8">
        <header className="flex h-16 items-center">
          <Link href="/" className="flex h-11 items-center"><Wordmark /></Link>
        </header>
        <main className="flex max-w-[52ch] flex-col gap-4 py-12">
          {stage === "checking" ? (
            <p className="text-muted">Looking for your sandbox…</p>
          ) : (
            <>
              <h1 className="text-2xl">{expired ? "This sandbox has ended" : "You have no sandbox yet"}</h1>
              <p className="text-muted">
                A sandbox is a made-up agency of your own, with invented caregivers, families and shifts. It
                lasts two hours, and an hour passes in a minute.
              </p>
              <div>
                <Button kind="primary" size="large" onClick={expired ? () => api.startSandbox().finally(() => window.location.reload()) : start} busy={stage === "starting" && "Starting…"}>
                  Start a new sandbox
                </Button>
              </div>
              {startProblem ? (
                <p role="alert" className="text-danger">
                  {startProblem}
                </p>
              ) : null}
            </>
          )}
        </main>
      </div>
    );
  }

  return (
    <div className="mx-auto flex max-w-[1440px] flex-col gap-4 px-4 pb-8 text-sm sm:px-6 lg:h-dvh lg:px-8 lg:pb-6">
      <header className="flex flex-wrap items-center gap-x-6 gap-y-2 py-3">
        <Link href="/" className="flex h-11 items-center"><Wordmark /></Link>
        <p className="mr-auto text-muted">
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
        <Chat people={people} signal={chatSignal} />
      </main>

      <p className="text-xs text-muted">
        Everyone here is invented.
        {me?.reader === "keywords" ? " Messages are read by keyword matching for now; a language model comes later." : ""}
      </p>
    </div>
  );
}
