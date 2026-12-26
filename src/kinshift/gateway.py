"""The message gateway: the one door every message comes through.

Real people and simulated people use the same functions here, so the demo, the
tests and a real agency all exercise the same code.
"""

from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import applications, cases, events, jobs, tenants
from kinshift.db import to_json
from kinshift.locks import lock_person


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

    If the owner holds this person's chat (rule 17), the message is saved as
    'held' and added to the owner's case. It is never read by the agent.
    """
    # One step at a time for each person, so "is the chat held?" cannot change
    # between looking and saving.
    await lock_person(conn, message.person_id)
    # Rule 41: an identity number in an applicant's message is replaced before
    # the message is saved, so it is never in the database at all.
    body, masked = message.body, False
    role = (
        await conn.execute(text("SELECT role FROM people WHERE id = :p"),
                           {"p": message.person_id})
    ).scalar_one_or_none()
    if role == "applicant":
        body, masked = applications.without_id_numbers(message.body)
        message = replace(message, body=body)
    conversation_id, held = await _conversation(conn, message)

    message_id = (
        await conn.execute(
            text(
                """
                INSERT INTO messages (tenant_id, conversation_id, direction, kind, body,
                                      external_message_id, status, occurred_at, sim, masked)
                VALUES (:t, :conversation, 'in', :kind, :body, :external, :status,
                        tenant_now(:t), CAST(:sim AS jsonb), :masked)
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
                "status": "held" if held else "received",
                "sim": to_json(message.sim) if message.sim else None,
                "masked": masked,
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
            **({"held": True} if held else {}),
        },
    )
    if held:
        await cases.note_chat(
            conn, message.tenant_id, message.person_id,
            "A message arrived while the owner held this chat", [message.body],
        )
        return message_id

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
    not_if_just_said: bool = False, owner_message_id: str | None = None,
    shift_id: UUID | None = None, brief: dict[str, Any] | None = None,
) -> int | None:
    """Put a reply in the outbox.

    With `shift_id`, the message is recorded as part of that shift's story, so
    whoever looks at the shift later can read what was said about it.

    Call this inside the transaction that decided to reply. The reply is sent by
    a separate job after that transaction commits, so a decision and its message
    are saved together and neither can exist without the other.

    With `not_if_just_said`, the reply is dropped if this chat was sent exactly
    the same words within the last minute. Two parts of the system can each have
    a good reason to say "this shift is filled"; the person should hear it once.
    The check here only sees what has been saved. Two decisions made at the same
    moment cannot see each other's message, so the send job checks again, when
    one person's messages go out one at a time (see `handlers.send_message`).

    With `owner_message_id`, these are the owner's own words (rule 20). The id
    was made up by the console, so sending the same one again saves nothing and
    returns None.

    With `brief`, a writer is asked to word the reply before it is sent (spec
    006): `body` is then the fixed sentence, which goes out if the draft fails.
    A reply that was reworded keeps its fixed sentence in its brief, and "the
    same words" above means that sentence, so a thing is still said once.
    """
    if not_if_just_said:
        said = (
            await conn.execute(
                text(
                    "SELECT 1 FROM messages WHERE conversation_id = :c AND direction = 'out' "
                    "AND COALESCE(brief->>'fixed', body) = :body AND status <> 'cancelled' "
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
                                      occurred_at, by_owner, external_message_id, brief)
                VALUES (:t, :conversation, 'out', :body, 'queued', tenant_now(:t),
                        CAST(:owner_id AS text) IS NOT NULL, :owner_id,
                        CAST(:brief AS jsonb))
                ON CONFLICT (conversation_id, external_message_id)
                    WHERE direction = 'out' AND external_message_id IS NOT NULL
                    DO NOTHING
                RETURNING id
                """
            ),
            {"t": tenant_id, "conversation": conversation_id, "body": body,
             "owner_id": owner_message_id, "brief": to_json(brief) if brief else None},
        )
    ).scalar_one_or_none()
    if message_id is None:
        return None
    await events.record(
        conn,
        tenant_id,
        "message.queued",
        subject_type="message",
        subject_id=str(message_id),
        reason=reason,
        data={"conversation_id": str(conversation_id), "body": body,
              **({"by_owner": True} if owner_message_id else {}),
              **({"shift_id": str(shift_id)} if shift_id else {})},
    )
    await jobs.enqueue(
        conn,
        tenant_id,
        "send_message",
        {"message_id": message_id, **({"once": True} if not_if_just_said else {})},
        lock_key=f"send:{conversation_id}",
    )
    return message_id


async def notify(
    conn: AsyncConnection, tenant_id: UUID, person_id: UUID, body: str, *, reason: str,
    not_if_just_said: bool = False, shift_id: UUID | None = None,
    brief: dict[str, Any] | None = None,
) -> int | None:
    """Send a message to a person, on the chat they last used with us.

    Someone we have never spoken to gets a chat on the simulator channel; real
    channels will pick this up when they are added.
    """
    conversation_id = await conversation_for(conn, tenant_id, person_id)
    return await queue_reply(conn, tenant_id, conversation_id, body, reason=reason,
                             not_if_just_said=not_if_just_said, shift_id=shift_id,
                             brief=brief)


async def held(conn: AsyncConnection, person_id: UUID) -> bool:
    """Does the owner hold this person's chat? Takeover is per person: it covers
    every chat they have with us."""
    return (
        await conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM conversations "
                 "WHERE person_id = :p AND human_control)"),
            {"p": person_id},
        )
    ).scalar_one()


async def conversation_for(conn: AsyncConnection, tenant_id: UUID, person_id: UUID) -> UUID:
    """The chat this person last used with us, made if there is none yet."""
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
                    # Two decisions can each have a first message for the same
                    # person at the same moment. The second waits for the first
                    # and then uses the chat it made, instead of failing.
                    "INSERT INTO conversations (tenant_id, person_id, channel, external_id) "
                    "VALUES (:t, :p, 'sim', :external) "
                    "ON CONFLICT (tenant_id, channel, external_id) "
                    "DO UPDATE SET external_id = EXCLUDED.external_id RETURNING id"
                ),
                {"t": tenant_id, "p": person_id, "external": str(person_id)},
            )
        ).scalar_one()
    return conversation_id


async def _conversation(conn: AsyncConnection, message: Inbound) -> tuple[UUID, bool]:
    """The chat this message belongs to, and whether the owner holds it. A new
    chat for someone whose other chat is held starts out held too."""
    row = (
        await conn.execute(
            text(
                """
                INSERT INTO conversations (tenant_id, person_id, channel, external_id,
                                           human_control)
                VALUES (:t, :person, :channel, :external, EXISTS (
                    SELECT 1 FROM conversations WHERE person_id = :person AND human_control))
                ON CONFLICT (tenant_id, channel, external_id)
                    DO UPDATE SET external_id = EXCLUDED.external_id
                RETURNING id, human_control
                """
            ),
            {
                "t": message.tenant_id,
                "person": message.person_id,
                "channel": message.channel,
                "external": message.external_conversation_id,
            },
        )
    ).one()
    return row.id, row.human_control
