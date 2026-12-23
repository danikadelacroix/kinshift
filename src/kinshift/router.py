"""What does this person have open?

Before a message can be understood, the system needs to know what it could be
about. "Haan" means "yes, I'll cover that shift" only because an offer is
waiting. The router builds that list.

Each item is described to the reader by type and time only (rule 4): no names,
no phone numbers, no addresses.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

# How far ahead a caregiver's own shifts are listed as something they might cancel.
OWN_SHIFT_HORIZON_HOURS = 36


@dataclass(frozen=True)
class OpenItem:
    kind: str  # "offer" or "own_shift"
    shift_id: UUID
    offer_id: UUID | None
    label: str


def shift_type(starts_at: datetime, zone: ZoneInfo) -> str:
    hour = starts_at.astimezone(zone).hour
    return "night" if hour >= 18 or hour < 6 else "day"


def when(starts_at: datetime, zone: ZoneInfo) -> str:
    """A start time as people say it, for example "14 Dec, 8:00 pm"."""
    local = starts_at.astimezone(zone)
    hour = local.hour % 12 or 12
    return f"{local.day} {local:%b}, {hour}:{local.minute:02d} {'am' if local.hour < 12 else 'pm'}"


async def open_items(conn: AsyncConnection, tenant_id: UUID, person_id: UUID) -> list[OpenItem]:
    zone = ZoneInfo(
        (
            await conn.execute(text("SELECT timezone FROM tenants WHERE id = :t"), {"t": tenant_id})
        ).scalar_one()
    )
    items: list[OpenItem] = []

    offers = await conn.execute(
        text(
            """
            SELECT o.id, o.shift_id, s.starts_at
            FROM offers o JOIN shifts s ON s.id = o.shift_id
            WHERE o.caregiver_id = :p AND o.status = 'sent' AND s.status = 'searching'
            ORDER BY s.starts_at, o.id
            """
        ),
        {"p": person_id},
    )
    for row in offers:
        label = f"offer: {shift_type(row.starts_at, zone)} shift, {when(row.starts_at, zone)}"
        items.append(OpenItem("offer", row.shift_id, row.id, label))

    # Their own shifts, from 36 hours before the start until the end.
    own = await conn.execute(
        text(
            """
            SELECT id, starts_at, status, reminded_at, confirmed_at FROM shifts
            WHERE caregiver_id = :p AND status IN ('scheduled', 'confirmed', 'checked_in')
              AND ends_at > tenant_now(:t)
              AND starts_at <= tenant_now(:t) + make_interval(hours => :horizon)
            ORDER BY starts_at, id
            """
        ),
        {"p": person_id, "t": tenant_id, "horizon": OWN_SHIFT_HORIZON_HOURS},
    )
    for row in own:
        # 'confirmed' with no confirmation of their own: put there by the owner.
        waiting = (row.status in ("scheduled", "confirmed") and row.reminded_at
                   and not row.confirmed_at)
        note = " (reminder not yet answered)" if waiting else ""
        label = (f"your shift{note}: {shift_type(row.starts_at, zone)} shift, "
                 f"{when(row.starts_at, zone)}")
        items.append(OpenItem("own_shift", row.id, None, label))

    # A shift that was theirs until they went quiet or did not arrive. While it
    # is still being searched for, they can have it back; once someone else has
    # it, they are told so.
    taken_away = await conn.execute(
        text(
            """
            SELECT id, starts_at, status FROM shifts
            WHERE cancelled_by = :p AND opened_because IN ('no_confirmation', 'no_show')
              AND status IN ('searching', 'confirmed', 'checked_in')
              AND ends_at > tenant_now(:t)
            ORDER BY starts_at, id
            """
        ),
        {"p": person_id, "t": tenant_id},
    )
    for row in taken_away:
        note = "being covered" if row.status == "searching" else "now covered by someone else"
        label = (f"your earlier shift ({note}): {shift_type(row.starts_at, zone)} shift, "
                 f"{when(row.starts_at, zone)}")
        items.append(OpenItem("own_shift", row.id, None, label))

    return items


# How long after losing an offer a late "yes" is answered with "already filled".
CLOSED_OFFER_HOURS = 12


async def recently_closed_offer(conn: AsyncConnection, tenant_id: UUID,
                                person_id: UUID) -> str | None:
    """If this person was asked about a shift that has just been filled or closed,
    and the shift is not over yet, return when that shift starts. Lets a late
    "Haan" be answered with "already filled", without saying that to every
    message they ever send."""
    row = (
        await conn.execute(
            text(
                """
                SELECT s.starts_at, t.timezone
                FROM offers o JOIN shifts s ON s.id = o.shift_id
                JOIN tenants t ON t.id = s.tenant_id
                WHERE o.caregiver_id = :p AND o.status IN ('withdrawn', 'expired')
                  AND o.closed_at > tenant_now(:t) - make_interval(hours => :hours)
                  AND s.ends_at > tenant_now(:t)
                ORDER BY o.closed_at DESC LIMIT 1
                """
            ),
            {"p": person_id, "t": tenant_id, "hours": CLOSED_OFFER_HOURS},
        )
    ).first()
    return when(row.starts_at, ZoneInfo(row.timezone)) if row else None
