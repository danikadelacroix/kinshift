"use client";

import { useState } from "react";
import type { EnquiryInFull } from "@/lib/api";
import { ago, type Offered } from "@/lib/cases";
import {
  callbackOf, closingQuestionOf, enquiryActionsOf, enquiryHintOf, enquiryTitleOf, factsOf, stageOf,
} from "@/lib/enquiries";
import { Button } from "./Button";
import { ConfirmDialog } from "./Dialog";
import { ToneLabel } from "./StatusLabel";
import { Steps } from "./Timeline";

type Props = {
  found: EnquiryInFull;
  /** The agency's clock, for "how long ago". */
  now: string;
  /** The action that is on its way, if any. */
  busy: string | null;
  /** Why the last action was refused, in the API's words. */
  problem: string | null;
  onAct: (action: string) => void;
};

/** What the front desk knows about one enquiry, what may be done about it
 *  now, and how it got here. The buttons are the API's list and nothing else
 *  (spec 005, check 96). The price is the API's own line: nothing here formats
 *  an amount. */
export function EnquiryView({ found, now, busy, problem, onAct }: Props) {
  const [asking, setAsking] = useState<Offered | null>(null);
  const offered = enquiryActionsOf(found);
  const hint = enquiryHintOf(found);
  const callback = callbackOf(found);
  const closed = found.stage === "closed";
  // "Yet" is a promise that more is coming. A closed enquiry makes none.
  const yet = closed ? "" : " yet";
  const question = closingQuestionOf(found, asking?.action ?? "won");

  return (
    <article className="flex flex-col gap-4 p-4">
      <header className="flex flex-col gap-1">
        <ToneLabel {...stageOf(found)} />
        <h3 className="text-lg">{enquiryTitleOf(found)}</h3>
      </header>

      {problem ? (
        <p role="alert" className="text-danger">
          {problem}
        </p>
      ) : null}

      <dl className="grid grid-cols-[6rem_1fr] gap-x-3 gap-y-1">
        {closed ? (
          <>
            <dt className="text-muted">Was</dt>
            <dd className="wrap-anywhere">{found.person.name}’s enquiry</dd>
          </>
        ) : null}
        {found.handed_over_because ? (
          <>
            <dt className="text-muted">Reason</dt>
            <dd>{found.handed_over_because}</dd>
          </>
        ) : null}
        {factsOf(found).map((fact) => (
          <div key={fact.label} className="contents">
            <dt className="text-muted">{fact.label}</dt>
            {fact.value ? (
              <dd className="wrap-anywhere">{fact.value}</dd>
            ) : (
              <dd className="text-muted">Not known{yet}</dd>
            )}
          </div>
        ))}
        <dt className="text-muted">Price told</dt>
        {found.price ? (
          <dd className="text-pretty tabular-nums">{found.price.line}, from the rate card</dd>
        ) : (
          <dd className="text-muted">Not told{yet}</dd>
        )}
        <dt className="text-muted">Callback</dt>
        {callback ? (
          <dd className="tabular-nums">{callback}</dd>
        ) : (
          <dd className="text-muted">Not booked{yet}</dd>
        )}
        <dt className="text-muted">Opened</dt>
        <dd className="tabular-nums">{ago(found.opened_at, now)}</dd>
        {closed && found.closed_at ? (
          <>
            <dt className="text-muted">Closed</dt>
            <dd className="tabular-nums">{ago(found.closed_at, now)}</dd>
          </>
        ) : null}
      </dl>

      {offered.length ? (
        <div className="flex flex-col gap-2">
          <div className="flex flex-wrap gap-2">
            {offered.map((action) => (
              <Button
                key={action.action}
                data-action={action.action}
                kind={action.first ? "primary" : "secondary"}
                busy={busy === action.action && action.doing}
                disabled={busy !== null}
                onClick={() => setAsking(action)}
              >
                {action.label}
              </Button>
            ))}
          </div>
          {hint ? <p className="max-w-[60ch] text-muted">{hint}</p> : null}
        </div>
      ) : null}

      {found.trail.length ? (
        <section className="flex flex-col gap-1">
          <h4 className="font-medium">What happened, newest first</h4>
          <Steps events={found.trail} flush />
        </section>
      ) : null}

      <ConfirmDialog
        open={asking !== null}
        onOpenChange={(open) => !open && setAsking(null)}
        title={question.title}
        description={question.description}
        confirm={asking?.label ?? "Close"}
        cancel="Keep it open"
        onConfirm={() => asking && onAct(asking.action)}
      />
    </article>
  );
}
