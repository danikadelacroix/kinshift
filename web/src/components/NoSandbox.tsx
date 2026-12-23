import Link from "next/link";
import { api } from "@/lib/api";
import type { Stage } from "@/lib/useSandbox";
import { Button } from "./Button";
import { Wordmark } from "./Logo";

/** What a sandbox screen shows when there is no sandbox to show: none yet, or
 *  one that has ended. Either way the one thing to do is start a new one. */
export function NoSandbox({ stage, expired, problem, onStart }: { stage: Stage; expired: boolean; problem: string | null; onStart: () => void }) {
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
              <Button
                kind="primary"
                size="large"
                onClick={expired ? () => api.startSandbox().finally(() => window.location.reload()) : onStart}
                busy={stage === "starting" && "Starting…"}
              >
                Start a new sandbox
              </Button>
            </div>
            {problem ? (
              <p role="alert" className="text-danger">
                {problem}
              </p>
            ) : null}
          </>
        )}
      </main>
    </div>
  );
}

export type Screen = "sandbox" | "console" | "enquiries";

/** The screens of a sandbox. A line under a name means "you are here"; the
 *  others are quiet links. (It was the other way round, a plain name for this
 *  screen and an underlined link, and it read backwards.) */
export function Screens({ on }: { on: Screen }) {
  const shape = "flex h-11 items-center border-b-2";
  const item = (to: Screen, label: string) =>
    on === to ? (
      <span aria-current="page" className={`${shape} border-accent font-medium`}>{label}</span>
    ) : (
      <Link href={`/${to}`} className={`${shape} border-transparent text-muted hover:text-foreground`}>
        {label}
      </Link>
    );
  return (
    <nav aria-label="Screens" className="flex gap-4">
      {item("sandbox", "Sandbox")}
      {item("console", "Owner’s console")}
      {item("enquiries", "Enquiries")}
    </nav>
  );
}
