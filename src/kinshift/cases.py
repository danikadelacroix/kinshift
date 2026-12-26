"""Cases: the things waiting for the owner (spec 004, section 3.1).

The timeline is the record of what happened. A case is one thing that is still
waiting for a person: a shift nobody covered, a "yes, but", a chat that
needs a human, or something said about a visit (a care case, spec 010). Each
is opened in the same transaction as the decision that caused it (rule 18), so
a case can never exist without its cause, or the cause without its case.

Locks: a shift's cases are touched only while that shift is locked, and a chat
case only while its person is locked. So the order everywhere is the person,
then the shift, then the case.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events
from kinshift.db import to_json


class Refused(Exception):
    """An owner's action that is not allowed now. Its message is a sentence for
    the owner. Nothing has been changed when it is raised (rule 16)."""


class NotFound(Refused):
    """There is no such case, or no such person, in this agency."""


# One moment in a case: when, why, and the person's own words if there were any.
NOTE = """
    jsonb_build_array(jsonb_build_object(
        'at', tenant_now(:t), 'reason', CAST(:reason AS text),
        'messages', CAST(:messages AS jsonb)))
"""


async def open_for_shift(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                         reason: str) -> UUID:
    """A shift has been handed to the owner. The caller holds the shift's lock."""
    case_id = (
        await conn.execute(
            text(
                f"""
                INSERT INTO cases (tenant_id, kind, shift_id, reason, notes, opened_at)
                VALUES (:t, 'uncovered_shift', :s, :reason, {NOTE}, tenant_now(:t))
                RETURNING id
                """
            ),
            {"t": tenant_id, "s": shift_id, "reason": reason, "messages": "[]"},
        )
    ).scalar_one()
    await _opened(conn, tenant_id, case_id, reason,
                  {"kind": "uncovered_shift", "shift_id": str(shift_id)})
    await _tell_simulated_owner(conn, tenant_id, case_id, "uncovered_shift", shift_id, None)
    return case_id


async def open_for_condition(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                             offer_id: UUID, person_id: UUID, words: list[str]) -> UUID:
    """A caregiver said "yes, but". The caller holds the shift's lock."""
    reason = "Said yes, but with a condition"
    case_id = (
        await conn.execute(
            text(
                f"""
                INSERT INTO cases (tenant_id, kind, shift_id, offer_id, person_id, reason,
                                   notes, opened_at)
                VALUES (:t, 'condition', :s, :o, :p, :reason, {NOTE}, tenant_now(:t))
                RETURNING id
                """
            ),
            {"t": tenant_id, "s": shift_id, "o": offer_id, "p": person_id, "reason": reason,
             "messages": to_json(words)},
        )
    ).scalar_one()
    await _opened(conn, tenant_id, case_id, reason,
                  {"kind": "condition", "shift_id": str(shift_id),
                   "person_id": str(person_id), "messages": words})
    await _tell_simulated_owner(conn, tenant_id, case_id, "condition", shift_id, person_id)
    return case_id


async def note_chat(conn: AsyncConnection, tenant_id: UUID, person_id: UUID, reason: str,
                    messages: list[str]) -> UUID:
    """Something in this person's chat needs the owner. Opens their chat case,
    or adds to the one already open. The caller holds the person's lock, which
    is what makes "look, then add or open" safe."""
    values = {"t": tenant_id, "p": person_id, "reason": reason, "messages": to_json(messages)}
    case_id = (
        await conn.execute(
            text(
                f"""
                UPDATE cases SET notes = notes || {NOTE}
                WHERE kind = 'chat' AND status = 'open' AND person_id = :p
                RETURNING id
                """
            ),
            values,
        )
    ).scalar_one_or_none()
    data: dict[str, Any] = {"kind": "chat", "person_id": str(person_id), "messages": messages}
    if case_id is not None:
        await events.record(conn, tenant_id, "case.noted", subject_type="case",
                            subject_id=str(case_id), reason=reason, data=data)
        return case_id
    case_id = (
        await conn.execute(
            text(
                f"""
                INSERT INTO cases (tenant_id, kind, person_id, reason, notes, opened_at)
                VALUES (:t, 'chat', :p, :reason, {NOTE}, tenant_now(:t))
                RETURNING id
                """
            ),
            values,
        )
    ).scalar_one()
    await _opened(conn, tenant_id, case_id, reason, data)
    await _tell_simulated_owner(conn, tenant_id, case_id, "chat", None, person_id)
    return case_id


# A moment in a care case also says who wrote (spec 010, section 3.8).
CARE_NOTE = """
    jsonb_build_array(jsonb_build_object(
        'at', tenant_now(:t), 'reason', CAST(:reason AS text), 'by', CAST(:p AS text),
        'messages', CAST(:messages AS jsonb)))
"""


