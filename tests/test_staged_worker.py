"""Staged jobs: slow work (a model call) happens outside any transaction, then
the result is saved together with "job done"."""

from uuid import UUID

from kinshift import db as database
from kinshift import events, jobs
from kinshift.db import Database
from kinshift.worker import Worker


async def _status(db: Database, job_id: int) -> str:
    from sqlalchemy import text

    async with db.transaction() as conn:
        return (
            await conn.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id})
        ).scalar_one()


async def _enqueue(db: Database, tenant: UUID) -> int:
    async with db.transaction(tenant) as conn:
        return await jobs.enqueue(conn, tenant, "think")


async def test_check_11_the_slow_step_runs_with_no_transaction_open(
    db: Database, tenant: UUID
) -> None:
    job_id = await _enqueue(db, tenant)
    seen: dict[str, bool] = {}

    async def think(db_: Database, job):
        seen["during_prepare"] = database.in_transaction()

        async def apply(conn) -> None:
            seen["during_apply"] = database.in_transaction()
            await events.record(conn, job.tenant_id, "thought.saved")

        return apply

    await Worker(db, {}, staged={"think": think}, only_tenant=tenant).run_until_idle()

    assert seen == {"during_prepare": False, "during_apply": True}
    assert await _status(db, job_id) == "done"
    async with db.transaction(tenant) as conn:
        assert [e.type for e in await events.list_after(conn, tenant)] == ["thought.saved"]


async def test_a_failed_save_leaves_no_trace_and_the_job_is_retried(
    db: Database, tenant: UUID
) -> None:
    job_id = await _enqueue(db, tenant)
    attempts = 0

    async def think(db_: Database, job):
        async def apply(conn) -> None:
            nonlocal attempts
            attempts += 1
            await events.record(conn, job.tenant_id, "thought.saved")
            if attempts == 1:
                raise RuntimeError("died while saving")

        return apply

    await Worker(db, {}, staged={"think": think}, only_tenant=tenant).run_until_idle(
        advance_clock=True
    )

    assert attempts == 2 and await _status(db, job_id) == "done"
    async with db.transaction(tenant) as conn:
        assert len(await events.list_after(conn, tenant)) == 1, "saved exactly once"


async def test_a_staged_job_with_nothing_to_save_still_finishes(
    db: Database, tenant: UUID
) -> None:
    job_id = await _enqueue(db, tenant)

    async def think(db_: Database, job):
        return None

    await Worker(db, {}, staged={"think": think}, only_tenant=tenant).run_until_idle()
    assert await _status(db, job_id) == "done"
