"""Tenants: one per agency, one per sandbox visitor, one per test."""

import hashlib
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift.db import from_json, to_json


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def create(
    conn: AsyncConnection,
    *,
    name: str,
    kind: str,
    clock_mode: str = "real",
    clock_scale: float = 1.0,
    manual_now: datetime | None = None,
    settings: dict[str, Any] | None = None,
    access_token: str | None = None,
    expires_at: datetime | None = None,
) -> UUID:
    return (
        await conn.execute(
            text(
                """
                INSERT INTO tenants (name, kind, clock_mode, clock_scale, clock_manual_now,
                                     settings, access_token_hash, expires_at)
                VALUES (:name, :kind, :clock_mode, :clock_scale,
                        CAST(:manual_now AS timestamptz), CAST(:settings AS jsonb),
                        :token_hash, CAST(:expires_at AS timestamptz))
                RETURNING id
                """
            ),
            {
                "name": name,
                "kind": kind,
                "clock_mode": clock_mode,
                "clock_scale": clock_scale,
                "manual_now": manual_now,
                "settings": to_json(settings or {}),
                "token_hash": hash_token(access_token) if access_token else None,
                "expires_at": expires_at,
            },
        )
    ).scalar_one()


async def find_by_token(conn: AsyncConnection, access_token: str) -> UUID | None:
    """The tenant this token opens, unless it has expired."""
    return (
        await conn.execute(
            text(
                "SELECT id FROM tenants WHERE access_token_hash = :h "
                "AND (expires_at IS NULL OR expires_at > now())"
            ),
            {"h": hash_token(access_token)},
        )
    ).scalar_one_or_none()


async def settings(conn: AsyncConnection, tenant_id: UUID) -> dict[str, Any]:
    value = (
        await conn.execute(text("SELECT settings FROM tenants WHERE id = :t"), {"t": tenant_id})
    ).scalar_one()
    return from_json(value)


async def take_model_call(conn: AsyncConnection, tenant_id: UUID) -> bool:
    """Count one model call against the tenant's limit. False if the limit is spent."""
    cap = (await settings(conn, tenant_id)).get("model_call_cap")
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


async def delete(conn: AsyncConnection, tenant_id: UUID) -> None:
    """Remove a tenant and, through cascades, everything it owns."""
    await conn.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})
