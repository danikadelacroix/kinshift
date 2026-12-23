import type { ReactNode } from "react";
import type { Case } from "@/lib/api";
import { ago, kindOf, whoOf, whyOf } from "@/lib/cases";
import { Button } from "./Button";
import { Panel, Rows } from "./Panel";
import { ToneLabel } from "./StatusLabel";

type Props = {
  title: string;
  /** null while the first answer is on its way. */
  cases: Case[] | null;
  /** The agency's clock, for "how long ago". */
  now: string | null;
  selected: string | null;
  onPick: (found: Case) => void;
  /** Why the list could not be loaded, in the API's words. */
  problem?: string | null;
  /** Loads the list again. With a problem, this is the "what to do". */
  onRetry?: () => void;
  /** Shown when the list is empty: why, and what fills it. */
  empty: ReactNode;
  className?: string;
};

/** Cases, newest first. Each row is one button: what kind it is, who or which
 *  shift, the reason (or, once settled, how it ended) and how long ago. */
export function CaseList({ title, cases, now, selected, onPick, problem = null, onRetry, empty, className = "" }: Props) {
  return (
    <Panel className={`max-h-[32rem] lg:max-h-none ${className}`} title={title} aside={cases?.length ? `${cases.length}, newest first` : null}>
      {problem ? (
        <div className={`flex flex-col items-start gap-3 p-4 ${cases?.length ? "border-b border-border" : ""}`}>
          <p role="alert" className="text-danger">
            {problem}
          </p>
          {onRetry ? <Button onClick={onRetry}>Try again</Button> : null}
        </div>
      ) : null}
      {!cases && !problem ? <Rows count={3} /> : null}
      {cases?.length === 0 ? <div className="flex flex-col gap-4 p-4">{empty}</div> : null}
      <ul>
        {cases?.map((found) => {
          const on = found.id === selected;
          const soft = on ? "" : "text-muted";
          const settled = found.status === "closed";
          return (
            <li key={found.id} className="border-b border-border last:border-b-0">
              <button
                type="button"
                aria-current={on ? "true" : undefined}
                onClick={() => onPick(found)}
                className={`ring-inside grid min-h-11 w-full grid-cols-[1fr_auto] gap-x-4 gap-y-1 px-4 py-2 text-left ${
                  on ? "bg-accent text-accent-foreground" : "hover:bg-background"
                }`}
              >
                {/* Once settled, the kind is a fact about the past, not an alarm. */}
                <ToneLabel label={kindOf(found).label} tone={settled ? "neutral" : kindOf(found).tone} plain={on} />
                <span className={`text-right tabular-nums ${soft}`}>
                  {now ? ago(settled && found.closed_at ? found.closed_at : found.opened_at, now) : ""}
                </span>
                <span className="col-span-2 min-w-0 truncate">{whoOf(found)}</span>
                <span className={`col-span-2 wrap-anywhere ${soft}`}>{whyOf(found)}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
