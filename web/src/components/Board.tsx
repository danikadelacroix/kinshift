import type { Shift } from "@/lib/api";
import { dayOf, timeOf } from "@/lib/timeline";
import { Panel, Rows } from "./Panel";
import { StatusLabel } from "./StatusLabel";

export function Board({ shifts, problem }: { shifts: Shift[] | null; problem: string | null }) {
  return (
    <Panel className="max-h-[32rem] lg:max-h-none" title="Shifts" aside={shifts ? `${shifts.length} under way or coming up` : null}>
      {problem ? <p className="p-4 text-danger">{problem}</p> : null}
      {!shifts && !problem ? <Rows count={8} /> : null}
      {shifts?.length === 0 ? (
        <p className="p-4 text-muted">No shifts in the next day. A new sandbox always starts with some.</p>
      ) : null}
      {/* Rows follow the panel's own width, not the window's: on a laptop, beside two
          other panels, the board is narrower than it is alone on a tablet. */}
      <ul className="@container">
        {shifts?.map((shift) => (
          <li
            key={shift.id}
            className="grid min-h-10 grid-cols-[5.5rem_1fr_auto] items-center gap-x-4 gap-y-1 border-b border-border px-4 py-2 last:border-b-0 @lg:grid-cols-[5.5rem_1fr_1fr_9rem]"
          >
            <span className="text-muted tabular-nums">
              {dayOf(shift.starts_at)} {timeOf(shift.starts_at)}
            </span>
            <span className="min-w-0 truncate font-medium">{shift.client}</span>
            <span
              className={`${shift.open_offers > 0 ? "" : "col-span-2 "}col-start-2 row-start-2 min-w-0 truncate @lg:col-span-1 @lg:col-start-3 @lg:row-start-1`}
            >
              {shift.caregiver ?? <span className="text-muted">Nobody yet</span>}
            </span>
            <span className="col-start-3 row-start-1 text-right @lg:col-start-4">
              <StatusLabel shift={shift} />
              {shift.open_offers > 0 ? (
                <span className="hidden text-muted @lg:inline">, {shift.open_offers} asked</span>
              ) : null}
            </span>
            {/* On a narrow panel the count goes on the second line, so the status
                does not squeeze the client's name to a letter. */}
            {shift.open_offers > 0 ? (
              <span className="col-start-3 row-start-2 text-right text-muted @lg:hidden">{shift.open_offers} asked</span>
            ) : null}
            {shift.escalation_reason ? (
              <span className="col-span-2 col-start-2 text-muted @lg:col-span-3">{shift.escalation_reason}</span>
            ) : null}
          </li>
        ))}
      </ul>
    </Panel>
  );
}
