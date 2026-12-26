"""The shift monitor: refilling a cancelled shift (spec 001).

Everything here is ordinary code running inside one database transaction. No
model is called from this file. By the time these functions run, the reader's
answer has already been checked and turned into an intent; this code decides
what that intent is allowed to do.

Every function that changes a shift first locks its row, then looks at the
shift's state again before acting. That is what makes two replies arriving at
the same moment safe: the second one waits for the lock, and then sees a shift
that is already filled.

The owner's actions (spec 004) change a shift through this file too, under the
same locks, so an owner and a caregiver acting at the same moment are settled
the same way as two caregivers.
"""

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import cases, events, gateway, jobs, router
from kinshift.cases import Refused
from kinshift.db import from_json
from kinshift.interpreter import Interpretation
from kinshift.locks import lock_person
from kinshift.ranking import Candidate, Need, Ranked, excluded, rank
from kinshift.router import OpenItem
from kinshift.templates import render

WAVE_SIZES = (3, 5, 10)
WAVE_WAIT_SECONDS = 10 * 60
SEARCH_SECONDS = 45 * 60
QUIET_FROM_HOUR, QUIET_UNTIL_HOUR = 22, 6
REST_HOURS = 8  # the least time off a caregiver must have between two shifts

# The timetable for one shift (spec 002, section 3.1), in seconds.
REMIND_BEFORE = 2 * 3600
CONFIRM_BEFORE = 1 * 3600
NO_SHOW_AFTER = 15 * 60
NO_SHOW_SEARCH_SECONDS = 30 * 60
CHECK_IN_EARLY = 30 * 60
# A replacement confirmed late (even after the start) gets this long to arrive
# before they in turn count as a no-show.
REPLACEMENT_TRAVEL = 45 * 60

# Messages that two parts of the system can each decide to send at nearly the
# same moment. The person should hear them once.
#
# The last three are said back to something the caregiver wrote: "coming",
# "arrived", or "arrived" long before the shift. Written twice in a minute and
# read as two batches, each got the same line (rule I8 broke once in a
# simulated agency on 26 Dec 2026, which is how it was looked for). None of
# them names a shift, and no two shifts of one person are a minute apart, so
# a second one within the minute is always a repeat.
ONCE_A_MINUTE = {"filled", "no_longer_needed", "coordinator_will_reply",
                 "checked_in", "reminder_confirmed", "too_early"}

OPEN_OFFERS = "SELECT count(*) FROM offers WHERE shift_id = :s AND status = 'sent'"

# True for a shift `o` that overlaps the shift in question, or sits too close to
# it to leave time to rest. Used when choosing who to ask and again when someone
# says yes.
CLASH = """
    o.id <> :shift
    -- 'completed' counts too: a shift that ended an hour ago still means no rest
    AND o.status IN ('scheduled', 'confirmed', 'checked_in', 'completed')
    AND o.starts_at < CAST(:ends AS timestamptz) + make_interval(hours => :rest)
    AND o.ends_at > CAST(:starts AS timestamptz) - make_interval(hours => :rest)
"""


# --- reading a reply ---------------------------------------------------------


async def handle_reply(
    conn: AsyncConnection,
    tenant_id: UUID,
    conversation_id: UUID,
    person_id: UUID,
    message_ids: list[int],
    bodies: list[str],
    items: list[OpenItem],
    interpretation: Interpretation | None,
    *,
    closed_offer: str | None,
    held_when_read: bool = False,
) -> None:
    """Act on one person's new messages. `interpretation` is None only when
    nothing was read, because nothing is open for this person or the owner
    holds the chat. A limit on model calls is not such a case: keywords read
    then (spec 007, section 3.3)."""
    # Rule 17. The messages were read a moment ago with no lock held; the owner
    # may have taken the chat since. Look again under the person's lock, and if
    # the chat is held (or was when it was read), decide nothing.
    await lock_person(conn, person_id)
    if held_when_read or await gateway.held(conn, person_id):
        await hold_messages(conn, tenant_id, person_id, conversation_id)
        return
    await conn.execute(
        text("UPDATE messages SET status = 'processed' WHERE id IN :ids").bindparams(
            bindparam("ids", expanding=True)
        ),
        {"ids": message_ids},
    )
    await events.record(
        conn, tenant_id, "conversation.read",
        subject_type="conversation", subject_id=str(conversation_id),
        reason="Waited for follow-up messages, then read them together",
        data={"message_ids": message_ids, "count": len(message_ids)},
    )
    language = await _language(conn, person_id)

    async def reply(template: str, reason: str, **values: str) -> None:
        await gateway.queue_reply(
            conn, tenant_id, conversation_id, render(template, language, **values),
            reason=reason, not_if_just_said=template in ONCE_A_MINUTE,
        )

    async def tell_owner(reason: str, *, chat_case: bool = True) -> None:
        await events.record(
            conn, tenant_id, "owner.notified",
            subject_type="conversation", subject_id=str(conversation_id),
            reason=reason, data={"person_id": str(person_id), "messages": bodies},
        )
        if chat_case:
            await cases.note_chat(conn, tenant_id, person_id, reason, bodies)

    if not items:
        if closed_offer:
            await reply("filled", "Replied about a shift that is no longer open",
                        when=closed_offer)
        else:
            await reply("coordinator_will_reply", "Nothing is open for this person")
            await tell_owner("A message arrived from someone with nothing open")
        return
    if interpretation is None:
        raise RuntimeError("Something is open for this person, so their reply must be read.")

    intent, item = interpretation.intent, interpretation.item
    if intent == "unclear" or item is None:
        # No row lock needed: the person's lock, taken above, already makes
        # this person's chats go one at a time.
        asked_before = (
            await conn.execute(
                text("SELECT unclear_count FROM conversations WHERE id = :c"),
                {"c": conversation_id},
            )
        ).scalar_one()
        if asked_before == 0:
            await _set_unclear(conn, conversation_id, 1)
            await reply("clarify", "The reply could not be understood; asking once")
        else:
            await _set_unclear(conn, conversation_id, 0)
            await reply("coordinator_will_reply", "Still unclear after asking once")
            await tell_owner("A reply was still unclear after one clarifying question")
        return

    await _set_unclear(conn, conversation_id, 0)
    if intent == "cancel":
        done = await cancel_shift(conn, tenant_id, item.shift_id, person_id, reply)
        if not done:
            await reply("coordinator_will_reply", "The shift had already changed")
            await tell_owner("A caregiver tried to cancel a shift that had already changed")
    elif intent in ("confirm", "check_in", "check_out"):
        outcome = await attend(conn, tenant_id, item.shift_id, person_id, intent, reply)
        if outcome is not None:
            await tell_owner(outcome)
    elif intent == "accept":
        await accept_offer(conn, tenant_id, item.offer_id, person_id, reply)
    elif intent == "decline":
        await decline_offer(conn, tenant_id, item.offer_id)
    elif intent == "conditional":
        if await _close_offer(conn, tenant_id, item.offer_id, "conditional"):
            await reply("coordinator_will_reply", "Said yes, but with a condition")
            # Its own kind of case, with the offer and the shift, not a chat case.
            await tell_owner("A caregiver said yes with a condition; nobody was confirmed",
                             chat_case=False)
            await cases.open_for_condition(conn, tenant_id, item.shift_id, item.offer_id,
                                           person_id, bodies)
            await _escalate_if_exhausted(conn, tenant_id, item.shift_id)
        else:
            await reply("filled", "Replied about a shift that is no longer open",
                        when=await _when(conn, item.shift_id))


