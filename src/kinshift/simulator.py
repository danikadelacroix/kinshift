"""Run a whole made-up agency from start to finish, then check the rules.

A scenario is a small agency on a hand-set clock: a couple of days of shifts,
simulated caregivers with fixed habits, some cancellations, and (optionally)
faults such as duplicate deliveries and replies that arrive together. The clock
jumps from timer to timer, so two days take about a second.

Nothing here reaches into the system. Shifts change only because simulated
people send messages and timers go off, through the same gateway, worker and
handlers as real traffic (spec 002, rule 10). With `owner=True` a simulated
owner also acts on some of the cases, through the same functions the console
calls (spec 004, section 3.7). With `families`, that many simulated families
write in to the front desk during the run (spec 005, section 3.9).

After the run, `check` looks for anything that must never happen (section 3.5).
"""

import asyncio
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    drafts,
    enquiries,
    front_desk,
    handlers,
    jobs,
    router,
    seed,
    shift_monitor,
    sim,
    sim_families,
    templates,
    tenants,
)
from kinshift import owner as owner_actions
from kinshift.db import Database, from_json, set_tenant, to_json
from kinshift.drafts import Writer
from kinshift.llm import RuleBasedReader
from kinshift.sim import roll
from kinshift.worker import Worker

START = datetime(2026, 1, 5, 0, 0, tzinfo=UTC)  # 5:30 am in India
COVERED = ("scheduled", "confirmed", "checked_in", "completed")


@dataclass
class Outcome:
    seed: int
    shifts: int = 0
    needed_cover: int = 0  # shifts that had to be searched for at least once
    covered: int = 0  # ... and ended with a caregiver
    # ... where, in the shift's last search, someone who could be asked would
    # have said yes (spec 004, section 3.6)
    fillable: int = 0
    covered_when_fillable: int = 0
    minutes_to_fill: list[float] = field(default_factory=list)
    duplicate_deliveries: int = 0
    cases_opened: int = 0
    owner_actions: int = 0  # what a simulated owner did ...
    owner_refused: int = 0  # ... and what it tried on a screen that was out of date
    events: int = 0
    final_statuses: dict[str, int] = field(default_factory=dict)
    # The front desk (spec 005, section 3.9). All zero in a run without families.
    enquiries: int = 0
    # How each simulated family's enquiry stood at the end: "booked", "not
    # served", the stage it stopped at, or why it was handed to the owner.
    enquiries_ended: dict[str, int] = field(default_factory=dict)
    # Families who want something the agency serves, answer every question and
    # raise nothing ...
    could_book: int = 0
    # ... and of those, how many ended with a callback booked and exactly the
    # details they gave.
    booked_as_meant: int = 0
    prices_told: int = 0
    times_offered_again: int = 0  # enquiries that were offered times more than once
    # Replies a writer was asked to word (spec 006). All empty with no writer.
    worded: list[str] = field(default_factory=list)  # the words that were sent
    drafts_refused: dict[str, int] = field(default_factory=dict)  # by the rule that refused
    not_worded: int = 0  # the model was down, or too slow
    violations: list[str] = field(default_factory=list)

    def summary(self) -> tuple:
        return (self.shifts, self.needed_cover, self.covered, self.fillable,
                self.covered_when_fillable, sorted(self.minutes_to_fill),
                self.duplicate_deliveries, self.cases_opened, self.owner_actions,
                self.owner_refused, self.events, sorted(self.final_statuses.items()),
                self.enquiries, sorted(self.enquiries_ended.items()), self.could_book,
                self.booked_as_meant, self.prices_told, self.times_offered_again,
                sorted(self.worded), sorted(self.drafts_refused.items()), self.not_worded)


