"""Job handlers: what each kind of background job does.

Two kinds:

- Plain handlers run inside one transaction.
- Staged handlers do slow work first with no transaction open (calling the
  model), then return the step that saves the result. Reading a chat is staged.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import channels, events, router, shift_monitor, sim, tenants
from kinshift.db import Database
from kinshift.interpreter import interpret
from kinshift.jobs import Job
from kinshift.llm import Reader
from kinshift.worker import Apply, Handler, StagedHandler


def build(reader: Reader) -> tuple[dict[str, Handler], dict[str, StagedHandler]]:
    """The handler tables for a worker, wired to the given reader."""

    async def read_conversation(db: Database, job: Job) -> Apply | None:
        """Read everything new in one chat, together, and act on it.

        1. Short read: the new messages, and what this person has open.
        2. No transaction: ask the reader what the messages mean.
        3. Returned step: lock, look again, and save the outcome.
        """
        conversation_id = UUID(job.payload["conversation_id"])
        async with db.transaction(job.tenant_id) as conn:
            messages = (
                await conn.execute(
                    text(
                        "SELECT id, body FROM messages WHERE conversation_id = :c "
                        "AND direction = 'in' AND status = 'received' ORDER BY id"
                    ),
                    {"c": conversation_id},
                )
            ).all()
            if not messages:
                return None
            person_id = (
                await conn.execute(
                    text("SELECT person_id FROM conversations WHERE id = :c"),
                    {"c": conversation_id},
                )
            ).scalar_one()
            items = await router.open_items(conn, job.tenant_id, person_id)
            closed_offer = not items and await router.recently_closed_offer(conn, person_id)
            may_ask = bool(items) and await _take_model_call(conn, job.tenant_id)

        bodies = [message.body for message in messages]
        interpretation = await interpret(reader, bodies, items) if may_ask else None

        async def apply(conn: AsyncConnection) -> None:
            await shift_monitor.handle_reply(
                conn, job.tenant_id, conversation_id, person_id,
                [message.id for message in messages], bodies, items, interpretation,
                closed_offer=closed_offer, over_limit=bool(items) and not may_ask,
            )

        return apply

    plain: dict[str, Handler] = {
        "send_message": send_message,
        "expire_sandbox": expire_sandbox,
        "next_wave": next_wave,
        "search_deadline": search_deadline,
        "sim_reply": sim.sim_reply,
    }
    return plain, {"read_conversation": read_conversation}


async def _take_model_call(conn: AsyncConnection, tenant_id: UUID) -> bool:
    """Count one model call against the tenant's limit. False if the limit is spent."""
    cap = (await tenants.settings(conn, tenant_id)).get("model_call_cap")
    taken = (
        await conn.execute(
            text(
                "UPDATE tenants SET model_calls = model_calls + 1 WHERE id = :t "
                "AND (CAST(:cap AS integer) IS NULL OR model_calls < CAST(:cap AS integer)) "
                "RETURNING model_calls"
            ),
            {"t": tenant_id, "cap": cap},
        )
    ).first()
    return taken is not None


async def next_wave(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.send_wave(conn, job.tenant_id, UUID(job.payload["shift_id"]))


async def search_deadline(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.escalate(
        conn, job.tenant_id, UUID(job.payload["shift_id"]), "Nobody accepted before the deadline"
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
