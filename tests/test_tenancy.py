"""One agency can never see another's data, enforced by Postgres itself."""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from kinshift import tenants
from kinshift.db import Database

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


@pytest.fixture
async def other_tenant(db: Database):
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name="Another agency", kind="test", clock_mode="manual", manual_now=START
        )
    yield tenant_id
    async with db.transaction() as conn:
        await tenants.delete(conn, tenant_id)


async def _add_person(db: Database, tenant: UUID, name: str) -> None:
    async with db.transaction(tenant) as conn:
        await conn.execute(
            text("INSERT INTO people (tenant_id, role, name) VALUES (:t, 'caregiver', :name)"),
            {"t": tenant, "name": name},
        )


async def test_a_tenant_sees_only_its_own_rows(
    db: Database, tenant: UUID, other_tenant: UUID
) -> None:
    await _add_person(db, tenant, "Sunita")
    await _add_person(db, other_tenant, "Rekha")

    async with db.transaction(tenant) as conn:
        names = (await conn.execute(text("SELECT name FROM people"))).scalars().all()
    assert names == ["Sunita"]


async def test_without_a_tenant_nothing_is_visible(db: Database, tenant: UUID) -> None:
    await _add_person(db, tenant, "Sunita")

    async with db.transaction() as conn:
        assert (await conn.execute(text("SELECT count(*) FROM people"))).scalar_one() == 0


async def test_writing_into_another_tenant_is_refused(
    db: Database, tenant: UUID, other_tenant: UUID
) -> None:
    with pytest.raises(DBAPIError, match="row-level security"):
        async with db.transaction(tenant) as conn:
            await conn.execute(
                text("INSERT INTO people (tenant_id, role, name) VALUES (:t, 'caregiver', 'X')"),
                {"t": other_tenant},
            )


async def test_the_app_role_cannot_bypass_the_rules(db: Database) -> None:
    async with db.transaction() as conn:
        role = (
            await conn.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            )
        ).one()
        owns_tables = (
            await conn.execute(
                text("SELECT count(*) FROM pg_tables WHERE tableowner = current_user")
            )
        ).scalar_one()
    assert (role.rolsuper, role.rolbypassrls, owns_tables) == (False, False, 0)