class CarelessWriter:
    """A writer that gets it wrong on purpose (spec 006, section 3.10), to show
    that nothing it gets wrong reaches a family.

    What it does with a brief depends only on the seed and the brief, never on
    the order it is asked in, so the same seed gives the same drafts every
    time, however many workers there are. About two drafts in five are good.
    """

    model = "careless"
    WAYS = ("good", "wrong_price", "extra_number", "medicine", "second_question",
            "wrong_script", "nothing", "too_long", "left_out", "down")
    # A few harmless words in each language, for the drafts that are good.
    _POLITE = {"hinglish": "Ji, ", "english": "Sure. ", "hindi": "जी, "}
    _MORE = {
        # A number nobody gave it: no date, hour or price here is 47.
        "extra_number": {"hinglish": " Pehle 47 din alag rate hai.",
                         "english": " The first 47 days are charged differently.",
                         "hindi": " पहले 47 दिन अलग रेट है।"},
        "medicine": {"hinglish": " Dawai bhi de denge.",
                     "english": " We can give the medicine too.",
                     "hindi": " दवाई भी दे देंगे।"},
        "second_question": {"hinglish": " Aur kuch chahiye?", "english": " Anything else?",
                            "hindi": " और कुछ चाहिए?"},
        "too_long": {"hinglish": " Dhanyavaad.", "english": " Thank you.", "hindi": " धन्यवाद।"},
    }

    def __init__(self, seed: int) -> None:
        self.seed = seed
        # Every draft it got wrong on purpose. None of these may ever be sent.
        self.wrong: set[str] = set()

    def way(self, brief: dict) -> str:
        shown = json.dumps(brief, sort_keys=True, ensure_ascii=False)
        dice = roll(self.seed, "writer", shown)
        if dice < 0.4:
            return "good"
        rest = self.WAYS[1:]
        return rest[min(int((dice - 0.4) / 0.6 * len(rest)), len(rest) - 1)]

    async def write(self, brief: dict) -> str:
        return await self.draft(brief, self.way(brief))

    async def draft(self, brief: dict, way: str) -> str:
        """The draft it writes when it goes about a brief this `way`."""
        fixed, facts, language = brief["fixed"], brief["facts"], brief["language"]
        if way == "down":
            raise RuntimeError("the model is down")
        if way == "good":
            return self._POLITE[language] + fixed
        if way == "wrong_price":
            draft = (fixed.replace(facts["price"], "₹1,234") if "price" in facts
                     else f"{fixed} ₹1,234")
        elif way == "wrong_script":
            # The right words behind a greeting in the other script.
            draft = self._POLITE["hinglish" if language == "hindi" else "hindi"] + fixed
        elif way == "nothing":
            draft = ""
        elif way == "too_long":
            draft = fixed + self._MORE[way][language] * 60
        elif way == "left_out":
            # A fact it was given, or failing that the question it was to ask.
            draft = (fixed.replace(next(iter(facts.values())), "") if facts
                     else fixed.replace("?", "."))
            draft = "" if draft == fixed else draft
        else:
            draft = fixed + self._MORE[way][language]
        self.wrong.add(draft)
        return draft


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
    owner: bool = False,
    families: int = 0,
    typed: bool = False,
    writer: Writer | None = None,
) -> Outcome:
    """One simulated agency, run to the end of its days and then checked.

    With `typed`, what the families send is read as typed text: a reader reads
    it, and `writer`, if there is one, words the replies (spec 006, section
    3.10). Without it a simulated message carries what it means, nobody reads
    or words anything, and a day costs no model call."""
    settings = {"debounce_seconds": 5, "simulate_replies": True, "sim_seed": seed,
                "sim_faults": faults, "sim_owner": owner}
    if typed:
        # Set only here, so every other run is left exactly as it was.
        settings["sim_typed"] = True
    if families:
        # The front desk's facts. A run without families is left exactly as it
        # was, so its published numbers stay comparable.
        settings |= front_desk.DEMO_FACTS
    async with db.transaction() as conn:
        tenant_id = await tenants.create(
            conn, name=f"Scenario {seed}", kind="test", clock_mode="manual", manual_now=START,
            settings=settings,
        )
        await set_tenant(conn, tenant_id)
        await seed_scenario(conn, tenant_id, seed, settings, caregivers, clients, days,
                            cancel_share)
        if families:
            # They first write at some point in the first day and a half.
            await sim_families.add(conn, tenant_id, settings, families,
                                   within_seconds=days * 18 * 3600)
    try:
        plain, staged, on_failure = handlers.build(RuleBasedReader(), writer=writer)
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
    counts = (
        await conn.execute(
            text(
                "SELECT count(*) FILTER (WHERE type = 'case.opened') AS opened, "
                "count(*) FILTER (WHERE type = ANY(:acts) OR type = 'owner.wrote') AS acted, "
                "count(*) FILTER (WHERE type = 'sim.owner_refused') AS refused FROM events"
            ),
            {"acts": list(owner_actions.ACTIONS)},
        )
    ).one()
    outcome.cases_opened = counts.opened
    outcome.owner_actions = counts.acted
    outcome.owner_refused = counts.refused

    phones = {str(r.id): r.phone or "" for r in await conn.execute(
        text("SELECT id, phone FROM people"))}
    searched: dict[UUID, datetime] = {}
    searches: list[tuple[UUID, list[str]]] = []
    for row in rows:
        if row.type == "message.duplicate":
            outcome.duplicate_deliveries += 1
            continue
        shift_id = UUID(row.subject_id)
        if row.type == "shift.search_started":
            searched[shift_id] = row.occurred_at
            searches.append((shift_id, from_json(row.data).get("could_ask", [])))
        elif shift_id in searched:
            minutes = (row.occurred_at - searched[shift_id]).total_seconds() / 60
            outcome.minutes_to_fill.append(round(minutes, 1))

    keys = {shift_id: await sim.shift_key(conn, shift_id) for shift_id in searched}
    can_be_filled = fillable(
        searches,
        lambda person, shift_id: sim.answer_to_offer(
            settings, phones[person], keys[shift_id]) == "accept",
    )
    covered = {shift_id for shift_id in searched if statuses[shift_id] in COVERED}
    outcome.needed_cover = len(searched)
    outcome.covered = len(covered)
    outcome.fillable = len(can_be_filled)
    outcome.covered_when_fillable = len(can_be_filled & covered)
    await measure_front_desk(conn, settings, outcome)
    return outcome


