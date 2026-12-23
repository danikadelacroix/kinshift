"""Enquiries: a family that is not yet a client, and what it has told us (spec 005).

An enquiry is a row of its own. It belongs to one person and is in one stage:
collecting details, choosing a callback time, booked, handed to the owner, or
closed. A person has at most one that is not closed, and a callback time holds
at most one; the database keeps both (rule 25).

Locks: an enquiry is only ever touched while its person is locked, like a chat
case. So the order everywhere is still the person, then the shift, then the case.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events
from kinshift.cases import NotFound, Refused
from kinshift.db import from_json, to_json

# The values a detail may have. Anything else a reader returns is dropped.
HOURS = ("day", "night", "full")
WHO = ("father", "mother", "spouse", "self", "child", "other")
PREFERENCE = ("female", "male", "any")
# The four details an enquiry needs, in the order they are asked for.
NEEDED = ("hours", "area", "start", "who")
FLAGS = ("emergency", "medical", "price", "complaint")
LANGUAGES = ("hindi", "hinglish", "english")

OPEN_STAGES = ("collecting", "choosing", "booked", "handed_over")
# How a rate-card line is written, on the timeline and on the screen.
HOURS_WORDS = {"day": "Day, 12 hours", "night": "Night, 12 hours", "full": "24 hours"}

# A sandbox takes at most this many families made by the visitor (rule 27).
MAX_VISITOR_FAMILIES = 5
MAX_DEMO_FAMILIES = 3
# How many families of each kind one agency may have. A sandbox is a stranger's,
# so nothing a button makes is without a limit.
MAX_FAMILIES = {"visitor": MAX_VISITOR_FAMILIES, "demo": MAX_DEMO_FAMILIES}


class TooMany(Exception):
    """The sandbox already has as many new families as it may (rule 27)."""


@dataclass(frozen=True)
class Enquiry:
    """An enquiry as the deciding function sees it: no ids, no database."""

    stage: str = "collecting"
    details: Mapping[str, str] = field(default_factory=dict)
    asked: str | None = None
    asked_twice: bool = False
    preference_asked: bool = False
    price_hours: str | None = None
    offered: tuple[datetime, ...] = ()
    callback_at: datetime | None = None
    outcome: str | None = None


COLUMNS = (
    "id, seq, person_id, stage, details, asked, asked_twice, preference_asked, price_told, "
    "price_hours, offered, callback_at, handed_over_because, outcome, opened_at, closed_at"
)


def as_enquiry(row: Any) -> Enquiry:
    return Enquiry(
        stage=row.stage, details=dict(from_json(row.details)), asked=row.asked,
        asked_twice=row.asked_twice, preference_asked=row.preference_asked,
        price_hours=row.price_hours,
        offered=tuple(datetime.fromisoformat(time) for time in from_json(row.offered)),
        callback_at=row.callback_at, outcome=row.outcome,
    )


def rate_line(hours: str, amount: int) -> str:
    """One line of the rate card, as it is shown: "Night, 12 hours: ₹1,000 a day"."""
    return f"{HOURS_WORDS[hours]}: {rupees(amount)} a day"


def rupees(amount: int) -> str:
    return f"₹{amount:,}"


async def new_enquirer(conn: AsyncConnection, tenant_id: UUID, *, phone: str | None = None,
                       language: str = "hinglish", made_by: str | None = None):
    """Someone who has never written before. They have no name yet, so they are
    listed as "New family 1", "New family 2".

    `made_by` says where they came from: "visitor" (the sandbox's button),
    "demo" or "simulator". The first two have a limit per agency; past it this
    raises `TooMany`.

    The tenant's row is locked first, so two made at the same moment get
    different numbers and a limit cannot be passed by a double click.
    """
    await conn.execute(text("SELECT 1 FROM tenants WHERE id = :t FOR UPDATE"), {"t": tenant_id})
    counts = (
        await conn.execute(
            text("SELECT count(*) AS everyone, "
                 "count(*) FILTER (WHERE attrs ->> 'made_by' = :made_by) AS by_them "
                 "FROM people WHERE role = 'enquirer'"),
            {"made_by": made_by},
        )
    ).one()
    if made_by in MAX_FAMILIES and counts.by_them >= MAX_FAMILIES[made_by]:
        raise TooMany
    return (
        await conn.execute(
            text(
                "INSERT INTO people (tenant_id, role, name, phone, language, attrs) "
                "VALUES (:t, 'enquirer', :name, :phone, :language, CAST(:attrs AS jsonb)) "
                "RETURNING id, name"
            ),
            {"t": tenant_id, "name": f"New family {counts.everyone + 1}", "phone": phone,
             "language": language, "attrs": to_json({"made_by": made_by} if made_by else {})},
        )
    ).one()


async def open_for(conn: AsyncConnection, person_id: UUID):
    """This person's enquiry that is not closed, if they have one. The caller
    holds the person's lock when it means to change it."""
    return (
        await conn.execute(
            text(f"SELECT {COLUMNS} FROM enquiries WHERE person_id = :p AND stage <> 'closed'"),
            {"p": person_id},
        )
    ).first()


async def open_new(conn: AsyncConnection, tenant_id: UUID, person_id: UUID):
    """A first message from someone with no open enquiry. The caller holds the
    person's lock, which is what makes "look, then open" safe."""
    row = (
        await conn.execute(
            text(f"INSERT INTO enquiries (tenant_id, person_id, opened_at) "
                 f"VALUES (:t, :p, tenant_now(:t)) RETURNING {COLUMNS}"),
            {"t": tenant_id, "p": person_id},
        )
    ).one()
    await step(conn, tenant_id, row.id, person_id, "enquiry.opened",
               "Someone who is not yet a client wrote in")
    return row


async def save(conn: AsyncConnection, tenant_id: UUID, enquiry_id: UUID, enquiry: Enquiry, *,
               price_told: int | None = None, handed_over_because: str | None = None) -> None:
    """Write the enquiry as the deciding function left it. A unique-rule error
    here (rule 25) is the caller's to handle."""
    await conn.execute(
        text(
            """
            UPDATE enquiries SET stage = :stage, details = CAST(:details AS jsonb),
                asked = :asked, asked_twice = :asked_twice,
                preference_asked = :preference_asked, price_hours = :price_hours,
                price_told = COALESCE(CAST(:price_told AS integer), price_told),
                offered = CAST(:offered AS jsonb),
                callback_at = CAST(:callback_at AS timestamptz),
                handed_over_because = COALESCE(CAST(:because AS text), handed_over_because),
                outcome = :outcome,
                closed_at = CASE WHEN :stage = 'closed' THEN tenant_now(:t) END
            WHERE id = :id
            """
        ),
        {
            "t": tenant_id, "id": enquiry_id, "stage": enquiry.stage,
            "details": to_json(dict(enquiry.details)), "asked": enquiry.asked,
            "asked_twice": enquiry.asked_twice, "preference_asked": enquiry.preference_asked,
            "price_hours": enquiry.price_hours, "price_told": price_told,
            "offered": to_json([time.isoformat() for time in enquiry.offered]),
            "callback_at": enquiry.callback_at, "because": handed_over_because,
            "outcome": enquiry.outcome,
        },
    )


async def booked_times(conn: AsyncConnection, except_for: UUID | None = None
                       ) -> frozenset[datetime]:
    """Callback times that already hold an enquiry."""
    rows = await conn.execute(
        text("SELECT callback_at FROM enquiries WHERE callback_at IS NOT NULL "
             "AND stage <> 'closed' AND id IS DISTINCT FROM :id"),
        {"id": except_for},
    )
    return frozenset(row.callback_at for row in rows)


async def find(conn: AsyncConnection, enquiry_id: UUID):
    """The enquiry as it is now, without locking it. Raises NotFound."""
    row = (
        await conn.execute(text(f"SELECT {COLUMNS} FROM enquiries WHERE id = :id"),
                           {"id": enquiry_id})
    ).first()
    if row is None:
        raise NotFound("There is no such enquiry.")
    return row


async def close(conn: AsyncConnection, tenant_id: UUID, enquiry_id: UUID, outcome: str,
                reason: str) -> None:
    """Close an enquiry, saying how it ended. The caller holds the person's
    lock. Refused, with nothing changed, if it is already closed."""
    row = (
        await conn.execute(
            text(
                "UPDATE enquiries SET stage = 'closed', outcome = :outcome, asked = NULL, "
                "offered = '[]', closed_at = tenant_now(:t) "
                "WHERE id = :id AND stage <> 'closed' RETURNING person_id"
            ),
            {"t": tenant_id, "id": enquiry_id, "outcome": outcome},
        )
    ).first()
    if row is None:
        raise Refused("This enquiry is already closed.")
    await step(conn, tenant_id, enquiry_id, row.person_id, "enquiry.closed", reason,
               outcome=outcome)


async def step(conn: AsyncConnection, tenant_id: UUID, enquiry_id: UUID, person_id: UUID,
               type: str, reason: str, **data: Any) -> None:
    """One step of an enquiry on the timeline, with its reason."""
    await events.record(conn, tenant_id, type, subject_type="enquiry",
                        subject_id=str(enquiry_id), reason=reason,
                        data={"person_id": str(person_id), **data})
