"""What the owner's console shows (spec 004, sections 3.8 and 3.9).

Reading only. Everything the page needs to draw a case is worked out here: the
facts, the trail, and the list of what may be done to it right now. The page
shows that list and decides nothing itself (rule 14). To change anything the
page calls an action in `owner.py`, which checks again under the locks.
"""

from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import cases, enquiries, events, front_desk, gateway, owner, shift_monitor
from kinshift.db import from_json

# Who decided what, in the owner's words. The page shows these as they are.
SAID = {
    "sent": "Has not answered yet",
    "accepted": "Said yes",
    "declined": "Said no",
    "conditional": "Said yes, with a condition",
    "withdrawn": "Offer withdrawn before they answered",
    "expired": "Did not answer",
    # Was confirmed for the shift, then cancelled or did not turn up.
    "cancelled": "Said yes, then dropped out",
}

OPEN_SHOWN = 100
CLOSED_SHOWN = 10

_CASES = """
    SELECT k.id, k.kind, k.status, k.reason, k.outcome, k.notes, k.opened_at, k.closed_at,
           s.id AS shift_id, s.status AS shift_status, s.starts_at, s.ends_at,
           s.ends_at <= tenant_now(:t) AS ended,
           c.name AS client, COALESCE(c.prefs->>'area', c.pincode, '') AS area,
           b.name AS caregiver,
           p.id AS person_id, p.name AS person, p.role,
           EXISTS (SELECT 1 FROM conversations h
                   WHERE h.person_id = p.id AND h.human_control) AS held
    FROM cases k
    LEFT JOIN shifts s ON s.id = k.shift_id
    LEFT JOIN clients c ON c.id = s.client_id
    LEFT JOIN people b ON b.id = s.caregiver_id
    LEFT JOIN people p ON p.id = k.person_id
"""


async def list_cases(conn: AsyncConnection, tenant_id: UUID, state: str) -> list[dict]:
    """The inbox (newest first), or the last few settled cases."""
    order = ("WHERE k.status = 'closed' ORDER BY k.closed_at DESC, k.seq DESC LIMIT :n"
             if state == "closed" else
             "WHERE k.status = 'open' ORDER BY k.seq DESC LIMIT :n")
    rows = await conn.execute(
        text(_CASES + order),
        {"t": tenant_id, "n": CLOSED_SHOWN if state == "closed" else OPEN_SHOWN},
    )
    return [_case(row) for row in rows]


