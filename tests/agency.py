"""A tiny agency for the refill tests, plus helpers to talk to it.

One client, one booked caregiver (Meena), a family contact, and a line of spare
caregivers whose reliability falls in order, so the ranking is known in advance:
spare[0] is always asked first.
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text

from kinshift import clock, gateway, handlers, shift_monitor, spend
from kinshift.db import Database, from_json, to_json
from kinshift.llm import ScriptedDeskReader, ScriptedReader
from kinshift.worker import Worker

CANCEL = "Aaj raat nahi aa paungi"
YES = "Haan"
NO = "Nahi"
BUT = "par 9 baje ke baad"
HUH = "kya?"
GARBAGE = "~garbage~"
COMING = "Haan aa rahi hoon"
ARRIVED = "Pahunch gayi"
LEAVING = "Nikal rahi hoon"
BOOM = "~boom~"  # makes the stand-in reader fail, like a model that is down


def _answer(messages: list[str], items: list[str]) -> str:
    """Stands in for the model: fixed phrases map to fixed forms."""
    said = " ".join(messages)
    offer = next((n for n, label in enumerate(items, 1) if label.startswith("offer")), None)
    # A shift taken away for silence comes first: that is the one "I'm coming" is about.
    own = next((n for n, label in enumerate(items, 1) if label.startswith("your earlier")),
               None) or next(
        (n for n, label in enumerate(items, 1) if label.startswith("your")), None)
    if BOOM in said:
        raise RuntimeError("the model is down")
    if GARBAGE in said:
        return "this is not a form"
    if said == COMING:
        return json.dumps({"intent": "confirm", "item": own})
    if said == ARRIVED:
        return json.dumps({"intent": "check_in", "item": own})
    if said == LEAVING:
        return json.dumps({"intent": "check_out", "item": own})
    if said == CANCEL:
        return json.dumps({"intent": "cancel", "item": own})
    if said == YES:
        return json.dumps({"intent": "accept", "item": offer})
    if said == NO:
        return json.dumps({"intent": "decline", "item": offer})
    if said == f"{YES} {BUT}":
        return json.dumps({"intent": "conditional", "item": offer})
    return json.dumps({"intent": "unclear", "item": None})


@dataclass
class Agency:
    db: Database
    tenant: UUID
    meena: UUID
    family: UUID
    client: UUID
    shift: UUID
    spare: list[UUID]
    reader: ScriptedReader = field(default_factory=lambda: ScriptedReader(_answer))
    # Stands in for the model that reads a family's enquiry (tests/desk.py).
    desk: ScriptedDeskReader = field(default_factory=lambda: ScriptedDeskReader("{}"))

    # Stands in for a model that reads an applicant's answers (tests/recruit.py);
    # None: keyword matching, as in the app.
    recruit: Any = None
    # Stands in for a model that marks an applicant's answers against the
    # checklist (spec 009); None: keyword matching, as with no key.
    marker: Any = None
    # Stands in for a model that reads report answers and a client's family's
    # messages beside the word lists (spec 011); None: the lists read alone.
    care: Any = None
    # Stands in for the model that words the front desk's replies; None: fixed sentences.
    writer: Any = None
    writer_timeout: float = 8.0
    budget: spend.Budget = field(default_factory=spend.Budget)

    def worker(self) -> Worker:
        plain, staged, on_failure = handlers.build(
            self.reader, self.desk, self.writer, budget=self.budget,
            writer_timeout=self.writer_timeout, recruit=self.recruit, marker=self.marker,
            care=self.care)
        return Worker(self.db, plain, staged=staged, on_failure=on_failure,
                      only_tenant=self.tenant)

    async def say(self, person: UUID, body: str) -> None:
        async with self.db.transaction(self.tenant) as conn:
            await gateway.receive(
                conn,
                gateway.Inbound(
                    tenant_id=self.tenant, person_id=person, channel="sim",
                    external_conversation_id=str(person), external_message_id=str(uuid4()),
                    body=body,
                ),
            )

    async def advance(self, seconds: float) -> None:
        async with self.db.transaction() as conn:
            await clock.advance(conn, self.tenant, seconds)

    async def deliver(self) -> None:
        """Let the pause for follow-ups pass, then run everything that is ready."""
        await self.advance(5)
        await self.worker().run_until_idle()

    async def says(self, person: UUID, *bodies: str) -> None:
        for body in bodies:
            await self.say(person, body)
        await self.deliver()

    async def one(self, sql: str, **params):
        async with self.db.transaction(self.tenant) as conn:
            return (await conn.execute(text(sql), params)).one()

    async def all(self, sql: str, **params) -> list:
        async with self.db.transaction(self.tenant) as conn:
            return (await conn.execute(text(sql), params)).all()

    async def shift_row(self, shift: UUID | None = None):
        return await self.one(
            "SELECT status, caregiver_id, cancelled_by, search_wave, escalation_reason, "
            "opened_because, reminded_at, confirmed_at, checked_in_at, checked_out_at, "
            "extract(epoch FROM search_deadline - tenant_now(tenant_id)) AS deadline_in "
            "FROM shifts WHERE id = :s", s=shift or self.shift)

    async def offers(self, shift: UUID | None = None) -> dict[UUID, tuple[int, str]]:
        rows = await self.all(
            # Oldest first, so someone asked twice shows their latest offer.
            "SELECT caregiver_id, wave, status FROM offers WHERE shift_id = :s "
            "ORDER BY created_at, id",
            s=shift or self.shift)
        return {r.caregiver_id: (r.wave, r.status) for r in rows}

    async def sent_to(self, person: UUID) -> list[str]:
        rows = await self.all(
            "SELECT m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id "
            "WHERE c.person_id = :p AND m.direction = 'out' ORDER BY m.id", p=person)
        return [r.body for r in rows]

    async def events(self, type: str | None = None) -> list:
        rows = await self.all("SELECT type, reason, data FROM events ORDER BY id")
        return [r for r in rows if type is None or r.type == type]

    async def cases(self, status: str = "open", kind: str | None = None) -> list:
        """The owner's cases, oldest first, with their notes decoded."""
        rows = await self.all(
            "SELECT id, kind, status, shift_id, offer_id, person_id, reason, notes, outcome "
            "FROM cases WHERE status = :status ORDER BY seq", status=status)
        return [SimpleNamespace(**{**row._mapping, "notes": from_json(row.notes)})
                for row in rows if kind is None or row.kind == kind]

    async def act(self, action, *args):
        """One owner action in its own transaction, as the API runs it."""
        async with self.db.transaction(self.tenant) as conn:
            return await action(conn, self.tenant, *args)

    async def held(self, person: UUID) -> bool:
        return bool((await self.one(
            "SELECT COALESCE(bool_or(human_control), false) AS held FROM conversations "
            "WHERE person_id = :p", p=person)).held)

    async def add_shift(self, starts_at: datetime, caregiver: UUID | None) -> UUID:
        async with self.db.transaction(self.tenant) as conn:
            return (
                await conn.execute(
                    text(
                        "INSERT INTO shifts (tenant_id, client_id, caregiver_id, starts_at, "
                        "ends_at) VALUES (:t, :c, :g, :s, :e) RETURNING id"
                    ),
                    {"t": self.tenant, "c": self.client, "g": caregiver, "s": starts_at,
                     "e": starts_at + timedelta(hours=12)},
                )
            ).scalar_one()


