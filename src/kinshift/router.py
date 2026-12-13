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

    own = await conn.execute(
        text(
            """
            SELECT id, starts_at FROM shifts
            WHERE caregiver_id = :p AND status IN ('scheduled', 'confirmed')
              AND starts_at > tenant_now(:t)
              AND starts_at <= tenant_now(:t) + make_interval(hours => :horizon)
            ORDER BY starts_at, id
            """
        ),
        {"p": person_id, "t": tenant_id, "horizon": OWN_SHIFT_HORIZON_HOURS},
    )
    for row in own:
        label = f"your shift: {shift_type(row.starts_at, zone)} shift, {when(row.starts_at, zone)}"
        items.append(OpenItem("own_shift", row.id, None, label))

    return items


async def recently_closed_offer(conn: AsyncConnection, person_id: UUID) -> bool:
    """True if this person was asked about a shift that has since been filled or
    closed. Lets a late "Haan" be answered with "already filled"."""
    return (
        await conn.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT 1 FROM offers
                    WHERE caregiver_id = :p AND status IN ('withdrawn', 'expired')
                )
                """
            ),
            {"p": person_id},
        )
    ).scalar_one()
