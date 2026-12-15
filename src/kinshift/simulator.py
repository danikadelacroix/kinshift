"""Run a whole made-up agency from start to finish, then check the rules.

A scenario is a small agency on a hand-set clock: a couple of days of shifts,
simulated caregivers with fixed habits, some cancellations, and (optionally)
faults such as duplicate deliveries and replies that arrive together. The clock
jumps from timer to timer, so two days take about a second.

Nothing here reaches into the system. Shifts change only because simulated
people send messages and timers go off, through the same gateway, worker and
handlers as real traffic (spec 002, rule 10).

After the run, `check` looks for anything that must never happen (section 3.5).
"""

import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import handlers, jobs, router, seed, shift_monitor, sim, tenants
from kinshift.db import Database, from_json, set_tenant
from kinshift.llm import RuleBasedReader
from kinshift.worker import Worker

START = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)  # 5:30 am in India
COVERED = ("scheduled", "confirmed", "checked_in", "completed")


@dataclass
class Outcome:
    seed: int
    shifts: int = 0
    needed_cover: int = 0  # shifts that had to be searched for at least once
    covered: int = 0  # ... and ended with a caregiver
    fillable: int = 0  # ... where someone who could be asked would have said yes
    covered_when_fillable: int = 0
    minutes_to_fill: list[float] = field(default_factory=list)
    duplicate_deliveries: int = 0
    events: int = 0
    final_statuses: dict[str, int] = field(default_factory=dict)
    violations: list[str] = field(default_factory=list)

    def summary(self) -> tuple:
        return (self.shifts, self.needed_cover, self.covered, self.fillable,
                self.covered_when_fillable, sorted(self.minutes_to_fill),
                self.duplicate_deliveries, self.events, sorted(self.final_statuses.items()))


async def run_scenario(
    db: Database,
    seed: int,
    *,
    caregivers: int = 14,
    clients: int = 6,
    days: int = 2,
    cancel_share: float = 0.35,
    faults: bool = True,
    workers: int = 1,
) -> Outcome:
    settings = {"debounce_seconds": 5, "simulate_replies": True, "sim_seed": seed,
                "sim_faults": faults}
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name=f"Scenario {seed}", kind="test", clock_mode="manual", manual_now=START,
            settings=settings,
        )
        await set_tenant(conn, tenant_id)
        await seed_scenario(conn, tenant_id, seed, settings, caregivers, clients, days,
                            cancel_share)
    try:
        plain, staged, on_failure = handlers.build(RuleBasedReader())
        crew = [Worker(db, plain, staged=staged, on_failure=on_failure, only_tenant=tenant_id)
                for _ in range(workers)]
        await asyncio.gather(*(w.run_until_idle(advance_clock=True, max_jobs=50_000)
                               for w in crew))
        await crew[0].run_until_idle(advance_clock=True, max_jobs=50_000)

        async with db.transaction(tenant_id) as conn:
            outcome = await measure(conn, tenant_id, seed, settings)
            outcome.violations = await check(conn, tenant_id)
        return outcome
    finally:
        async with db.transaction() as conn:
            await tenants.delete(conn, tenant_id)


async def seed_scenario(conn: AsyncConnection, tenant_id: UUID, seed_number: int,
                        settings: dict, caregivers: int, clients: int, days: int,
                        cancel_share: float) -> None:
    await seed.seed_demo_agency(conn, tenant_id, seed=seed_number, caregivers=caregivers,
                                clients=clients, days=days)
    await shift_monitor.schedule_shift_timers(conn, tenant_id)
    booked = await conn.execute(
        text(
            "SELECT s.id, s.caregiver_id, c.name, "
            "extract(epoch FROM s.starts_at - tenant_now(:t)) AS wait "
            "FROM shifts s JOIN clients c ON c.id = s.client_id "
            "WHERE s.status = 'scheduled' ORDER BY s.starts_at, c.name"
        ),
        {"t": tenant_id},
    )
    for shift in booked.all():
        key = f"{shift.name}@{round(float(shift.wait))}"
        if sim.roll(seed_number, key, "cancels") >= cancel_share:
            continue
        # Some time between now and ten minutes before the shift starts.
        latest = max(float(shift.wait) - 600, 60)
        delay = 60 + sim.roll(seed_number, key, "cancels-when") * (latest - 60)
        await jobs.enqueue(
            conn, tenant_id, "sim_say",
            {"intent": "cancel", "shift_id": str(shift.id), "person_id": str(shift.caregiver_id)},
            delay_seconds=delay,
        )


async def measure(conn: AsyncConnection, tenant_id: UUID, seed_number: int,
                  settings: dict) -> Outcome:
    outcome = Outcome(seed_number)
    statuses = {
        row.id: row.status
        for row in await conn.execute(text("SELECT id, status FROM shifts"))
    }
    outcome.shifts = len(statuses)
    for status in statuses.values():
        outcome.final_statuses[status] = outcome.final_statuses.get(status, 0) + 1

    rows = (
        await conn.execute(
            text(
                "SELECT type, subject_id, occurred_at, data FROM events "
                "WHERE type IN ('shift.search_started', 'shift.confirmed', 'message.duplicate') "
                "ORDER BY id"
            )
        )
    ).all()
    outcome.events = (await conn.execute(text("SELECT count(*) FROM events"))).scalar_one()

    phones = {str(r.id): r.phone or "" for r in await conn.execute(
        text("SELECT id, phone FROM people"))}
    searched: dict[UUID, datetime] = {}
    fillable: set[UUID] = set()
    for row in rows:
        if row.type == "message.duplicate":
            outcome.duplicate_deliveries += 1
            continue
        shift_id = UUID(row.subject_id)
        if row.type == "shift.search_started":
            searched[shift_id] = row.occurred_at
            could_ask = from_json(row.data).get("could_ask", [])
            which = await sim.shift_key(conn, shift_id)
            if any(sim.answer_to_offer(settings, phones[p], which) == "accept"
                   for p in could_ask):
                fillable.add(shift_id)
        elif shift_id in searched:
            minutes = (row.occurred_at - searched[shift_id]).total_seconds() / 60
            outcome.minutes_to_fill.append(round(minutes, 1))

    covered = {shift_id for shift_id in searched if statuses[shift_id] in COVERED}
    outcome.needed_cover = len(searched)
    outcome.covered = len(covered)
    outcome.fillable = len(fillable)
    outcome.covered_when_fillable = len(fillable & covered)
    return outcome