async def hold_messages(conn: AsyncConnection, tenant_id: UUID, person_id: UUID,
                        conversation_id: UUID) -> None:
    """The owner holds this chat: keep its unread messages for them and decide
    nothing. A message marked 'held' is never read by the agent, even after the
    chat is handed back. The caller holds the person's lock."""
    kept = (
        await conn.execute(
            text(
                "UPDATE messages SET status = 'held' WHERE conversation_id = :c "
                "AND direction = 'in' AND status = 'received' RETURNING id, body"
            ),
            {"c": conversation_id},
        )
    ).all()
    if kept:
        await cases.note_chat(
            conn, tenant_id, person_id, "A message arrived while the owner held this chat",
            [row.body for row in sorted(kept, key=lambda row: row.id)],
        )


# --- the search --------------------------------------------------------------


async def cancel_shift(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                       caregiver_id: UUID, reply) -> bool:
    shift = await lock_shift(conn, shift_id)
    if shift.status == "searching" and shift.cancelled_by == caregiver_id:
        # Their shift was already being covered and now they say they are not
        # coming. The search carries on; they just cannot have it back.
        await conn.execute(
            text(
                "UPDATE shifts SET gave_up_ids = array_append(gave_up_ids, :p), "
                "cancelled_by = NULL WHERE id = :s"
            ),
            {"s": shift_id, "p": caregiver_id},
        )
        await reply("cancel_acknowledged", "Acknowledging the cancellation",
                    name=await _name(conn, caregiver_id),
                    when=router.when(shift.starts_at, shift.zone))
        return True
    if shift.status not in ("scheduled", "confirmed") or shift.caregiver_id != caregiver_id:
        return False
    # If they were a replacement, their accepted offer is closed too. Otherwise
    # the one-accepted-offer-per-shift rule would refuse the next person.
    await conn.execute(
        text(
            "UPDATE offers SET status = 'cancelled', closed_at = tenant_now(:t) "
            "WHERE shift_id = :s AND status = 'accepted'"
        ),
        {"t": tenant_id, "s": shift_id},
    )
    await conn.execute(
        text(
            "UPDATE shifts SET status = 'open', caregiver_id = NULL, cancelled_by = :p, "
            "gave_up_ids = array_append(gave_up_ids, :p), opened_because = 'cancelled' "
            "WHERE id = :s"
        ),
        {"s": shift_id, "p": caregiver_id},
    )
    await events.record(
        conn, tenant_id, "shift.cancelled", subject_type="shift", subject_id=str(shift_id),
        reason="The booked caregiver said they cannot come",
        data={"caregiver_id": str(caregiver_id)},
    )
    name = await _name(conn, caregiver_id)
    await reply("cancel_acknowledged", "Acknowledging the cancellation",
                name=name, when=router.when(shift.starts_at, shift.zone))
    await start_search(conn, tenant_id, shift_id)
    return True


async def start_search(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                       seconds: int = SEARCH_SECONDS) -> None:
    shift = await lock_shift(conn, shift_id)
    if shift.status != "open":
        return
    row = (
        await conn.execute(
            text(
                """
                UPDATE shifts SET status = 'searching', search_wave = 0,
                    search_round = search_round + 1,
                    -- stop at the shift's start, unless it has already started
                    search_deadline = CASE WHEN starts_at > tenant_now(:t)
                        THEN LEAST(tenant_now(:t) + make_interval(secs => :search), starts_at)
                        ELSE tenant_now(:t) + make_interval(secs => :search) END
                WHERE id = :s
                RETURNING search_deadline, search_round,
                    extract(epoch FROM search_deadline - tenant_now(:t)) AS seconds_left
                """
            ),
            {"t": tenant_id, "s": shift_id, "search": seconds},
        )
    ).one()
    shift.search_round = row.search_round
    could_ask = [str(r.candidate_id) for r in await _ranked(conn, tenant_id, shift)]
    await events.record(
        conn, tenant_id, "shift.search_started", subject_type="shift",
        subject_id=str(shift_id),
        reason="Looking for a replacement, a few people at a time",
        data={"deadline": row.search_deadline.isoformat(), "could_ask": could_ask},
    )
    await jobs.enqueue(
        conn, tenant_id, "search_deadline",
        {"shift_id": str(shift_id), "round": row.search_round},
        delay_seconds=max(float(row.seconds_left), 0),
    )
    await send_wave(conn, tenant_id, shift_id)


async def wave_timer(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                     search_round: int) -> None:
    """The ten-minute timer between waves. A timer left over from an earlier
    search of the same shift does nothing."""
    if (await lock_shift(conn, shift_id)).search_round == search_round:
        await send_wave(conn, tenant_id, shift_id)


async def deadline_timer(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                         search_round: int) -> None:
    if (await lock_shift(conn, shift_id)).search_round == search_round:
        await escalate(conn, tenant_id, shift_id, "Nobody accepted before the deadline")


