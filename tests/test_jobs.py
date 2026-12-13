"""The job queue's three promises: one worker per job, retry after a crash,
and one-at-a-time ordering for jobs that share a lock key."""

import asyncio
from uuid import UUID

from sqlalchemy import text

from kinshift import clock, events, jobs
from kinshift.db import Database
from kinshift.worker import Worker


async def _job(db: Database, job_id: int):
    async with db.transaction() as conn:
        return (
            await conn.execute(
                text("SELECT status, attempts, last_error, run_at FROM jobs WHERE id = :id"),
                {"id": job_id},
            )
        ).one()


async def _enqueue(db: Database, tenant: UUID, kind: str = "work", **options) -> int:
    async with db.transaction(tenant) as conn:
        return await jobs.enqueue(conn, tenant, kind, **options)


async def test_two_workers_never_run_the_same_job(db: Database, tenant: UUID) -> None:
    ids = [await _enqueue(db, tenant, payload={"n": n}) for n in range(20)]
    ran: list[int] = []

    async def handler(conn, job) -> None:
        await asyncio.sleep(0.001)  # give the other worker a chance to collide
        ran.append(job.id)

    workers = [Worker(db, {"work": handler}, only_tenant=tenant) for _ in range(3)]
    await asyncio.gather(*(worker.run_until_idle() for worker in workers))

    assert sorted(ran) == ids


async def test_job_is_handed_out_again_after_its_worker_dies(db: Database, tenant: UUID) -> None:
    job_id = await _enqueue(db, tenant)
    worker = Worker(db, {}, only_tenant=tenant, visibility_seconds=60)

    first = await worker.claim()  # this worker now "dies": it never finishes the job
    assert first is not None and first.id == job_id
    assert await worker.claim() is None, "a job being worked on must not be claimed twice"

    async with db.transaction() as conn:  # the visibility timeout passes
        await conn.execute(
            text("UPDATE jobs SET locked_until = now() - interval '1 second' WHERE id = :id"),
            {"id": job_id},
        )

    second = await worker.claim()
    assert second is not None and second.id == job_id
    assert second.attempts == 2


async def test_failed_handler_leaves_no_trace_and_is_retried(db: Database, tenant: UUID) -> None:
    job_id = await _enqueue(db, tenant)
    calls = 0

    async def flaky(conn, job) -> None:
        nonlocal calls
        calls += 1
        await events.record(conn, job.tenant_id, "work.done")
        if calls == 1:
            raise RuntimeError("worker crashed after writing")

    worker = Worker(db, {"work": flaky}, only_tenant=tenant)

    assert await worker.run_once() is True
    async with db.transaction(tenant) as conn:
        assert await events.list_after(conn, tenant) == [], "the failed attempt was rolled back"
    row = await _job(db, job_id)
    assert row.status == "queued" and "crashed" in row.last_error

    assert await worker.run_once() is False, "the retry waits for its backoff"
    await worker.run_until_idle(advance_clock=True)

    async with db.transaction(tenant) as conn:
        recorded = await events.list_after(conn, tenant)
    assert [event.type for event in recorded] == ["work.done"], "the work happened exactly once"
    assert (await _job(db, job_id)).status == "done"


async def test_job_gives_up_after_max_attempts(db: Database, tenant: UUID) -> None:
    job_id = await _enqueue(db, tenant, max_attempts=2)
    calls = 0

    async def always_fails(conn, job) -> None:
        nonlocal calls
        calls += 1
        raise RuntimeError("no")

    worker = Worker(db, {"work": always_fails}, only_tenant=tenant)
    await worker.run_until_idle(advance_clock=True)

    assert calls == 2
    assert (await _job(db, job_id)).status == "failed"


async def test_unknown_job_kind_fails_loudly_not_silently(db: Database, tenant: UUID) -> None:
    job_id = await _enqueue(db, tenant, kind="nobody-handles-this", max_attempts=1)
    await Worker(db, {}, only_tenant=tenant).run_until_idle(advance_clock=True)

    row = await _job(db, job_id)
    assert row.status == "failed" and "no handler" in row.last_error


async def test_jobs_with_one_lock_key_run_one_at_a_time_in_order(
    db: Database, tenant: UUID
) -> None:
    first = await _enqueue(db, tenant, lock_key="chat:1")
    second = await _enqueue(db, tenant, lock_key="chat:1")
    other = await _enqueue(db, tenant, lock_key="chat:2")
    worker = Worker(db, {}, only_tenant=tenant)

    claimed = await worker.claim()
    assert claimed.id == first
    # The second job for chat 1 must wait, but chat 2 is free to go.
    assert (await worker.claim()).id == other
    assert await worker.claim() is None

    async with db.transaction() as conn:
        await jobs.mark_done(conn, first)
    assert (await worker.claim()).id == second


async def test_timer_waits_for_the_tenant_clock(db: Database, tenant: UUID) -> None:
    job_id = await _enqueue(db, tenant, delay_seconds=600)
    worker = Worker(db, {}, only_tenant=tenant)

    assert await worker.claim() is None
    async with db.transaction() as conn:
        await clock.advance(conn, tenant, 599)
    assert await worker.claim() is None
    async with db.transaction() as conn:
        await clock.advance(conn, tenant, 1)
    assert (await worker.claim()).id == job_id


async def test_dedupe_key_pushes_the_waiting_job_back(db: Database, tenant: UUID) -> None:
    first = await _enqueue(db, tenant, delay_seconds=5, dedupe_key="read:1")
    before = (await _job(db, first)).run_at

    async with db.transaction() as conn:
        await clock.advance(conn, tenant, 3)
    again = await _enqueue(db, tenant, delay_seconds=5, dedupe_key="read:1")

    assert again == first, "no second job was added"
    assert ((await _job(db, first)).run_at - before).total_seconds() == 3
