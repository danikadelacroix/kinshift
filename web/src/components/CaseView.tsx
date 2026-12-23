"use client";

import { useState } from "react";
import type { CaseInFull } from "@/lib/api";
import { actionsOf, ago, hintOf, kindOf, titleOf, whoOf, type Offered } from "@/lib/cases";
import { dayOf, statusOf, timeOf } from "@/lib/timeline";
import { Button } from "./Button";
import { ChoiceDialog, ConfirmDialog } from "./Dialog";
import { ToneLabel } from "./StatusLabel";
import { Steps } from "./Timeline";

type Props = {
  found: CaseInFull;
  /** The agency's clock, for "how long ago". */
  now: string;
  /** The action that is on its way, if any. */
  busy: string | null;
  /** Why the last action was refused, in the API's words. */
  problem: string | null;
  onAct: (action: string, body?: { caregiver_id: string }) => void;
};

/** The facts of a case, what may be done about it now, and how it got here.
 *  The buttons are the API's list and nothing else (spec 004, rule 14). */
export function CaseView({ found, now, busy, problem, onAct }: Props) {
  const [asking, setAsking] = useState<"who" | "sure" | null>(null);
  const [choice, setChoice] = useState("");
  const offered = actionsOf(found);
  const hint = hintOf(found);
  const chosen = found.caregivers.find((caregiver) => caregiver.id === choice);
  const press = (action: Offered) => (action.asks ? setAsking(action.asks) : onAct(action.action));
  const rounds = new Set(found.asked.map((offer) => offer.search)).size;
  const settled = found.status === "closed";

  return (
    <article className="flex flex-col gap-4 p-4">
      <header className="flex flex-col gap-1">
        {settled ? <ToneLabel label="Settled" tone="neutral" /> : <ToneLabel {...kindOf(found)} />}
        <h3 className="text-lg">{titleOf(found)}</h3>
      </header>

      {problem ? (
        <p role="alert" className="text-danger">
          {problem}
        </p>
      ) : null}

      <dl className="grid grid-cols-[4.5rem_1fr] gap-x-3 gap-y-1">
        {settled ? (
          <>
            <dt className="text-muted">Was</dt>
            <dd>
              {kindOf(found).label}: {whoOf(found)}
            </dd>
          </>
        ) : null}
        {found.shift ? (
          <>
            <dt className="text-muted">Shift</dt>
            <dd>
              <span className="tabular-nums">
                {dayOf(found.shift.starts_at)} {timeOf(found.shift.starts_at)} to {timeOf(found.shift.ends_at)}
              </span>
              , {found.shift.client}
              {found.shift.area ? `, ${found.shift.area}` : ""}
            </dd>
            <dt className="text-muted">Status</dt>
            <dd>
              <ToneLabel {...statusOf({ status: found.shift.status, reminded: false })} />
              {found.shift.caregiver ? `, ${found.shift.caregiver}` : ""}
            </dd>
          </>
        ) : null}
        <dt className="text-muted">Reason</dt>
        <dd>{found.reason}</dd>
        <dt className="text-muted">Opened</dt>
        <dd className="tabular-nums">{ago(found.opened_at, now)}</dd>
        {settled && found.closed_at ? (
          <>
            <dt className="text-muted">Settled</dt>
            <dd className="tabular-nums">{ago(found.closed_at, now)}</dd>
          </>
        ) : null}
      </dl>

      {found.words.length ? (
        <figure className="flex flex-col gap-1">
          <figcaption className="text-muted">{found.person?.name ?? "They"} wrote</figcaption>
          {found.words.map((words, index) => (
            <blockquote key={index} className="wrap-anywhere">
              “{words}”
            </blockquote>
          ))}
        </figure>
      ) : null}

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
                onClick={() => press(action)}
              >
                {action.label}
              </Button>
            ))}
          </div>
          {hint ? <p className="max-w-[60ch] text-muted">{hint}</p> : null}
        </div>
      ) : null}

      {found.asked.length ? (
        <section className="flex flex-col gap-1">
          <h4 className="font-medium">Who was asked</h4>
          <ul>
            {found.asked.map((offer) => (
              <li
                key={`${offer.id}:${offer.search}`}
                className="grid grid-cols-[1fr_auto] gap-x-3 border-b border-border py-2 last:border-b-0"
              >
                <span className="min-w-0 truncate">
                  {offer.name}{" "}
                  <span className="text-muted tabular-nums">
                    {rounds > 1 ? `search ${offer.search}, wave ${offer.wave}` : `wave ${offer.wave}`}
                  </span>
                </span>
                <span className="text-right">{offer.said}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      {found.trail.length ? (
        <section className="flex flex-col gap-1">
          <h4 className="font-medium">What happened, newest first</h4>
          <Steps events={found.trail} flush />
        </section>
      ) : null}

      <ChoiceDialog
        open={asking === "who"}
        onOpenChange={(open) => !open && setAsking(null)}
        title="Assign a caregiver to this shift"
        description="They are booked at once and told by message; the family is told who is coming."
      >
        {/* Not a fieldset: a fieldset will not shrink and scroll inside the dialog. */}
        <div role="radiogroup" aria-label="Caregivers, the most suitable first" className="relative min-h-0 flex-1 overflow-y-auto border-y border-border">
          {found.caregivers.map((caregiver, index) => (
            <div key={caregiver.id}>
              {/* The API sends the list grouped; a heading marks where each group starts. */}
              {caregiver.standing !== found.caregivers[index - 1]?.standing ? (
                <p className="pt-3 pb-1 font-medium">{caregiver.standing}</p>
              ) : null}
              <label className="flex min-h-11 items-start gap-3 border-b border-border py-2">
                <input
                  type="radio"
                  name="caregiver"
                  className="mt-1"
                  value={caregiver.id}
                  checked={choice === caregiver.id}
                  disabled={!caregiver.can_assign}
                  onChange={() => setChoice(caregiver.id)}
                />
                <span className="min-w-0">
                  <span className={`block ${caregiver.can_assign ? "" : "text-muted"}`}>{caregiver.name}</span>
                  <span className="block text-muted">{caregiver.line}</span>
                </span>
              </label>
            </div>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button
            kind="primary"
            disabled={!chosen}
            onClick={() => {
              setAsking(null);
              onAct("assign", { caregiver_id: choice });
            }}
          >
            {chosen ? `Assign ${chosen.name}` : "Assign"}
          </Button>
          <Button onClick={() => setAsking(null)}>Cancel</Button>
        </div>
      </ChoiceDialog>

      <ConfirmDialog
        open={asking === "sure"}
        onOpenChange={(open) => !open && setAsking(null)}
        title="Close this shift without a caregiver?"
        description="The family is told that nobody could be arranged. This cannot be taken back here."
        confirm="Close without a caregiver"
        cancel="Keep it open"
        onConfirm={() => onAct("close-unfilled")}
      />
    </article>
  );
}