async def send_wave(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID) -> None:
    shift = await lock_shift(conn, shift_id)
    if shift.status != "searching" or shift.search_wave >= len(WAVE_SIZES):
        return
    wave = shift.search_wave + 1
    chosen = (await _ranked(conn, tenant_id, shift))[: WAVE_SIZES[wave - 1]]

    if not chosen:
        open_offers = (await conn.execute(text(OPEN_OFFERS), {"s": shift_id})).scalar_one()
        if open_offers == 0:
            await escalate(
                conn, tenant_id, shift_id,
                "Nobody suitable is free to ask" if wave == 1 else "Nobody is left to ask",
            )
        return

    await conn.execute(
        text("UPDATE shifts SET search_wave = :w WHERE id = :s"), {"w": wave, "s": shift_id}
    )
    for person in chosen:
        # Asked in an earlier search of this shift, and never got to answer.
        again = (
            await conn.execute(
                text("SELECT EXISTS (SELECT 1 FROM offers WHERE shift_id = :s "
                     "AND caregiver_id = :p)"),
                {"s": shift_id, "p": person.candidate_id},
            )
        ).scalar_one()
        offer_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO offers (tenant_id, shift_id, caregiver_id, wave, round, score,
                                        reason, created_at)
                    VALUES (:t, :s, :p, :w, :round, :score, :reason, tenant_now(:t))
                    RETURNING id
                    """
                ),
                {"t": tenant_id, "s": shift_id, "p": person.candidate_id, "w": wave,
                 "round": shift.search_round, "score": person.score, "reason": person.reason},
            )
        ).scalar_one()
        await events.record(
            conn, tenant_id, "offer.sent", subject_type="offer", subject_id=str(offer_id),
            reason=f"Wave {wave}: {person.reason}"
                   + ("; asked again, because they never got to answer last time"
                      if again else ""),
            data={"shift_id": str(shift_id), "caregiver_id": str(person.candidate_id),
                  "wave": wave, "score": person.score, "asked_again": again},
        )
        await gateway.notify(
            conn, tenant_id, person.candidate_id,
            render("offer_again" if again else "offer",
                   await _language(conn, person.candidate_id),
                   name=await _name(conn, person.candidate_id),
                   when=router.when(shift.starts_at, shift.zone),
                   type=router.shift_type(shift.starts_at, shift.zone),
                   client=shift.client_name, area=shift.area),
            reason=f"Offering the shift{' again' if again else ''} (wave {wave})",
            # The same words twice within a minute would only be noise.
            not_if_just_said=again,
        )
        await _offer_sent(conn, tenant_id, offer_id)
    if wave < len(WAVE_SIZES):
        await jobs.enqueue(
            conn, tenant_id, "next_wave",
            {"shift_id": str(shift_id), "round": shift.search_round},
            delay_seconds=WAVE_WAIT_SECONDS,
        )


async def accept_offer(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID,
                       caregiver_id: UUID, reply) -> None:
    shift_id = (
        await conn.execute(text("SELECT shift_id FROM offers WHERE id = :o"), {"o": offer_id})
    ).scalar_one()
    # Lock the person first, then the shift, always in that order. Two replies
    # from one caregiver about two different shifts then go one after the other,
    # so the second can see what the first one took.
    await lock_person(conn, caregiver_id)
    shift = await lock_shift(conn, shift_id)
    # Looked at again now that the shift is locked: someone else may have been
    # confirmed while this reply was being read.
    offer = (
        await conn.execute(
            text("SELECT status, reason FROM offers WHERE id = :o"), {"o": offer_id}
        )
    ).one()
    if shift.status != "searching" or offer.status != "sent":
        # If their offer was withdrawn or expired, they were told so at that
        # moment; saying it again a second later would be a duplicate.
        if offer.status not in ("withdrawn", "expired"):
            await reply("filled", "Said yes after the shift was already filled or closed",
                        when=router.when(shift.starts_at, shift.zone))
        return
    # They were free when asked. They may have taken another shift since.
    if await _clashes(conn, caregiver_id, shift):
        await conn.execute(
            text(
                "UPDATE offers SET status = 'withdrawn', closed_at = tenant_now(:t) "
                "WHERE id = :o"
            ),
            {"t": tenant_id, "o": offer_id},
        )
        await events.record(
            conn, tenant_id, "offer.withdrawn", subject_type="offer", subject_id=str(offer_id),
            reason="Said yes, but has since taken another shift too close to this one",
            data={"shift_id": str(shift_id), "caregiver_id": str(caregiver_id)},
        )
        await reply("clashes_with_your_shift", "Their other shift is too close to this one")
        await _escalate_if_exhausted(conn, tenant_id, shift_id)
        return

    await conn.execute(
        text(
            "UPDATE offers SET status = 'accepted', closed_at = tenant_now(:t) WHERE id = :o"
        ),
        {"t": tenant_id, "o": offer_id},
    )
    await conn.execute(
        text(
            "UPDATE shifts SET status = 'confirmed', caregiver_id = :p, "
            "confirmed_at = tenant_now(:t), checked_in_at = NULL, booking = booking + 1 "
            "WHERE id = :s"
        ),
        {"p": caregiver_id, "s": shift_id, "t": tenant_id},
    )
    # They have just said yes, so no reminder is needed, but they are still
    # expected to arrive.
    await schedule_shift_timers(conn, tenant_id, shift_id, reminders=False)
    name = await _name(conn, caregiver_id)
    when = router.when(shift.starts_at, shift.zone)
    await events.record(
        conn, tenant_id, "shift.confirmed", subject_type="shift", subject_id=str(shift_id),
        reason=f"First to say yes. Asked because: {offer.reason}",
        data={"caregiver_id": str(caregiver_id), "offer_id": str(offer_id)},
    )
    await reply("confirmed", "Confirming the shift", name=name, when=when,
                client=shift.client_name, area=shift.area)
    await _close_other_offers(conn, tenant_id, shift_id, "withdrawn", "filled",
                              "The shift was filled by someone else")
    if shift.family_id is not None:
        await gateway.notify(
            conn, tenant_id, shift.family_id,
            render("family_replacement", await _language(conn, shift.family_id),
                   caregiver=name, when=when),
            reason="Telling the family who is coming", shift_id=shift_id,
        )
    await _settle_conditions(conn, tenant_id, shift_id, "filled",
                             "Someone else was confirmed first")


async def decline_offer(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID) -> None:
    shift_id = (
        await conn.execute(text("SELECT shift_id FROM offers WHERE id = :o"), {"o": offer_id})
    ).scalar_one()
    if await _close_offer(conn, tenant_id, offer_id, "declined"):
        await _escalate_if_exhausted(conn, tenant_id, shift_id)


async def escalate(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID, reason: str) -> None:
    """Hand the shift to the owner, with the reason."""
    shift = await lock_shift(conn, shift_id)
    if shift.status not in ("open", "searching"):
        return
    await conn.execute(
        text("UPDATE shifts SET status = 'escalated', escalation_reason = :r WHERE id = :s"),
        {"r": reason, "s": shift_id},
    )
    await _close_other_offers(conn, tenant_id, shift_id, "expired", "no_longer_needed",
                              "The search ended without a replacement")
    await events.record(
        conn, tenant_id, "shift.escalated", subject_type="shift", subject_id=str(shift_id),
        reason=reason,
    )
    # Rule 18: the case is opened here, with the decision that caused it. A
    # "yes, but" still waiting for the owner stays open: it may be their best option.
    await cases.open_for_shift(conn, tenant_id, shift_id, reason)


async def _settle_conditions(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                             template: str, outcome: str, *, keep: UUID | None = None) -> None:
    """The shift no longer needs anyone, so a "yes, but" still waiting for the
    owner is over. Its caregiver is told and its case is closed. `keep` is the
    offer being accepted, if that is why the shift is settled."""
    waiting = (
        await conn.execute(
            text(
                "SELECT id, person_id FROM cases WHERE kind = 'condition' AND status = 'open' "
                "AND shift_id = :s AND (CAST(:keep AS uuid) IS NULL "
                "OR offer_id <> CAST(:keep AS uuid)) ORDER BY seq FOR UPDATE"
            ),
            {"s": shift_id, "keep": keep},
        )
    ).all()
    if not waiting:
        return
    when = await _when(conn, shift_id)
    for case in waiting:
        await cases.close(conn, tenant_id, case.id, outcome)
        await gateway.notify(
            conn, tenant_id, case.person_id,
            render(template, await _language(conn, case.person_id), when=when),
            reason="Their yes with a condition is no longer needed", not_if_just_said=True,
        )


# --- what the owner can do to a shift (spec 004) ------------------------------
#
# Each function below expects its caller (owner.py) to hold the locks already:
# the person's if a caregiver is involved, then the shift's, and to have looked
# at its case again under them. Each checks first and changes second, so it
# either raises Refused having changed nothing, or does the whole thing.

_NOW = {
    "scheduled": "booked", "open": "about to be searched for", "searching": "being searched for",
    "confirmed": "covered", "checked_in": "under way", "completed": "over",
    "escalated": "waiting for you", "unfilled": "closed as unfilled", "cancelled": "cancelled",
}


def _must_still_be(shift: "_Shift", allowed: tuple[str, ...], *, not_ended: bool = True) -> None:
    """Rule 16: an action from a screen that is out of date changes nothing."""
    if not_ended and shift.ends_at <= shift.now:
        raise Refused("This shift has already ended.")
    if shift.status not in allowed:
        raise Refused(
            f"This shift has changed since you looked: it is now {_NOW[shift.status]}.")


async def search_again(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                       case_id: UUID) -> None:
    """The owner asks for another search of a shift that was handed to them."""
    _must_still_be(shift, ("escalated",))
    await events.record(
        conn, tenant_id, "owner.search_again", subject_type="shift", subject_id=str(shift.id),
        reason="The owner asked for another search", data={"case_id": str(case_id)},
    )
    # Closed before the search starts: if nobody can be asked, the search ends
    # at once and opens a new case, and a shift has one open case at most.
    await cases.close(conn, tenant_id, case_id, "The owner searched again")
    await conn.execute(
        text("UPDATE shifts SET status = 'open', escalation_reason = NULL WHERE id = :s"),
        {"s": shift.id},
    )
    await start_search(conn, tenant_id, shift.id)


async def put_on_shift(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                       caregiver_id: UUID, *, condition_offer: UUID | None = None) -> str:
    """The owner puts a caregiver on a shift: someone they chose, or someone
    whose "yes, but" they accept (`condition_offer`). Returns the caregiver's name.

    The only thing that stops the owner is a clash (rule 15). The agent's other
    reasons for not asking someone are the owner's to overrule.
    """
    said_yes = condition_offer is not None
    _must_still_be(shift, ("searching", "escalated"))
    person = (
        await conn.execute(
            text("SELECT name, language FROM people WHERE id = :p AND role = 'caregiver'"),
            {"p": caregiver_id},
        )
    ).first()
    if person is None:
        raise Refused("That person is not one of your caregivers.")
    if await _clashes(conn, caregiver_id, shift):
        raise Refused(f"{person.name} holds another shift that overlaps this one or is "
                      f"within {REST_HOURS} hours of it.")

    await events.record(
        conn, tenant_id, "owner.accepted_condition" if said_yes else "owner.assigned",
        subject_type="shift", subject_id=str(shift.id),
        reason="The owner accepted a yes with a condition" if said_yes
        else "The owner chose a caregiver by hand",
        data={"caregiver_id": str(caregiver_id), "name": person.name},
    )
    # Their own offer, if one is open or waiting on a condition, is the accepted one.
    await conn.execute(
        text(
            "UPDATE offers SET status = 'accepted', closed_at = tenant_now(:t) "
            "WHERE shift_id = :s AND caregiver_id = :p AND (status = 'sent' "
            "OR (status = 'conditional' AND id = CAST(:offer AS uuid)))"
        ),
        {"t": tenant_id, "s": shift.id, "p": caregiver_id, "offer": condition_offer},
    )
    await conn.execute(
        text(
            # Someone who said yes has confirmed. Someone the owner chose has
            # not: they are reminded and must confirm, like any booked caregiver.
            # reminded_at is cleared because a reminder sent to the caregiver
            # before them must not count against them.
            "UPDATE shifts SET status = 'confirmed', caregiver_id = :p, booking = booking + 1, "
            "escalation_reason = NULL, checked_in_at = NULL, reminded_at = NULL, "
            "confirmed_at = CASE WHEN CAST(:said_yes AS boolean) THEN tenant_now(:t) END "
            "WHERE id = :s"
        ),
        {"p": caregiver_id, "s": shift.id, "t": tenant_id, "said_yes": said_yes},
    )
    await schedule_shift_timers(conn, tenant_id, shift.id, reminders=not said_yes,
                                just_booked=True)
    when = router.when(shift.starts_at, shift.zone)
    await events.record(
        conn, tenant_id, "shift.confirmed", subject_type="shift", subject_id=str(shift.id),
        reason="The owner accepted their yes, with a condition" if said_yes
        else "Assigned by the owner",
        data={"caregiver_id": str(caregiver_id), "by": "owner"},
    )
    await gateway.notify(
        conn, tenant_id, caregiver_id,
        render("confirmed" if said_yes else "assigned", person.language, name=person.name,
               when=when, client=shift.client_name, area=shift.area),
        reason="Confirming the shift" if said_yes
        else "Telling the caregiver the owner has booked them",
    )
    if shift.family_id is not None:
        await gateway.notify(
            conn, tenant_id, shift.family_id,
            render("family_replacement_details" if said_yes else "family_replacement",
                   await _language(conn, shift.family_id), caregiver=person.name, when=when),
            reason="Telling the family who is coming", shift_id=shift.id,
        )
    await _close_other_offers(conn, tenant_id, shift.id, "withdrawn", "filled",
                              "The shift was filled by someone else")
    await _settle_conditions(conn, tenant_id, shift.id, "filled",
                             "Someone else was put on the shift", keep=condition_offer)
    return person.name


async def close_unfilled(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                         case_id: UUID) -> None:
    """The owner gives up on a shift. Allowed after it has ended too, which is
    the only way an old uncovered shift ever leaves the inbox."""
    _must_still_be(shift, ("escalated",), not_ended=False)
    await events.record(
        conn, tenant_id, "owner.closed_unfilled", subject_type="shift",
        subject_id=str(shift.id), reason="The owner closed the shift as unfilled",
        data={"case_id": str(case_id)},
    )
    await conn.execute(text("UPDATE shifts SET status = 'unfilled' WHERE id = :s"),
                       {"s": shift.id})
    await events.record(
        conn, tenant_id, "shift.unfilled", subject_type="shift", subject_id=str(shift.id),
        reason="No caregiver could be arranged",
    )
    if shift.family_id is not None:
        await gateway.notify(
            conn, tenant_id, shift.family_id,
            render("family_unfilled", await _language(conn, shift.family_id),
                   when=router.when(shift.starts_at, shift.zone)),
            reason="Telling the family no caregiver could be arranged", shift_id=shift.id,
        )
    await cases.close(conn, tenant_id, case_id, "The owner closed the shift as unfilled")
    await _settle_conditions(conn, tenant_id, shift.id, "no_longer_needed",
                             "The shift was closed without a caregiver")


async def turn_down(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                    caregiver_id: UUID, case_id: UUID) -> None:
    """The owner says no to a "yes, but". Nobody is confirmed and a running
    search is left as it is. The offer stays 'conditional', so the agent never
    asks this caregiver about this shift again (rule 19)."""
    await events.record(
        conn, tenant_id, "owner.turned_down", subject_type="shift", subject_id=str(shift.id),
        reason="The owner turned down a yes with a condition",
        data={"caregiver_id": str(caregiver_id), "case_id": str(case_id)},
    )
    await gateway.notify(
        conn, tenant_id, caregiver_id,
        render("condition_turned_down", await _language(conn, caregiver_id),
               name=await _name(conn, caregiver_id),
               when=router.when(shift.starts_at, shift.zone)),
        reason="Telling the caregiver their condition cannot be met",
    )
    await cases.close(conn, tenant_id, case_id, "The owner turned it down")


# --- reminders, arrival and no-shows (spec 002) ------------------------------

# Timers for a whole agency are made in one order: by the shift's start, then
# by the booked caregiver's phone. Jobs due at the same moment run in the
# order they were made, so without this that order is wherever the rows
# happen to sit in the table, and the database moves rows when it reuses
# space (found by the simulator on a busy machine, 24 Dec 2026). A phone and a
# start time are the same in every run of a seed; an id is not, so it comes
# last and only settles what nothing else can.
_IN_ONE_ORDER = "ORDER BY s.starts_at, p.phone, s.id"

_TIMERS = (
    # kind, when it is due, only for reminders?
    ("shift_reminder", "s.starts_at - make_interval(secs => :remind)", True),
    ("shift_confirm_deadline", "s.starts_at - make_interval(secs => :confirm)", True),
    ("shift_no_show",
     "GREATEST(s.starts_at + make_interval(secs => :no_show), "
     "tenant_now(:t) + make_interval(secs => :travel))", False),
)


async def schedule_shift_timers(conn: AsyncConnection, tenant_id: UUID,
                                shift_id: UUID | None = None, *, reminders: bool = True,
                                just_booked: bool = False) -> None:
    """Set the timers for one booked shift, or for every booked shift of the tenant.

    Each timer remembers who was booked when it was set, and which booking of
    the shift that was. If the shift has since passed to someone else, or been
    given to the same person afresh, the timer does nothing (rule 8).

    `reminders=False` is for someone who has just said yes themselves.
    `just_booked` is for anyone put on the shift now, perhaps after it started:
    they get time to travel before they can count as a no-show.
    """
    from kinshift import sim

    for kind, due, is_reminder in _TIMERS:
        if is_reminder and not reminders:
            continue
        only_future = f"AND {due} > tenant_now(:t)" if is_reminder else ""
        await conn.execute(
            text(
                f"""
                INSERT INTO jobs (tenant_id, kind, payload, run_at)
                SELECT s.tenant_id, CAST(:kind AS text),
                       jsonb_build_object('shift_id', s.id, 'caregiver_id', s.caregiver_id,
                                          'booking', s.booking),
                       GREATEST({due}, tenant_now(:t))
                FROM shifts s JOIN people p ON p.id = s.caregiver_id
                WHERE s.status IN ('scheduled', 'confirmed')
                  AND (CAST(:shift AS uuid) IS NULL OR s.id = CAST(:shift AS uuid))
                  {only_future}
                {_IN_ONE_ORDER}
                """
            ),
            {"t": tenant_id, "kind": kind, "shift": shift_id, "remind": REMIND_BEFORE,
             "confirm": CONFIRM_BEFORE, "no_show": NO_SHOW_AFTER,
             # only someone put on the shift just now needs travel time
             "travel": REPLACEMENT_TRAVEL if just_booked or not reminders else 0},
        )
    # The end-of-shift timer also covers shifts already under way.
    await conn.execute(
        text(
            f"""
            INSERT INTO jobs (tenant_id, kind, payload, run_at)
            SELECT s.tenant_id, 'shift_end',
                   jsonb_build_object('shift_id', s.id, 'caregiver_id', s.caregiver_id,
                                      'booking', s.booking),
                   GREATEST(s.ends_at, tenant_now(:t))
            FROM shifts s JOIN people p ON p.id = s.caregiver_id
            WHERE s.status IN ('scheduled', 'confirmed', 'checked_in')
              AND (CAST(:shift AS uuid) IS NULL OR s.id = CAST(:shift AS uuid))
            {_IN_ONE_ORDER}
            """
        ),
        {"t": tenant_id, "shift": shift_id},
    )
    await sim.on_shifts_booked(conn, tenant_id, shift_id)


async def shift_timer(conn: AsyncConnection, tenant_id: UUID, kind: str, shift_id: UUID,
                      caregiver_id: UUID, booking: int = 0) -> None:
    """One of the four timers has gone off. Look at the shift as it is now."""
    if kind == "shift_end":
        # Completing a shift opens its caregiver's report (spec 010), and a
        # report is only touched while its caregiver is locked. The one lock
        # order is the person, then the shift.
        await lock_person(conn, caregiver_id)
    shift = await lock_shift(conn, shift_id)
    if shift.caregiver_id != caregiver_id:
        return  # the shift has passed to someone else since this timer was set
    if shift.booking != booking:
        # Found by the simulated owner: the same person, booked afresh. An owner
        # can give a shift back to someone who held it before, and their timers
        # from the first time must not remind them twice or cut short the time
        # they have to get there.
        return
    booked = shift.status in ("scheduled", "confirmed")

    # "Has not said they are coming" covers a roster booking and a caregiver the
    # owner put on the shift by hand (spec 004): both are reminded and must
    # confirm. A replacement who said yes has confirmed_at set already.
    if kind == "shift_reminder":
        if booked and shift.confirmed_at is None:
            await conn.execute(
                text("UPDATE shifts SET reminded_at = tenant_now(:t) WHERE id = :s"),
                {"t": tenant_id, "s": shift_id},
            )
            await events.record(
                conn, tenant_id, "shift.reminder_sent", subject_type="shift",
                subject_id=str(shift_id), reason="Two hours before the shift",
                data={"caregiver_id": str(caregiver_id)},
            )
            await gateway.notify(
                conn, tenant_id, caregiver_id,
                render("reminder", await _language(conn, caregiver_id),
                       name=await _name(conn, caregiver_id),
                       when=router.when(shift.starts_at, shift.zone),
                       client=shift.client_name, area=shift.area),
                reason="Reminding the caregiver and asking them to confirm",
            )
            from kinshift import sim

            await sim.on_reminder_sent(conn, tenant_id, shift_id, caregiver_id)
    elif kind == "shift_confirm_deadline":
        reminded = (
            await conn.execute(
                text("SELECT reminded_at IS NOT NULL FROM shifts WHERE id = :s"), {"s": shift_id}
            )
        ).scalar_one()
        if booked and shift.confirmed_at is None and reminded:
            await _open_unattended(conn, tenant_id, shift, "no_confirmation")
    elif kind == "shift_no_show":
        if booked:
            await _open_unattended(conn, tenant_id, shift, "no_show")
    elif kind == "shift_end" and shift.status == "checked_in":
        await _complete(conn, tenant_id, shift, "The shift's end time passed",
                        left_by="end_time")
        await _ask_how_it_went(conn, tenant_id, shift)


async def attend(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID, person_id: UUID,
                 intent: str, reply) -> str | None:
    """The caregiver says they are coming, have arrived, or are leaving.

    Returns a reason to tell the owner, or None if nothing needs their attention.
    """
    await lock_person(conn, person_id)
    shift = await lock_shift(conn, shift_id)
    name = await _name(conn, person_id)
    when = router.when(shift.starts_at, shift.zone)
    holds_it = shift.caregiver_id == person_id
    had_it = shift.cancelled_by == person_id and shift.opened_because in (
        "no_confirmation", "no_show")
    arriving = intent == "check_in"

    if intent == "check_out":
        if holds_it and shift.status == "checked_in":
            await _complete(conn, tenant_id, shift, "The caregiver said they are leaving",
                            left_by="caregiver")
            await reply("checked_out", "Acknowledging the end of the shift", name=name)
            # After the thank-you, so the first question follows it in the chat.
            await _ask_how_it_went(conn, tenant_id, shift)
            return None
        await reply("coordinator_will_reply", "Said they are leaving a shift they are not on")
        return "A caregiver said they were leaving a shift they had not checked in to"

    if arriving and (shift.now - shift.starts_at).total_seconds() < -CHECK_IN_EARLY:
        await reply("too_early", "Said they had arrived long before the shift", name=name)
        return None

    if holds_it and shift.status in ("scheduled", "confirmed"):
        await _mark_attending(conn, tenant_id, shift, person_id, arriving)
        await reply("checked_in" if arriving else "reminder_confirmed",
                    "Acknowledging the check-in" if arriving else "Acknowledging the confirmation",
                    name=name)
        return None
    if holds_it and shift.status == "checked_in":
        await reply("checked_in", "Already checked in", name=name)
        return None
    if had_it and shift.status == "searching" and await _clashes(conn, person_id, shift):
        # Found by the simulator: while this shift was being covered they took
        # another one next to it. Giving this one back would leave them with both.
        await reply("coordinator_will_reply", "They now hold another shift too close to this one")
        return "A caregiver turned up for a shift being covered, but has since taken another shift"
    if had_it and shift.status == "searching":
        # Rule 9: they turned up and nobody else has been confirmed. It is theirs.
        await conn.execute(
            text(
                "UPDATE shifts SET status = 'scheduled', caregiver_id = :p, cancelled_by = NULL "
                "WHERE id = :s"
            ),
            {"p": person_id, "s": shift_id},
        )
        await _mark_attending(conn, tenant_id, shift, person_id, arriving)
        await events.record(
            conn, tenant_id, "shift.reclaimed", subject_type="shift", subject_id=str(shift_id),
            reason="The booked caregiver turned up while the search was still running",
            data={"caregiver_id": str(person_id)},
        )
        await _close_other_offers(conn, tenant_id, shift_id, "withdrawn", "no_longer_needed",
                                  "The booked caregiver is coming after all")
        await _settle_conditions(conn, tenant_id, shift_id, "no_longer_needed",
                                 "The booked caregiver is coming after all")
        await reply("checked_in" if arriving else "shift_returned",
                    "Giving the shift back to its caregiver", name=name, when=when)
        if not arriving and shift.opened_because == "no_show":
            # Their first no-show timer has been used up; they still have to arrive.
            await jobs.enqueue(
                conn, tenant_id, "shift_no_show",
                {"shift_id": str(shift_id), "caregiver_id": str(person_id),
                 "booking": shift.booking},
                delay_seconds=NO_SHOW_AFTER,
            )
        return None
    if had_it:
        await reply("shift_covered", "The shift has gone to someone else", name=name, when=when)
        return "The original caregiver turned up, but the shift was already covered"
    await reply("coordinator_will_reply", "Not booked for that shift")
    return "A caregiver confirmed or checked in to a shift that is not theirs"


async def _mark_attending(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                          person_id: UUID, arriving: bool) -> None:
    if arriving:
        await conn.execute(
            text(
                "UPDATE shifts SET status = 'checked_in', checked_in_at = tenant_now(:t), "
                "confirmed_at = COALESCE(confirmed_at, tenant_now(:t)) WHERE id = :s"
            ),
            {"t": tenant_id, "s": shift.id},
        )
        await events.record(
            conn, tenant_id, "shift.checked_in", subject_type="shift", subject_id=str(shift.id),
            reason="The caregiver said they have arrived",
            data={"caregiver_id": str(person_id)},
        )
    else:
        await conn.execute(
            text("UPDATE shifts SET confirmed_at = tenant_now(:t) WHERE id = :s"),
            {"t": tenant_id, "s": shift.id},
        )
        await events.record(
            conn, tenant_id, "shift.attendance_confirmed", subject_type="shift",
            subject_id=str(shift.id), reason="The caregiver confirmed they are coming",
            data={"caregiver_id": str(person_id)},
        )


async def _complete(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                    reason: str, *, left_by: str) -> None:
    """`left_by` says how the visit ended: its caregiver said she was leaving,
    or its end time passed. The time is set either way, so without this the
    note to the family could not tell a time somebody gave from one nobody
    did (spec 011, section 3.2)."""
    await conn.execute(
        text(
            "UPDATE shifts SET status = 'completed', checked_out_at = tenant_now(:t), "
            "left_by = :by WHERE id = :s"
        ),
        {"t": tenant_id, "s": shift.id, "by": left_by},
    )
    await events.record(
        conn, tenant_id, "shift.completed", subject_type="shift", subject_id=str(shift.id),
        reason=reason,
    )


async def _ask_how_it_went(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift") -> None:
    """The shift has just been completed: its report opens in the same
    transaction (spec 010, section 3.2). Nothing about the shift depends on
    it, and with reports off it does nothing."""
    from kinshift import coordinator

    await coordinator.open_report(conn, tenant_id, shift)


async def _open_unattended(conn: AsyncConnection, tenant_id: UUID, shift: "_Shift",
                           because: str) -> None:
    """The booked caregiver went quiet or did not arrive. Start looking for cover.

    Unlike a cancellation, they have not given the shift up: they can still have
    it back if they turn up before someone else is confirmed.
    """
    caregiver_id = shift.caregiver_id
    await conn.execute(
        text(
            "UPDATE offers SET status = 'cancelled', closed_at = tenant_now(:t) "
            "WHERE shift_id = :s AND status = 'accepted'"
        ),
        {"t": tenant_id, "s": shift.id},
    )
    await conn.execute(
        text(
            # They may still have the shift back by turning up (rule 9), but they
            # are never asked to cover it, however many searches follow.
            "UPDATE shifts SET status = 'open', caregiver_id = NULL, cancelled_by = :p, "
            "gave_up_ids = array_append(gave_up_ids, :p), opened_because = :because "
            "WHERE id = :s"
        ),
        {"p": caregiver_id, "because": because, "s": shift.id},
    )
    no_show = because == "no_show"
    await events.record(
        conn, tenant_id, "shift.opened", subject_type="shift", subject_id=str(shift.id),
        reason="The caregiver had not arrived 15 minutes after the start" if no_show
        else "The caregiver did not confirm the reminder by an hour before the shift",
        data={"caregiver_id": str(caregiver_id), "because": because},
    )
    when = router.when(shift.starts_at, shift.zone)
    await gateway.notify(
        conn, tenant_id, caregiver_id,
        render("being_covered", await _language(conn, caregiver_id),
               name=await _name(conn, caregiver_id), when=when),
        reason="Telling the caregiver their shift is being covered",
    )
    if no_show and shift.family_id is not None:
        # The family is already waiting, so they hear now, not only once it is settled.
        await gateway.notify(
            conn, tenant_id, shift.family_id,
            render("family_no_show", await _language(conn, shift.family_id), when=when),
            reason="The family is waiting, so they are told straight away",
        )
    await start_search(conn, tenant_id, shift.id,
                       NO_SHOW_SEARCH_SECONDS if no_show else SEARCH_SECONDS)


# --- helpers -----------------------------------------------------------------


async def _when(conn: AsyncConnection, shift_id: UUID) -> str:
    row = (
        await conn.execute(
            text(
                "SELECT s.starts_at, t.timezone FROM shifts s JOIN tenants t "
                "ON t.id = s.tenant_id WHERE s.id = :s"
            ),
            {"s": shift_id},
        )
    ).one()
    return router.when(row.starts_at, ZoneInfo(row.timezone))


async def _clashes(conn: AsyncConnection, person_id: UUID, shift: "_Shift") -> bool:
    """Does this person hold another shift overlapping this one, or too close to it?"""
    return (
        await conn.execute(
            text(f"SELECT EXISTS (SELECT 1 FROM shifts o WHERE o.caregiver_id = :p AND {CLASH})"),
            {"p": person_id, "shift": shift.id, "starts": shift.starts_at,
             "ends": shift.ends_at, "rest": REST_HOURS},
        )
    ).scalar_one()


class _Shift:
    def __init__(self, shift_id: UUID, row) -> None:
        self.id = shift_id
        self.status: str = row.status
        self.caregiver_id: UUID | None = row.caregiver_id
        self.cancelled_by: UUID | None = row.cancelled_by
        self.client_id: UUID = row.client_id
        self.client_name: str = row.client_name
        self.family_id: UUID | None = row.family_id
        self.starts_at: datetime = row.starts_at
        self.ends_at: datetime = row.ends_at
        self.search_wave: int = row.search_wave
        self.search_round: int = row.search_round
        self.gave_up_ids: list[UUID] = list(row.gave_up_ids)
        self.opened_because: str | None = row.opened_because
        self.confirmed_at: datetime | None = row.confirmed_at
        self.checked_in_at: datetime | None = row.checked_in_at
        self.checked_out_at: datetime | None = row.checked_out_at
        self.left_by: str | None = row.left_by
        self.booking: int = row.booking  # goes up each time the shift is given to someone
        self.pincode: str | None = row.pincode
        self.prefs: dict = from_json(row.prefs)
        self.area: str = self.prefs.get("area") or (row.pincode or "")
        self.zone = ZoneInfo(row.timezone)
        self.now: datetime = row.now


_SHIFT = """
    SELECT s.status, s.caregiver_id, s.cancelled_by, s.client_id, s.starts_at,
           s.ends_at, s.search_wave, s.search_round, s.gave_up_ids,
           s.opened_because, s.confirmed_at, s.checked_in_at, s.checked_out_at,
           s.left_by, s.booking,
           c.name AS client_name, c.family_id,
           c.pincode, c.prefs, t.timezone, tenant_now(s.tenant_id) AS now
    FROM shifts s
    JOIN clients c ON c.id = s.client_id
    JOIN tenants t ON t.id = s.tenant_id
    WHERE s.id = :s
