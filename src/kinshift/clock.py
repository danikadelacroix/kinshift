"""Each tenant has its own clock.

- real:   a live agency. Time is wall-clock time.
- scaled: a public sandbox. Time runs `clock_scale` times faster, so a ten-minute
          wait takes ten seconds.
- manual: tests. Time stands still until the test moves it.

The clock lives in Postgres (the `tenant_now` function) so that the job queue
can ask "is this timer due?" in the same query that claims the job.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection


async def now(conn: AsyncConnection, tenant_id: UUID) -> datetime:
    return (await conn.execute(text("SELECT tenant_now(:t)"), {"t": tenant_id})).scalar_one()


async def advance(conn: AsyncConnection, tenant_id: UUID, seconds: float) -> datetime:
    """Move a manual clock forward. Refuses to touch real or scaled clocks."""
    row = (
        await conn.execute(
            text(
                """
                UPDATE tenants
                SET clock_manual_now = clock_manual_now
                    + make_interval(secs => CAST(:seconds AS double precision))
                WHERE id = :t AND clock_mode = 'manual'
                RETURNING clock_manual_now
                """
            ),
            {"t": tenant_id, "seconds": seconds},
        )
    ).first()
    if row is None:
        raise ValueError("Only a manual clock can be advanced")
    return row[0]


async def scale(conn: AsyncConnection, tenant_id: UUID) -> float:
    """How many tenant seconds pass per real second (1 for real and manual clocks)."""
    return (
        await conn.execute(
            text(
                "SELECT CASE clock_mode WHEN 'scaled' THEN clock_scale ELSE 1 END "
                "FROM tenants WHERE id = :t"
            ),
            {"t": tenant_id},
        )
    ).scalar_one()
