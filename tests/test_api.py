"""End to end through the HTTP API: the week-1 goal.

A chat message goes in and shows up on the timeline, along with every step the
system took because of it.
"""

import asyncio
from collections.abc import AsyncIterator
from uuid import UUID, uuid4

import httpx
import pytest

from kinshift.api.app import create_app
from kinshift.config import Settings
from kinshift.db import Database
from kinshift.handlers import HANDLERS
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


async def _start(client: httpx.AsyncClient) -> tuple[UUID, str]:
    tenant_id = UUID((await client.post("/api/sandbox")).json()["tenant_id"])
    caregivers = (await client.get("/api/people", params={"role": "caregiver"})).json()
    return tenant_id, caregivers[0]["id"]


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

    await asyncio.sleep(0.2)  # the pause for follow-up messages passes
    await Worker(db, HANDLERS, only_tenant=tenant_id).run_until_idle()

    timeline = (await visitor.get("/api/timeline")).json()
    assert [event["type"] for event in timeline] == [
        "sandbox.created",
        "message.received",
        "conversation.read",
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