"""


async def lock_shift(conn: AsyncConnection, shift_id: UUID) -> _Shift:
    row = (await conn.execute(text(_SHIFT + " FOR UPDATE OF s"), {"s": shift_id})).one()
    return _Shift(shift_id, row)


async def look_at_shift(conn: AsyncConnection, shift_id: UUID) -> _Shift:
    """The shift as it is now, with no lock. For showing, never for deciding."""
    return _Shift(shift_id, (await conn.execute(text(_SHIFT), {"s": shift_id})).one())


_WOULD_NOT_ASK = {
    "declined": "they said no",
    "conditional": "they said yes, with a condition",
    "sent": "they have been asked and have not answered yet",
    "expired": "they were asked in this search and did not answer",
    "withdrawn": "they were asked in this search and did not answer",
}


# Where a caregiver stands for an owner choosing by hand, best group first.
STANDINGS = ("The agent would ask them", "The agent would not ask them", "Cannot be assigned")


async def caregivers_for(conn: AsyncConnection, tenant_id: UUID, shift: _Shift) -> list[dict]:
    """Every caregiver, for an owner choosing one by hand (spec 004, 3.2), each
    with where they stand and one line on why: the agent would ask them, and
    why they rank where they do; the agent would not, and why not; or they
    cannot be assigned. Only a clash stops the owner (rule 15). The rest is the
    owner's call, because the owner may have settled it by phone."""
    need, candidates = await _candidates(conn, tenant_id, shift)
    names = {row.id: row.name for row in await conn.execute(
        text("SELECT id, name FROM people WHERE role = 'caregiver'"))}
    answered = {row.caregiver_id: row.status for row in await conn.execute(
        text("SELECT DISTINCT ON (caregiver_id) caregiver_id, status FROM offers "
             "WHERE shift_id = :s ORDER BY caregiver_id, round DESC, created_at DESC"),
        {"s": shift.id})}
    ranked = {row.candidate_id: (place, row.reason)
              for place, row in enumerate(rank(need, candidates))}
    rows = []
    for person in candidates:
        if person.busy:
            group, place = 2, 0
            line = f"holds a shift that overlaps this one or is within {REST_HOURS} hours of it"
        elif person.id in ranked:
            group, (place, line) = 0, ranked[person.id]
        else:
            if person.id == shift.cancelled_by:
                why = "they cancelled this shift"
            elif person.id in shift.gave_up_ids:
                why = "they gave this shift up, or did not turn up for it"
            else:
                why = _WOULD_NOT_ASK.get(answered.get(person.id, ""), excluded(need, person))
            group, place, line = 1, 0, why or "the agent has no reason on record"
        # Phone before id: ids are random, and a seeded run must repeat exactly.
        rows.append((group, place, names[person.id], person.tie_break, str(person.id), line))
    return [{"id": person_id, "name": name, "can_assign": group < 2,
             "standing": STANDINGS[group], "line": line[:1].upper() + line[1:]}
            for group, _, name, _, person_id, line in sorted(rows)]


