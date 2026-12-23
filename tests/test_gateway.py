"""Messages in, replies out: duplicates, follow-ups and takeover."""

import asyncio
from uuid import UUID, uuid4

from sqlalchemy import text

from kinshift import clock, events, gateway, handlers
from kinshift.db import Database
from kinshift.llm import ScriptedReader
from kinshift.worker import Worker


def _worker(db: Database, tenant: UUID) -> Worker:
    # These people have nothing open, so the reader is never asked.
    plain, staged, on_failure = handlers.build(ScriptedReader([]))
    return Worker(db, plain, staged=staged, on_failure=on_failure, only_tenant=tenant)


async def _caregiver(db: Database, tenant: UUID) -> UUID:
    async with db.transaction(tenant) as conn:
        return (
            await conn.execute(
                text(
                    "INSERT INTO people (tenant_id, role, name) "
                    "VALUES (:t, 'caregiver', 'Sunita') RETURNING id"
                ),
                {"t": tenant},
            )
        ).scalar_one()


async def _say(db: Database, tenant: UUID, person: UUID, body: str, message_id: str | None = None):
    async with db.transaction(tenant) as conn:
        return await gateway.receive(
            conn,
            gateway.Inbound(
                tenant_id=tenant, person_id=person, channel="sim",
                external_conversation_id=str(person),
                external_message_id=message_id or str(uuid4()), body=body,
            ),
        )


async def _event_types(db: Database, tenant: UUID) -> list[str]:
    async with db.transaction(tenant) as conn:
        return [event.type for event in await events.list_after(conn, tenant)]


async def _messages(db: Database, tenant: UUID) -> list[tuple[str, str, str]]:
    async with db.transaction(tenant) as conn:
        rows = await conn.execute(text("SELECT direction, status, body FROM messages ORDER BY id"))
        return [tuple(row) for row in rows]


async def test_a_repeated_delivery_is_saved_once(db: Database, tenant: UUID) -> None:
    person = await _caregiver(db, tenant)

    assert await _say(db, tenant, person, "Haan", message_id="wamid-1") is not None
    assert await _say(db, tenant, person, "Haan", message_id="wamid-1") is None

    assert await _event_types(db, tenant) == ["message.received", "message.duplicate"]


async def test_follow_up_messages_are_read_together(db: Database, tenant: UUID) -> None:
    person = await _caregiver(db, tenant)
    worker = _worker(db, tenant)

    await _say(db, tenant, person, "Haan")
    assert await worker.run_until_idle() == 0, "the chat is not read while more may be coming"
    await _say(db, tenant, person, "par 9 baje ke baad")

    await worker.run_until_idle(advance_clock=True)

    assert await _event_types(db, tenant) == [
        "message.received",
        "message.received",
        "conversation.read",
        "message.queued",
        "owner.notified",
        "case.opened",      # spec 004: "the owner is told" now opens a case as well
        "message.sent",
    ]
    async with db.transaction(tenant) as conn:
        read = [e for e in await events.list_after(conn, tenant) if e.type == "conversation.read"]
    assert read[0].data["count"] == 2, "both messages were read in one go"
    assert [(d, s) for d, s, _ in await _messages(db, tenant)] == [
        ("in", "processed"), ("in", "processed"), ("out", "sent"),
    ]


async def test_reply_is_cancelled_if_a_person_took_over_the_chat(
    db: Database, tenant: UUID
) -> None:
    person = await _caregiver(db, tenant)
    await _say(db, tenant, person, "Aaj nahi aa paungi")
    worker = _worker(db, tenant)

    # Read the chat (which queues a reply), then the owner takes over before it is sent.
    async with db.transaction() as conn:
        await clock.advance(conn, tenant, 10)
    assert await worker.run_once() is True
    async with db.transaction(tenant) as conn:
        await conn.execute(text("UPDATE conversations SET human_control = true"))

    await worker.run_until_idle()

    assert (await _messages(db, tenant))[-1][:2] == ("out", "cancelled")
    assert (await _event_types(db, tenant))[-1] == "message.cancelled"


async def test_two_first_messages_to_someone_at_the_same_moment_share_one_chat(
    db: Database, tenant: UUID
) -> None:
    """Seen in a simulated day with an owner: two decisions each had something
    to tell a caregiver nobody had written to before, and each tried to open
    their chat. The second failed and had to be run again."""
    person = await _caregiver(db, tenant)

    async def tell(body: str) -> None:
        async with db.transaction(tenant) as conn:
            await gateway.notify(conn, tenant, person, body, reason="First contact")
            await asyncio.sleep(0.2)   # still open while the other one starts

    await asyncio.gather(tell("Namaste"), tell("Ek shift khaali hai"))

    async with db.transaction(tenant) as conn:
        chats = (await conn.execute(text("SELECT count(*) FROM conversations"))).scalar_one()
        queued = (await conn.execute(
            text("SELECT count(*) FROM messages WHERE direction = 'out'"))).scalar_one()
    assert (chats, queued) == (1, 2)
