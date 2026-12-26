"""The note a client's family gets after a visit (spec 011, section 3.2).

One note for a completed booking: who came, when she checked in and when she
left, every time from the shift's own row (rule 66). After three plain answers
to the report it adds that she told us the visit went as usual. It never says
more than that about a visit (rule 60).

    a report opens                  a timer for thirty minutes on
    a report stops being open       the same job, with no wait
    the owner closes a care case    the same job again, if the note was held
    -> decide                       under the family's lock, then the shift's
    -> note_move                    one function with no database in it

Nothing acts on a note (rule 74): it changes its own row and what a family is
sent, and nothing about a shift, a report or a case.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, gateway, jobs, reports, router, tenants
from kinshift.locks import lock_person
from kinshift.reports import NO, YES
from kinshift.templates import render

# --- the agency's facts (section 3.1) -----------------------------------------

NOTE_WAIT_SECONDS = 30 * 60
# Thirty minutes is thirty real seconds on a sandbox's clock: a visitor who is
# playing the caregiver would still be typing. Two real minutes instead
# (`sandbox.create` stretches it).
SANDBOX_WAIT_REAL_SECONDS = 2 * 60

# The four sentences a note can be, by whether a leaving time is on the row
# and whether "told us" is in it.
SENTENCES = {(True, False): "care_note", (True, True): "care_note_usual",
             (False, False): "care_note_booked", (False, True): "care_note_booked_usual"}

# What a note that has not gone yet is waiting for, as the timeline says it.
HELD = {
    "case": "The note is held: a care case about this visit is open, and the family is to "
            "hear about it from the coordinator",
    "six": "Quiet hours: the note waits until six",
}
# Why a note was not sent, as the timeline says it.
NOT_SENT = {
    "no_family": "No note: the client has no family contact on file",
    "chat_held": "No note: the owner holds their chat",
    "owner_spoke": "No note: the owner has spoken to the family about this visit",
}


@dataclass(frozen=True)
class Facts:
    on: bool
    wait_seconds: float


def facts_from(settings: Mapping[str, Any]) -> Facts:
    """Notes are on only where reports are: a note is decided for a report."""
    return Facts(
        on=bool(settings.get("care_reports")) and bool(settings.get("care_notes")),
        wait_seconds=float(settings.get("care_note_wait_seconds") or NOTE_WAIT_SECONDS),
    )


# --- what to do about one note (section 3.2) ----------------------------------


@dataclass(frozen=True)
class Seen:
    """What the job found under the locks."""

    # The report's booking is the shift's, and it completed.
    completed: bool = False
    # The client has a family contact on file.
    family: bool = False
    # A note for this booking was sent, or will not be: that is final.
    decided: bool = False
    # What an undecided note is already waiting for: "case", "six" or nothing.
    waiting_for: str | None = None
    chat_held: bool = False
    # A care case on this visit is open, and the family has been or will be
    # told about it: its line is due or has gone, or they raised it themselves.
    case_waits: bool = False
    # A care case on this visit was closed as "spoken to the family".
    owner_spoke: bool = False
    # The visit has, or has had, a care case of any kind.
    ever_case: bool = False
    quiet: bool = False
    # This is the timer that was set for six.
    at_six: bool = False
    # The report finished with yes, yes and no.
    plain: bool = False


@dataclass(frozen=True)
class NoteMove:
    """One move. `kind` is one of: nothing, not_sent, hold, wait, send."""

    kind: str
    reason: str
    why: str | None = None
    told_us: bool = False
    # A hold is put on the timeline the first time, not every time a timer
    # finds the note still held.
    say: bool = False


def note_move(seen: Seen) -> NoteMove:
    """Decide what to do about one booking's note. The first rule that applies
    wins, so the order of the rules is the design."""
    # 1. Decided already, or never a completed booking: nothing.
    if seen.decided:
        return NoteMove("nothing", "This booking's note has been decided already")
    if not seen.completed:
        return NoteMove("nothing", "Only a completed booking has a note")
    # 2 and 3. Nobody to tell, or the owner is the one talking to them.
    if not seen.family:
        return NoteMove("not_sent", NOT_SENT["no_family"], "no_family")
    if seen.chat_held:
        return NoteMove("not_sent", NOT_SENT["chat_held"], "chat_held")
    # 4. A problem the family will hear about: the note waits for the owner.
    if seen.case_waits:
        return NoteMove("hold", HELD["case"], say=seen.waiting_for != "case")
    # The owner told them about this visit in their own words.
    if seen.owner_spoke:
        return NoteMove("not_sent", NOT_SENT["owner_spoke"], "owner_spoke")
    # 5. Quiet hours: it goes at six, by one timer.
    if seen.quiet and not seen.at_six:
        if seen.waiting_for == "six":
            return NoteMove("nothing", "The note is already waiting for six")
        return NoteMove("wait", HELD["six"])
    # 6. Three plain answers and never a case: she told us it went as usual.
    if seen.plain and not seen.ever_case:
        return NoteMove("send", "Telling the family who came and when, and that the "
                                "caregiver said the visit went as usual", told_us=True)
    # 7. Otherwise who and when only.
    return NoteMove("send", "Telling the family who came and when")


# --- the timers ------------------------------------------------------------------


async def _on(conn: AsyncConnection, tenant_id: UUID) -> Facts | None:
    facts = facts_from(await tenants.settings(conn, tenant_id))
    return facts if facts.on else None


async def report_opened(conn: AsyncConnection, tenant_id: UUID, report_id: UUID) -> None:
    """A report has opened: its note is decided thirty minutes on at the
    latest. With notes off this does nothing at all."""
    facts = await _on(conn, tenant_id)
    if facts is not None:
        await jobs.enqueue(conn, tenant_id, "visit_note", {"report_id": str(report_id)},
                           delay_seconds=facts.wait_seconds)


async def report_ended(conn: AsyncConnection, tenant_id: UUID, report_id: UUID) -> None:
    """A report has stopped being open, in this transaction: its note is
    decided now."""
    if await _on(conn, tenant_id) is not None:
        await jobs.enqueue(conn, tenant_id, "visit_note", {"report_id": str(report_id)})


async def case_closed(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID) -> None:
    """The owner has closed a care case on this visit. A note it was holding
    is decided again, by a job, which takes the locks in their one order."""
    held = (
        await conn.execute(
            text("SELECT report_id FROM visit_notes WHERE shift_id = :s AND state = 'held' "
                 "AND waiting_for = 'case' AND report_id IS NOT NULL"),
            {"s": shift_id},
        )
    ).scalar_one_or_none()
    if held is not None:
        await jobs.enqueue(conn, tenant_id, "visit_note", {"report_id": str(held)})


# --- deciding, under the locks ---------------------------------------------------


async def decide(conn: AsyncConnection, tenant_id: UUID, report_id: UUID, *,
                 at_six: bool = False, wording: bool = False) -> NoteMove | None:
    """Decide the note for one report's booking. `wording` says a writer is
    set, so a note for a family somebody typed as is saved with a brief
    (section 3.7). Returns the move, or None with notes off."""
    from kinshift import care_family, drafts, shift_monitor

    if await _on(conn, tenant_id) is None:
        return None
    found = (
        await conn.execute(
            text("SELECT r.shift_id, r.booking, r.caregiver_id, c.family_id, p.name AS caregiver "
                 "FROM shift_reports r JOIN shifts s ON s.id = r.shift_id "
                 "JOIN clients c ON c.id = s.client_id "
                 "JOIN people p ON p.id = r.caregiver_id WHERE r.id = :r"),
            {"r": report_id},
        )
    ).first()
    if found is None:
        return None
    # The one lock order: the person, then the shift, then the case.
    if found.family_id is not None:
        await lock_person(conn, found.family_id)
    shift = await shift_monitor.lock_shift(conn, found.shift_id)
    if shift.family_id != found.family_id:
        raise RuntimeError("The client's family contact changed while a note was decided.")
    note = (
        await conn.execute(
            text("SELECT id, state, waiting_for FROM visit_notes "
                 "WHERE shift_id = :s AND booking = :b FOR UPDATE"),
            {"s": found.shift_id, "b": found.booking},
        )
    ).first()
    care = (
        await conn.execute(
            text("SELECT status, outcome, family_line_due_at, family_told_at FROM cases "
                 "WHERE kind = 'care' AND shift_id = :s ORDER BY seq FOR UPDATE"),
            {"s": found.shift_id},
        )
    ).all()
    report = await reports.by_id(conn, report_id)
    assert report is not None
    from kinshift.owner import CARE_OUTCOMES

    hour = shift.now.astimezone(shift.zone).hour
    seen = Seen(
        completed=shift.status == "completed" and shift.booking == found.booking,
        family=found.family_id is not None,
        decided=note is not None and note.state != "held",
        waiting_for=note.waiting_for if note is not None else None,
        chat_held=found.family_id is not None and await gateway.held(conn, found.family_id),
        case_waits=any(case.status == "open" and (case.family_line_due_at is not None
                                                  or case.family_told_at is not None)
                       for case in care),
        owner_spoke=any(case.status != "open"
                        and case.outcome == CARE_OUTCOMES["owner.spoke_to_family"]
                        for case in care),
        ever_case=bool(care),
        quiet=(hour >= shift_monitor.QUIET_FROM_HOUR or hour < shift_monitor.QUIET_UNTIL_HOUR),
        at_six=at_six,
        plain=(report.state == "finished"
               and dict(report.answers) == {"usual": YES, "tasks": YES, "more": NO}),
    )
    move = note_move(seen)
    if move.kind == "nothing":
        return move

    async def save(state: str, *, waiting_for: str | None = None, why: str | None = None,
                   told_us: bool = False, message_id: int | None = None) -> UUID:
        """The booking's one row: made the first time, changed until decided."""
        return (
            await conn.execute(
                text(
                    """
                    INSERT INTO visit_notes (tenant_id, shift_id, booking, report_id, family_id,
                                             state, waiting_for, why, told_us, message_id,
                                             first_at, decided_at)
                    VALUES (:t, :s, :b, :r, :f, :state, :waiting, :why, :told, :m,
                            tenant_now(:t),
                            CASE WHEN :state = 'held' THEN NULL ELSE tenant_now(:t) END)
                    ON CONFLICT (shift_id, booking) DO UPDATE
                    SET state = EXCLUDED.state, waiting_for = EXCLUDED.waiting_for,
                        why = EXCLUDED.why, told_us = EXCLUDED.told_us,
                        message_id = EXCLUDED.message_id, decided_at = EXCLUDED.decided_at
                    WHERE visit_notes.state = 'held'
                    RETURNING id
                    """
                ),
                {"t": tenant_id, "s": found.shift_id, "b": found.booking, "r": report_id,
                 "f": found.family_id, "state": state, "waiting": waiting_for, "why": why,
                 "told": told_us, "m": message_id},
            )
        ).scalar_one()

    async def step(type: str, note_id: UUID, **more: Any) -> None:
        await events.record(
            conn, tenant_id, type, subject_type="note", subject_id=str(note_id),
            reason=move.reason,
            data={"note_id": str(note_id), "shift_id": str(found.shift_id),
                  "booking": found.booking, "report_id": str(report_id),
                  "family_id": str(found.family_id) if found.family_id else None, **more},
        )

    if move.kind == "not_sent":
        await step("care.note_not_sent", await save("not_sent", why=move.why), why=move.why)
    elif move.kind == "hold":
        note_id = await save("held", waiting_for="case")
        if move.say:
            await step("care.note_held", note_id)
    elif move.kind == "wait":
        note_id = await save("held", waiting_for="six")
        await jobs.enqueue(conn, tenant_id, "visit_note",
                           {"report_id": str(report_id), "at_six": True},
                           delay_seconds=care_family._until_six(shift.now, shift.zone))
        await step("care.note_moved", note_id)
    else:
        assert found.family_id is not None and shift.checked_in_at is not None
        left = shift.checked_out_at if shift.left_by == "caregiver" else None
        sentence = SENTENCES[left is not None, move.told_us]
        values = {"caregiver": found.caregiver, "client": shift.client_name,
                  "when": router.when(shift.starts_at, shift.zone),
                  "arrived": care_family.clock_time(shift.checked_in_at, shift.zone)}
        if left is not None:
            values["left"] = care_family.clock_time(left, shift.zone)
        else:
            values["end"] = care_family.clock_time(shift.ends_at, shift.zone)
        language = (
            await conn.execute(text("SELECT language FROM people WHERE id = :p"),
                               {"p": found.family_id})
        ).scalar_one()
        brief = None
        if wording and await somebody_typed(conn, tenant_id, found.family_id):
            # None too if the two names could be mistaken for each other.
            brief = drafts.note_brief(sentence, language, values, told_us=move.told_us)
        sent = await gateway.notify(conn, tenant_id, found.family_id,
                                    render(sentence, language, **values),
                                    reason=move.reason, brief=brief)
        note_id = await save("sent", told_us=move.told_us, message_id=sent)
        # The message is named by its id, so rule I28 can read what it said
        # and whose chat it went to.
        await step("care.note_sent", note_id, message_id=sent, told_us=move.told_us,
                   caregiver_id=str(found.caregiver_id), sentence=sentence,
                   left_by=shift.left_by)
        from kinshift import sim_reports

        await sim_reports.on_note(conn, tenant_id, found.family_id, found.shift_id)
    return move


async def somebody_typed(conn: AsyncConnection, tenant_id: UUID, person_id: UUID) -> bool:
    """Whether this person's chat holds a message somebody typed. A note is
    worded only then (section 3.7): a simulated family, and a family nobody
    has written as, gets the fixed sentence and costs no call.

    In a scenario whose families' messages are read as typed (check 315), a
    simulated family's message counts as typed here as well."""
    as_typed = bool((await tenants.settings(conn, tenant_id)).get("sim_typed"))
    return bool((
        await conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM messages m JOIN conversations c "
                 "ON c.id = m.conversation_id WHERE c.person_id = :p "
                 "AND m.direction = 'in' AND (m.sim IS NULL OR :as_typed))"),
            {"p": person_id, "as_typed": as_typed},
        )
    ).scalar_one())