async def _ranked(conn: AsyncConnection, tenant_id: UUID, shift: _Shift) -> list[Ranked]:
    """Everyone who may still be asked about this shift, best first."""
    need, candidates = await _candidates(conn, tenant_id, shift)
    return rank(need, candidates)


async def _candidates(conn: AsyncConnection, tenant_id: UUID,
                      shift: _Shift) -> tuple[Need, list[Candidate]]:
    """What the shift needs, and every caregiver with the facts ranking uses."""
    rows = await conn.execute(
        text(
            f"""
            SELECT p.id, p.language, p.pincode, p.attrs, p.phone,
                EXISTS (
                    SELECT 1 FROM shifts o WHERE o.caregiver_id = p.id AND {CLASH}
                ) AS busy,
                EXISTS (
                    SELECT 1 FROM shifts h
                    WHERE h.caregiver_id = p.id AND h.client_id = :client AND h.id <> :shift
                ) AS worked,
                (p.id = ANY(CAST(:gave_up AS uuid[]))
                 OR COALESCE(p.id = CAST(:previous AS uuid), false) OR EXISTS (
                    -- Asked already in this search, or gave an answer in an earlier
                    -- one. An offer that was withdrawn or ran out before they
                    -- answered does not count: they may be asked again (spec 004).
                    SELECT 1 FROM offers f WHERE f.shift_id = :shift AND f.caregiver_id = p.id
                      AND (f.round = :round OR f.status NOT IN ('withdrawn', 'expired'))
                )) AS involved,
                -- The owner has taken over their chat: no new offers (spec 004).
                EXISTS (
                    SELECT 1 FROM conversations h WHERE h.person_id = p.id AND h.human_control
                ) AS held
            FROM people p
            WHERE p.role = 'caregiver'
            """
        ),
        {"shift": shift.id, "starts": shift.starts_at, "ends": shift.ends_at,
         "client": shift.client_id, "gave_up": shift.gave_up_ids, "previous": shift.cancelled_by,
         "rest": REST_HOURS, "round": shift.search_round},
    )
    candidates = []
    for row in rows:
        attrs = from_json(row.attrs)
        candidates.append(Candidate(
            id=row.id, gender=attrs.get("gender", ""),
            shift_types=tuple(attrs.get("shift_types", ())),
            reliability=float(attrs.get("reliability", 0.5)), pincode=row.pincode,
            language=row.language, urgent_offers=bool(attrs.get("urgent_offers")),
            worked_with_client=row.worked, busy=row.busy, already_involved=row.involved,
            chat_held=row.held, tie_break=row.phone or "",
        ))
    family_language = "hinglish"
    if shift.family_id is not None:
        family_language = await _language(conn, shift.family_id)
    hour = shift.now.astimezone(shift.zone).hour
    need = Need(
        shift_type=router.shift_type(shift.starts_at, shift.zone),
        caregiver_gender=shift.prefs.get("caregiver_gender", "any"),
        pincode=shift.pincode, family_language=family_language,
        quiet_hours=hour >= QUIET_FROM_HOUR or hour < QUIET_UNTIL_HOUR,
    )
    return need, candidates