async def check(conn: AsyncConnection, tenant_id: UUID) -> list[str]:
    """Everything that must never be true at the end of a run. Empty means clean."""
    found: list[str] = []

    async def none(rule: str, sql: str, **params) -> None:
        rows = (await conn.execute(text(sql), params)).all()
        if rows:
            found.append(f"{rule}: {len(rows)} case(s), first {tuple(rows[0])}")

    await none(
        "I1 an accepted offer's caregiver is not the one on the shift",
        """
        SELECT o.shift_id, o.caregiver_id, s.caregiver_id, s.status
        FROM offers o JOIN shifts s ON s.id = o.shift_id
        WHERE o.status = 'accepted'
          AND (s.caregiver_id IS DISTINCT FROM o.caregiver_id
               OR s.status NOT IN ('confirmed', 'checked_in', 'completed'))
        """,
    )
    await none(
        "I1 a shift has two accepted offers",
        "SELECT shift_id FROM offers WHERE status = 'accepted' GROUP BY shift_id "
        "HAVING count(*) > 1",
    )
    await none(
        "I2 a caregiver holds two shifts with no rest between them",
        """
        SELECT a.caregiver_id, a.id, b.id FROM shifts a
        JOIN shifts b ON b.caregiver_id = a.caregiver_id AND a.id < b.id
        WHERE a.status IN ('scheduled', 'confirmed', 'checked_in', 'completed')
          AND b.status IN ('scheduled', 'confirmed', 'checked_in', 'completed')
          AND a.starts_at < b.ends_at + make_interval(hours => :rest)
          AND b.starts_at < a.ends_at + make_interval(hours => :rest)
        """,
        rest=shift_monitor.REST_HOURS,
    )
    await none(
        "I3 a shift was left open or searching",
        "SELECT id, status FROM shifts WHERE status IN ('open', 'searching')",
    )
    await none(
        "I4 someone who gave the shift up was offered it",
        "SELECT o.shift_id, o.caregiver_id FROM offers o JOIN shifts s ON s.id = o.shift_id "
        "WHERE o.caregiver_id = ANY(s.gave_up_ids) AND o.status = 'sent'",
    )
    zone = ZoneInfo(
        (await conn.execute(text("SELECT timezone FROM tenants WHERE id = :t"),
                            {"t": tenant_id})).scalar_one()
    )
    offered = await conn.execute(
        text(
            "SELECT o.shift_id, s.starts_at, p.attrs, c.prefs FROM offers o "
            "JOIN shifts s ON s.id = o.shift_id JOIN people p ON p.id = o.caregiver_id "
            "JOIN clients c ON c.id = s.client_id"
        )
    )
    for row in offered:
        attrs, prefs = from_json(row.attrs), from_json(row.prefs)
        wanted = prefs.get("caregiver_gender", "any")
        if wanted != "any" and attrs.get("gender") != wanted:
            found.append(f"I4 an offer went to someone of the wrong gender: {row.shift_id}")
        if router.shift_type(row.starts_at, zone) not in attrs.get("shift_types", []):
            found.append(f"I4 an offer went to someone who does not work that shift type: "
                         f"{row.shift_id}")
    await none(
        "I5 a confirmation without a message to the family",
        """
        SELECT e.subject_id FROM events e WHERE e.type = 'shift.confirmed'
          AND NOT EXISTS (
            SELECT 1 FROM events m WHERE m.type = 'message.queued'
              AND m.reason = 'Telling the family who is coming' AND m.id > e.id
              AND m.id < e.id + 40)
        """,
    )
    await none(
        "I5 an escalation without a reason",
        "SELECT id FROM shifts WHERE status = 'escalated' AND escalation_reason IS NULL",
    )
    await none(
        "I6 a job was left unfinished or failed",
        "SELECT id, kind, status, last_error FROM jobs WHERE tenant_id = :t "
        "AND status <> 'done'",
        t=tenant_id,
    )
    await none(
        "I7 a message was sent to a chat a person had taken over",
        "SELECT m.id FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.human_control AND m.direction = 'out' AND m.status = 'sent'",
    )
    await none(
        "I8 someone was sent the same message twice within a minute",
        """
        SELECT a.conversation_id, a.body FROM messages a
        JOIN messages b ON b.conversation_id = a.conversation_id AND b.id > a.id
            AND b.body = a.body AND b.direction = 'out'
        WHERE a.direction = 'out' AND a.status <> 'cancelled' AND b.status <> 'cancelled'
          AND b.occurred_at - a.occurred_at < interval '1 minute'
        """,
    )
    return found
