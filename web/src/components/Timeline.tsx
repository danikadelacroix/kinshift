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
      <ol aria-live="polite">
        {[...shown].reverse().map((event) => {
          const line = describe(event);
          return (
            <li
              key={event.id}
              className="grid animate-arrive grid-cols-[4.5rem_1fr] gap-x-3 border-b border-border px-4 py-2 last:border-b-0"
            >
              <span className="text-muted tabular-nums">{timeOf(event.at)}</span>
              <div className="min-w-0">
                <p className="font-medium">{line.title}</p>
                {line.reason ? <p className="text-muted">{line.reason}</p> : null}
                {line.quote ? <p className="wrap-anywhere">“{line.quote}”</p> : null}
              </div>
            </li>
          );
        })}
      </ol>
    </Panel>
  );
}
