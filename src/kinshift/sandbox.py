"""Sandboxes: a private, short-lived copy of the demo agency for each visitor."""

import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from kinshift import (
    care_notes,
    care_weekly,
    coordinator,
    events,
    front_desk,
    jobs,
    recruiter,
    seed,
    shift_monitor,
    tenants,
)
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
                "sim_seed": secrets.randbelow(1_000_000),
                # Everyone confirms and arrives unless the visitor arranges otherwise.
                "sim_reliable": True,
                # The front desk's facts (spec 005, section 3.5): invented.
                **front_desk.DEMO_FACTS,
                # What the recruiter asks an applicant about (spec 008, section 3.2).
                **recruiter.DEMO_FACTS,
                # Half an hour's notice on a clock this fast would be gone
                # before a visitor had typed "1". Three real minutes instead.
                "callback_lead_seconds": max(
                    front_desk.CALLBACK_LEAD_SECONDS, front_desk.SANDBOX_LEAD_REAL_SECONDS * scale
                ),
                # After a visit its caregiver is asked how it went (spec 010).
                **coordinator.DEMO_FACTS,
                "care_reports": True,
                # An hour for the owner to read a care case is one real minute
                # on a clock this fast. Three real minutes instead.
                "care_family_line_seconds": max(
                    coordinator.FAMILY_LINE_SECONDS,
                    coordinator.SANDBOX_LINE_REAL_SECONDS * scale,
                ),
                # The note a family gets after a visit (spec 011). Half an
                # hour for the report is thirty real seconds here: two real
                # minutes instead, so a visitor can answer the three questions.
                "care_notes": True,
                "care_note_wait_seconds": max(
                    care_notes.NOTE_WAIT_SECONDS, care_notes.SANDBOX_WAIT_REAL_SECONDS * scale
                ),
                # The weekly question. A sandbox rarely lives a week of its
                # own clock, so the screen's demo call asks at once.
                **care_weekly.DEMO_FACTS,
                "care_weekly": True,
            },
            access_token=token,
            expires_at=datetime.now(UTC) + timedelta(seconds=settings.sandbox_ttl_seconds),
        )
        await set_tenant(conn, tenant_id)
        # Fewer clients than the full demo agency, so more caregivers are free.
        # With 25 clients only about three people could be asked about a night
        # shift, and most demo cancellations ended with the owner being told.
        counts = await seed.seed_demo_agency(conn, tenant_id, clients=16)
        await shift_monitor.schedule_shift_timers(conn, tenant_id)
        await care_weekly.start(conn, tenant_id)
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
