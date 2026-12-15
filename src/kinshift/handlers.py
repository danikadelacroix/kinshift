"""Job handlers: what each kind of background job does.

Two kinds:

- Plain handlers run inside one transaction.
- Staged handlers do slow work first with no transaction open (calling the
  model), then return the step that saves the result. Reading a chat is staged.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import channels, events, gateway, router, shift_monitor, sim, tenants
from kinshift.db import Database, from_json
from kinshift.interpreter import interpret
from kinshift.jobs import Job
from kinshift.llm import Reader
from kinshift.templates import render
from kinshift.worker import Apply, Handler, StagedHandler


def build(
    reader: Reader,
) -> tuple[dict[str, Handler], dict[str, StagedHandler], dict[str, Handler]]:
    """The handler tables for a worker, wired to the given reader: plain
    handlers, staged handlers, and what to do when a job of some kind gives up."""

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
                        "SELECT id, body, sim FROM messages WHERE conversation_id = :c "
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
            closed_offer = None if items else await router.recently_closed_offer(
                conn, job.tenant_id, person_id
            )
            simulated = all(message.sim is not None for message in messages)
            # A reader that costs nothing is not counted against the limit, and
            # neither is a message whose meaning the simulator already knows.
            may_ask = bool(items) and (
                simulated or not reader.uses_model
                or await _take_model_call(conn, job.tenant_id)
            )

        bodies = [message.body for message in messages]
        meant = [from_json(message.sim) for message in messages if message.sim is not None]
        if items and len(meant) == len(messages):
            # Every message came from the simulator, which knows what its people
            # mean. No reader is asked, so a simulated day costs nothing.
            interpretation, may_ask = sim.meaning(meant[-1], items), True
        else:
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
        "shift_reminder": shift_timer,
        "shift_confirm_deadline": shift_timer,
        "shift_no_show": shift_timer,
        "shift_end": shift_timer,
        "sim_reply": sim.sim_reply,
        "sim_say": sim.sim_say,
    }
    on_failure: dict[str, Handler] = {
        "read_conversation": conversation_unreadable,
        "next_wave": search_timer_failed,
        "search_deadline": search_timer_failed,
    }
    return plain, {"read_conversation": read_conversation}, on_failure


async def conversation_unreadable(conn: AsyncConnection, job: Job) -> None:
    """Reading a chat failed on every attempt (the model was down, say). The
    person still gets an answer, and the owner is told."""
    conversation_id = UUID(job.payload["conversation_id"])
    unread = (
        await conn.execute(
            text(
                "UPDATE messages SET status = 'failed' WHERE conversation_id = :c "
                "AND direction = 'in' AND status = 'received' RETURNING body"
            ),
            {"c": conversation_id},
        )
    ).all()
    if not unread:
        return
    row = (
        await conn.execute(
            text(
                "SELECT p.id, p.language FROM conversations c JOIN people p "
                "ON p.id = c.person_id WHERE c.id = :c"
            ),
            {"c": conversation_id},
        )
    ).one()
    await gateway.queue_reply(
        conn, job.tenant_id, conversation_id,
        render("coordinator_will_reply", row.language),
        reason="The message could not be read, so a person will reply",
        not_if_just_said=True,
    )
    await events.record(
        conn, job.tenant_id, "owner.notified", subject_type="conversation",
        subject_id=str(conversation_id),
        reason="A message could not be read after several attempts",
        data={"person_id": str(row.id), "messages": [m.body for m in unread]},
    )


async def search_timer_failed(conn: AsyncConnection, job: Job) -> None:
    """A search timer kept failing. Do not leave the shift searching for ever."""
    await shift_monitor.escalate(
        conn, job.tenant_id, UUID(job.payload["shift_id"]),
        "A search timer failed, so the shift was handed to the owner",
    )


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


async def shift_timer(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.shift_timer(
        conn, job.tenant_id, job.kind, UUID(job.payload["shift_id"]),
        UUID(job.payload["caregiver_id"]),
    )


async def next_wave(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.wave_timer(
        conn, job.tenant_id, UUID(job.payload["shift_id"]), job.payload["round"]
    )


async def search_deadline(conn: AsyncConnection, job: Job) -> None:
    await shift_monitor.deadline_timer(
        conn, job.tenant_id, UUID(job.payload["shift_id"]), job.payload["round"]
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
