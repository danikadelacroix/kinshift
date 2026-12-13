"""The background worker: claims jobs and runs their handlers.

A handler runs inside one transaction, scoped to the job's tenant, and the job
is marked done in that same transaction. So a handler's database changes happen
exactly once: if the worker dies before the commit, nothing was saved and the
job is simply run again.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import jobs
from kinshift.db import Database
from kinshift.jobs import Job

log = logging.getLogger("kinshift.worker")

Handler = Callable[[AsyncConnection, Job], Awaitable[None]]

# A staged handler does its slow work first, with no transaction open (this is
# where a model is called), and returns the step that saves the result.
Apply = Callable[[AsyncConnection], Awaitable[None]]
StagedHandler = Callable[[Database, Job], Awaitable[Apply | None]]


class Worker:
    def __init__(
        self,
        db: Database,
        handlers: dict[str, Handler],
        *,
        staged: dict[str, StagedHandler] | None = None,
        visibility_seconds: float = 60.0,
        only_tenant: UUID | None = None,
    ) -> None:
        self.db = db
        self.handlers = handlers
        self.staged = staged or {}
        self.visibility_seconds = visibility_seconds
        self.only_tenant = only_tenant

    async def claim(self) -> Job | None:
        async with self.db.transaction() as conn:
            return await jobs.claim(
                conn, visibility_seconds=self.visibility_seconds, only_tenant=self.only_tenant
            )

    async def run_once(self) -> bool:
        """Run one job if any is ready. Returns False when there was nothing to do."""
        job = await self.claim()
        if job is None:
            return False

        if job.attempts > job.max_attempts:
            # Its worker kept dying mid-run. Stop handing it out.
            async with self.db.transaction() as conn:
                await jobs.mark_failed(conn, job.id, "worker died on every attempt")
            return True

        try:
            if job.kind in self.staged:
                apply = await self.staged[job.kind](self.db, job)
                async with self.db.transaction(job.tenant_id) as conn:
                    if apply is not None:
                        await apply(conn)
                    await jobs.mark_done(conn, job.id)
            else:
                handler = self.handlers.get(job.kind)
                if handler is None:
                    raise LookupError(f"no handler for job kind {job.kind!r}")
                async with self.db.transaction(job.tenant_id) as conn:
                    await handler(conn, job)
                    await jobs.mark_done(conn, job.id)
        except Exception as exc:  # the handler's transaction has been rolled back
            backoff = min(2.0**job.attempts, 60.0)
            async with self.db.transaction() as conn:
                status = await jobs.mark_retry(conn, job.id, repr(exc), backoff)
            log.warning("job %s (%s) failed, now %s: %r", job.id, job.kind, status, exc)
        return True

    async def run_until_idle(self, *, advance_clock: bool = False, max_jobs: int = 10_000) -> int:
        """Run jobs until none is ready. Returns how many ran.

        With `advance_clock`, a tenant on a manual clock is jumped forward to its
        next timer whenever the queue goes quiet. Tests and the simulator use this
        so that a ten-minute wait costs nothing.
        """
        ran = 0
        while ran < max_jobs:
            if await self.run_once():
                ran += 1
            elif not (advance_clock and await self._jump_to_next_timer()):
                break
        return ran

    async def run_forever(self, stop: asyncio.Event, poll_seconds: float = 0.5) -> None:
        while not stop.is_set():
            try:
                worked = await self.run_once()
            except Exception:
                log.exception("worker loop error")
                worked = False
            if not worked:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=poll_seconds)
                except TimeoutError:
                    pass

    async def _jump_to_next_timer(self) -> bool:
        if self.only_tenant is None:
            return False
        async with self.db.transaction() as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        UPDATE tenants t
                        SET clock_manual_now = upcoming.run_at
                        FROM (
                            SELECT min(run_at) AS run_at FROM jobs
                            WHERE tenant_id = :t AND status = 'queued' AND run_at IS NOT NULL
                        ) upcoming
                        WHERE t.id = :t AND t.clock_mode = 'manual'
                          AND upcoming.run_at > t.clock_manual_now
                        RETURNING t.id
                        """
                    ),
                    {"t": self.only_tenant},
                )
            ).first()
        return row is not None
