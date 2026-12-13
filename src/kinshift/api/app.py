"""The HTTP API. Week 1: start a sandbox, send a chat message, watch the timeline."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from kinshift import events, gateway, handlers, sandbox, tenants
from kinshift.config import Settings
from kinshift.db import Database, from_json
from kinshift.llm import Reader, reader_from_settings
from kinshift.worker import Worker

COOKIE = "kinshift_sandbox"
STATIC = Path(__file__).parent / "static"


class NewMessage(BaseModel):
    person_id: UUID
    text: str = Field(min_length=1, max_length=1000)
    # Made up by the browser, so a retried request is not saved twice.
    client_message_id: str = Field(min_length=8, max_length=64)


def create_app(
    db: Database | None = None, settings: Settings | None = None, reader: Reader | None = None
) -> FastAPI:
    settings = settings or Settings()
    db = db or Database(settings.database_url)
    reader = reader or reader_from_settings(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task = None
        if settings.inline_worker:
            plain, staged = handlers.build(reader)
            worker = Worker(db, plain, staged=staged,
                            visibility_seconds=settings.job_visibility_seconds)
            task = asyncio.create_task(worker.run_forever(stop))
        yield
        stop.set()
        if task is not None:
            await task
        await db.dispose()

    app = FastAPI(title="Kinshift", lifespan=lifespan)

    async def current_tenant(request: Request) -> UUID:
        token = request.cookies.get(COOKIE)
        if not token:
            raise HTTPException(401, "Start a sandbox first.")
        async with db.transaction() as conn:
            tenant_id = await tenants.find_by_token(conn, token)
        if tenant_id is None:
            raise HTTPException(401, "This sandbox has expired. Start a new one.")
        return tenant_id

    Tenant = Annotated[UUID, Depends(current_tenant)]

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    @app.get("/api/health")
    async def health() -> dict:
        async with db.transaction() as conn:
            await conn.execute(text("SELECT 1"))
        return {"ok": True}

    @app.post("/api/sandbox", status_code=201)
    async def start_sandbox(request: Request, response: Response) -> dict:
        tenant_id, token = await sandbox.create(db, settings)
        response.set_cookie(
            COOKIE,
            token,
            max_age=settings.sandbox_ttl_seconds,
            httponly=True,
            samesite="lax",
            secure=request.url.scheme == "https",
        )
        return {"tenant_id": str(tenant_id), "clock_scale": settings.sandbox_clock_scale}

    @app.get("/api/me")
    async def me(tenant_id: Tenant) -> dict:
        async with db.transaction(tenant_id) as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT name, clock_scale, tenant_now(id) AS now FROM tenants "
                        "WHERE id = :t"
                    ),
                    {"t": tenant_id},
                )
            ).one()
        return {"tenant_id": str(tenant_id), "agency": row.name, "clock_scale": row.clock_scale,
                "now": row.now.isoformat(),
                "reader": "model" if settings.llm_api_key and settings.llm_model else "keywords"}

    @app.get("/api/people")
    async def people(tenant_id: Tenant, role: str = "caregiver") -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            rows = await conn.execute(
                text(
                    "SELECT id, name, role, language, attrs FROM people "
                    "WHERE role = :role ORDER BY name"
                ),
                {"role": role},
            )
            return [
                {"id": str(r.id), "name": r.name, "role": r.role, "language": r.language,
                 "attrs": from_json(r.attrs)}
                for r in rows
            ]

    @app.post("/api/chat/messages", status_code=202)
    async def send_message(tenant_id: Tenant, body: NewMessage) -> dict:
        async with db.transaction(tenant_id) as conn:
            person = (
                await conn.execute(
                    text("SELECT id FROM people WHERE id = :p"), {"p": body.person_id}
                )
            ).first()
            if person is None:
                raise HTTPException(404, "No such person in this sandbox.")
            sent = (
                await conn.execute(
                    text("SELECT count(*) FROM messages WHERE direction = 'in'")
                )
            ).scalar_one()
            if sent >= settings.sandbox_max_inbound_messages:
                raise HTTPException(429, "This sandbox has reached its message limit.")
            message_id = await gateway.receive(
                conn,
                gateway.Inbound(
                    tenant_id=tenant_id,
                    person_id=body.person_id,
                    channel="web",
                    external_conversation_id=str(body.person_id),
                    external_message_id=body.client_message_id,
                    body=body.text,
                ),
            )
        return {"message_id": message_id, "duplicate": message_id is None}

    @app.get("/api/chat/messages")
    async def list_messages(tenant_id: Tenant, person_id: UUID) -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT m.id, m.direction, m.body, m.status, m.occurred_at
                    FROM messages m
                    JOIN conversations c ON c.id = m.conversation_id
                    WHERE c.person_id = :p AND m.status <> 'cancelled'
                    ORDER BY m.id
                    """
                ),
                {"p": person_id},
            )
            return [
                {"id": r.id, "direction": r.direction, "body": r.body, "status": r.status,
                 "at": r.occurred_at.isoformat()}
                for r in rows
            ]

    @app.get("/api/shifts")
    async def shifts(tenant_id: Tenant) -> list[dict]:
        """Shifts starting in the next 24 hours, soonest first."""
        async with db.transaction(tenant_id) as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT s.id, s.status, s.starts_at, s.escalation_reason,
                           c.name AS client, p.name AS caregiver,
                           (SELECT count(*) FROM offers o
                            WHERE o.shift_id = s.id AND o.status = 'sent') AS open_offers
                    FROM shifts s
                    JOIN clients c ON c.id = s.client_id
                    LEFT JOIN people p ON p.id = s.caregiver_id
                    WHERE s.starts_at > tenant_now(:t)
                      AND s.starts_at <= tenant_now(:t) + interval '24 hours'
                    ORDER BY s.starts_at, c.name
                    """
                ),
                {"t": tenant_id},
            )
            return [
                {"id": str(r.id), "status": r.status, "starts_at": r.starts_at.isoformat(),
                 "client": r.client, "caregiver": r.caregiver, "open_offers": r.open_offers,
                 "escalation_reason": r.escalation_reason}
                for r in rows
            ]

    @app.post("/api/demo/cancel", status_code=202)
    async def demo_cancel(tenant_id: Tenant) -> dict:
        """The sandbox's "attendant just cancelled" button.

        It does not touch the shift. It sends a message as the booked caregiver,
        through the same gateway as any other message, and the system does the rest.
        """
        async with db.transaction(tenant_id) as conn:
            shift = (
                await conn.execute(
                    text(
                        """
                        SELECT id, caregiver_id FROM shifts
                        WHERE status = 'scheduled' AND caregiver_id IS NOT NULL
                          AND starts_at > tenant_now(:t) + interval '1 hour'
                        ORDER BY starts_at, id LIMIT 1
                        """
                    ),
                    {"t": tenant_id},
                )
            ).first()
            if shift is None:
                raise HTTPException(409, "No scheduled shift is left to cancel.")
            await gateway.receive(
                conn,
                gateway.Inbound(
                    tenant_id=tenant_id, person_id=shift.caregiver_id, channel="sim",
                    external_conversation_id=str(shift.caregiver_id),
                    external_message_id=f"demo-cancel-{shift.id}",
                    body="Aaj nahi aa paungi",
                ),
            )
        return {"shift_id": str(shift.id)}

    @app.get("/api/timeline")
    async def timeline(tenant_id: Tenant, after: int = Query(0, ge=0)) -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return [_event_json(e) for e in await events.list_after(conn, tenant_id, after)]

    @app.get("/api/timeline/stream")
    async def timeline_stream(request: Request, tenant_id: Tenant) -> StreamingResponse:
        """Server-sent events. The log is in the database, so a browser that
        reconnects just asks for everything after the last id it saw."""
        last = int(request.headers.get("last-event-id") or request.query_params.get("after") or 0)

        async def stream() -> AsyncIterator[str]:
            nonlocal last
            while not await request.is_disconnected():
                async with db.transaction(tenant_id) as conn:
                    batch = await events.list_after(conn, tenant_id, last)
                for event in batch:
                    last = event.id
                    yield f"id: {event.id}\ndata: {json.dumps(_event_json(event))}\n\n"
                await asyncio.sleep(0.5)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    return app


def _event_json(event: events.Event) -> dict:
    return {
        "id": event.id,
        "type": event.type,
        "subject_type": event.subject_type,
        "subject_id": event.subject_id,
        "reason": event.reason,
        "data": event.data,
        "at": event.occurred_at.isoformat(),
    }
