"""The message gateway: the one door every message comes through.

Real people and simulated people use the same functions here, so the demo, the
tests and a real agency all exercise the same code.
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import events, jobs, tenants
from kinshift.db import to_json


@dataclass(frozen=True)
class Inbound:
    tenant_id: UUID
    person_id: UUID
    channel: str
    # The chat's id on that channel, and the message's id within it.
    external_conversation_id: str
    external_message_id: str
    body: str
    kind: str = "text"
    # Set only by the simulator: what the simulated person meant by this message.
    sim: dict | None = None


async def receive(conn: AsyncConnection, message: Inbound) -> int | None:
    """Save an incoming message and schedule the chat to be read.

    Returns the new message id, or None if this delivery was a repeat.

    The chat is not read straight away. People often send "Haan" and then
    "par 9 baje ke baad", so reading waits a few seconds, and every new message
    restarts that wait.
    """
    conversation_id = await _conversation(conn, message)

    message_id = (
        await conn.execute(
            text(
                """
                INSERT INTO messages (tenant_id, conversation_id, direction, kind, body,
                                      external_message_id, status, occurred_at, sim)
                VALUES (:t, :conversation, 'in', :kind, :body, :external, 'received',
                        tenant_now(:t), CAST(:sim AS jsonb))
                ON CONFLICT (conversation_id, external_message_id)
                    WHERE direction = 'in' AND external_message_id IS NOT NULL
                    DO NOTHING
                RETURNING id
                """
            ),
            {
                "t": message.tenant_id,
                "conversation": conversation_id,
                "kind": message.kind,
                "body": message.body,
                "external": message.external_message_id,
                "sim": to_json(message.sim) if message.sim else None,
            },
        )
    ).scalar_one_or_none()
    if message_id is None:
        await events.record(
            conn, message.tenant_id, "message.duplicate",
            subject_type="conversation", subject_id=str(conversation_id),
            reason="The channel delivered this message twice; the second copy was ignored",
        )
        return None

    await events.record(
        conn,
        message.tenant_id,
        "message.received",
        subject_type="message",
        subject_id=str(message_id),
        data={
            "conversation_id": str(conversation_id),
            "person_id": str(message.person_id),
            "channel": message.channel,
            "body": message.body,
        },
    )

    debounce = float((await tenants.settings(conn, message.tenant_id)).get("debounce_seconds", 0))
    await jobs.enqueue(
        conn,
        message.tenant_id,
        "read_conversation",
        {"conversation_id": str(conversation_id)},
        delay_seconds=debounce,
        lock_key=f"read:{conversation_id}",
        dedupe_key=f"read:{conversation_id}",
    )
    return message_id


async def queue_reply(
    conn: AsyncConnection, tenant_id: UUID, conversation_id: UUID, body: str, *, reason: str,
    not_if_just_said: bool = False,
) -> int | None:
    """Put a reply in the outbox.

    Call this inside the transaction that decided to reply. The reply is sent by
    a separate job after that transaction commits, so a decision and its message
    are saved together and neither can exist without the other.

    With `not_if_just_said`, the reply is dropped if this chat was sent exactly
    the same words within the last minute. Two parts of the system can each have
    a good reason to say "this shift is filled"; the person should hear it once.
    """
    if not_if_just_said:
        said = (
            await conn.execute(
                text(
                    "SELECT 1 FROM messages WHERE conversation_id = :c AND direction = 'out' "
                    "AND body = :body AND status <> 'cancelled' "
                    "AND occurred_at > tenant_now(:t) - interval '1 minute' LIMIT 1"
                ),
                {"c": conversation_id, "body": body, "t": tenant_id},
            )
        ).first()
        if said is not None:
            return None
    message_id = (
        await conn.execute(
            text(
                """
                INSERT INTO messages (tenant_id, conversation_id, direction, body, status,
                                      occurred_at)
                VALUES (:t, :conversation, 'out', :body, 'queued', tenant_now(:t))
                RETURNING id
                """
            ),
            {"t": tenant_id, "conversation": conversation_id, "body": body},
        )
    ).scalar_one()
    await events.record(
        conn,
        tenant_id,
        "message.queued",
        subject_type="message",
        subject_id=str(message_id),
        reason=reason,
        data={"conversation_id": str(conversation_id), "body": body},
    )
    await jobs.enqueue(
        conn,
        tenant_id,
        "send_message",
        {"message_id": message_id},
        lock_key=f"send:{conversation_id}",
    )
    return message_id


async def notify(
    conn: AsyncConnection, tenant_id: UUID, person_id: UUID, body: str, *, reason: str,
    not_if_just_said: bool = False,
) -> int | None:
    """Send a message to a person, on the chat they last used with us.

    Someone we have never spoken to gets a chat on the simulator channel; real
    channels will pick this up when they are added.
    """
    conversation_id = (
        await conn.execute(
            text(
                "SELECT id FROM conversations WHERE person_id = :p "
                "ORDER BY created_at DESC, id LIMIT 1"
            ),
            {"p": person_id},
        )
    ).scalar_one_or_none()
    if conversation_id is None:
        conversation_id = (
            await conn.execute(
                text(
                    "INSERT INTO conversations (tenant_id, person_id, channel, external_id) "
                    "VALUES (:t, :p, 'sim', :external) RETURNING id"
                ),
                {"t": tenant_id, "p": person_id, "external": str(person_id)},
            )
        ).scalar_one()
    return await queue_reply(conn, tenant_id, conversation_id, body, reason=reason,
                             not_if_just_said=not_if_just_said)


async def _conversation(conn: AsyncConnection, message: Inbound) -> UUID:
    return (
        await conn.execute(
            text(
                """
                INSERT INTO conversations (tenant_id, person_id, channel, external_id)
                VALUES (:t, :person, :channel, :external)
                ON CONFLICT (tenant_id, channel, external_id)
                    DO UPDATE SET external_id = EXCLUDED.external_id
                RETURNING id
                """
            ),
            {
                "t": message.tenant_id,
                "person": message.person_id,
                "channel": message.channel,
                "external": message.external_conversation_id,
            },
        )
    ).scalar_one()
