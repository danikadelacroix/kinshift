"""Tenant clocks, and the demo agency they are seeded with."""

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import clock, seed, tenants
from kinshift.db import Database


async def test_manual_clock_moves_only_when_told(db: Database, tenant: UUID) -> None:
    async with db.transaction() as conn:
        before = await clock.now(conn, tenant)
        assert await clock.now(conn, tenant) == before
        after = await clock.advance(conn, tenant, 90)
    assert after - before == timedelta(seconds=90)


async def test_scaled_clock_runs_fast(db: Database) -> None:
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name="Fast", kind="test", clock_mode="scaled", clock_scale=60
        )
        # Pretend the sandbox was created ten real seconds ago.
        await conn.execute(
            text("UPDATE tenants SET clock_epoch_real = now() - interval '10 seconds', "
                 "clock_epoch_virtual = now() - interval '10 seconds' WHERE id = :t"),
            {"t": tenant_id},
        )
        elapsed = (
            await conn.execute(
                text("SELECT extract(epoch FROM tenant_now(:t) - clock_epoch_virtual) "
                     "FROM tenants WHERE id = :t"),
                {"t": tenant_id},
            )
        ).scalar_one()
        await tenants.delete(conn, tenant_id)
    assert float(elapsed) == pytest.approx(600, abs=1), "ten real seconds are ten sandbox minutes"


async def test_a_real_clock_cannot_be_advanced(db: Database) -> None:
    async with db.transaction() as conn:
        tenant_id = await tenants.create(conn, name="Live agency", kind="test")
        with pytest.raises(ValueError):
            await clock.advance(conn, tenant_id, 60)
        await tenants.delete(conn, tenant_id)


async def test_demo_agency_is_complete_and_nobody_is_double_booked(
    db: Database, tenant: UUID
) -> None:
    async with db.transaction(tenant) as conn:
        counts = await seed.seed_demo_agency(conn, tenant)
        clashes = (
            await conn.execute(
                text(
                    """
                    SELECT count(*) FROM shifts a
                    JOIN shifts b ON a.caregiver_id = b.caregiver_id AND a.id < b.id
                        AND a.starts_at < b.ends_at AND b.starts_at < a.ends_at
                    """
                )
            )
        ).scalar_one()
        free = (
            await conn.execute(
                text(
                    "SELECT count(*) FROM people p WHERE role = 'caregiver' AND NOT EXISTS "
                    "(SELECT 1 FROM shifts s WHERE s.caregiver_id = p.id)"
                )
            )
        ).scalar_one()
        real_looking_phones = (
            await conn.execute(
                text("SELECT count(*) FROM people WHERE phone NOT LIKE '+91 00000 %'")
            )
        ).scalar_one()

    assert counts == {"caregivers": 40, "clients": 25, "shifts": 175}
    assert clashes == 0
    assert free == 15, "fifteen caregivers are free to cover cancellations"
    assert real_looking_phones == 0, "every phone number is obviously invented"
