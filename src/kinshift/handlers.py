"""Job handlers. Each runs in one transaction, scoped to the job's tenant."""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import channels, events, gateway
from kinshift.jobs import Job
from kinshift.worker import Handler

# Week 1 has no agents yet, so a chat that has been read gets this placeholder.
# Week 2 replaces it with the interpreter and the shift monitor.
ACKNOWLEDGEMENT = "Message mil gaya. (Kinshift's agents arrive in week 2.)"


async def read_conversation(conn: AsyncConnection, job: Job) -> None:
    """Read everything new in one chat, together, in the order it arrived."""
    conversation_id = UUID(job.payload["conversation_id"])
    rows = (
        await conn.execute(
            text(
                """
                UPDATE messages SET status = 'processed'
                WHERE conversation_id = :conversation AND direction = 'in'
                  AND status = 'received'
                RETURNING id
                """
            ),
            {"conversation": conversation_id},
        )
    ).all()
    if not rows:
        return
    message_ids = sorted(row.id for row in rows)

    await events.record(
        conn,
        job.tenant_id,
        "conversation.read",
        subject_type="conversation",
        subject_id=str(conversation_id),
        reason="Waited for follow-up messages, then read them together",
        data={"message_ids": message_ids, "count": len(message_ids)},
    )
    await gateway.queue_reply(
        conn,
        job.tenant_id,
        conversation_id,
        ACKNOWLEDGEMENT,
        reason="Placeholder reply until the agents exist",
    )


async def send_message(conn: AsyncConnection, job: Job) -> None:
    """Send one message from the outbox.

    Takeover is checked here, at the last moment: if a person has taken the chat
    since the reply was queued, the reply is cancelled, not sent.

    The row stays locked while the channel is called, so two workers can never
    send the same message. If the worker dies after the channel accepted the
    message but before this transaction commits, the retry sends it again; that
    is rare and harmless, because no decision depends on exactly-once delivery.
    """
    row = (
        await conn.execute(
            text(
                """
                SELECT m.id, m.status, m.body, m.conversation_id,
                       c.channel, c.external_id, c.human_control
                FROM messages m
                JOIN conversations c ON c.id = m.conversation_id
                WHERE m.id = :id
                FOR UPDATE OF m
                """
            ),
            {"id": job.payload["message_id"]},
        )
    ).first()
    if row is None or row.status != "queued":
        return

    if row.human_control:
        await conn.execute(
            text("UPDATE messages SET status = 'cancelled' WHERE id = :id"), {"id": row.id}
        )
        await events.record(
            conn,
            job.tenant_id,
            "message.cancelled",
            subject_type="message",
            subject_id=str(row.id),
            reason="A person has taken over this chat",
            data={"conversation_id": str(row.conversation_id)},
        )
        return

    await channels.send(row.channel, row.external_id, row.body)
    await conn.execute(
        text(
            "UPDATE messages SET status = 'sent', sent_at = tenant_now(:t) WHERE id = :id"
        ),
        {"t": job.tenant_id, "id": row.id},
    )
    await events.record(
        conn,
        job.tenant_id,
        "message.sent",
        subject_type="message",
        subject_id=str(row.id),
        data={"conversation_id": str(row.conversation_id), "channel": row.channel},
    )


async def expire_sandbox(conn: AsyncConnection, job: Job) -> None:
    """Delete a visitor's private copy of the demo agency."""
    await conn.execute(
        text("DELETE FROM tenants WHERE id = :t AND kind = 'sandbox'"), {"t": job.tenant_id}
    )


HANDLERS: dict[str, Handler] = {
    "read_conversation": read_conversation,
    "send_message": send_message,
    "expire_sandbox": expire_sandbox,
}
