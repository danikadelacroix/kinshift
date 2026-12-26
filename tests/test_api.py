"""End to end through the HTTP API: the week-1 goal.

A chat message goes in and shows up on the timeline, along with every step the
system took because of it.
"""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import text

from kinshift import handlers
from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.llm import RuleBasedReader
from kinshift.worker import Worker

# The worker is driven by hand in tests, and the pause for follow-ups is short.
SETTINGS = Settings(inline_worker=False, debounce_seconds=0.05)


@pytest.fixture
async def visitor(db: Database) -> AsyncIterator[httpx.AsyncClient]:
    """A browser with its own cookie jar."""
    app = create_app(db, SETTINGS)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def _start(client: httpx.AsyncClient, role: str = "family") -> tuple[UUID, str]:
    """Start a sandbox and pick someone to chat as. A family member has nothing
    open, so their message takes the simplest path through the system."""
    tenant_id = UUID((await client.post("/api/sandbox")).json()["tenant_id"])
    people = (await client.get("/api/people", params={"role": role})).json()
    return tenant_id, people[0]["id"]


async def _run(db: Database, tenant_id: UUID) -> None:
    await asyncio.sleep(0.2)  # the pause for follow-up messages passes
    plain, staged, on_failure = handlers.build(RuleBasedReader())
    await Worker(db, plain, staged=staged, on_failure=on_failure,
                 only_tenant=tenant_id).run_until_idle()


async def _send(
    client: httpx.AsyncClient, person_id: str, text: str, message_id: str | None = None
) -> httpx.Response:
    return await client.post(
        "/api/chat/messages",
        json={"person_id": person_id, "text": text,
              "client_message_id": message_id or str(uuid4())},
    )


async def test_nothing_works_before_a_sandbox_is_started(visitor: httpx.AsyncClient) -> None:
    assert (await visitor.get("/api/me")).status_code == 401
    assert (await visitor.get("/api/timeline")).status_code == 401


