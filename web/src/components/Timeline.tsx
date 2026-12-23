"use client";

import { useState } from "react";
import type { TimelineEvent } from "@/lib/api";
import { describe, isDelivery, timeOf } from "@/lib/timeline";
import { Panel } from "./Panel";

/** Every step the system took, newest first, each with its reason. */
export function Timeline({ events }: { events: TimelineEvent[] }) {
  const [all, setAll] = useState(false);
  const delivery = events.filter(isDelivery).length;
  const shown = all ? events : events.filter((event) => !isDelivery(event));
  return (
    <Panel
      className="max-h-[32rem] lg:max-h-none"
      title="Every step"
      aside={
        delivery ? (
          <label className="flex h-10 items-center gap-2">
            <input type="checkbox" checked={all} onChange={(event) => setAll(event.target.checked)} />
            Show {delivery} delivery steps
          </label>
        ) : (
          "Newest first"
        )
      }
    >
      {events.length === 0 ? (
        <p className="p-4 text-muted">
          Nothing has happened yet. Press “A caregiver cancels” and each step appears here with its reason.
        </p>
      ) : null}
      <Steps events={shown} live />
    </Panel>
  );
}

/** Steps, newest first: when, what, who it is about, why, and what was said. `live` announces
 *  new ones to a screen reader. `flush` is for a list that sits inside padding
 *  already. */
export function Steps({ events, live = false, flush = false }: { events: TimelineEvent[]; live?: boolean; flush?: boolean }) {
  return (
    <ol aria-live={live ? "polite" : undefined}>
      {[...events].reverse().map((event) => {
        const line = describe(event);
        return (
          <li
            key={event.id}
            className={`grid animate-arrive grid-cols-[4.5rem_1fr] gap-x-3 border-b border-border py-2 last:border-b-0 ${flush ? "" : "px-4"}`}
          >
            <span className="text-muted tabular-nums">{timeOf(event.at)}</span>
            <div className="min-w-0">
              <p>
                <span className="font-medium">{line.title}</span>
                {line.who ? <span className="text-muted"> {line.who}</span> : null}
              </p>
              {line.reason ? <p className="text-muted">{line.reason}</p> : null}
              {line.quote ? <p className="wrap-anywhere">“{line.quote}”</p> : null}
              {line.unsent ? (
                <p className="mt-1 wrap-anywhere text-muted">
                  <span className="font-medium">Not sent:</span> “{line.unsent}”
                </p>
              ) : null}
            </div>
          </li>
        );
      })}
    </ol>
  );
}