async def note_care(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID, person_id: UUID,
                    reason: str, messages: list[str], *,
                    message_ids: list[int] | None = None) -> UUID:
    """Something said about a visit needs the owner. Opens the shift's care
    case with the person's messages whole (rule 55), or adds a note to the one
    already open: a second problem about the same visit, from the caregiver
    or from the family, opens nothing. The caller holds the shift's lock,
    which is what makes "look, then add or open" safe."""
    values = {"t": tenant_id, "s": shift_id, "p": str(person_id), "reason": reason,
              "messages": to_json(messages)}
    data: dict[str, Any] = {"kind": "care", "shift_id": str(shift_id),
                            "person_id": str(person_id), "messages": messages}
    if message_ids is not None:
        # Which messages these were, so rule I31 can account for each one.
        data["message_ids"] = message_ids
    case_id = (
        await conn.execute(
            text(
                f"""
                UPDATE cases SET notes = notes || {CARE_NOTE}
                WHERE kind = 'care' AND status = 'open' AND shift_id = :s
                RETURNING id
                """
            ),
            values,
        )
    ).scalar_one_or_none()
    if case_id is not None:
        await events.record(conn, tenant_id, "case.noted", subject_type="case",
                            subject_id=str(case_id), reason=reason, data=data)
        return case_id
    case_id = (
        await conn.execute(
            text(
                f"""
                INSERT INTO cases (tenant_id, kind, shift_id, person_id, reason, notes, opened_at)
                VALUES (:t, 'care', :s, CAST(:p AS uuid), :reason, {CARE_NOTE}, tenant_now(:t))
                RETURNING id
                """
            ),
            values,
        )
    ).scalar_one()
    await _opened(conn, tenant_id, case_id, reason, data)
    await _tell_simulated_owner(conn, tenant_id, case_id, "care", shift_id, person_id)
    return case_id


async def find(conn: AsyncConnection, case_id: UUID):
    """The case as it is now, without locking it. Raises NotFound."""
    row = (
        await conn.execute(
            text("SELECT id, kind, status, shift_id, offer_id, person_id, reason "
                 "FROM cases WHERE id = :c"),
            {"c": case_id},
        )
    ).first()
    if row is None:
        raise NotFound("There is no such case.")
    return row


async def must_be_open(conn: AsyncConnection, case_id: UUID) -> None:
    """Lock the case and look at it again. Call this after taking the person's
    and the shift's locks: by then, anything that could close the case has
    either finished or is waiting behind us."""
    status = (
        await conn.execute(text("SELECT status FROM cases WHERE id = :c FOR UPDATE"),
                           {"c": case_id})
    ).scalar_one_or_none()
    if status != "open":
        raise Refused("This case is already closed.")


async def close(conn: AsyncConnection, tenant_id: UUID, case_id: UUID, outcome: str) -> bool:
    """Close a case, saying how it ended. False if it was already closed."""
    row = (
        await conn.execute(
            text(
                "UPDATE cases SET status = 'closed', outcome = :outcome, "
                "closed_at = tenant_now(:t) WHERE id = :c AND status = 'open' "
                "RETURNING kind, shift_id, person_id"
            ),
            {"t": tenant_id, "c": case_id, "outcome": outcome},
        )
    ).first()
    if row is None:
        return False
    await events.record(
        conn, tenant_id, "case.closed", subject_type="case", subject_id=str(case_id),
        reason=outcome,
        data={"kind": row.kind, "shift_id": str(row.shift_id) if row.shift_id else None,
              "person_id": str(row.person_id) if row.person_id else None},
    )
    return True


async def close_for_shift(conn: AsyncConnection, tenant_id: UUID, shift_id: UUID,
                          outcome: str) -> None:
    """Close the shift's open uncovered-shift case, if it has one."""
    case_id = (
        await conn.execute(
            text("SELECT id FROM cases WHERE kind = 'uncovered_shift' AND status = 'open' "
                 "AND shift_id = :s FOR UPDATE"),
            {"s": shift_id},
        )
    ).scalar_one_or_none()
    if case_id is not None:
        await close(conn, tenant_id, case_id, outcome)


async def open_chat_case(conn: AsyncConnection, person_id: UUID) -> UUID | None:
    return (
        await conn.execute(
            text("SELECT id FROM cases WHERE kind = 'chat' AND status = 'open' "
                 "AND person_id = :p"),
            {"p": person_id},
        )
    ).scalar_one_or_none()


async def _tell_simulated_owner(conn: AsyncConnection, tenant_id: UUID, case_id: UUID,
                                kind: str, shift_id: UUID | None,
                                person_id: UUID | None) -> None:
    """Hook for the scenario runner's owner; does nothing for a real agency."""
    from kinshift import sim_owner

    await sim_owner.on_case_opened(conn, tenant_id, case_id, kind, shift_id, person_id)


async def _opened(conn: AsyncConnection, tenant_id: UUID, case_id: UUID, reason: str,
                  data: dict[str, Any]) -> None:
    await events.record(conn, tenant_id, "case.opened", subject_type="case",
                        subject_id=str(case_id), reason=reason, data=data)