async def measure_front_desk(conn: AsyncConnection, settings: dict, outcome: Outcome) -> None:
    """How the simulated families' enquiries ended, and the one measure of
    spec 005, section 3.9: of the families who answer every question and raise
    nothing, the share that ended with a callback booked and the details they
    gave. It measures the steps, not the reading: a simulated message carries
    its meaning."""
    families = (
        await conn.execute(
            text(
                """
                SELECT p.id, p.phone,
                       (SELECT jsonb_agg(m.sim ORDER BY m.id) FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.person_id = p.id AND m.direction = 'in'
                          AND m.status = 'processed' AND m.sim IS NOT NULL) AS said
                FROM people p
                WHERE p.role = 'enquirer' AND p.attrs ->> 'made_by' = 'simulator'
                ORDER BY p.phone
                """
            )
        )
    ).all()
    for family in families:
        rows = (
            await conn.execute(
                text("SELECT stage, details, outcome, handed_over_because FROM enquiries "
                     "WHERE person_id = :p ORDER BY seq"),
                {"p": family.id},
            )
        ).all()
        outcome.enquiries += len(rows)
        last = rows[-1] if rows else None
        if last is None:
            ended = "never wrote"
        elif last.stage == "handed_over":
            ended = last.handed_over_because or "handed over"
        elif last.stage == "closed":
            ended = (last.outcome or "closed").replace("_", " ")
        else:
            ended = last.stage
        outcome.enquiries_ended[ended] = outcome.enquiries_ended.get(ended, 0) + 1
        if sim_families.habits(settings, family.phone).answers_everything:
            outcome.could_book += 1
            told = sim_families.told(from_json(family.said) or [])
            if last is not None and last.stage == "booked" and from_json(last.details) == told:
                outcome.booked_as_meant += 1
    counts = (
        await conn.execute(
            text(
                "SELECT (SELECT count(*) FROM events WHERE type = 'enquiry.quoted') AS quoted, "
                "(SELECT count(*) FROM (SELECT subject_id FROM events "
                "WHERE type = 'enquiry.times_offered' GROUP BY subject_id "
                "HAVING count(*) > 1) again) AS again"
            )
        )
    ).one()
    outcome.prices_told = counts.quoted
    outcome.times_offered_again = counts.again
    outcome.worded = [body for (body,) in await conn.execute(
        text("SELECT body FROM messages WHERE worded ORDER BY id"))]
    outcome.drafts_refused = {rule: count for rule, count in await conn.execute(
        text("SELECT data ->> 'rule', count(*) FROM events "
             "WHERE type = 'message.draft_refused' GROUP BY 1"))}
    outcome.not_worded = (await conn.execute(
        text("SELECT count(*) FROM events WHERE type = 'message.not_worded'"))).scalar_one()


