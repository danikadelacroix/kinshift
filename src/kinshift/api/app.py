"""The HTTP API: sandboxes, chat, the shift board, the timeline, the demo
buttons, and (when it has been built) the web app's pages."""

import asyncio
import json
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from kinshift import events, gateway, handlers, sandbox, shift_monitor, tenants
from kinshift.config import Settings
from kinshift.db import Database, from_json
from kinshift.llm import Reader, reader_from_settings
from kinshift.worker import Worker

COOKIE = "kinshift_sandbox"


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
            plain, staged, on_failure = handlers.build(reader)
            worker = Worker(db, plain, staged=staged, on_failure=on_failure,
                            visibility_seconds=settings.job_visibility_seconds)
            app.state.worker = worker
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

    started: dict[str, deque[float]] = defaultdict(deque)

    def visitor_address(request: Request) -> str:
        if settings.trust_proxy and settings.visitor_address_header:
            named = request.headers.get(settings.visitor_address_header, "").strip()
            if named:
                return named
        forwarded = request.headers.get("x-forwarded-for", "")
        if settings.trust_proxy and forwarded:
            # The last entry is the one our own proxy added; earlier ones are
            # whatever the visitor chose to send.
            return forwarded.split(",")[-1].strip()
        return request.client.host if request.client else "unknown"

    def too_many_from(address: str) -> bool:
        now = time.monotonic()
        recent = started[address]
        while recent and now - recent[0] > settings.sandbox_window_seconds:
            recent.popleft()
        if len(recent) >= settings.sandbox_per_address:
            return True
        recent.append(now)
        if len(started) > 10_000:  # forget addresses that have gone quiet
            for key in [k for k, v in started.items() if not v or now - v[-1]
                        > settings.sandbox_window_seconds]:
                del started[key]
        return False

    @app.get("/api/health")
    async def health() -> JSONResponse:
        async with db.transaction() as conn:
            await conn.execute(text("SELECT 1"))
        worker = getattr(app.state, "worker", None)
        if worker is None:
            return JSONResponse({"ok": True, "worker": "elsewhere"})
        if time.monotonic() - worker.last_looked > settings.worker_stale_seconds:
            return JSONResponse({"ok": False, "worker": "stuck"}, status_code=503)
        return JSONResponse({"ok": True, "worker": "running"})

    @app.post("/api/sandbox", status_code=201)
    async def start_sandbox(request: Request, response: Response) -> dict:
        token = request.cookies.get(COOKIE)
        if token:
            async with db.transaction() as conn:
                existing = await tenants.find_by_token(conn, token)
            if existing is not None:
                response.status_code = 200
                return {"tenant_id": str(existing), "clock_scale": settings.sandbox_clock_scale}
        if too_many_from(visitor_address(request)):
            raise HTTPException(429, "You have started several sandboxes in a few minutes. "
                                     "Try again shortly.")
        async with db.transaction() as conn:
            live = (await conn.execute(text(
                "SELECT count(*) FROM tenants WHERE kind = 'sandbox' AND expires_at > now()"
            ))).scalar_one()
        if live >= settings.sandbox_max_live:
            raise HTTPException(429, "The demo is busy. Try again in a few minutes.")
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
        """Shifts under way or starting in the next 24 hours, soonest first."""
        async with db.transaction(tenant_id) as conn:
            rows = await conn.execute(
                text(
                    """
                    SELECT s.id, s.status, s.starts_at, s.escalation_reason, s.reminded_at,
                           c.name AS client, p.name AS caregiver,
                           (SELECT count(*) FROM offers o
                            WHERE o.shift_id = s.id AND o.status = 'sent') AS open_offers
                    FROM shifts s
                    JOIN clients c ON c.id = s.client_id
                    LEFT JOIN people p ON p.id = s.caregiver_id
                    WHERE s.ends_at > tenant_now(:t)
                      AND s.starts_at <= tenant_now(:t) + interval '24 hours'
                    ORDER BY s.starts_at, c.name
                    """
                ),
                {"t": tenant_id},
            )
            return [
                {"id": str(r.id), "status": r.status, "starts_at": r.starts_at.isoformat(),
                 "client": r.client, "caregiver": r.caregiver, "open_offers": r.open_offers,
                 "reminded": r.reminded_at is not None,
                 "escalation_reason": r.escalation_reason}
                for r in rows
            ]

    async def cancel_next_shift(conn, tenant_id: UUID) -> UUID:
        """Send "I can't come" as the caregiver booked on the next shift. It does
        not touch the shift: the message goes through the same gateway as any
        other, and the system does the rest."""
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
        return shift.id

    @app.post("/api/demo/cancel", status_code=202)
    async def demo_cancel(tenant_id: Tenant) -> dict:
        """The sandbox's "a caregiver cancels" button."""
        async with db.transaction(tenant_id) as conn:
            return {"shift_id": str(await cancel_next_shift(conn, tenant_id))}

    @app.post("/api/demo/play", status_code=202)
    async def demo_play(tenant_id: Tenant) -> dict:
        """The landing page's demo: a shift is cancelled, and the visitor answers
        its first offer themselves (spec 003, 3.3 item 7)."""
        async with db.transaction(tenant_id) as conn:
            shift_id = await cancel_next_shift(conn, tenant_id)
            await conn.execute(
                text("UPDATE tenants SET settings = settings || "
                     "jsonb_build_object('visitor_shift', CAST(:s AS text)) WHERE id = :t"),
                {"s": str(shift_id), "t": tenant_id},
            )
        return {"shift_id": str(shift_id)}

    @app.post("/api/demo/no-show", status_code=202)
    async def demo_no_show(tenant_id: Tenant) -> dict:
        """The sandbox's "a caregiver does not turn up" button.

        It adds one short shift starting in twenty sandbox minutes, booked to a
        free caregiver who has confirmed. The shift itself is then left alone:
        only the simulated arrival is removed, so fifteen minutes after the
        start the ordinary no-show timer finds nobody there.
        """
        async with db.transaction(tenant_id) as conn:
            row = (
                await conn.execute(
                    text(
                        """
                        WITH slot AS (
                            SELECT tenant_now(:t) + interval '20 minutes' AS starts_at,
                                   tenant_now(:t) + interval '4 hours 20 minutes' AS ends_at
                        )
                        INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at,
                                            ends_at, status, confirmed_at)
                        SELECT :t, c.id, p.id, slot.starts_at, slot.ends_at, 'confirmed',
                               tenant_now(:t)
                        FROM slot,
                             LATERAL (
                                -- an extra visit for the client with the fewest shifts
                                SELECT c.id FROM clients c
                                WHERE c.family_id IS NOT NULL
                                ORDER BY (SELECT count(*) FROM shifts s
                                          WHERE s.client_id = c.id), c.name
                                LIMIT 1) c,
                             LATERAL (
                                SELECT p.id FROM people p
                                WHERE p.role = 'caregiver' AND NOT EXISTS (
                                    SELECT 1 FROM shifts s WHERE s.caregiver_id = p.id
                                      AND s.starts_at < slot.ends_at + :rest * interval '1 hour'
                                      AND s.ends_at > slot.starts_at - :rest * interval '1 hour')
                                ORDER BY p.phone LIMIT 1) p
                        RETURNING id, caregiver_id
                        """
                    ),
                    {"t": tenant_id, "rest": shift_monitor.REST_HOURS},
                )
            ).first()
            if row is None:
                raise HTTPException(409, "Nobody is free to be booked for a new shift.")
            caregiver = (
                await conn.execute(text("SELECT name FROM people WHERE id = :p"),
                                   {"p": row.caregiver_id})
            ).scalar_one()
            await shift_monitor.schedule_shift_timers(conn, tenant_id, row.id)
            # The simulator would make this caregiver arrive. Take that one
            # simulated arrival away: this is the person who does not turn up.
            await conn.execute(
                text("DELETE FROM jobs WHERE tenant_id = :t AND kind = 'sim_say' "
                     "AND status = 'queued' AND payload->>'shift_id' = :s"),
                {"t": tenant_id, "s": str(row.id)},
            )
            await events.record(
                conn, tenant_id, "demo.shift_added", subject_type="shift",
                subject_id=str(row.id),
                reason=f"Demo: a shift starting in 20 minutes, booked to {caregiver}, "
                       "who has confirmed but will not turn up",
            )
        return {"shift_id": str(row.id), "caregiver": caregiver}

    @app.get("/api/timeline")
    async def timeline(tenant_id: Tenant, after: int = Query(0, ge=0)) -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return [_event_json(e) for e in await events.list_after(conn, tenant_id, after)]

    @app.get("/api/timeline/stream")
    async def timeline_stream(request: Request, tenant_id: Tenant) -> StreamingResponse:
        """Server-sent events. The log is in the database, so a browser that
        reconnects just asks for everything after the last id it saw."""
        last = int(request.headers.get("last-event-id") or request.query_params.get("after") or 0)
        ends = time.monotonic() + settings.stream_lifetime_seconds

        async def stream() -> AsyncIterator[str]:
            nonlocal last
            # Tell the browser to come back quickly once this stream ends.
            yield "retry: 1000\n\n"
            spoke = time.monotonic()
            while time.monotonic() < ends and not await request.is_disconnected():
                async with db.transaction(tenant_id) as conn:
                    batch = await events.list_after(conn, tenant_id, last)
                for event in batch:
                    last = event.id
                    yield f"id: {event.id}\ndata: {json.dumps(_event_json(event))}\n\n"
                    spoke = time.monotonic()
                if time.monotonic() - spoke >= settings.stream_keepalive_seconds:
                    yield ": keep-alive\n\n"  # a comment; browsers ignore it
                    spoke = time.monotonic()
                await asyncio.sleep(0.5)

        return StreamingResponse(
            stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    site = Path(settings.web_dir).resolve() if settings.web_dir else None

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    async def page(path: str) -> FileResponse:
        """The built web app. A page is a file: `/sandbox` is `sandbox.html`."""
        if site is None or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        wanted = (site / (path or "index.html")).resolve()
        for candidate in (wanted, wanted.with_name(wanted.name + ".html")):
            if candidate.is_relative_to(site) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(site / "404.html", status_code=404)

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
