"""A small job queue in Postgres.

Jobs live in the same database as everything else, so a decision and the work it
triggers are saved in one transaction: either both happen or neither does. A
Redis queue could not promise that.

Three things the queue guarantees:

1. A job is handed to one worker at a time (FOR UPDATE SKIP LOCKED).
2. If a worker dies mid-job, the job is handed out again after a timeout.
3. Jobs that share a `lock_key` run one at a time, oldest first. That is how one
   person's messages stay in order.

Timers are jobs with a `run_at`, measured on the tenant's own clock.
"""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift.db import from_json, to_json


@dataclass(frozen=True)
class Job:
    id: int
    tenant_id: UUID
    kind: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int


async def enqueue(
    conn: AsyncConnection,
    tenant_id: UUID,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    delay_seconds: float | None = None,
    lock_key: str | None = None,
    dedupe_key: str | None = None,
    max_attempts: int = 5,
) -> int:
    """Queue a job. Call this inside the transaction that made the job necessary.

    `delay_seconds` is measured on the tenant's clock. With a `dedupe_key`, a
    second call while the first job is still waiting does not add a job; it
    pushes the waiting job's time back. That is the "wait for follow-up
    messages" behaviour.
    """
    params: dict[str, Any] = {
        "t": tenant_id,
        "kind": kind,
        "payload": to_json(payload or {}),
        "lock_key": lock_key,
        "dedupe_key": dedupe_key,
        "max_attempts": max_attempts,
    }
    if delay_seconds is None:
        run_at = "NULL"
    else:
        run_at = "tenant_now(:t) + make_interval(secs => CAST(:delay AS double precision))"
        params["delay"] = delay_seconds
    return (
        await conn.execute(
            text(
                f"""
                INSERT INTO jobs (tenant_id, kind, payload, run_at, lock_key, dedupe_key,
                                  max_attempts)
                VALUES (:t, :kind, CAST(:payload AS jsonb), {run_at}, :lock_key, :dedupe_key,
                        :max_attempts)
                ON CONFLICT (tenant_id, dedupe_key)
                    WHERE status = 'queued' AND dedupe_key IS NOT NULL
                    DO UPDATE SET run_at = EXCLUDED.run_at, payload = EXCLUDED.payload
                RETURNING id
                """
            ),
            params,
        )
    ).scalar_one()


_CLAIM = text(
    """
    WITH candidate AS (
        SELECT j.id
        FROM jobs j
        WHERE (
                -- waiting, and its time has come on the tenant's clock
                (j.status = 'queued'
                 AND (j.run_at IS NULL OR j.run_at <= tenant_now(j.tenant_id)))
                -- or its worker went silent
                OR (j.status = 'running' AND j.locked_until < now())
              )
          AND (CAST(:only_tenant AS uuid) IS NULL OR j.tenant_id = CAST(:only_tenant AS uuid))
          AND (
                j.lock_key IS NULL
                OR NOT EXISTS (
                    SELECT 1
                    FROM jobs o
                    WHERE o.tenant_id = j.tenant_id
                      AND o.lock_key = j.lock_key
                      AND o.id <> j.id
                      AND (
                            -- another job with this key is being worked on
                            (o.status = 'running' AND o.locked_until >= now())
                            -- or an older one is ready and must go first
                            OR (o.id < j.id AND o.status = 'running')
                            OR (o.id < j.id AND o.status = 'queued'
                                AND (o.run_at IS NULL OR o.run_at <= tenant_now(o.tenant_id)))
                          )
                )
              )
        ORDER BY j.id
        LIMIT 1
        FOR UPDATE OF j SKIP LOCKED
    )
    UPDATE jobs
    SET status = 'running',
        attempts = jobs.attempts + 1,
        locked_until = now() + make_interval(secs => CAST(:visibility AS double precision))
    FROM candidate
    WHERE jobs.id = candidate.id
    RETURNING jobs.id, jobs.tenant_id, jobs.kind, jobs.payload, jobs.attempts, jobs.max_attempts
    """
)


async def claim(
    conn: AsyncConnection, *, visibility_seconds: float, only_tenant: UUID | None = None
) -> Job | None:
    """Take the oldest job that is ready, or return None."""
    row = (
        await conn.execute(
            _CLAIM, {"visibility": visibility_seconds, "only_tenant": only_tenant}
        )
    ).first()
    if row is None:
        return None
    return Job(row.id, row.tenant_id, row.kind, from_json(row.payload), row.attempts,
               row.max_attempts)


async def mark_done(conn: AsyncConnection, job_id: int) -> None:
    await conn.execute(
        text(
            "UPDATE jobs SET status = 'done', locked_until = NULL, finished_at = now() "
            "WHERE id = :id"
        ),
        {"id": job_id},
    )


async def mark_failed(conn: AsyncConnection, job_id: int, error: str) -> None:
    await conn.execute(
        text(
            "UPDATE jobs SET status = 'failed', locked_until = NULL, finished_at = now(), "
            "last_error = :error WHERE id = :id"
        ),
        {"id": job_id, "error": error[:2000]},
    )


async def mark_retry(conn: AsyncConnection, job_id: int, error: str, backoff_seconds: float) -> str:
    """Put a failed job back in the queue, or give up if it has run out of attempts.

    `backoff_seconds` is in real seconds and is stretched to the tenant's clock.
    Returns the job's new status.
    """
    status = (
        await conn.execute(
            text(
                """
                UPDATE jobs SET
                    status = CASE
                        WHEN attempts >= max_attempts THEN 'failed'
                        -- a newer job for the same thing is already waiting; let it take over
                        WHEN dedupe_key IS NOT NULL AND EXISTS (
                            SELECT 1 FROM jobs q
                            WHERE q.tenant_id = jobs.tenant_id
                              AND q.dedupe_key = jobs.dedupe_key
                              AND q.status = 'queued' AND q.id <> jobs.id
                        ) THEN 'done'
                        ELSE 'queued'
                    END,
                    last_error = :error,
                    locked_until = NULL,
                    run_at = tenant_now(tenant_id) + make_interval(
                        secs => CAST(:backoff AS double precision) * (
                            SELECT CASE clock_mode WHEN 'scaled' THEN clock_scale ELSE 1 END
                            FROM tenants WHERE tenants.id = jobs.tenant_id)),
                    finished_at = CASE WHEN attempts >= max_attempts THEN now() ELSE NULL END
                WHERE id = :id
                RETURNING status
                """
            ),
            {"id": job_id, "error": error[:2000], "backoff": backoff_seconds},
        )
    ).scalar_one_or_none()
    return status or "gone"