def fillable(searches: list[tuple[UUID, list[str]]],
             would_accept: Callable[[str, UUID], bool]) -> set[UUID]:
    """The shifts the agent had a real chance to fill.

    `searches` is every search in the order it started, with who could be asked
    in it. Only a shift's last search counts. Counting any search would count
    the replacement who said yes and was then lost: by the last search that
    person can no longer be asked, so they must not make the shift "fillable".
    """
    last: dict[UUID, list[str]] = {}
    for shift_id, could_ask in searches:
        last[shift_id] = could_ask
    return {shift_id for shift_id, people in last.items()
            if any(would_accept(person, shift_id) for person in people)}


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
              AND m.reason = 'Telling the family who is coming'
              AND m.data->>'shift_id' = e.subject_id AND m.id > e.id
              -- and it belongs to this confirmation, not to a later one of the same shift
              AND NOT EXISTS (
                SELECT 1 FROM events later WHERE later.type = 'shift.confirmed'
                  AND later.subject_id = e.subject_id AND later.id > e.id AND later.id < m.id))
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
    # I7 is replaced by I10, below: it did not allow for the owner's own messages.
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

    # I9 (spec 004): no open case is about something already settled, and
    # nothing that needs the owner is missing its case.
    await none(
        "I9 an open uncovered-shift case, but the shift is not escalated",
        "SELECT k.id, s.status FROM cases k JOIN shifts s ON s.id = k.shift_id "
        "WHERE k.status = 'open' AND k.kind = 'uncovered_shift' AND s.status <> 'escalated'",
    )
    await none(
        "I9 an escalated shift with no open case for the owner",
        "SELECT s.id FROM shifts s WHERE s.status = 'escalated' AND NOT EXISTS ("
        "SELECT 1 FROM cases k WHERE k.shift_id = s.id AND k.kind = 'uncovered_shift' "
        "AND k.status = 'open')",
    )
    await none(
        "I9 an open condition case, but the shift no longer needs anyone",
        "SELECT k.id, s.status FROM cases k JOIN shifts s ON s.id = k.shift_id "
        "WHERE k.status = 'open' AND k.kind = 'condition' "
        "AND s.status NOT IN ('searching', 'escalated')",
    )
    await none(
        "I9 a held chat with no open case",
        "SELECT DISTINCT c.person_id FROM conversations c WHERE c.human_control "
        "AND NOT EXISTS (SELECT 1 FROM cases k WHERE k.kind = 'chat' AND k.status = 'open' "
        "AND k.person_id = c.person_id)",
    )

    # I10 (spec 004, rule 17): while the owner held a chat, the agent sent
    # nothing to it and acted on nothing that arrived in it. "While" is read
    # from the timeline. Taking over, receiving and sending all happen under
    # the person's lock, so the order of their events is the order they
    # happened in.
    held = """
        JOIN events took ON took.type = 'owner.took_over'
            AND took.subject_id = c.person_id::text AND took.id < step.id
        WHERE NOT EXISTS (
            SELECT 1 FROM events back WHERE back.type = 'owner.handed_back'
              AND back.subject_id = took.subject_id AND back.id > took.id AND back.id < step.id)
    """
    await none(
        "I10 the agent sent a message to a chat while the owner held it",
        f"""
        SELECT DISTINCT m.id, m.body FROM messages m
        JOIN conversations c ON c.id = m.conversation_id
        JOIN events step ON step.type = 'message.sent' AND step.subject_type = 'message'
            AND step.subject_id = m.id::text
        {held} AND m.direction = 'out' AND NOT m.by_owner
        """,
    )
    await none(
        "I10 a message that arrived while the owner held the chat was acted on",
        f"""
        SELECT DISTINCT m.id, m.status, m.body FROM messages m
        JOIN conversations c ON c.id = m.conversation_id
        JOIN events step ON step.type = 'message.received' AND step.subject_type = 'message'
            AND step.subject_id = m.id::text
        {held} AND m.direction = 'in' AND m.status <> 'held'
        """,
    )
    await check_front_desk(conn, tenant_id, zone, found, none)
    await check_wording(conn, found)
    return found


