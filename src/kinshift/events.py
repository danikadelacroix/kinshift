"""The event log: one row for every decision, with the reason for it.

Events are written in the same transaction as the change they describe, so the
log can never disagree with the state. The live timeline, the "why did it do
that?" trail and the tests all read from here.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift.db import from_json, to_json


@dataclass(frozen=True)
class Event:
    id: int
    type: str
    subject_type: str | None
    subject_id: str | None
    reason: str | None
    data: dict[str, Any]
    occurred_at: datetime


async def record(
    conn: AsyncConnection,
    tenant_id: UUID,
    type: str,
    *,
    subject_type: str | None = None,
    subject_id: str | None = None,
    reason: str | None = None,
    data: dict[str, Any] | None = None,
) -> int:
    return (
        await conn.execute(
            text(
                """
                INSERT INTO events (tenant_id, type, subject_type, subject_id, reason, data,
                                    occurred_at)
                VALUES (:t, :type, :subject_type, :subject_id, :reason, CAST(:data AS jsonb),
                        tenant_now(:t))
                RETURNING id
                """
            ),
            {
                "t": tenant_id,
                "type": type,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "reason": reason,
                "data": to_json(data or {}),
            },
        )
    ).scalar_one()


def as_dict(event: Event) -> dict[str, Any]:
    """An event as the API sends it."""
    return {
        "id": event.id, "type": event.type, "subject_type": event.subject_type,
        "subject_id": event.subject_id, "reason": event.reason, "data": event.data,
        "at": event.occurred_at.isoformat(),
    }


async def about(conn: AsyncConnection, tenant_id: UUID, *, shift_id: UUID | None = None,
                person_id: UUID | None = None, limit: int = 200) -> list[Event]:
    """The trail of one shift or one person: the latest steps about it, oldest
    first. A step is "about" a shift if it is the step's subject or is named in
    its data; about a person likewise, or if it happened in one of their chats."""
    rows = await conn.execute(
        text(
            """
            SELECT id, type, subject_type, subject_id, reason, data, occurred_at
            FROM events
            WHERE tenant_id = :t AND (
                (CAST(:shift AS text) IS NOT NULL AND (
                    (subject_type = 'shift' AND subject_id = :shift)
                    OR data->>'shift_id' = :shift))
                OR (CAST(:person AS text) IS NOT NULL AND (
                    (subject_type = 'person' AND subject_id = :person)
                    OR data->>'person_id' = :person OR data->>'caregiver_id' = :person
                    OR data->>'conversation_id' IN (
                        SELECT c.id::text FROM conversations c
                        WHERE c.person_id = CAST(:person AS uuid)))))
            ORDER BY id DESC
            LIMIT :limit
            """
        ),
        {"t": tenant_id, "shift": str(shift_id) if shift_id else None,
         "person": str(person_id) if person_id else None, "limit": limit},
    )
    return [
        Event(r.id, r.type, r.subject_type, r.subject_id, r.reason, from_json(r.data),
              r.occurred_at)
        for r in reversed(rows.all())
    ]


async def list_after(
    conn: AsyncConnection, tenant_id: UUID, after_id: int = 0, limit: int = 200
) -> list[Event]:
    rows = await conn.execute(
        text(
            """
            SELECT id, type, subject_type, subject_id, reason, data, occurred_at
            FROM events
            WHERE tenant_id = :t AND id > :after
            ORDER BY id
            LIMIT :limit
            """
        ),
        {"t": tenant_id, "after": after_id, "limit": limit},
    )
    return [
        Event(r.id, r.type, r.subject_type, r.subject_id, r.reason, from_json(r.data),
              r.occurred_at)
        for r in rows
    ]