async def _close_offer(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID,
                       status: str) -> bool:
    """Close one open offer. Returns False if it was no longer open."""
    row = (
        await conn.execute(text("SELECT shift_id FROM offers WHERE id = :o"), {"o": offer_id})
    ).one()
    await lock_shift(conn, row.shift_id)
    closed = (
        await conn.execute(
            text(
                "UPDATE offers SET status = :status, closed_at = tenant_now(:t) "
                "WHERE id = :o AND status = 'sent' RETURNING caregiver_id"
            ),
            {"status": status, "t": tenant_id, "o": offer_id},
        )
    ).first()
    if closed is None:
        return False
    await events.record(
        conn, tenant_id, f"offer.{status}", subject_type="offer", subject_id=str(offer_id),
        reason="The caregiver said no" if status == "declined"
        else "The caregiver said yes, but with a condition",
        data={"shift_id": str(row.shift_id), "caregiver_id": str(closed.caregiver_id)},
    )
    return True


async def _close_other_offers(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                              status: str, template: str, reason: str) -> None:
    rows = (
        await conn.execute(
            text(
                # Everyone is told at the same moment, and messages queued at
                # the same moment go out in the order they were queued. So the
                # order is named, by what a seed fixes: an UPDATE hands its
                # rows back in the order they sit in the table, and the
                # database moves rows (spec 002, section 6).
                "WITH closed AS ("
                "UPDATE offers SET status = :status, closed_at = tenant_now(:t) "
                "WHERE shift_id = :s AND status = 'sent' RETURNING caregiver_id) "
                "SELECT closed.caregiver_id FROM closed "
                "JOIN people p ON p.id = closed.caregiver_id "
                "ORDER BY p.phone, closed.caregiver_id"
            ),
            {"status": status, "t": tenant_id, "s": shift_id},
        )
    ).all()
    when = await _when(conn, shift_id)
    for row in rows:
        await gateway.notify(
            conn, tenant_id, row.caregiver_id,
            render(template, await _language(conn, row.caregiver_id), when=when),
            reason=reason, not_if_just_said=True,
        )


