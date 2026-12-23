import type { ReactNode } from "react";
import type { Enquiry } from "@/lib/api";
import { ago } from "@/lib/cases";
import { endedOf, knownOf, stageOf } from "@/lib/enquiries";
import { Button } from "./Button";
import { Panel, Rows } from "./Panel";
import { ToneLabel } from "./StatusLabel";

type Props = {
  title: string;
  /** null while the first answer is on its way. */
  enquiries: Enquiry[] | null;
  /** The agency's clock, for "how long ago". */
  now: string | null;
  selected: string | null;
  onPick: (found: Enquiry) => void;
  /** Why the list could not be loaded, in the API's words. */
  problem?: string | null;
  /** Loads the list again. With a problem, this is the "what to do". */
  onRetry?: () => void;
  /** Shown when the list is empty: why, and what fills it. */
  empty: ReactNode;
  className?: string;
};

/** Enquiries, newest first. Each row is one button: the stage (or, once
 *  closed, how it ended), how long ago, the family, and what is known. */
export function EnquiryList({ title, enquiries, now, selected, onPick, problem = null, onRetry, empty, className = "" }: Props) {
  return (
    <Panel className={`max-h-[32rem] lg:max-h-none ${className}`} title={title} aside={enquiries?.length ? `${enquiries.length}, newest first` : null}>
      {problem ? (
        <div className={`flex flex-col items-start gap-3 p-4 ${enquiries?.length ? "border-b border-border" : ""}`}>
          <p role="alert" className="text-danger">
            {problem}
          </p>
          {onRetry ? <Button onClick={onRetry}>Try again</Button> : null}
        </div>
      ) : null}
      {!enquiries && !problem ? <Rows count={3} /> : null}
      {enquiries?.length === 0 ? <div className="flex flex-col gap-4 p-4">{empty}</div> : null}
      <ul>
        {enquiries?.map((found) => {
          const on = found.id === selected;
          const soft = on ? "" : "text-muted";
          const closed = found.stage === "closed";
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
                {/* Once closed, the ending is a fact about the past, not an alarm. */}
                {closed ? (
                  <ToneLabel label={endedOf(found)} tone="neutral" plain={on} />
                ) : (
                  <ToneLabel {...stageOf(found)} plain={on} />
                )}
                <span className={`text-right tabular-nums ${soft}`}>
                  {now ? ago(closed && found.closed_at ? found.closed_at : found.opened_at, now) : ""}
                </span>
                <span className="col-span-2 min-w-0 truncate">{found.person.name}</span>
                <span className={`col-span-2 wrap-anywhere ${soft}`}>{knownOf(found)}</span>
              </button>
            </li>
          );
        })}
      </ul>
    </Panel>
  );
}