async def build_agency(db: Database, tenant: UUID, start: datetime, *, spares: int = 10,
                       spare_attrs: dict | None = None, timers: bool = False) -> Agency:
    """`start` is the tenant's current time. The shift begins three hours later.

    With `timers`, the shift gets its reminder, confirmation, no-show and end
    timers, as every real shift does. The refill tests leave them off so that
    nothing but the search is going on."""
    def attrs(reliability: float) -> str:
        return to_json({"gender": "female", "shift_types": ["day", "night"],
                        "reliability": reliability, "urgent_offers": True,
                        **(spare_attrs or {})})

    meena, family, client = uuid4(), uuid4(), uuid4()
    spare = [uuid4() for _ in range(spares)]
    people = [
        {"id": meena, "role": "caregiver", "name": "Meena", "attrs": attrs(0.9)},
        {"id": family, "role": "family", "name": "Amit", "attrs": "{}"},
    ] + [
        {"id": person, "role": "caregiver", "name": f"Spare {n}",
         "attrs": attrs(round(0.95 - n * 0.02, 2))}
        for n, person in enumerate(spare)
    ]
    async with db.transaction(tenant) as conn:
        await conn.execute(
            text(
                "INSERT INTO people (id, tenant_id, role, name, language, pincode, attrs) "
                f"VALUES (:id, '{tenant}', :role, :name, 'hinglish', '122016', "
                "CAST(:attrs AS jsonb))"
            ),
            people,
        )
        await conn.execute(
            text(
                "INSERT INTO clients (id, tenant_id, name, pincode, family_id, prefs) "
                "VALUES (:id, :t, 'Mr Sharma', '122016', :family, CAST(:prefs AS jsonb))"
            ),
            {"id": client, "t": tenant, "family": family,
             "prefs": to_json({"caregiver_gender": "any", "area": "Sector 21"})},
        )
    agency = Agency(db, tenant, meena, family, client, uuid4(), spare)
    agency.shift = await agency.add_shift(start + timedelta(hours=3), meena)
    if timers:
        async with db.transaction(tenant) as conn:
            await shift_monitor.schedule_shift_timers(conn, tenant, agency.shift)
    return agency