async def _escalate_if_exhausted(conn: AsyncConnection, tenant_id: UUID,
                                 shift_id: UUID) -> None:
    """If nobody is still thinking it over and nobody is left to ask, stop."""
    shift = await lock_shift(conn, shift_id)
    if shift.status != "searching":
        return
    if (await conn.execute(text(OPEN_OFFERS), {"s": shift_id})).scalar_one() > 0:
        return
    if shift.search_wave >= len(WAVE_SIZES) or not await _ranked(conn, tenant_id, shift):
        await escalate(conn, tenant_id, shift_id, "Everyone who was asked has declined")


async def _offer_sent(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID) -> None:
    """Hook for the sandbox simulator; does nothing for a real agency."""
    from kinshift import sim

    await sim.on_offer_sent(conn, tenant_id, offer_id)


async def _set_unclear(conn: AsyncConnection, conversation_id: UUID, count: int) -> None:
    await conn.execute(
        text("UPDATE conversations SET unclear_count = :n WHERE id = :c"),
        {"n": count, "c": conversation_id},
    )


async def _language(conn: AsyncConnection, person_id: UUID) -> str:
    return (
        await conn.execute(text("SELECT language FROM people WHERE id = :p"), {"p": person_id})
    ).scalar_one()


async def _name(conn: AsyncConnection, person_id: UUID) -> str:
    return (
        await conn.execute(text("SELECT name FROM people WHERE id = :p"), {"p": person_id})
    ).scalar_one()
