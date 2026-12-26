"""The HTTP API: sandboxes, chat, the shift board, the timeline, the owner's
console, the demo buttons, and (when it has been built) the web app's pages."""

import asyncio
import json
import time
from collections import defaultdict, deque
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import text

from kinshift import (
    applications,
    care_weekly,
    console,
    enquiries,
    events,
    gateway,
    handlers,
    marks,
    owner,
    sandbox,
    shift_monitor,
    sim_families,
    spend,
    tenants,
)
from kinshift.config import Settings
from kinshift.db import Database, from_json
from kinshift.drafts import Writer, writer_from_settings
from kinshift.llm import (
    ApplicantReader,
    CareReader,
    DeskReader,
    Reader,
    applicant_reader_from_settings,
    care_reader_from_settings,
    desk_reader_from_settings,
    reader_from_settings,
)
from kinshift.worker import Worker

COOKIE = "kinshift_sandbox"
KEEP_FOR_GOOD = "public, max-age=31536000, immutable"
# How many times a sandbox's "a caregiver reports a problem" may be pressed.
# Each adds a visit and a case, like the three demo enquiries.
MAX_DEMO_CARE_PROBLEMS = 3
# ... and its "ask a family the weekly question". Each writes to one family.
MAX_DEMO_WEEKLY_QUESTIONS = 3


class NewMessage(BaseModel):
    person_id: UUID
    text: str = Field(min_length=1, max_length=1000)
    # Made up by the browser, so a retried request is not saved twice.
    client_message_id: str = Field(min_length=8, max_length=64)


class OwnerMessage(BaseModel):
    text: str = Field(min_length=1, max_length=owner.MESSAGE_MAX)
    # Made up by the console, so a retried request is not sent twice.
    client_message_id: str = Field(min_length=8, max_length=64)


class Assignment(BaseModel):
    caregiver_id: UUID


