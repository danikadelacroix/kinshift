"""Sandboxes: a private, short-lived copy of the demo agency for each visitor."""

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from kinshift import events, jobs, seed, tenants
from kinshift.config import Settings
from kinshift.db import Database, set_tenant


async def create(db: Database, settings: Settings) -> tuple[UUID, str]:
    """Create a sandbox and return its id and the secret token that opens it.

    The sandbox clock runs fast, so waits measured in "real seconds" (the pause
    for follow-up messages, the sandbox's own lifetime) are stretched by the
    same factor when they are stored.
    """
    token = secrets.token_urlsafe(32)
    scale = settings.sandbox_clock_scale
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn,
            name=seed.AGENCY_NAME,
            kind="sandbox",
            clock_mode="scaled",
            clock_scale=scale,
            settings={
                "debounce_seconds": settings.debounce_seconds * scale,
                "model_call_cap": settings.sandbox_model_call_cap,
                # There are no real caregivers in a sandbox, so replies are simulated.
                "simulate_replies": True,
            },
            access_token=token,
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.sandbox_ttl_seconds),
        )
        await set_tenant(conn, tenant_id)
        counts = await seed.seed_demo_agency(conn, tenant_id)
        await events.record(
            conn,
            tenant_id,
            "sandbox.created",
            reason="A private copy of the demo agency was made for this visitor",
            data=counts,
        )
        await jobs.enqueue(
            conn, tenant_id, "expire_sandbox", delay_seconds=settings.sandbox_ttl_seconds * scale
        )
    return tenant_id, token
