"""The shift monitor: refilling a cancelled shift (spec 001).

Everything here is ordinary code running inside one database transaction. No
model is called from this file. By the time these functions run, the reader's
answer has already been checked and turned into an intent; this code decides
what that intent is allowed to do.

Every function that changes a shift first locks its row, then looks at the
shift's state again before acting. That is what makes two replies arriving at
the same moment safe: the second one waits for the lock, and then sees a shift
that is already filled.
"""

from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import bindparam, text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, gateway, jobs, router
from kinshift.db import from_json
from kinshift.interpreter import Interpretation
from kinshift.ranking import Candidate, Need, Ranked, rank
from kinshift.router import OpenItem
from kinshift.templates import render

WAVE_SIZES = (3, 5, 10)
WAVE_WAIT_SECONDS = 10 * 60
SEARCH_SECONDS = 45 * 60
QUIET_FROM_HOUR, QUIET_UNTIL_HOUR = 22, 6
REST_HOURS = 8  # the least time off a caregiver must have between two shifts

OPEN_OFFERS = "SELECT count(*) FROM offers WHERE shift_id = :s AND status = 'sent'"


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
    closed_offer: bool,
    over_limit: bool,
) -> None:
    """Act on one person's new messages. `interpretation` is None when the
    model was not asked (nothing open, or the model-call limit was reached)."""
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
            conn, tenant_id, conversation_id, render(template, language, **values), reason=reason
        )

    async def tell_owner(reason: str) -> None:
        await events.record(
            conn, tenant_id, "owner.notified",
            subject_type="conversation", subject_id=str(conversation_id),
            reason=reason, data={"person_id": str(person_id), "messages": bodies},
        )

    if not items:
        if closed_offer:
            await reply("filled", "Replied about a shift that is no longer open")
        else:
            await reply("coordinator_will_reply", "Nothing is open for this person")
            await tell_owner("A message arrived from someone with nothing open")
        return
    if over_limit or interpretation is None:
        await reply("coordinator_will_reply", "The model-call limit was reached")
        await tell_owner("The model-call limit was reached, so this message was not read")
        return

    intent, item = interpretation.intent, interpretation.item
    if intent == "unclear" or item is None:
        asked_before = (
            await conn.execute(
                text("SELECT unclear_count FROM conversations WHERE id = :c FOR UPDATE"),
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
    elif intent == "accept":
        await accept_offer(conn, tenant_id, item.offer_id, person_id, reply)
    elif intent == "decline":
        await decline_offer(conn, tenant_id, item.offer_id)
    elif intent == "conditional":
        if await _close_offer(conn, tenant_id, item.offer_id, "conditional"):
            await reply("coordinator_will_reply", "Said yes, but with a condition")
            await tell_owner("A caregiver said yes with a condition; nobody was confirmed")
            await _escalate_if_exhausted(conn, tenant_id, item.shift_id)
        else:
            await reply("filled", "Replied about a shift that is no longer open")


# --- the search --------------------------------------------------------------


async def cancel_shift(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                       caregiver_id: UUID, reply) -> bool:
    shift = await _lock_shift(conn, shift_id)
    if shift.status not in ("scheduled", "confirmed") or shift.caregiver_id != caregiver_id:
        return False
    await conn.execute(
        text(
            "UPDATE shifts SET status = 'open', caregiver_id = NULL, cancelled_by = :p "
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


async def start_search(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID) -> None:
    shift = await _lock_shift(conn, shift_id)
    if shift.status != "open":
        return
    row = (
        await conn.execute(
            text(
                """
                UPDATE shifts SET status = 'searching', search_wave = 0,
                    search_deadline = LEAST(
                        tenant_now(:t) + make_interval(secs => :search), starts_at)
                WHERE id = :s
                RETURNING search_deadline,
                    extract(epoch FROM search_deadline - tenant_now(:t)) AS seconds_left
                """
            ),
            {"t": tenant_id, "s": shift_id, "search": SEARCH_SECONDS},
        )
    ).one()
    await events.record(
        conn, tenant_id, "shift.search_started", subject_type="shift",
        subject_id=str(shift_id),
        reason="Looking for a replacement, a few people at a time",
        data={"deadline": row.search_deadline.isoformat()},
    )
    await jobs.enqueue(conn, tenant_id, "search_deadline", {"shift_id": str(shift_id)},
                       delay_seconds=max(float(row.seconds_left), 0))
    await send_wave(conn, tenant_id, shift_id)


async def send_wave(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID) -> None:
    shift = await _lock_shift(conn, shift_id)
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
        offer_id = (
            await conn.execute(
                text(
                    """
                    INSERT INTO offers (tenant_id, shift_id, caregiver_id, wave, score, reason,
                                        created_at)
                    VALUES (:t, :s, :p, :w, :score, :reason, tenant_now(:t))
                    RETURNING id
                    """
                ),
                {"t": tenant_id, "s": shift_id, "p": person.candidate_id, "w": wave,
                 "score": person.score, "reason": person.reason},
            )
        ).scalar_one()
        await events.record(
            conn, tenant_id, "offer.sent", subject_type="offer", subject_id=str(offer_id),
            reason=f"Wave {wave}: {person.reason}",
            data={"shift_id": str(shift_id), "caregiver_id": str(person.candidate_id),
                  "wave": wave, "score": person.score},
        )
        await gateway.notify(
            conn, tenant_id, person.candidate_id,
            render("offer", await _language(conn, person.candidate_id),
                   name=await _name(conn, person.candidate_id),
                   when=router.when(shift.starts_at, shift.zone),
                   type=router.shift_type(shift.starts_at, shift.zone), area=shift.area),
            reason=f"Offering the shift (wave {wave})",
        )
        await _offer_sent(conn, tenant_id, offer_id)
    if wave < len(WAVE_SIZES):
        await jobs.enqueue(conn, tenant_id, "next_wave", {"shift_id": str(shift_id)},
                           delay_seconds=WAVE_WAIT_SECONDS)


async def accept_offer(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID,
                       caregiver_id: UUID, reply) -> None:
    shift_id = (
        await conn.execute(text("SELECT shift_id FROM offers WHERE id = :o"), {"o": offer_id})
    ).scalar_one()
    shift = await _lock_shift(conn, shift_id)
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
            await reply("filled", "Said yes after the shift was already filled or closed")
        return

    await conn.execute(
        text(
            "UPDATE offers SET status = 'accepted', closed_at = tenant_now(:t) WHERE id = :o"
        ),
        {"t": tenant_id, "o": offer_id},
    )
    await conn.execute(
        text("UPDATE shifts SET status = 'confirmed', caregiver_id = :p WHERE id = :s"),
        {"p": caregiver_id, "s": shift_id},
    )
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
            reason="Telling the family who is coming",
        )


async def decline_offer(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID) -> None:
    shift_id = (
        await conn.execute(text("SELECT shift_id FROM offers WHERE id = :o"), {"o": offer_id})
    ).scalar_one()
    if await _close_offer(conn, tenant_id, offer_id, "declined"):
        await _escalate_if_exhausted(conn, tenant_id, shift_id)


async def escalate(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID, reason: str) -> None:
    """Hand the shift to the owner, with the reason."""
    shift = await _lock_shift(conn, shift_id)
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


# --- helpers -----------------------------------------------------------------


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
        self.pincode: str | None = row.pincode
        self.prefs: dict = from_json(row.prefs)
        self.area: str = self.prefs.get("area") or (row.pincode or "")
        self.zone = ZoneInfo(row.timezone)
        self.now: datetime = row.now


async def _lock_shift(conn: AsyncConnection, shift_id: UUID) -> _Shift:
    row = (
        await conn.execute(
            text(
                """
                SELECT s.status, s.caregiver_id, s.cancelled_by, s.client_id, s.starts_at,
                       s.ends_at, s.search_wave, c.name AS client_name, c.family_id,
                       c.pincode, c.prefs, t.timezone, tenant_now(s.tenant_id) AS now
                FROM shifts s
                JOIN clients c ON c.id = s.client_id
                JOIN tenants t ON t.id = s.tenant_id
                WHERE s.id = :s
                FOR UPDATE OF s
                """
            ),
            {"s": shift_id},
        )
    ).one()
    return _Shift(shift_id, row)


async def _ranked(conn: AsyncConnection, tenant_id: UUID, shift: _Shift) -> list[Ranked]:
    """Everyone who may still be asked about this shift, best first."""
    rows = await conn.execute(
        text(
            """
            SELECT p.id, p.language, p.pincode, p.attrs,
                EXISTS (
                    SELECT 1 FROM shifts o
                    WHERE o.caregiver_id = p.id AND o.id <> :shift
                      AND o.status IN ('scheduled', 'confirmed', 'checked_in')
                      -- overlapping, or too close to leave time to rest
                      AND o.starts_at < CAST(:ends AS timestamptz) + make_interval(hours => :rest)
                      AND o.ends_at > CAST(:starts AS timestamptz) - make_interval(hours => :rest)
                ) AS busy,
                EXISTS (
                    SELECT 1 FROM shifts h
                    WHERE h.caregiver_id = p.id AND h.client_id = :client AND h.id <> :shift
                ) AS worked,
                (COALESCE(p.id = CAST(:cancelled_by AS uuid), false) OR EXISTS (
                    SELECT 1 FROM offers f WHERE f.shift_id = :shift AND f.caregiver_id = p.id
                )) AS involved
            FROM people p
            WHERE p.role = 'caregiver'
            """
        ),
        {"shift": shift.id, "starts": shift.starts_at, "ends": shift.ends_at,
         "client": shift.client_id, "cancelled_by": shift.cancelled_by, "rest": REST_HOURS},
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
    return rank(need, candidates)


async def _close_offer(conn: AsyncConnection, tenant_id: UUID, offer_id: UUID,
                       status: str) -> bool:
    """Close one open offer. Returns False if it was no longer open."""
    row = (
        await conn.execute(text("SELECT shift_id FROM offers WHERE id = :o"), {"o": offer_id})
    ).one()
    await _lock_shift(conn, row.shift_id)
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
                "UPDATE offers SET status = :status, closed_at = tenant_now(:t) "
                "WHERE shift_id = :s AND status = 'sent' RETURNING caregiver_id"
            ),
            {"status": status, "t": tenant_id, "s": shift_id},
        )
    ).all()
    for row in rows:
        await gateway.notify(
            conn, tenant_id, row.caregiver_id,
            render(template, await _language(conn, row.caregiver_id)), reason=reason,
        )


async def _escalate_if_exhausted(conn: AsyncConnection, tenant_id: UUID,
                                 shift_id: UUID) -> None:
    """If nobody is still thinking it over and nobody is left to ask, stop."""
    shift = await _lock_shift(conn, shift_id)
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