def create_app(
    db: Database | None = None, settings: Settings | None = None, reader: Reader | None = None,
    desk: DeskReader | None = None, writer: Writer | None = None,
    marker: marks.Marker | None = None, recruit: ApplicantReader | None = None,
    care: CareReader | None = None,
) -> FastAPI:
    settings = settings or Settings()
    db = db or Database(settings.database_url)
    reader = reader or reader_from_settings(settings)
    desk = desk or desk_reader_from_settings(settings)
    writer = writer or writer_from_settings(settings)
    # One count of the day's model calls for the whole process, shared by the
    # reader and the writer (spec 006, section 3.5).
    budget = spend.Budget(daily_cap=settings.llm_daily_call_cap)
    # With a key a model reads an applicant's five facts (spec 009, section
    # 3.7); the two "what would you do if" answers are never read by one.
    recruit = recruit or applicant_reader_from_settings(settings)
    # Who holds a finished interview against the checklist: keyword matching
    # unless a marker is given (spec 009). A key alone turns no marker on.
    marker = marker or marks.marker_from_settings(settings)
    marked_by = marks.MODEL if marker is not None else marks.KEYWORDS
    read_by = marks.MODEL if recruit.uses_model else marks.KEYWORDS
    # Who reads a report answer and a client's family's message beside the
    # word lists: nobody, unless the care model is set (spec 011, rule 71).
    care = care or care_reader_from_settings(settings)
    care_read_by = "model" if care is not None and care.uses_model else "keywords"
    # What the pages are told, and all they are told: no provider, no model.
    reading = {"reader": "model" if reader.uses_model or desk.uses_model else "keywords",
               "writer": "model" if writer is not None else "fixed",
               "applicant_reader": read_by,
               "marker": marked_by,
               # For the page where a visitor writes as an applicant (rule 51).
               "applicant_notice": marks.notice(marked_by, read_by),
               # A report after a visit and a client's family's message are
               # read by code (spec 010), and by a model as well only when
               # the care setting names one. A key alone changes nothing.
               "report_reader": care_read_by,
               "care_family_reader": care_read_by,
               # The note after a visit is the one care sentence a model may
               # word (spec 011, rule 72), by the same writer as the front desk.
               "note_writer": "model" if writer is not None else "fixed"}
    # What each background job does, with this app's readers, writer and caps.
    # Built once and kept on the app, so a worker anywhere runs the same jobs.
    built = handlers.build(reader, desk, writer, budget=budget,
                           writer_timeout=settings.llm_writer_timeout_seconds,
                           recruit=recruit, marker=marker, care=care)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task = None
        if settings.inline_worker:
            plain, staged, on_failure = built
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
    app.state.handlers = built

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
                "now": row.now.isoformat(), **reading}

    @app.get("/api/reading")
    async def how_messages_are_read() -> dict:
        """Who reads a typed message and who words a reply. Open to anyone:
        the landing page says it before a visitor has typed a word."""
        return reading

    @app.get("/api/people")
    async def people(tenant_id: Tenant, role: str = "caregiver") -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            rows = await conn.execute(
                text(
                    # New families have no names yet, only numbers: listed in
                    # the order they first wrote, not "1, 10, 2".
                    "SELECT id, name, role, language, attrs FROM people WHERE role = :role "
                    "ORDER BY CASE WHEN role = 'enquirer' THEN created_at END, length(name), "
                    "name"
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
            # What the visitor typed. A simulated person's message carries
            # what it means (`sim`) and is not the visitor's: with reports on,
            # the sandbox's own caregivers write several hundred in its life.
            sent = (
                await conn.execute(
                    text("SELECT count(*) FROM messages WHERE direction = 'in' "
                         "AND sim IS NULL")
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
                    SELECT m.id, m.direction, m.body, m.status, m.occurred_at, m.by_owner
                    FROM messages m
                    JOIN conversations c ON c.id = m.conversation_id
                    WHERE c.person_id = :p AND m.status <> 'cancelled'
                      -- A reply still waiting to be worded may be replaced by the
                      -- model's wording a moment later. It is shown once it is sent.
                      AND NOT (m.direction = 'out' AND m.status = 'queued'
                               AND m.brief IS NOT NULL)
                    ORDER BY m.id
                    """
                ),
                {"p": person_id},
            )
            return [
                {"id": r.id, "direction": r.direction, "body": r.body, "status": r.status,
                 "at": r.occurred_at.isoformat(), "by_owner": r.by_owner}
                for r in rows
            ]

    # --- the owner's console (spec 004) ---------------------------------------
    #
    # In a sandbox the visitor is the owner. Reading comes from console.py and
    # every change is one function in owner.py, run in one transaction: if it
    # is refused, nothing was changed, and the page gets the sentence to show.

    @app.get("/api/cases")
    async def list_cases(tenant_id: Tenant,
                         state: Literal["open", "closed"] = "open") -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return await console.list_cases(conn, tenant_id, state)

    @app.get("/api/cases/{case_id}")
    async def one_case(tenant_id: Tenant, case_id: UUID) -> dict:
        async with db.transaction(tenant_id) as conn:
            try:
                return await console.case_in_full(conn, tenant_id, case_id)
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None

    async def owner_does[T](tenant_id: UUID, action: Callable[..., Awaitable[T]],
                            *args: object) -> tuple[T, UUID]:
        """Run one owner action. Returns its result and the tenant, having
        turned "not allowed now" into 409 and "no such thing" into 404."""
        async with db.transaction(tenant_id) as conn:
            if await console.actions_used(conn) >= settings.sandbox_max_owner_actions:
                raise HTTPException(429, "This sandbox has reached its limit of owner "
                                         "actions. Start a new sandbox to carry on.")
            try:
                return await action(conn, tenant_id, *args), tenant_id
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None
            except owner.Refused as refused:
                raise HTTPException(409, str(refused)) from None

    async def after(tenant_id: UUID, case_id: UUID) -> dict:
        """The case as the action left it, so the page can show how it ended."""
        async with db.transaction(tenant_id) as conn:
            return await console.one_case(conn, tenant_id, case_id)

    @app.post("/api/cases/{case_id}/search-again")
    async def search_again(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.search_again, case_id)
        return await after(tenant_id, case_id)

    @app.post("/api/cases/{case_id}/assign")
    async def assign(tenant_id: Tenant, case_id: UUID, body: Assignment) -> dict:
        await owner_does(tenant_id, owner.assign, case_id, body.caregiver_id)
        return await after(tenant_id, case_id)

    @app.post("/api/cases/{case_id}/close-unfilled")
    async def close_unfilled(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.close_unfilled, case_id)
        return await after(tenant_id, case_id)

    @app.post("/api/cases/{case_id}/accept")
    async def accept(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.accept, case_id)
        return await after(tenant_id, case_id)

    @app.post("/api/cases/{case_id}/turn-down")
    async def turn_down(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.turn_down, case_id)
        return await after(tenant_id, case_id)

    @app.post("/api/cases/{case_id}/done")
    async def done(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.done, case_id)
        return await after(tenant_id, case_id)

    # --- the care coordinator (spec 010, section 3.12) --------------------------
    #
    # No screen is built for reports yet. A care case is on the console with
    # every other case; its two actions are here.

    @app.post("/api/cases/{case_id}/spoke-to-family")
    async def spoke_to_family(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.spoke_to_family, case_id)
        return await after(tenant_id, case_id)

    @app.post("/api/cases/{case_id}/nothing-wrong")
    async def nothing_wrong(tenant_id: Tenant, case_id: UUID) -> dict:
        await owner_does(tenant_id, owner.nothing_wrong, case_id)
        return await after(tenant_id, case_id)

    @app.get("/api/reports")
    async def list_reports(tenant_id: Tenant) -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return await console.list_reports(conn)

    @app.get("/api/reports/{report_id}")
    async def one_report(tenant_id: Tenant, report_id: UUID) -> dict:
        async with db.transaction(tenant_id) as conn:
            try:
                return await console.report_in_full(conn, tenant_id, report_id)
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None

    # --- the weekly question (spec 011, section 3.9) ------------------------------

    @app.get("/api/weekly-questions")
    async def list_weekly_questions(tenant_id: Tenant) -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return await console.list_weekly(conn, tenant_id)

    @app.get("/api/weekly-questions/{question_id}")
    async def one_weekly_question(tenant_id: Tenant, question_id: UUID) -> dict:
        async with db.transaction(tenant_id) as conn:
            try:
                return await console.weekly_in_full(conn, tenant_id, question_id)
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None

    @app.get("/api/chats/{person_id}")
    async def chat(tenant_id: Tenant, person_id: UUID) -> dict:
        async with db.transaction(tenant_id) as conn:
            try:
                return await console.chat(conn, person_id)
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None

    @app.post("/api/chats/{person_id}/take-over")
    async def take_over(tenant_id: Tenant, person_id: UUID) -> dict:
        case_id, _ = await owner_does(tenant_id, owner.take_over, person_id)
        return {"case_id": str(case_id)}

    @app.post("/api/chats/{person_id}/messages", status_code=202)
    async def write(tenant_id: Tenant, person_id: UUID, body: OwnerMessage) -> dict:
        async with db.transaction(tenant_id) as conn:
            if await console.messages_used(conn) >= settings.sandbox_max_owner_messages:
                raise HTTPException(429, "This sandbox has reached its limit of owner "
                                         "messages. Start a new sandbox to carry on.")
            try:
                saved = await owner.write(conn, tenant_id, person_id, body.text,
                                          body.client_message_id)
            except owner.Refused as refused:
                raise HTTPException(409, str(refused)) from None
        return {"duplicate": not saved}

    # --- the front desk (spec 005) ---------------------------------------------

    @app.post("/api/front-desk/visitors", status_code=201)
    async def new_family(tenant_id: Tenant) -> dict:
        """Someone who has never written before, for the visitor to write as.
        They join the same chat, and the same gateway, as everyone else."""
        async with db.transaction(tenant_id) as conn:
            try:
                person = await enquiries.new_enquirer(conn, tenant_id, made_by="visitor")
            except enquiries.TooMany:
                raise HTTPException(429, "This sandbox already has its "
                                         f"{enquiries.MAX_VISITOR_FAMILIES} new families. "
                                         "Write as one of them.") from None
        return {"id": str(person.id), "name": person.name}

    @app.get("/api/front-desk/facts")
    async def desk_facts(tenant_id: Tenant) -> dict:
        async with db.transaction(tenant_id) as conn:
            return await console.desk_facts(conn, tenant_id)

    @app.get("/api/enquiries")
    async def list_enquiries(tenant_id: Tenant,
                             state: Literal["open", "closed"] = "open") -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return await console.list_enquiries(conn, state)

    @app.get("/api/enquiries/{enquiry_id}")
    async def one_enquiry(tenant_id: Tenant, enquiry_id: UUID) -> dict:
        async with db.transaction(tenant_id) as conn:
            try:
                return await console.enquiry_in_full(conn, tenant_id, enquiry_id)
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None

    async def close_enquiry(tenant_id: UUID, enquiry_id: UUID, outcome: str) -> dict:
        await owner_does(tenant_id, owner.close_enquiry, enquiry_id, outcome)
        async with db.transaction(tenant_id) as conn:
            return await console.one_enquiry(conn, enquiry_id)

    @app.post("/api/enquiries/{enquiry_id}/won")
    async def enquiry_won(tenant_id: Tenant, enquiry_id: UUID) -> dict:
        return await close_enquiry(tenant_id, enquiry_id, "won")

    @app.post("/api/enquiries/{enquiry_id}/lost")
    async def enquiry_lost(tenant_id: Tenant, enquiry_id: UUID) -> dict:
        return await close_enquiry(tenant_id, enquiry_id, "lost")

    # --- the recruiter (spec 008, section 3.11) --------------------------------
    #
    # No screen is built for this yet. These give one everything it needs: it
    # would format nothing and decide nothing.

    @app.post("/api/recruiter/applicants", status_code=201)
    async def new_applicant(tenant_id: Tenant) -> dict:
        """Someone who wants to work as a caregiver, for the visitor to write
        as. Their chat then uses the same endpoints as everyone else's."""
        async with db.transaction(tenant_id) as conn:
            try:
                person = await applications.new_applicant(conn, tenant_id, made_by="visitor")
            except applications.TooMany:
                raise HTTPException(429, "This sandbox already has its "
                                         f"{applications.MAX_VISITOR_APPLICANTS} applicants. "
                                         "Write as one of them.") from None
        return {"id": str(person.id), "name": person.name}

    @app.get("/api/applications")
    async def list_applications(
        tenant_id: Tenant,
        stage: Literal["interviewing", "ready", "shortlisted", "closed"] | None = None,
    ) -> list[dict]:
        async with db.transaction(tenant_id) as conn:
            return await console.list_applications(conn, tenant_id, stage,
                                                   model=marker is not None)

    @app.get("/api/applications/{application_id}")
    async def one_application(tenant_id: Tenant, application_id: UUID) -> dict:
        async with db.transaction(tenant_id) as conn:
            try:
                return await console.application_in_full(conn, tenant_id, application_id,
                                                         model=marker is not None)
            except owner.NotFound as missing:
                raise HTTPException(404, str(missing)) from None

    async def decide_application(tenant_id: UUID, application_id: UUID,
                                 action: Callable[..., Awaitable[None]]) -> dict:
        await owner_does(tenant_id, action, application_id)
        async with db.transaction(tenant_id) as conn:
            return await console.one_application(conn, tenant_id, application_id,
                                                 model=marker is not None)

    @app.post("/api/applications/{application_id}/shortlist")
    async def shortlist_application(tenant_id: Tenant, application_id: UUID) -> dict:
        return await decide_application(tenant_id, application_id, owner.shortlist)

    @app.post("/api/applications/{application_id}/close")
    async def close_application(tenant_id: Tenant, application_id: UUID) -> dict:
        return await decide_application(tenant_id, application_id, owner.close_application)

    @app.post("/api/applications/{application_id}/check-again")
    async def check_application_again(tenant_id: Tenant, application_id: UUID) -> dict:
        """Ask for the two answers to be held against the checklist again
        (spec 009, section 3.6). It decides nothing about the applicant."""
        return await decide_application(
            tenant_id, application_id, partial(owner.check_again, model=marker is not None))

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
        other, and the system does the rest.

        The message carries what it means, like every simulated message: which
        shift it is about. Left to a reader, "Aaj nahi aa paungi" is taken to be
        about the caregiver's first shift, and from seven to eight, morning and
        evening, that is the one they are on now, which cannot be cancelled."""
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
                sim={"intent": "cancel", "shift_id": str(shift.id)},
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

    @app.post("/api/demo/hard-case", status_code=202)
    async def demo_hard_case(tenant_id: Tenant) -> dict:
        """The console's demo (spec 004, 3.10): a shift is cancelled, and the
        simulated caregivers make it a hard one. The first one asked says "yes,
        but only after 9" and the rest say no, so the owner gets a condition to
        decide on and then a shift nobody covered. Nothing is changed here but
        a setting: the simulator still only sends messages."""
        async with db.transaction(tenant_id) as conn:
            shift_id = await cancel_next_shift(conn, tenant_id)
            await conn.execute(
                text("UPDATE tenants SET settings = settings || jsonb_build_object("
                     "'hard_shifts', COALESCE(settings->'hard_shifts', '[]'::jsonb) "
                     "|| to_jsonb(CAST(:s AS text))) WHERE id = :t"),
                {"s": str(shift_id), "t": tenant_id},
            )
        return {"shift_id": str(shift_id)}

    @app.post("/api/demo/enquiry", status_code=202)
    async def demo_enquiry(tenant_id: Tenant) -> dict:
        """The enquiries screen's demo (spec 005, 3.10): a simulated family
        writes in now and answers each question, so the visitor watches an
        enquiry go from the first message to a booked callback. Only a person
        and a timer are made here: the family still only sends messages."""
        async with db.transaction(tenant_id) as conn:
            try:
                person = await sim_families.demo(conn, tenant_id)
            except enquiries.TooMany:
                raise HTTPException(429, "This sandbox has had its "
                                         f"{enquiries.MAX_DEMO_FAMILIES} demo enquiries. "
                                         "Write as a new family yourself.") from None
        return {"person_id": str(person.id), "name": person.name}

    @app.post("/api/demo/weekly-question", status_code=202)
    async def demo_weekly_question(tenant_id: Tenant) -> dict:
        """The sandbox's "ask a family the weekly question" (spec 011, 3.9).

        A sandbox rarely lives a week of its own time, so this brings one
        family's weekly timer forward to now. It skips no rule: the family is
        one that may be asked, and a refusal says why in a sentence and
        leaves nothing behind.
        """
        over = HTTPException(429, "This sandbox has had its "
                                  f"{MAX_DEMO_WEEKLY_QUESTIONS} demo weekly questions.")
        counting = text("SELECT count(*) FROM events WHERE type = 'demo.weekly_question'")
        async with db.transaction(tenant_id) as conn:
            if (await conn.execute(counting)).scalar_one() >= MAX_DEMO_WEEKLY_QUESTIONS:
                raise over
            try:
                question_id = await care_weekly.ask_now(conn, tenant_id)
            except care_weekly.CannotAsk as no:
                raise HTTPException(409, str(no)) from None
            # Counted again with the agency's row locked, so a double click
            # cannot pass the limit. The lock comes after the family's and the
            # visits', never before: a send job counts a model call on this
            # row while it holds a person.
            await conn.execute(text("SELECT 1 FROM tenants WHERE id = :t FOR UPDATE"),
                               {"t": tenant_id})
            if (await conn.execute(counting)).scalar_one() >= MAX_DEMO_WEEKLY_QUESTIONS:
                raise over
            asked = await console.weekly_in_full(conn, tenant_id, question_id)
            await events.record(
                conn, tenant_id, "demo.weekly_question", subject_type="weekly",
                subject_id=str(question_id),
                reason=f"Demo: {asked['family']['name']} was asked how "
                       f"{asked['client']['name']}'s care has been this week",
                data={"question_id": str(question_id), "client_id": asked["client"]["id"],
                      "family_id": asked["family"]["id"]},
            )
        return {key: value for key, value in asked.items() if key not in ("case", "trail")}

    @app.post("/api/demo/care-problem", status_code=202)
    async def demo_care_problem(tenant_id: Tenant) -> dict:
        """The sandbox's "a caregiver reports a problem" (spec 010, 3.12).

        It adds one short visit that is under way and ends in ten sandbox
        minutes, with a free caregiver checked in. Nothing else is arranged: the visit
        ends by its own timer, its report opens, and the simulated caregiver's
        answer carries a planted problem because this step names the visit.
        """
        async with db.transaction(tenant_id) as conn:
            # Locked before counting, so a double click cannot pass the limit.
            await conn.execute(text("SELECT 1 FROM tenants WHERE id = :t FOR UPDATE"),
                               {"t": tenant_id})
            made = (
                await conn.execute(
                    text("SELECT count(*) FROM events WHERE type = 'demo.care_problem'"))
            ).scalar_one()
            if made >= MAX_DEMO_CARE_PROBLEMS:
                raise HTTPException(429, "This sandbox has had its "
                                         f"{MAX_DEMO_CARE_PROBLEMS} demo reports.")
            row = (
                await conn.execute(
                    text(
                        """
                        WITH slot AS (
                            SELECT tenant_now(:t) - interval '50 minutes' AS starts_at,
                                   tenant_now(:t) + interval '10 minutes' AS ends_at
                        )
                        INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at,
                                            ends_at, status, confirmed_at, checked_in_at)
                        SELECT :t, c.id, p.id, slot.starts_at, slot.ends_at, 'checked_in',
                               slot.starts_at, slot.starts_at
                        FROM slot,
                             LATERAL (
                                -- A client with a family to tell: one with no
                                -- visit at this hour if there is one. (When the
                                -- day shifts hand over to the night's, nobody
                                -- is without one.)
                                SELECT c.id FROM clients c
                                WHERE c.family_id IS NOT NULL
                                ORDER BY EXISTS (
                                    SELECT 1 FROM shifts s WHERE s.client_id = c.id
                                      AND s.starts_at < slot.ends_at
                                      AND s.ends_at > slot.starts_at),
                                  (SELECT count(*) FROM shifts s
                                   WHERE s.client_id = c.id), c.name
                                LIMIT 1) c,
                             LATERAL (
                                -- someone free, with no report or chat of their
                                -- own in the way, whom no visitor is playing
                                SELECT p.id FROM people p
                                WHERE p.role = 'caregiver' AND NOT EXISTS (
                                    SELECT 1 FROM shifts s WHERE s.caregiver_id = p.id
                                      AND s.starts_at < slot.ends_at + :rest * interval '1 hour'
                                      AND s.ends_at > slot.starts_at - :rest * interval '1 hour')
                                  AND NOT EXISTS (
                                    SELECT 1 FROM conversations v WHERE v.person_id = p.id
                                      AND (v.channel = 'web' OR v.human_control))
                                  AND NOT EXISTS (
                                    SELECT 1 FROM shift_reports r WHERE r.caregiver_id = p.id
                                      AND r.state = 'open')
                                ORDER BY p.phone LIMIT 1) p
                        RETURNING id, caregiver_id
                        """
                    ),
                    {"t": tenant_id, "rest": shift_monitor.REST_HOURS},
                )
            ).first()
            if row is None:
                raise HTTPException(409, "Nobody is free to have been on a visit just now.")
            caregiver = (
                await conn.execute(text("SELECT name FROM people WHERE id = :p"),
                                   {"p": row.caregiver_id})
            ).scalar_one()
            # Only the end-of-shift timer applies to a visit already under way.
            await shift_monitor.schedule_shift_timers(conn, tenant_id, row.id)
            await events.record(
                conn, tenant_id, "demo.care_problem", subject_type="shift",
                subject_id=str(row.id),
                reason=f"Demo: {caregiver}'s visit ends in 10 minutes, and their report "
                       "will carry a problem",
                data={"shift_id": str(row.id), "caregiver_id": str(row.caregiver_id)},
            )
        return {"shift_id": str(row.id), "caregiver": caregiver,
                "caregiver_id": str(row.caregiver_id)}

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
            return [events.as_dict(e) for e in await events.list_after(conn, tenant_id, after)]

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
                    yield f"id: {event.id}\ndata: {json.dumps(events.as_dict(event))}\n\n"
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
        """The built web app. A page is a file: `/sandbox` is `sandbox.html`.

        A build gives every script and style file a new name and the pages name
        them. So a browser must ask again for a page each visit (it is told
        "unchanged" when it is), and may keep the named files for good. Without
        this a browser guesses how long a page stays fresh, and after a release
        shows yesterday's page asking for files that are gone.
        """
        if site is None or path.startswith("api/"):
            raise HTTPException(404, "Not found")
        wanted = (site / (path or "index.html")).resolve()
        for candidate in (wanted, wanted.with_name(wanted.name + ".html")):
            if candidate.is_relative_to(site) and candidate.is_file():
                named_by_the_build = candidate.is_relative_to(site / "_next" / "static")
                return FileResponse(candidate, headers={
                    "Cache-Control": KEEP_FOR_GOOD if named_by_the_build else "no-cache"})
        return FileResponse(site / "404.html", status_code=404,
                            headers={"Cache-Control": "no-cache"})

    return app