async def one_case(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> dict:
    row = (
        await conn.execute(text(_CASES + "WHERE k.id = :c"), {"t": tenant_id, "c": case_id})
    ).first()
    if row is None:
        raise cases.NotFound("There is no such case.")
    return _case(row)


async def case_in_full(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> dict:
    """One case with its trail, who was asked about its shift and what each
    said, and (while someone can still be assigned) every caregiver with one
    line on whether they can be."""
    case = await one_case(conn, tenant_id, case_id)
    shift_id = UUID(case["shift"]["id"]) if case["shift"] else None
    person_id = UUID(case["person"]["id"]) if case["person"] else None
    # A shift's case tells the shift's story; a chat's case tells the person's.
    trail = await events.about(conn, tenant_id, shift_id=shift_id,
                               person_id=None if shift_id else person_id)
    asked: list[dict] = []
    caregivers: list[dict] = []
    if shift_id is not None:
        rows = await conn.execute(
            text(
                "SELECT p.id, p.name, o.status, o.wave, o.round FROM offers o "
                "JOIN people p ON p.id = o.caregiver_id WHERE o.shift_id = :s "
                "ORDER BY o.round, o.wave, o.score DESC, p.name"
            ),
            {"s": shift_id},
        )
        asked = [{"id": str(r.id), "name": r.name, "said": SAID[r.status], "wave": r.wave,
                  "search": r.round} for r in rows]
    if "assign" in case["actions"]:
        caregivers = await shift_monitor.caregivers_for(
            conn, tenant_id, await shift_monitor.look_at_shift(conn, shift_id))
    # A chat's case is one person's story: naming them on every step is noise.
    names = await _with_names(conn, trail) if shift_id else [
        {**events.as_dict(event), "who": None} for event in trail]
    return {**case, "trail": names, "asked": asked, "caregivers": caregivers}


async def _with_names(conn: AsyncConnection, trail: list[events.Event]) -> list[dict]:
    """Each step as the API sends it, plus `who`: the person the step is about
    (the caregiver an offer went to, the person whose chat a message is in), or
    nothing for a step about the shift alone. Without it a trail reads
    "Caregiver said no" eight times and the owner cannot tell who."""
    def person_of(event: events.Event) -> str | None:
        found = event.data.get("caregiver_id") or event.data.get("person_id")
        return str(found) if found else None

    def chat_of(event: events.Event) -> str | None:
        found = event.data.get("conversation_id")
        return str(found) if found else None

    people = {person_of(e) for e in trail} - {None}
    chats = {chat_of(e) for e in trail} - {None}
    names: dict[str, str] = {}
    if people:
        rows = await conn.execute(
            text("SELECT id, name FROM people WHERE id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": sorted(people)},
        )
        names.update({str(r.id): r.name for r in rows})
    if chats:
        rows = await conn.execute(
            text("SELECT c.id, p.name FROM conversations c JOIN people p ON p.id = c.person_id "
                 "WHERE c.id = ANY(CAST(:ids AS uuid[]))"),
            {"ids": sorted(chats)},
        )
        names.update({str(r.id): r.name for r in rows})
    return [
        {**events.as_dict(e), "who": names.get(person_of(e) or "") or names.get(chat_of(e) or "")}
        for e in trail
    ]


async def chat(conn: AsyncConnection, person_id: UUID) -> dict:
    """Whose chat this is and who holds it. The console can open the chat of
    any caregiver or family member, with or without a case."""
    person = (
        await conn.execute(
            text("SELECT id, name, role FROM people WHERE id = :p "
                 "AND role IN ('caregiver', 'family', 'enquirer')"),
            {"p": person_id},
        )
    ).first()
    if person is None:
        raise cases.NotFound("There is no such person.")
    held = await gateway.held(conn, person_id)
    case_id = await cases.open_chat_case(conn, person_id)
    return {
        "person": {"id": str(person.id), "name": person.name, "role": person.role},
        **_chat_state(held), "case_id": str(case_id) if case_id else None,
    }


# --- enquiries (spec 005, section 3.10) ----------------------------------------

_ENQUIRIES = """
    SELECT e.id, e.stage, e.details, e.price_told, e.price_hours, e.offered, e.callback_at,
           e.handed_over_because, e.outcome, e.opened_at, e.closed_at,
           p.id AS person_id, p.name AS person,
           EXISTS (SELECT 1 FROM conversations h
                   WHERE h.person_id = p.id AND h.human_control) AS held
    FROM enquiries e JOIN people p ON p.id = e.person_id
"""


async def list_enquiries(conn: AsyncConnection, state: str) -> list[dict]:
    """Open enquiries (newest first), or the last few closed ones."""
    order = ("WHERE e.stage = 'closed' ORDER BY e.closed_at DESC, e.seq DESC LIMIT :n"
             if state == "closed" else
             "WHERE e.stage <> 'closed' ORDER BY e.seq DESC LIMIT :n")
    rows = await conn.execute(
        text(_ENQUIRIES + order), {"n": CLOSED_SHOWN if state == "closed" else OPEN_SHOWN})
    return [_enquiry(row) for row in rows]


async def one_enquiry(conn: AsyncConnection, enquiry_id: UUID) -> dict:
    row = (await conn.execute(text(_ENQUIRIES + "WHERE e.id = :id"), {"id": enquiry_id})).first()
    if row is None:
        raise cases.NotFound("There is no such enquiry.")
    return _enquiry(row)


async def enquiry_in_full(conn: AsyncConnection, tenant_id: UUID, enquiry_id: UUID) -> dict:
    """One enquiry with its trail: every step about this family, oldest first."""
    enquiry = await one_enquiry(conn, enquiry_id)
    trail = await events.about(conn, tenant_id, person_id=UUID(enquiry["person"]["id"]))
    # It is one family's story: naming them on every step is noise.
    return {**enquiry, "trail": [{**events.as_dict(event), "who": None} for event in trail]}


async def desk_facts(conn: AsyncConnection, tenant_id: UUID) -> dict:
    """The agency's facts as the screen shows them: sentences, not numbers to
    format. They are invented in a sandbox, and the screen says so."""
    row = (
        await conn.execute(text("SELECT settings, timezone FROM tenants WHERE id = :t"),
                           {"t": tenant_id})
    ).one()
    facts = front_desk.facts_from(from_json(row.settings), row.timezone)

    def hour(of_day: int) -> str:
        return f"{of_day % 12 or 12} {'am' if of_day < 12 else 'pm'}"

    return {
        "rate_card": [enquiries.rate_line(hours, facts.rate_card[hours])
                      for hours in enquiries.HOURS if hours in facts.rate_card],
        "office_hours": f"{hour(facts.opens)} to {hour(facts.closes)}",
        "areas": list(facts.areas),
    }


def _enquiry(row: Any) -> dict:
    details = from_json(row.details)
    price = None
    if row.price_told is not None and row.price_hours is not None:
        price = {"hours": row.price_hours, "amount": row.price_told,
                 "line": enquiries.rate_line(row.price_hours, row.price_told)}
    return {
        "id": str(row.id),
        "person": {"id": str(row.person_id), "name": row.person},
        "stage": row.stage,
        "details": details,
        # The needed details not yet known, in the order they are asked for.
        "missing": [detail for detail in enquiries.NEEDED if detail not in details],
        "price": price,
        "offered": from_json(row.offered),
        "callback_at": row.callback_at.isoformat() if row.callback_at else None,
        "handed_over_because": row.handed_over_because,
        "outcome": row.outcome,
        "opened_at": row.opened_at.isoformat(),
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "chat": {"person_id": str(row.person_id), "name": row.person, **_chat_state(row.held)},
        "actions": owner.allowed_for_enquiry(row.stage),
    }


async def actions_used(conn: AsyncConnection) -> int:
    return (
        await conn.execute(text("SELECT count(*) FROM events WHERE type = ANY(:types)"),
                           {"types": list(owner.ACTIONS)})
    ).scalar_one()


async def messages_used(conn: AsyncConnection) -> int:
    return (
        await conn.execute(text("SELECT count(*) FROM messages WHERE by_owner"))
    ).scalar_one()


def _chat_state(held: bool) -> dict[str, bool]:
    # Exactly one of the two is possible: the agent and the owner never both
    # talk to one person.
    return {"held": held, "can_take_over": not held, "can_write": held}


def _case(row: Any) -> dict:
    notes = from_json(row.notes)
    if row.kind == "condition":
        words = notes[0]["messages"] if notes else []
    else:
        words = next((n["messages"] for n in reversed(notes) if n["messages"]), [])
    return {
        "id": str(row.id),
        "kind": row.kind,
        "status": row.status,
        "reason": row.reason,
        "outcome": row.outcome,
        "opened_at": row.opened_at.isoformat(),
        "closed_at": row.closed_at.isoformat() if row.closed_at else None,
        "shift": None if row.shift_id is None else {
            "id": str(row.shift_id), "client": row.client, "area": row.area,
            "starts_at": row.starts_at.isoformat(), "ends_at": row.ends_at.isoformat(),
            "status": row.shift_status, "ended": row.ended, "caregiver": row.caregiver,
        },
        "person": None if row.person_id is None else {
            "id": str(row.person_id), "name": row.person, "role": row.role,
        },
        "words": words,
        "notes": notes,
        "chat": None if row.person_id is None else {
            "person_id": str(row.person_id), "name": row.person, **_chat_state(row.held),
        },
        "actions": owner.allowed(
            row.kind, is_open=row.status == "open", shift_status=row.shift_status,
            ended=bool(row.ended), held=row.held,
        ),
    }