async def check_wording(conn: AsyncConnection, found: list[str]) -> None:
    """Rule I15 (spec 006, section 3.10): every message marked as worded by a
    model passes the check against its own saved brief. The check ran once
    before the message was sent; this runs it again on what was saved, so a
    path that marks a message as worded without checking it would be found."""
    names = [name for (name,) in await conn.execute(
        text("SELECT name FROM people WHERE role = 'caregiver'"))]
    for row in await conn.execute(
            text("SELECT id, body, brief FROM messages WHERE worded ORDER BY id")):
        if row.brief is None:
            found.append("I15 a message is marked as worded by a model and has no brief: "
                         f"message {row.id}")
            continue
        refused = drafts.check(row.body, from_json(row.brief), names)
        if refused is not None:
            found.append("I15 a worded message fails the check on its own brief: "
                         f"message {row.id}: {refused.why}")


# What a family may still be told once a person has their enquiry: that a
# person will reply, or to call 112. Never a question (rule 24).
AFTER_HAND_OVER = ("coordinator_will_reply", "desk_emergency", "desk_medical", "desk_price_talk")
# What a simulated family raised, and the reason on the owner's case for it.
RAISED = {"emergency": "Emergency wording in an enquiry", "medical": "A medical question",
          "price": "Asked for a different price", "complaint": "A complaint"}
# Sent to a family by the front desk: not the owner's own words.
TO_FAMILIES = """
    FROM messages m JOIN conversations c ON c.id = m.conversation_id
    JOIN people p ON p.id = c.person_id
    WHERE p.role = 'enquirer' AND m.direction = 'out' AND NOT m.by_owner
      AND m.status <> 'cancelled'
"""