async def test_a_message_goes_in_and_every_step_shows_on_the_timeline(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id, person_id = await _start(visitor)

    response = await _send(visitor, person_id, "Aaj raat nahi aa paungi", message_id="browser-1")
    assert response.status_code == 202 and response.json()["duplicate"] is False
    retry = await _send(visitor, person_id, "Aaj raat nahi aa paungi", message_id="browser-1")
    assert retry.json()["duplicate"] is True, "a retried request is not saved twice"

    await _run(db, tenant_id)

    timeline = (await visitor.get("/api/timeline")).json()
    assert [event["type"] for event in timeline] == [
        "sandbox.created",
        "message.received",
        "message.duplicate",
        "conversation.read",
        # Spec 010: the first person listed is a client's family, and their
        # message is the coordinator's. It opens the owner's case, then speaks.
        "owner.notified",
        "case.opened",      # spec 004: "the owner is told" now opens a case as well
        "message.queued",
        "message.sent",
    ]
    assert all(event["reason"] for event in timeline if event["type"] == "conversation.read")

    chat = (await visitor.get("/api/chat/messages", params={"person_id": person_id})).json()
    assert [(m["direction"], m["status"]) for m in chat] == [("in", "processed"), ("out", "sent")]

    later = (await visitor.get("/api/timeline", params={"after": timeline[-1]["id"]})).json()
    assert later == []


async def test_one_visitor_cannot_see_or_touch_anothers_sandbox(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    _, person_id = await _start(visitor)
    await _send(visitor, person_id, "Haan")

    app = create_app(db, SETTINGS)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as stranger:
        await _start(stranger)
        theirs = [event["type"] for event in (await stranger.get("/api/timeline")).json()]
        assert theirs == ["sandbox.created"]
        assert (await _send(stranger, person_id, "hello")).status_code == 404


async def test_empty_or_huge_messages_are_rejected(visitor: httpx.AsyncClient) -> None:
    _, person_id = await _start(visitor)

    assert (await _send(visitor, person_id, "")).status_code == 422
    assert (await _send(visitor, person_id, "x" * 1001)).status_code == 422


async def test_the_demo_cancels_the_shift_it_names_when_its_caregiver_is_at_work_now(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    """Found by the clock: the suite passed all day and failed at 7:26 in the
    evening. From seven to eight, morning and evening, the next shift more
    than an hour away belongs to someone who is on a shift now. "Aaj nahi aa
    paungi" was read as being about the shift under way, which cannot be
    cancelled, so the button did nothing but call the owner. Here the
    caregiver is put at work whatever the hour."""
    tenant_id, _ = await _start(visitor)
    async with db.transaction(tenant_id) as conn:
        await conn.execute(text(
            """
            INSERT INTO shifts (id, tenant_id, client_id, caregiver_id, starts_at, ends_at,
                                status, checked_in_at)
            SELECT gen_random_uuid(), tenant_id, client_id, caregiver_id,
                   tenant_now(tenant_id) - interval '11 hours',
                   tenant_now(tenant_id) + interval '30 minutes',
                   'checked_in', tenant_now(tenant_id) - interval '11 hours'
            FROM shifts
            WHERE status = 'scheduled' AND caregiver_id IS NOT NULL
              AND starts_at > tenant_now(tenant_id) + interval '1 hour'
            ORDER BY starts_at, id LIMIT 1
            """))

    cancelled = (await visitor.post("/api/demo/cancel")).json()
    await _run(db, tenant_id)

    shift = next(s for s in (await visitor.get("/api/shifts")).json()
                 if s["id"] == cancelled["shift_id"])
    assert shift["status"] == "searching" and shift["caregiver"] is None
    types = [event["type"] for event in (await visitor.get("/api/timeline")).json()]
    assert "owner.notified" not in types, "nobody had to be called"


async def test_the_demo_button_cancels_a_shift_and_the_search_starts(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id, _ = await _start(visitor)
    before = (await visitor.get("/api/shifts")).json()
    assert before and {shift["status"] for shift in before} <= {"scheduled", "checked_in"}

    cancelled = (await visitor.post("/api/demo/cancel")).json()
    await _run(db, tenant_id)

    shift = next(s for s in (await visitor.get("/api/shifts")).json()
                 if s["id"] == cancelled["shift_id"])
    assert shift["status"] == "searching" and shift["caregiver"] is None
    assert 1 <= shift["open_offers"] <= 3
    types = [event["type"] for event in (await visitor.get("/api/timeline")).json()]
    assert "shift.cancelled" in types and "offer.sent" in types


async def test_a_sandbox_limits_model_calls_and_simulates_replies(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    from kinshift import tenants

    tenant_id, _ = await _start(visitor)
    async with db.transaction() as conn:
        settings = await tenants.settings(conn, tenant_id)
    assert settings["model_call_cap"] == 60 and settings["simulate_replies"] is True


async def test_the_no_show_button_adds_a_shift_whose_caregiver_never_arrives(
    db: Database, visitor: httpx.AsyncClient
) -> None:
    tenant_id, _ = await _start(visitor)

    added = (await visitor.post("/api/demo/no-show")).json()

    shift = next(s for s in (await visitor.get("/api/shifts")).json()
                 if s["id"] == added["shift_id"])
    assert shift["status"] == "confirmed" and shift["caregiver"]

    # Forty sandbox minutes later: the start has passed and nobody has arrived.
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET clock_epoch_virtual = clock_epoch_virtual "
                 "+ interval '40 minutes' WHERE id = :t"), {"t": tenant_id})
    await _run(db, tenant_id)

    shift = next(s for s in (await visitor.get("/api/shifts")).json()
                 if s["id"] == added["shift_id"])
    # Still looking, or a simulated replacement has already said yes (and even arrived).
    assert shift["status"] in ("searching", "confirmed", "checked_in")
    assert shift["caregiver"] != added["caregiver"]
    events_seen = (await visitor.get("/api/timeline")).json()
    opened = [e for e in events_seen if e["type"] == "shift.opened"]
    assert opened and "not arrived" in opened[0]["reason"]
    assert any(e["type"] == "message.queued" and "family" in (e["reason"] or "").lower()
               for e in events_seen)
