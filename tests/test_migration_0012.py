"""Spec 011, check 324: migration 0012 only adds.

A second database in the tests' own Postgres is taken to migration 0011, given
a demo agency (people, clients, a week of visits in every state, their timers
and steps), and then taken to the newest migration. Every row of every table
that was there before must be the same afterwards, the one new column empty.

The larger check, on a database holding what weeks 5 to 8 leave behind, is
made by hand on a private Postgres with the simulations and is in the debrief.
"""

import os
import subprocess
import sys
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import make_url

from kinshift import seed, shift_monitor, tenants
from kinshift.db import Database, set_tenant

ROOT = Path(__file__).resolve().parents[1]
NAME = "kinshift_before_0012"
NEW_TABLES = {"visit_notes", "weekly_questions"}


def _migrate(url: str, to: str) -> None:
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", to], check=True,
                   capture_output=True, cwd=ROOT,
                   env={**os.environ, "KINSHIFT_MIGRATIONS_URL": url})


async def _tables(db: Database) -> list[str]:
    async with db.transaction() as conn:
        return sorted(row[0] for row in await conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
            "AND table_type = 'BASE TABLE' AND table_name <> 'alembic_version'")))


async def _rows(db: Database, tenant_id: UUID,
                tables: list[str]) -> dict[str, tuple[int, str]]:
    """How many rows each table holds, and one hash of all of them. The new
    column is left out of the hash and checked on its own. Read with the
    agency set: row-level security is forced, so it fences the owner too."""
    found = {}
    async with db.transaction(tenant_id) as conn:
        for table in tables:
            row = (await conn.execute(text(
                f"SELECT count(*), md5(coalesce(string_agg(line, '|' ORDER BY line), '')) "
                f"FROM (SELECT (to_jsonb(t) - 'left_by')::text AS line FROM {table} t) rows"
            ))).one()
            found[table] = (row[0], row[1])
    return found


async def test_check_324_migration_0012_keeps_every_row(database_urls: dict[str, str]) -> None:
    app = make_url(database_urls["app"])
    subprocess.run(
        ["psql", "-h", "localhost", "-p", str(app.port), "-U", "postgres", "-d", "postgres",
         "-q", "-v", "ON_ERROR_STOP=1", "-c", f"DROP DATABASE IF EXISTS {NAME}",
         "-c", f"CREATE DATABASE {NAME} OWNER kinshift_owner"],
        check=True, capture_output=True)
    owner_url = make_url(database_urls["owner"]).set(database=NAME)
    _migrate(owner_url.render_as_string(hide_password=False), "0011")
    db = Database(owner_url.render_as_string(hide_password=False), pooled=False)
    try:
        async with db.transaction() as conn:
            tenant_id = await tenants.create(conn, name="Before 0012", kind="test")
            await set_tenant(conn, tenant_id)
            made = await seed.seed_demo_agency(conn, tenant_id)
            await shift_monitor.schedule_shift_timers(conn, tenant_id)
        before_tables = await _tables(db)
        before = await _rows(db, tenant_id, before_tables)
        assert not NEW_TABLES & set(before_tables)
        assert before["shifts"][0] == made["shifts"] > 100
        assert before["people"][0] > 50 and before["jobs"][0] > 100

        _migrate(owner_url.render_as_string(hide_password=False), "head")

        assert set(await _tables(db)) == set(before_tables) | NEW_TABLES
        assert await _rows(db, tenant_id, before_tables) == before, "every row as it was"
        async with db.transaction(tenant_id) as conn:
            assert (await conn.execute(text(
                "SELECT count(*) FROM shifts WHERE left_by IS NOT NULL"))).scalar_one() == 0
            for table in sorted(NEW_TABLES):
                assert (await conn.execute(
                    text(f"SELECT count(*) FROM {table}"))).scalar_one() == 0
                assert (await conn.execute(text(
                    "SELECT count(*) FROM pg_policies WHERE tablename = :n "
                    "AND policyname = 'tenant_isolation'"), {"n": table})).scalar_one() == 1
                assert (await conn.execute(text(
                    "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class "
                    "WHERE relname = :n"), {"n": table})).scalar_one() is True
        # The comparison can see a change: one name altered is one hash altered.
        async with db.transaction(tenant_id) as conn:
            await conn.execute(text(
                "UPDATE people SET name = name || '!' WHERE id = (SELECT min(id::text)::uuid "
                "FROM people)"))
        after = await _rows(db, tenant_id, before_tables)
        assert [table for table in before_tables if after[table] != before[table]] == ["people"]
    finally:
        await db.dispose()