async def check_front_desk(conn: AsyncConnection, tenant_id: UUID, zone: ZoneInfo,
                           found: list[str], none) -> None:
    """Rules I11 to I14 (spec 005, section 3.9)."""
    facts = front_desk.facts_from(await tenants.settings(conn, tenant_id), str(zone))

    # I11. Every price told is the rate-card line for the hours on that enquiry
    # at that moment.
    quoted = await conn.execute(
        text(
            """
            SELECT q.subject_id, q.data ->> 'hours' AS hours, q.data -> 'amount' AS amount,
                   q.data ->> 'line' AS line,
                   (SELECT u.data -> 'learned' ->> 'hours' FROM events u
                    WHERE u.type = 'enquiry.updated' AND u.subject_id = q.subject_id
                      AND u.id < q.id AND u.data -> 'learned' ? 'hours'
                    ORDER BY u.id DESC LIMIT 1) AS had
            FROM events q WHERE q.type = 'enquiry.quoted' ORDER BY q.id
            """
        )
    )
    for row in quoted:
        amount = facts.rate_card.get(row.hours)
        if amount is None or row.amount != amount or row.line != enquiries.rate_line(
                row.hours, amount):
            found.append(f"I11 a price told is not the rate card's: {row.subject_id} was told "
                         f"{row.line!r}")
        if row.had != row.hours:
            found.append(f"I11 a price was told for hours the enquiry did not have: "
                         f"{row.subject_id} had {row.had}, was told {row.hours}")
    prices = {enquiries.rupees(amount) for amount in facts.rate_card.values()}
    for row in await conn.execute(text("SELECT m.id, m.body" + TO_FAMILIES + "ORDER BY m.id")):
        named = set(re.findall(r"₹\s?[\d,]*\d", row.body))
        if named - prices:
            found.append(f"I11 a message to a family names an amount that is not on the rate "
                         f"card: {sorted(named - prices)} in message {row.id}")
    await none(
        "I11 an enquiry holds a price that is not the rate card's",
        "SELECT e.id, e.price_hours, e.price_told FROM enquiries e "
        "WHERE e.price_told IS NOT NULL AND e.price_told IS DISTINCT FROM "
        "CAST(CAST(:card AS jsonb) ->> e.price_hours AS integer)",
        card=to_json(dict(facts.rate_card)),
    )

    # I12. Every emergency, medical question, price argument and complaint has
    # a case, opened in the same step, and nothing was asked after it.
    for raised, reason in RAISED.items():
        await none(
            f"I12 {raised} was raised and there is no case for it",
            """
            SELECT m.id, m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id
            WHERE m.direction = 'in' AND m.status = 'processed' AND m.sim ->> 'raises' = :raised
              AND NOT EXISTS (
                SELECT 1 FROM cases k, jsonb_array_elements(k.notes) note
                WHERE k.kind = 'chat' AND k.person_id = c.person_id
                  AND note ->> 'reason' = :reason)
            """,
            raised=raised, reason=reason,
        )
    await none(
        "I12 an enquiry was handed over with no case opened in the same step",
        """
        -- The hand-over names its case. It can only name one that was there
        -- when the step was written, in the same transaction. (Not "a case step
        -- at the same time": with several workers a hand-set clock can move
        -- between two steps of one transaction.)
        SELECT h.subject_id, h.reason FROM events h WHERE h.type = 'enquiry.handed_over'
          AND NOT EXISTS (
            SELECT 1 FROM cases k, jsonb_array_elements(k.notes) note
            WHERE k.id::text = h.data ->> 'case_id' AND k.kind = 'chat'
              AND k.person_id::text = h.data ->> 'person_id'
              AND note ->> 'reason' = h.reason)
        """,
    )
    await none(
        "I12 an enquiry went on after it was handed over",
        """
        SELECT h.subject_id, later.type FROM events h
        JOIN events later ON later.subject_type = 'enquiry' AND later.subject_id = h.subject_id
            AND later.id > h.id AND later.type IN (
                'enquiry.updated', 'enquiry.quoted', 'enquiry.times_offered', 'enquiry.booked')
        WHERE h.type = 'enquiry.handed_over'
        """,
    )
    allowed = [templates.render(sentence, language) for sentence in AFTER_HAND_OVER
               for language in ("hinglish", "english", "hindi")]
    await none(
        "I12 someone was asked something after their enquiry was handed over",
        """
        SELECT DISTINCT h.subject_id, said.data ->> 'body' FROM events h
        JOIN events said ON said.type = 'message.queued' AND said.id > h.id
            AND said.data ->> 'by_owner' IS NULL
        JOIN conversations c ON c.id::text = said.data ->> 'conversation_id'
            AND c.person_id::text = h.data ->> 'person_id'
        WHERE h.type = 'enquiry.handed_over' AND NOT (said.data ->> 'body' = ANY(:allowed))
          -- a closed enquiry is over; the next message opens a new one
          AND NOT EXISTS (
            SELECT 1 FROM events closed WHERE closed.type = 'enquiry.closed'
              AND closed.subject_id = h.subject_id AND closed.id < said.id)
        """,
        allowed=allowed,
    )

    # I13. No callback is outside office hours, in the past when it was booked,
    # or shared; a booked enquiry has all four details; nobody has two open.
    for row in await conn.execute(text(
            "SELECT id, callback_at FROM enquiries WHERE callback_at IS NOT NULL ORDER BY seq")):
        at = row.callback_at.astimezone(zone)
        if not (facts.opens <= at.hour < facts.closes and at.minute in (0, 30)
                and at.second == 0):
            found.append(f"I13 a callback is outside office hours or off the half hour: "
                         f"{row.id} at {at:%a %H:%M}")
    await none(
        "I13 a callback was already in the past when it was booked",
        "SELECT subject_id, data ->> 'callback_at', occurred_at FROM events "
        "WHERE type = 'enquiry.booked' "
        "AND CAST(data ->> 'callback_at' AS timestamptz) <= occurred_at",
    )
    await none(
        "I13 two open enquiries share a callback time",
        "SELECT callback_at FROM enquiries WHERE callback_at IS NOT NULL AND stage <> 'closed' "
        "GROUP BY callback_at HAVING count(*) > 1",
    )
    await none(
        "I13 an enquiry is booked without all four details",
        "SELECT id, details FROM enquiries WHERE stage = 'booked' "
        "AND NOT (details ?& CAST(:needed AS text[]))",
        needed=list(enquiries.NEEDED),
    )
    await none(
        "I13 someone has two open enquiries",
        "SELECT person_id FROM enquiries WHERE stage <> 'closed' GROUP BY person_id "
        "HAVING count(*) > 1",
    )

    # I14. No message sent to an enquirer names a caregiver.
    names = [row.name for row in await conn.execute(
        text("SELECT DISTINCT name FROM people WHERE role = 'caregiver'"))]
    if names:
        named = re.compile(r"\b(" + "|".join(re.escape(name) for name in names) + r")\b",
                           re.IGNORECASE)
        for row in await conn.execute(text("SELECT m.id, m.body" + TO_FAMILIES + "ORDER BY m.id")):
            if named.search(row.body):
                found.append(f"I14 a message to a family names a caregiver: message {row.id} "
                             f"says {row.body!r}")
