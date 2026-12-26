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
write in to the front desk during the run (spec 005, section 3.9). With
`care`, every completed visit's caregiver is asked how it went and answers by
habit, the clients' families write in, and a simulated owner deals with the
care cases (spec 010, section 3.11).

After the run, `check` looks for anything that must never happen (section 3.5).
"""

import asyncio
import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from kinshift import (
    applications,
    care_family,
    care_notes,
    care_weekly,
    coordinator,
    drafts,
    enquiries,
    front_desk,
    handlers,
    jobs,
    marks,
    recruiter,
    router,
    seed,
    shift_monitor,
    sim,
    sim_applicants,
    sim_families,
    sim_reports,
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
    # The recruiter (spec 008, section 3.10). All zero in a run without applicants.
    applications: int = 0
    # How each simulated applicant's application stood at the end, by the
    # stage's own label; "Never wrote" for one who had not written yet.
    applications_ended: dict[str, int] = field(default_factory=dict)
    # Applicants who answer every question, the second time if not the first ...
    could_finish: int = 0
    # ... and of those, how many interviews finished with the five facts they meant,
    finished_as_meant: int = 0
    # and how many messages each of those applicants had to send.
    interview_messages: list[int] = field(default_factory=list)
    ids_replaced: int = 0  # messages an identity number was taken out of at the door
    asked_twice: int = 0  # questions asked a second time
    questions_given_up: int = 0  # ... and saved as "not answered"
    # The checklist (spec 009, section 3.9). No count here is of one applicant
    # against another: they are sums over a whole run (rule 49).
    interviews_finished: int = 0
    interviews_marked: int = 0  # ... and held against the checklist
    marks_made: int = 0  # "found" or "no words found", for a situation that was answered
    marks_found: int = 0
    marker_calls: int = 0  # model calls made to mark: none, for simulated applicants
    # The care coordinator (spec 010, section 3.11). All zero in a run without it.
    reports: int = 0
    # How each report stood at the end: every question answered, some given
    # up on, closed with no answer, passed to the owner, or still open.
    reports_ended: dict[str, int] = field(default_factory=dict)
    report_asked_twice: int = 0  # report questions asked a second time
    report_given_up: int = 0  # ... and saved as "not answered"
    # A problem the dice planted in a report: a no, their own words, problem
    # wording or an emergency. Counted for reports that exist.
    problems_planted: int = 0
    problems_said: int = 0  # ... that the caregiver did say
    # ... and of those said, whose words are on a case for the owner, whole.
    problems_reached: int = 0
    problems_never_said: int = 0  # planted on someone who stopped answering first
    care_cases: int = 0
    care_cases_ended: dict[str, int] = field(default_factory=dict)
    family_lines: int = 0  # the one line, sent
    # A line that was due and did not go, by why: the owner closed the case
    # first, the family had already been told, and so on.
    family_lines_held: dict[str, int] = field(default_factory=dict)
    family_messages: int = 0  # what the clients' families wrote in
    # ... and what became of each: answered from the roster, a care case with
    # their words, or handed to the owner.
    family_answers: dict[str, int] = field(default_factory=dict)
    # The note after a visit and the weekly question (spec 011, section 3.8).
    # All zero in a run without them.
    notes_told_us: int = 0  # notes sent that say the visit went as usual
    notes_plain: int = 0  # notes sent that say only who came and when
    notes_held: int = 0  # notes that waited for a care case ...
    notes_held_ended: dict[str, int] = field(default_factory=dict)  # ... and what became of each
    notes_moved: int = 0  # notes moved to six in the morning by quiet hours
    notes_not_sent: dict[str, int] = field(default_factory=dict)  # by why
    weekly_asked: int = 0
    weekly_asked_twice: int = 0
    weekly_ended: dict[str, int] = field(default_factory=dict)  # how each one asked ended
    weekly_not_asked: dict[str, int] = field(default_factory=dict)  # by why
    acknowledgements: int = 0  # thank-yous kept, with nothing sent and no case
    # What a family wrote that should reach the owner (all but a question
    # about the roster, a thank-you and a plain "fine"), and how much of it
    # is on a case, character for character.
    family_owed: int = 0
    family_reached: int = 0
    model_calls: int = 0  # every model call of the run, of any kind
    violations: list[str] = field(default_factory=list)

    def summary(self) -> tuple:
        return (self.shifts, self.needed_cover, self.covered, self.fillable,
                self.covered_when_fillable, sorted(self.minutes_to_fill),
                self.duplicate_deliveries, self.cases_opened, self.owner_actions,
                self.owner_refused, self.events, sorted(self.final_statuses.items()),
                self.enquiries, sorted(self.enquiries_ended.items()), self.could_book,
                self.booked_as_meant, self.prices_told, self.times_offered_again,
                sorted(self.worded), sorted(self.drafts_refused.items()), self.not_worded,
                self.applications, sorted(self.applications_ended.items()), self.could_finish,
                self.finished_as_meant, sorted(self.interview_messages), self.ids_replaced,
                self.asked_twice, self.questions_given_up, self.interviews_finished,
                self.interviews_marked, self.marks_made, self.marks_found, self.marker_calls,
                self.reports, sorted(self.reports_ended.items()), self.report_asked_twice,
                self.report_given_up, self.problems_planted, self.problems_said,
                self.problems_reached, self.problems_never_said, self.care_cases,
                sorted(self.care_cases_ended.items()), self.family_lines,
                sorted(self.family_lines_held.items()), self.family_messages,
                sorted(self.family_answers.items()), self.notes_told_us, self.notes_plain,
                self.notes_held, sorted(self.notes_held_ended.items()), self.notes_moved,
                sorted(self.notes_not_sent.items()), self.weekly_asked,
                self.weekly_asked_twice, sorted(self.weekly_ended.items()),
                sorted(self.weekly_not_asked.items()), self.acknowledgements,
                self.family_owed, self.family_reached, self.model_calls)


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

    # The ways it goes about the note after a visit (spec 011, section 3.7).
    # It is given blanks for the names, so the name it writes is one it made up.
    NOTE_WAYS = ("good", "wellbeing", "problem", "no_blank", "twice", "named", "usual",
                 "wrong_time", "extra_number", "second_question", "wrong_script", "nothing",
                 "too_long", "down")
    _NOTE_MORE = {
        "wellbeing": {"hinglish": " Woh bilkul theek hain.", "english": " They are doing well.",
                      "hindi": " वे बिल्कुल ठीक हैं।"},
        "problem": {"hinglish": " Unhe bukhar nahi tha.", "english": " There was no fever.",
                    "hindi": " उन्हें बुखार नहीं था।"},
        "twice": {"hinglish": " [CAREGIVER] ko dhanyavaad.", "english": " Thanks to [CAREGIVER].",
                  "hindi": " [CAREGIVER] को धन्यवाद।"},
        # Said of a visit whose caregiver told us no such thing.
        "usual": {"hinglish": " Visit roz jaisi rahi.", "english": " The visit went as usual.",
                  "hindi": " विज़िट रोज़ जैसी रही।"},
    }
    _SOMEBODY = {"hinglish": "unke", "english": "them", "hindi": "उनके"}

    def __init__(self, seed: int) -> None:
        self.seed = seed
        # Every draft it got wrong on purpose. None of these may ever be sent.
        self.wrong: set[str] = set()

    def way(self, brief: dict) -> str:
        shown = json.dumps(brief, sort_keys=True, ensure_ascii=False)
        dice = roll(self.seed, "writer", shown)
        if dice < 0.4:
            return "good"
        rest = (self.NOTE_WAYS if brief.get("kind") == drafts.NOTE else self.WAYS)[1:]
        return rest[min(int((dice - 0.4) / 0.6 * len(rest)), len(rest) - 1)]

    async def write(self, brief: dict) -> str:
        return await self.draft(brief, self.way(brief))

    async def draft(self, brief: dict, way: str) -> str:
        """The draft it writes when it goes about a brief this `way`."""
        if brief.get("kind") == drafts.NOTE:
            return self._note(brief, way)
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

    def _note(self, brief: dict, way: str) -> str:
        """A note's draft. It was given the note with a blank for each name."""
        form, facts, language = brief["form"], brief["facts"], brief["language"]
        if way == "down":
            raise RuntimeError("the model is down")
        if way == "good":
            return self._POLITE[language] + form
        if way in ("wellbeing", "problem", "twice"):
            draft = form + self._NOTE_MORE[way][language]
        elif way in ("extra_number", "second_question"):
            draft = form + self._MORE[way][language]
        elif way == "no_blank":
            draft = form.replace(drafts.CLIENT, self._SOMEBODY[language])
        elif way == "named":
            draft = form.replace(drafts.CAREGIVER, "Didi")
        elif way == "usual":
            # Left out where the caregiver did tell us, added where they did not.
            draft = (form.replace(drafts.USUAL[language], "") if brief["told_us"]
                     else form + self._NOTE_MORE[way][language])
        elif way == "wrong_time":
            last = list(facts.values())[-1]
            draft = form[:form.rindex(last)] + "11:11 pm" + form[form.rindex(last) + len(last):]
        elif way == "wrong_script":
            draft = self._POLITE["hinglish" if language == "hindi" else "hindi"] + form
        elif way == "nothing":
            draft = ""
        else:
            draft = form + self._MORE["too_long"][language] * 60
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
    applicants: int = 0,
    care: bool = False,
    notes: bool | None = None,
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
    if applicants:
        # The recruiter's facts, and the areas it asks about, which are the
        # front desk's. Again only here: every other run is left as it was.
        settings |= front_desk.DEMO_FACTS | recruiter.DEMO_FACTS
    if care:
        # Reports after a visit, and a simulated owner for care cases only.
        # Again only here: with reports off nothing of the coordinator runs,
        # so every other run is left exactly as it was.
        settings |= coordinator.DEMO_FACTS | {"care_reports": True, "sim_care_owner": True}
    if care and notes is not False:
        # The note after a visit and the weekly question (spec 011). A week
        # here is one day, so that two days hold two of them, and the last
        # is named so that the run comes to an end. `notes=False` leaves them
        # off, to compare a shift's steps with them on and off.
        settings |= care_weekly.DEMO_FACTS | {
            "care_notes": True, "care_weekly": True, "care_weekly_days": 1,
            "care_weekly_open_seconds": 6 * 3600, "care_weekly_last": days,
            "sim_care_families": True}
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
        if applicants:
            await sim_applicants.add(conn, tenant_id, settings, applicants,
                                     within_seconds=days * 18 * 3600)
        if care:
            await sim_reports.add_families(conn, tenant_id, settings)
            await care_weekly.start(conn, tenant_id)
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
    await measure_recruiter(conn, settings, outcome)
    await measure_coordinator(conn, settings, outcome)
    return outcome


def _care_notes(rows) -> dict[str, set[str]]:
    """Every message on a care case's notes, by the shift the case is about."""
    held: dict[str, set[str]] = {}
    for row in rows:
        for note in from_json(row.notes):
            held.setdefault(str(row.shift_id), set()).update(note.get("messages", ()))
    return held


async def measure_coordinator(conn: AsyncConnection, settings: dict, outcome: Outcome) -> None:
    """What the reports, the care cases and the families' messages came to
    (spec 010, section 3.11). The simulator knows where each problem was
    planted from the dice alone: a phone and a shift's time."""
    outcome.model_calls = (
        await conn.execute(text("SELECT count(*) FROM model_calls"))).scalar_one()
    listed = (
        await conn.execute(text(
            """
            SELECT r.id, r.state, r.shift_id, p.phone,
                   (SELECT count(*) FROM shift_report_answers a WHERE a.report_id = r.id
                      AND a.answer <> 'not_answered') AS answered,
                   (SELECT count(*) FROM shift_report_answers a WHERE a.report_id = r.id
                      AND a.answer = 'not_answered') AS given_up
            FROM shift_reports r JOIN people p ON p.id = r.caregiver_id ORDER BY r.seq
            """))
    ).all()
    if not listed and not coordinator.facts_from(settings).on:
        return
    planted: set[str] = set()   # the shifts whose report the dice put a problem in
    for report in listed:
        outcome.reports += 1
        if report.state == "problem":
            ended = "Passed to the owner"
        elif report.state == "open":
            ended = "Still open at the end of the run"
        elif report.answered == len(coordinator.QUESTIONS):
            ended = "Finished, every question answered"
        elif report.answered:
            ended = "Finished, some questions not answered"
        else:
            ended = "Closed with nothing answered"
        outcome.reports_ended[ended] = outcome.reports_ended.get(ended, 0) + 1
        outcome.report_given_up += report.given_up
        way = sim_reports.habit(settings, report.phone or "",
                                await sim.shift_key(conn, report.shift_id))
        if settings.get("simulate_replies") and way in sim_reports.PLANTS:
            planted.add(str(report.shift_id))
    outcome.problems_planted = len(planted)
    outcome.report_asked_twice = (
        await conn.execute(text(
            "SELECT count(*) FROM events WHERE type = 'report.asked' "
            "AND data ->> 'time' = '2'"))
    ).scalar_one()

    # A problem that was said reached the owner if its words are on a care
    # case for that visit, whole. One that arrived after the report was over
    # is on the case for that person's chat instead.
    on_care = _care_notes((await conn.execute(text(
        "SELECT shift_id, notes FROM cases WHERE kind = 'care'"))).all())
    on_chat: dict[str, set[str]] = {}
    for row in await conn.execute(text(
            "SELECT person_id, notes FROM cases WHERE kind = 'chat'")):
        for note in from_json(row.notes):
            on_chat.setdefault(str(row.person_id), set()).update(note.get("messages", ()))
    said: set[str] = set()
    for row in await conn.execute(text(
            """
            SELECT m.body, m.sim, c.person_id FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE m.direction = 'in' AND m.sim ->> 'kind' = 'report' AND m.sim ? 'planted'
            ORDER BY m.id
            """)):
        meant = from_json(row.sim)
        if meant["planted"] == "follow_up":
            continue   # more words about a problem already counted
        outcome.problems_said += 1
        said.add(meant["shift_id"])
        if (row.body in on_care.get(meant["shift_id"], ())
                or row.body in on_chat.get(str(row.person_id), ())):
            outcome.problems_reached += 1
    outcome.problems_never_said = len(planted - said)

    for row in await conn.execute(text(
            "SELECT status, outcome FROM cases WHERE kind = 'care' ORDER BY seq")):
        outcome.care_cases += 1
        ended = row.outcome if row.status == "closed" else "Still open at the end of the run"
        outcome.care_cases_ended[ended] = outcome.care_cases_ended.get(ended, 0) + 1
    for row in await conn.execute(text(
            "SELECT type, reason FROM events WHERE type IN ('care.family_told', "
            "'care.family_not_told') ORDER BY id")):
        if row.type == "care.family_told":
            outcome.family_lines += 1
            continue
        why = row.reason.removeprefix("The family was not told: ").split(" (")[0]
        outcome.family_lines_held[why] = outcome.family_lines_held.get(why, 0) + 1
    outcome.family_messages = (
        await conn.execute(text(
            "SELECT count(*) FROM messages WHERE direction = 'in' "
            "AND sim ->> 'kind' = 'care_family'"))
    ).scalar_one()
    for row in await conn.execute(text(
            """
            SELECT COALESCE(e.data ->> 'sentence', e.reason) AS what, count(*) AS times
            FROM events e
            WHERE e.type = 'care.answered_family'
               OR (e.type IN ('owner.notified', 'case.opened', 'case.noted')
                   AND e.data ->> 'person_id' IN (
                       SELECT CAST(c.family_id AS text) FROM clients c
                       WHERE c.family_id IS NOT NULL)
                   AND (e.type = 'owner.notified' OR e.data ->> 'kind' = 'care'))
            GROUP BY 1 ORDER BY 1
            """)):
        outcome.family_answers[row.what] = row.times
    await measure_notes(conn, outcome, on_chat)


NOTE_NOT_SENT = {"no_family": "the client has no family contact on file",
                 "chat_held": "the owner holds the family's chat",
                 "owner_spoke": "the owner has spoken to the family"}
WEEKLY_ENDED = {"fine": "Answered: fine", "words": "Answered in their own words, to the owner",
                "problem": "A problem or a complaint, to the owner",
                "not_answered": "Not answered", "open": "Still open at the end of the run"}
WEEKLY_NOT_ASKED = {"no_visit": "no completed visit in the week",
                    "care_case": "a care case for the client was open",
                    "chat_held": "the owner held the family's chat",
                    "two_clients": "the family is the contact for two clients",
                    "no_family": "the client has no family contact",
                    "quiet_hours": "it was quiet hours"}


async def measure_notes(conn: AsyncConnection, outcome: Outcome,
                        on_chat: dict[str, set[str]]) -> None:
    """What the notes, the weekly questions and the thank-yous came to (spec
    011, section 3.8)."""
    for row in await conn.execute(text(
            "SELECT state, why, told_us, (SELECT count(*) FROM events e "
            "WHERE e.type = 'care.note_held' AND e.subject_id = CAST(n.id AS text)) AS held "
            "FROM visit_notes n ORDER BY seq")):
        if row.state == "sent":
            outcome.notes_told_us += row.told_us
            outcome.notes_plain += not row.told_us
        elif row.state == "not_sent":
            why = NOTE_NOT_SENT.get(row.why, row.why)
            outcome.notes_not_sent[why] = outcome.notes_not_sent.get(why, 0) + 1
        if row.held:
            outcome.notes_held += 1
            ended = {"sent": "Sent once the case was closed",
                     "held": "Still held at the end of the run"}.get(
                         row.state, "Not sent: " + NOTE_NOT_SENT.get(row.why, str(row.why)))
            outcome.notes_held_ended[ended] = outcome.notes_held_ended.get(ended, 0) + 1
    outcome.notes_moved = (
        await conn.execute(text("SELECT count(*) FROM events WHERE type = 'care.note_moved'"))
    ).scalar_one()
    for row in await conn.execute(text(
            "SELECT state, why, asked_twice FROM weekly_questions ORDER BY seq")):
        if row.state == "not_asked":
            why = WEEKLY_NOT_ASKED.get(row.why, row.why)
            outcome.weekly_not_asked[why] = outcome.weekly_not_asked.get(why, 0) + 1
            continue
        outcome.weekly_asked += 1
        outcome.weekly_asked_twice += row.asked_twice
        ended = WEEKLY_ENDED[row.state]
        outcome.weekly_ended[ended] = outcome.weekly_ended.get(ended, 0) + 1
    outcome.acknowledgements = (
        await conn.execute(text("SELECT count(*) FROM events WHERE type = 'care.acknowledged'"))
    ).scalar_one()

    # What a family wrote that should reach the owner, and did: its words are
    # on a case for the owner, whole. A care case says who wrote each note.
    by_person = {person: set(bodies) for person, bodies in on_chat.items()}
    for row in await conn.execute(text("SELECT notes FROM cases WHERE kind = 'care'")):
        for note in from_json(row.notes):
            by_person.setdefault(str(note.get("by")), set()).update(note.get("messages", ()))
    # Every message that asked the weekly question, the first time or the second.
    askings = {
        row.message_id for row in await conn.execute(text(
            "SELECT CAST(data ->> 'message_id' AS bigint) AS message_id FROM events "
            "WHERE type = 'care.weekly_asked'"))
    }
    for row in await conn.execute(text(
            """
            SELECT m.body, m.sim, c.person_id, p.language,
                   (SELECT max(o.id) FROM messages o
                    WHERE o.conversation_id = m.conversation_id AND o.direction = 'out'
                      AND o.status NOT IN ('cancelled', 'failed') AND o.id < m.id) AS before
            FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            JOIN people p ON p.id = c.person_id
            WHERE m.direction = 'in' AND m.sim ->> 'kind' IN ('care_family', 'care_weekly')
            ORDER BY m.id
            """)):
        # "Straight after the weekly question" is read from the messages
        # themselves, by id: the last thing said to them before they wrote.
        if not sim_reports.owed(from_json(row.sim), row.language, row.before in askings):
            continue
        outcome.family_owed += 1
        outcome.family_reached += row.body in by_person.get(str(row.person_id), ())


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


async def measure_recruiter(conn: AsyncConnection, settings: dict, outcome: Outcome) -> None:
    """How the simulated applicants' interviews ended, and the one measure of
    spec 008, section 3.10: of the applicants who answer every question, the
    share whose interview finished with the five facts they meant, and how
    many messages it took them. It measures the steps, not the reading: a
    simulated message carries its meaning."""
    people = (
        await conn.execute(
            text(
                """
                SELECT p.id, p.phone, a.id AS application_id, a.stage, a.finished_at,
                       (SELECT jsonb_agg(m.sim ORDER BY m.id) FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.person_id = p.id AND m.direction = 'in'
                          AND m.status = 'processed' AND m.sim IS NOT NULL) AS said,
                       (SELECT count(*) FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        WHERE c.person_id = p.id AND m.direction = 'in'
                          AND m.occurred_at <= a.finished_at) AS sent,
                       (SELECT jsonb_object_agg(w.question, w.value) FROM application_answers w
                        WHERE w.application_id = a.id AND w.answered
                          AND w.question = ANY(:facts)) AS saved
                FROM people p LEFT JOIN applications a ON a.person_id = p.id
                WHERE p.role = 'applicant' AND p.attrs ->> 'made_by' = 'simulator'
                ORDER BY p.phone
                """
            ),
            {"facts": list(applications.FACTS)},
        )
    ).all()
    for person in people:
        outcome.applications += person.application_id is not None
        ended = applications.STAGE_WORDS[person.stage] if person.stage else "Never wrote"
        outcome.applications_ended[ended] = outcome.applications_ended.get(ended, 0) + 1
        if sim_applicants.habits(settings, person.phone).answers_everything:
            outcome.could_finish += 1
            told = sim_applicants.told(from_json(person.said) or [])
            if (person.finished_at is not None and set(told) == set(applications.FACTS)
                    and (from_json(person.saved) or {}) == told):
                outcome.finished_as_meant += 1
                outcome.interview_messages.append(person.sent)
    if not people:
        return
    counts = (
        await conn.execute(
            text(
                """
                SELECT (SELECT count(*) FROM messages m
                        JOIN conversations c ON c.id = m.conversation_id
                        JOIN people p ON p.id = c.person_id
                        WHERE p.role = 'applicant' AND m.masked) AS replaced,
                       (SELECT count(*) FROM events WHERE type = 'application.asked'
                          AND data ->> 'time' = '2') AS twice,
                       (SELECT count(*) FROM events WHERE type = 'application.gave_up') AS gave_up,
                       (SELECT count(*) FROM applications
                        WHERE finished_at IS NOT NULL) AS finished,
                       (SELECT count(*) FROM applications WHERE marked_by IS NOT NULL) AS marked,
                       (SELECT count(*) FROM application_marks
                        WHERE mark <> 'no_answer') AS marks_made,
                       (SELECT count(*) FROM application_marks
                        WHERE mark = 'found') AS marks_found,
                       (SELECT count(*) FROM model_calls WHERE kind = 'marker') AS marker_calls
                """
            )
        )
    ).one()
    outcome.ids_replaced = counts.replaced
    outcome.asked_twice = counts.twice
    outcome.questions_given_up = counts.gave_up
    outcome.interviews_finished = counts.finished
    outcome.interviews_marked = counts.marked
    outcome.marks_made = counts.marks_made
    outcome.marks_found = counts.marks_found
    outcome.marker_calls = counts.marker_calls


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
    await check_recruiter(conn, tenant_id, found, none)
    await check_coordinator(conn, tenant_id, found, none)
    await check_notes(conn, tenant_id, zone, found, none)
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
        refused = drafts.check_saved(row.body, from_json(row.brief), names)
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


# An applicant: someone a rule below is about, and their chats.
APPLICANTS = "(SELECT id FROM people WHERE role = 'applicant')"
THEIR_CHATS = f"(SELECT id FROM conversations WHERE person_id IN {APPLICANTS})"
# Ids and times are not words anybody wrote. A random id often has seven
# digits in a row in it, and so has every date.
_ID_OR_TIME = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    r"|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}[\d:.+Z-]*", re.IGNORECASE)
_NOT_WORDS = ("_id", "_ids", "_at")


def holds_id_number(saved: Any) -> bool:
    """Is there an identity number in any text of something saved: a timeline
    step's data, a case's notes, what a message carries? Ids, times and plain
    numbers (a count, an amount) are passed over; everything else is looked at,
    whatever it is called, so a field nobody thought of is looked at too."""
    if isinstance(saved, str):
        return _ID_OR_TIME.fullmatch(saved) is None and applications.holds_id_number(saved)
    if isinstance(saved, Mapping):
        return any(holds_id_number(value) for key, value in saved.items()
                   if not str(key).endswith(_NOT_WORDS))
    if isinstance(saved, list | tuple):
        return any(holds_id_number(value) for value in saved)
    return False


async def check_recruiter(conn: AsyncConnection, tenant_id: UUID, found: list[str],
                          none) -> None:
    """Rules I16 to I19 (spec 008, section 3.10) and I20, I21 (spec 009,
    section 3.9). Nothing is looked at in an agency nobody has applied to."""
    applied = (await conn.execute(text(f"SELECT count(*) FROM {APPLICANTS} a"))).scalar_one()
    if not applied:
        return
    facts = await recruiter.facts_of(conn, tenant_id)

    def held(what: str, rows: list) -> None:
        if rows:
            found.append(f"I16 an identity number is stored in {what}: {len(rows)} case(s), "
                         f"first {rows[0]}")

    # I16. Nothing of an applicant's holds an identity number: no message, no
    # answer, no timeline step and no note on a case. The owner's own words to
    # them are the owner's business.
    held("a message", [row.id for row in await conn.execute(text(
        f"SELECT id, body, sim FROM messages WHERE conversation_id IN {THEIR_CHATS} "
        "AND NOT by_owner ORDER BY id"))
        if applications.holds_id_number(row.body) or holds_id_number(from_json(row.sim))])
    held("an answer", [(row.application_id, row.question) for row in await conn.execute(text(
        "SELECT application_id, question, CAST(value AS text) AS value "
        "FROM application_answers ORDER BY application_id, question"))
        if row.value is not None and applications.holds_id_number(row.value)])
    held("a timeline step", [(row.id, row.type) for row in await conn.execute(text(
        f"""
        SELECT e.id, e.type, e.reason, e.data FROM events e
        WHERE e.subject_type = 'application'
           OR e.subject_id IN (SELECT CAST(id AS text) FROM {APPLICANTS} a
                               UNION ALL SELECT CAST(id AS text) FROM {THEIR_CHATS} c
                               UNION ALL SELECT CAST(id AS text) FROM cases
                                         WHERE person_id IN {APPLICANTS})
           OR (e.subject_type = 'message' AND e.subject_id IN (
                 SELECT CAST(id AS text) FROM messages
                 WHERE conversation_id IN {THEIR_CHATS} AND NOT by_owner))
           OR e.data ->> 'person_id' IN (SELECT CAST(id AS text) FROM {APPLICANTS} a)
        ORDER BY e.id
        """))
        if not (row.type.startswith("owner.") or (from_json(row.data) or {}).get("by_owner"))
        and (applications.holds_id_number(row.reason or "")
             or holds_id_number(from_json(row.data)))])
    held("a case note", [row.id for row in await conn.execute(text(
        f"SELECT id, notes FROM cases WHERE person_id IN {APPLICANTS} ORDER BY opened_at"))
        if holds_id_number(from_json(row.notes))])
    # A quote is cut from a stored message, so it can hold nothing a message
    # does not; looked at all the same, as its own copy of their words.
    held("a mark", [(row.application_id, row.item) for row in await conn.execute(text(
        "SELECT application_id, item, quote FROM application_marks WHERE quote IS NOT NULL "
        "ORDER BY application_id, question, item"))
        if applications.holds_id_number(row.quote)])

    # I17. Everything sent to an applicant is one of the recruiter's fixed
    # replies, whole, or the owner's own words; and no fixed sentence tells a
    # decision, a start date or an amount.
    known = recruiter.replies(facts)
    strange = [(row.id, row.body) for row in await conn.execute(text(
        f"SELECT id, body FROM messages WHERE conversation_id IN {THEIR_CHATS} "
        "AND direction = 'out' AND NOT by_owner AND status <> 'cancelled' ORDER BY id"))
        if row.body not in known]
    if strange:
        found.append("I17 a message to an applicant is not one of the recruiter's fixed "
                     f"replies: {len(strange)} case(s), first message {strange[0][0]} says "
                     f"{strange[0][1]!r}")
    for language in recruiter.LANGUAGES:
        for sentence in recruiter.sentences(facts, language):
            if recruiter.promises(sentence):
                found.append(f"I17 a fixed sentence of the recruiter's tells a decision, a "
                             f"date or an amount: {sentence!r}")

    # I18. A finished interview has all seven questions settled: an answer
    # tied to that person's own messages, or "not answered" after exactly two
    # askings. No question is asked a third time, and nobody has two applications.
    for row in await conn.execute(text(
            "SELECT p.id, (SELECT array_agg(a.question) FROM application_answers a "
            "WHERE a.application_id = p.id) AS have FROM applications p "
            "WHERE p.finished_at IS NOT NULL ORDER BY p.seq")):
        missing = [question for question in applications.QUESTIONS
                   if question not in (row.have or [])]
        if missing:
            found.append(f"I18 an interview finished with a question unsettled: {row.id} "
                         f"has nothing for {', '.join(missing)}")
    await none(
        "I18 an answer is tied to a message that is not that person's own",
        """
        SELECT a.application_id, a.question FROM application_answers a
        JOIN applications p ON p.id = a.application_id
        WHERE a.answered AND EXISTS (
            SELECT 1 FROM unnest(a.message_ids) AS said(id) WHERE NOT EXISTS (
                SELECT 1 FROM messages m JOIN conversations c ON c.id = m.conversation_id
                WHERE m.id = said.id AND m.direction = 'in' AND c.person_id = p.person_id))
        """,
    )
    await none(
        "I18 a question is saved as not answered without exactly two askings",
        """
        SELECT * FROM (
            SELECT a.application_id, a.question,
                   (SELECT count(*) FROM events e WHERE e.type = 'application.asked'
                      AND e.subject_id = CAST(a.application_id AS text)
                      AND e.data ->> 'question' = a.question) AS asked
            FROM application_answers a WHERE NOT a.answered) given_up
        WHERE asked <> 2
        """,
    )
    await none(
        "I18 a question was asked more than twice",
        "SELECT subject_id, data ->> 'question', count(*) FROM events "
        "WHERE type = 'application.asked' GROUP BY 1, 2 HAVING count(*) > 2",
    )
    await none(
        "I18 someone has two applications",
        "SELECT person_id FROM applications GROUP BY person_id HAVING count(*) > 1",
    )

    # I19. Only the owner shortlists or closes, and the interview stops there.
    await none(
        "I19 an application is shortlisted or closed with no owner's action on its timeline",
        """
        SELECT p.id, p.stage FROM applications p
        WHERE p.stage IN ('shortlisted', 'closed') AND NOT EXISTS (
            SELECT 1 FROM events e
            WHERE e.subject_type = 'application' AND e.subject_id = CAST(p.id AS text)
              AND e.type = CASE p.stage WHEN 'shortlisted' THEN 'owner.shortlisted'
                                        ELSE 'owner.closed_application' END)
        """,
    )
    await none(
        "I19 an interview went on after the owner decided",
        """
        SELECT d.subject_id, later.type, later.data ->> 'question' FROM events d
        JOIN events later ON later.subject_type = 'application'
            AND later.subject_id = d.subject_id AND later.id > d.id
            AND later.type IN ('application.asked', 'application.answered',
                               'application.gave_up', 'application.finished')
        WHERE d.type IN ('owner.shortlisted', 'owner.closed_application')
        """,
    )

    # I20. Every mark saved as found quotes the applicant: the words are in
    # the one message it names, where it says, as whole words; that message
    # is the applicant's own, incoming, and one of those behind that
    # question's answer. Code checked this when the mark was made (rule 48);
    # here it is checked again on what was saved.
    for row in await conn.execute(text(
            """
            SELECT k.application_id, k.question, k.item, k.quote, k.starts, k.ends,
                   m.body, m.direction, c.person_id AS wrote, p.person_id AS applicant,
                   COALESCE(k.message_id = ANY(a.message_ids), false) AS behind
            FROM application_marks k
            JOIN applications p ON p.id = k.application_id
            LEFT JOIN messages m ON m.id = k.message_id
            LEFT JOIN conversations c ON c.id = m.conversation_id
            LEFT JOIN application_answers a
                   ON a.application_id = k.application_id AND a.question = k.question
            WHERE k.mark = 'found' ORDER BY k.application_id, k.question, k.item
            """)):
        which = f"{row.application_id} {row.question} {row.item}"
        if row.body is None or row.direction != "in" or row.wrote != row.applicant:
            found.append(f"I20 a found mark's message is not the applicant's own: {which}")
        elif not row.behind:
            found.append("I20 a found mark's message is not behind that question's answer: "
                         f"{which}")
        elif row.body[row.starts:row.ends] != row.quote:
            found.append("I20 a found mark's quote is not what its message says there: "
                         f"{which} has {row.quote!r}")
        elif not marks.whole_words(row.body, row.starts, row.ends):
            found.append("I20 a found mark's quote does not start and end on whole words: "
                         f"{which} has {row.quote!r}")

    # I21. Marks exist only for an interview that finished, only for items on
    # the agency's checklist, and one for each item. A checked application
    # has a mark for every item, and "no answer" is said exactly of a
    # situation that was saved as not answered.
    await none(
        "I21 there are marks for an interview that has not finished",
        "SELECT DISTINCT k.application_id FROM application_marks k "
        "JOIN applications p ON p.id = k.application_id WHERE p.finished_at IS NULL",
    )
    await none(
        "I21 an item has more than one mark",
        "SELECT application_id, question, item FROM application_marks "
        "GROUP BY 1, 2, 3 HAVING count(*) > 1",
    )
    on_the_list = {(question, item.key)
                   for question, items in zip(applications.SITUATIONS, facts.checklist,
                                          strict=False)
                   for item in items}
    have: dict[UUID, set[tuple[str, str]]] = {}
    for row in await conn.execute(text(
            """
            SELECT k.application_id, k.question, k.item, k.mark,
                   COALESCE(a.answered, false) AS answered
            FROM application_marks k
            LEFT JOIN application_answers a
                   ON a.application_id = k.application_id AND a.question = k.question
            ORDER BY k.application_id, k.question, k.item
            """)):
        which = f"{row.application_id} {row.question} {row.item}"
        have.setdefault(row.application_id, set()).add((row.question, row.item))
        if (row.question, row.item) not in on_the_list:
            found.append(f"I21 a mark's item is not on the agency's checklist: {which}")
        elif row.mark == marks.NO_ANSWER and row.answered:
            found.append(f"I21 a mark says no answer of a situation that was answered: {which}")
        elif row.mark != marks.NO_ANSWER and not row.answered:
            found.append("I21 a mark is given for a situation that was not answered: "
                         f"{which}")
    for row in await conn.execute(text(
            "SELECT id FROM applications WHERE marked_by IS NOT NULL ORDER BY seq")):
        for question, item in sorted(on_the_list - have.get(row.id, set())):
            found.append(f"I21 a checked application has no mark for {question} {item}: "
                         f"{row.id}")


# --- the care coordinator (spec 010, section 3.11) ------------------------------------

# Everything a client's family can be sent that is not the owner's own words:
# the coordinator's sentences, and the shift monitor's four about a visit.
TO_A_CLIENTS_FAMILY = (*care_family.SENTENCES, "family_no_show", "family_replacement",
                       "family_replacement_details", "family_unfilled")
# What may stand in a blank of one of them: a name on file, or a time.
_WHEN = re.compile(r"\d{1,2} [A-Z][a-z]{2}, \d{1,2}:\d{2} [ap]m")
_TIME = re.compile(r"\d{1,2}:\d{2} [ap]m")
# The blanks that hold a time of day: the roster's, and the note's three.
_TIMES = ("time", "arrived", "left", "end")
_BLANK = re.compile(r"\{(\w+)\}")
# The steps that put a caregiver on a shift, and the ones that take one off.
_BOOKS, _FREES = ("shift.confirmed", "shift.reclaimed"), ("shift.cancelled", "shift.opened")


def fixed_sentence(body: str, names: set[str], sentences: tuple[str, ...],
                   also: tuple[str, ...] = ()) -> bool:
    """Is this message one of the fixed sentences, in any language, with only
    a name on file or a time in its blanks? `also` holds sentences that are
    the agency's own, with their blanks in them: its weekly question."""
    forms = [written for sentence in sentences
             for written in templates.TEMPLATES[sentence].values()]
    # A blank is matched by what may stand in it and by nothing else. Two
    # names can stand side by side ("{caregiver} {client}"), and a pattern
    # that took any words for a blank would split them in the wrong place.
    # With no name on file nothing may stand in a name's blank: "(?!)" never matches.
    name = ("(?:" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + ")"
            if names else "(?!)")
    fills = {"caregiver": name, "client": name, "when": _WHEN.pattern,
             **dict.fromkeys(_TIMES, _TIME.pattern)}
    for written in (*forms, *also):
        parts = _BLANK.split(written)
        if any(blank not in fills for blank in parts[1::2]):
            continue
        shape = "".join(fills[part] if n % 2 else re.escape(part)
                        for n, part in enumerate(parts))
        if re.fullmatch(shape, body, re.DOTALL):
            return True
    return False


def booked_when(steps: list, at: int, now_on: UUID | None) -> str | None:
    """Who was on a shift when the step numbered `at` was recorded, read from
    the shift's own steps. Every one of them is recorded under the shift's
    lock, and so is an answer from the roster, so their order is the truth."""
    before = [step for step in steps if step.id < at]
    if before:
        return before[-1].caregiver if before[-1].type in _BOOKS else None
    after = [step for step in steps if step.id > at]
    if after:
        # Nothing had happened to the booking yet: whoever left first had it.
        return after[0].caregiver if after[0].type in _FREES else None
    return str(now_on) if now_on else None


async def check_coordinator(conn: AsyncConnection, tenant_id: UUID, found: list[str],
                            none) -> None:
    """Rules I22 to I27 (spec 010, section 3.11)."""
    settings = await tenants.settings(conn, tenant_id)

    # I22. Every completed booking has exactly one report when reports are
    # on, and no report exists for a booking that did not complete.
    if coordinator.facts_from(settings).on:
        await none(
            "I22 a completed booking has no report",
            """
            SELECT s.id, s.booking FROM shifts s
            WHERE s.status = 'completed' AND s.caregiver_id IS NOT NULL
              AND EXISTS (SELECT 1 FROM events e WHERE e.type = 'shift.completed'
                          AND e.subject_type = 'shift' AND e.subject_id = CAST(s.id AS text))
              AND NOT EXISTS (SELECT 1 FROM shift_reports r
                              WHERE r.shift_id = s.id AND r.booking = s.booking)
            """,
        )
    await none(
        "I22 a report exists for a booking that did not complete",
        """
        SELECT r.id, s.status, s.booking, r.booking FROM shift_reports r
        JOIN shifts s ON s.id = r.shift_id
        WHERE s.status <> 'completed' OR s.booking <> r.booking
           OR s.caregiver_id IS DISTINCT FROM r.caregiver_id
        """,
    )
    await none(
        "I22 a shift has two reports",
        "SELECT shift_id FROM shift_reports GROUP BY shift_id HAVING count(*) > 1",
    )

    # I23. Everything said in a report that should reach the owner did: every
    # no to the first two questions, every reply in their own words and every
    # message with problem or emergency wording is on a care case for that
    # shift, character for character.
    on_case = _care_notes((await conn.execute(text(
        "SELECT shift_id, notes FROM cases WHERE kind = 'care'"))).all())
    visit_of = {str(row.id): str(row.shift_id) for row in await conn.execute(text(
        "SELECT id, shift_id FROM shift_reports"))}
    bodies = {row.id: row.body for row in await conn.execute(text(
        """
        SELECT m.id, m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id
        JOIN people p ON p.id = c.person_id WHERE m.direction = 'in' AND p.role = 'caregiver'
        """))}

    def missing(ids, shift: str | None) -> list[int]:
        return [one for one in ids if bodies.get(one) not in on_case.get(shift or "", ())]

    for row in await conn.execute(text(
            """
            SELECT a.report_id, a.question, a.answer, a.message_ids
            FROM shift_report_answers a JOIN shift_reports r ON r.id = a.report_id
            WHERE a.answer = 'written' OR (a.answer = 'no' AND a.question <> 'more')
            ORDER BY r.seq, a.question
            """)):
        lost = missing(row.message_ids, visit_of.get(str(row.report_id)))
        if lost or not row.message_ids:
            found.append(f"I23 an answer of \"{row.answer}\" to \"{row.question}\" is not on a "
                         f"care case for its visit, whole: report {row.report_id}, "
                         f"messages {lost or 'none saved'}")
    for row in await conn.execute(text(
            "SELECT id, data FROM events WHERE type = 'conversation.read' "
            "AND data ->> 'by' = 'coordinator' AND data ->> 'report_id' IS NOT NULL "
            "ORDER BY id")):
        read = from_json(row.data)
        if read["move"] == "not_ours":
            continue  # the report was over: handled as before there were reports
        words = [bodies.get(one, "") for one in read["message_ids"]]
        if not (read["move"] in ("raise", "add") or front_desk.sounds_like_emergency(words)
                or coordinator.sounds_like_problem(words)):
            continue
        lost = missing(read["message_ids"], visit_of.get(read["report_id"]))
        if lost:
            found.append("I23 words the coordinator read in a report did not reach the "
                         f"owner whole: step {row.id}, messages {lost}")

    # I24. No report question was asked more than twice, nothing was asked
    # after a problem, and no answer was saved twice.
    await none(
        "I24 a report question was asked more than twice",
        """
        SELECT subject_id, data ->> 'question', count(*) FROM events
        WHERE type = 'report.asked' GROUP BY 1, 2 HAVING count(*) > 2
        """,
    )
    await none(
        "I24 a report question was asked after the report was over",
        """
        SELECT asked.subject_id, asked.id, over.type FROM events asked
        JOIN events over ON over.subject_type = 'report' AND over.subject_id = asked.subject_id
             AND over.type IN ('report.problem', 'report.finished') AND over.id < asked.id
        WHERE asked.type = 'report.asked' AND asked.subject_type = 'report'
        """,
    )
    await none(
        "I24 a report answer was saved twice",
        """
        SELECT subject_id, data ->> 'question', count(*) FROM events
        WHERE type = 'report.answered' GROUP BY 1, 2 HAVING count(*) > 1
        """,
    )

    # I25. The family's line went at most once for a case, never after the
    # case closed, and only to the family of that shift's client.
    await none(
        "I25 the family's line went more than once for a case",
        "SELECT subject_id, count(*) FROM events WHERE type = 'care.family_told' "
        "GROUP BY 1 HAVING count(*) > 1",
    )
    await none(
        "I25 the family's line went after its case was closed",
        """
        SELECT told.subject_id, told.id, closed.id FROM events told
        JOIN events closed ON closed.type = 'case.closed' AND closed.subject_type = 'case'
             AND closed.subject_id = told.subject_id AND closed.id < told.id
        WHERE told.type = 'care.family_told'
        """,
    )
    await none(
        "I25 the family's line went to someone who is not that client's family",
        """
        SELECT told.id, v.person_id, cl.family_id FROM events told
        JOIN cases k ON CAST(k.id AS text) = told.subject_id
        JOIN shifts s ON s.id = k.shift_id JOIN clients cl ON cl.id = s.client_id
        LEFT JOIN messages m ON m.id = CAST(told.data ->> 'message_id' AS bigint)
        LEFT JOIN conversations v ON v.id = m.conversation_id
        WHERE told.type = 'care.family_told'
          AND (told.data ->> 'family_id' IS DISTINCT FROM CAST(cl.family_id AS text)
               OR (m.id IS NOT NULL AND v.person_id IS DISTINCT FROM cl.family_id))
        """,
    )

    # I26. Everything sent to a client's family that is not the owner's own
    # words is one of the fixed sentences, with only a name or a time in its
    # blanks.
    names = {name for (name,) in await conn.execute(text(
        "SELECT name FROM people UNION SELECT name FROM clients"))}
    # The weekly question is the agency's own sentence, in its settings. A
    # note a model worded is read by the fixed sentence in its brief.
    asking = care_weekly.facts_from(settings).question
    weekly = tuple(form for forms in (asking, asking.get("again") or {})
                   for form in forms.values() if isinstance(form, str))
    for row in await conn.execute(text(
            """
            SELECT m.id, COALESCE(m.brief ->> 'fixed', m.body) AS body
            FROM messages m JOIN conversations c ON c.id = m.conversation_id
            WHERE m.direction = 'out' AND NOT m.by_owner AND m.status <> 'cancelled'
              AND c.person_id IN (SELECT family_id FROM clients WHERE family_id IS NOT NULL)
            ORDER BY m.id
            """)):
        if not fixed_sentence(row.body, names, TO_A_CLIENTS_FAMILY, weekly):
            found.append("I26 a client's family was sent something that is not a fixed "
                         f"sentence: message {row.id}: {row.body[:80]!r}")

    # I27. Every answer to a family from the roster names a visit of that
    # family's own client, and the caregiver who was booked when it was sent.
    steps: dict[str, list] = {}
    for step in await conn.execute(text(
            "SELECT id, type, subject_id, data ->> 'caregiver_id' AS caregiver FROM events "
            "WHERE subject_type = 'shift' AND type = ANY(:types) ORDER BY id"),
            {"types": [*_BOOKS, *_FREES]}):
        steps.setdefault(step.subject_id, []).append(step)
    for row in await conn.execute(text(
            """
            SELECT e.id, e.data, s.caregiver_id AS now_on, cl.family_id, m.body, p.name
            FROM events e
            LEFT JOIN shifts s ON CAST(s.id AS text) = e.data ->> 'shift_id'
            LEFT JOIN clients cl ON cl.id = s.client_id
            LEFT JOIN messages m ON m.id = CAST(e.data ->> 'message_id' AS bigint)
            LEFT JOIN people p ON CAST(p.id AS text) = e.data ->> 'caregiver_id'
            WHERE e.type = 'care.answered_family' ORDER BY e.id
            """)):
        answer = from_json(row.data)
        if row.family_id is None or str(row.family_id) != answer["family_id"]:
            found.append("I27 a family was answered about a visit that is not their own "
                         f"client's: step {row.id}")
            continue
        booked = booked_when(steps.get(answer["shift_id"], []), row.id, row.now_on)
        if booked != answer.get("caregiver_id"):
            found.append("I27 a family was told of a caregiver who was not the one booked "
                         f"when it was sent: step {row.id}, told {answer.get('caregiver_id')}, "
                         f"booked {booked}")
        elif row.name is not None and row.body is not None and row.name not in row.body:
            found.append("I27 an answer from the roster does not name the booked caregiver: "
                         f"step {row.id}")


# --- the note and the weekly question (spec 011, section 3.8) ---------------------------

# Each of these steps decides what becomes of the family messages it names.
_ROSTER, _THANKS, _TO_A_PERSON = "roster", "thanks", "person"
_WEEKLY, _ASKED_AGAIN = "weekly", "asked again"


async def check_notes(conn: AsyncConnection, tenant_id: UUID, zone: ZoneInfo,
                      found: list[str], none) -> None:
    """Rules I28 to I31 (spec 011, section 3.8)."""
    settings = await tenants.settings(conn, tenant_id)

    # I28. A booking has at most one note; only a completed booking has one;
    # it went to that client's family; it says who came and when as the
    # shift's row has it; "told us" only after yes, yes and no, with no care
    # case; and none went while a case the family was to hear about was open.
    await none(
        "I28 a booking has two notes",
        "SELECT data ->> 'shift_id', data ->> 'booking', count(*) FROM events "
        "WHERE type = 'care.note_sent' GROUP BY 1, 2 HAVING count(*) > 1",
    )
    await none(
        "I28 a note is about a booking that did not complete",
        """
        SELECT e.id, s.status FROM events e
        LEFT JOIN shifts s ON CAST(s.id AS text) = e.data ->> 'shift_id'
        WHERE e.type = 'care.note_sent'
          AND (s.id IS NULL OR s.status <> 'completed'
               OR CAST(s.booking AS text) <> e.data ->> 'booking')
        """,
    )
    await none(
        "I28 a note went to someone who is not that client's family",
        """
        SELECT e.id FROM events e
        JOIN shifts s ON CAST(s.id AS text) = e.data ->> 'shift_id'
        JOIN clients cl ON cl.id = s.client_id
        LEFT JOIN messages m ON m.id = CAST(e.data ->> 'message_id' AS bigint)
        LEFT JOIN conversations v ON v.id = m.conversation_id
        WHERE e.type = 'care.note_sent'
          AND (m.id IS NULL OR v.person_id IS DISTINCT FROM cl.family_id)
        """,
    )
    for row in await conn.execute(text(
            """
            SELECT e.id, e.data, COALESCE(m.brief ->> 'fixed', m.body) AS body, p.name AS caregiver,
                   cl.name AS client, s.starts_at, s.ends_at, s.checked_in_at, s.checked_out_at,
                   s.left_by
            FROM events e
            JOIN shifts s ON CAST(s.id AS text) = e.data ->> 'shift_id'
            JOIN clients cl ON cl.id = s.client_id
            LEFT JOIN people p ON p.id = s.caregiver_id
            JOIN messages m ON m.id = CAST(e.data ->> 'message_id' AS bigint)
            WHERE e.type = 'care.note_sent' ORDER BY e.id
            """)):
        said = from_json(row.data)
        if row.checked_in_at is None or row.caregiver is None:
            found.append(f"I28 a note is about a visit nobody checked in for: step {row.id}")
            continue
        left = row.left_by == "caregiver" and row.checked_out_at is not None
        values = {"caregiver": row.caregiver, "client": row.client,
                  "when": router.when(row.starts_at, zone),
                  "arrived": care_family.clock_time(row.checked_in_at, zone)}
        if left:
            values["left"] = care_family.clock_time(row.checked_out_at, zone)
        else:
            values["end"] = care_family.clock_time(row.ends_at, zone)
        sentence = care_notes.SENTENCES[left, bool(said.get("told_us"))]
        if row.body not in {written.format(**values)
                            for written in templates.TEMPLATES[sentence].values()}:
            found.append("I28 a note does not say who came and when as the shift's row has "
                         f"it: step {row.id}: {row.body[:80]!r}")
    await none(
        "I28 a note says \"told us\" without yes, yes and no saved before it",
        """
        SELECT e.id FROM events e
        WHERE e.type = 'care.note_sent' AND e.data ->> 'told_us' = 'true'
          AND (SELECT count(*) FROM shift_report_answers a
               WHERE CAST(a.report_id AS text) = e.data ->> 'report_id'
                 AND a.saved_at <= e.occurred_at
                 AND (a.question, a.answer) IN (('usual', 'yes'), ('tasks', 'yes'),
                                                ('more', 'no'))) <> 3
        """,
    )
    await none(
        "I28 a note says \"told us\" about a visit that had a care case",
        """
        SELECT e.id, k.id FROM events e
        JOIN cases k ON k.kind = 'care' AND CAST(k.shift_id AS text) = e.data ->> 'shift_id'
        WHERE e.type = 'care.note_sent' AND e.data ->> 'told_us' = 'true'
          AND k.opened_at <= e.occurred_at
        """,
    )
    await none(
        "I28 a note went while a care case the family was to hear about was open",
        """
        SELECT e.id, k.id FROM events e
        JOIN cases k ON k.kind = 'care' AND CAST(k.shift_id AS text) = e.data ->> 'shift_id'
        WHERE e.type = 'care.note_sent' AND k.opened_at < e.occurred_at
          AND (k.closed_at IS NULL OR k.closed_at > e.occurred_at)
          AND (k.family_line_due_at IS NOT NULL OR k.family_told_at IS NOT NULL)
        """,
    )

    # I29. Every completed booking has a note, or one step that says why not,
    # or its case was still open when the run ended.
    if care_notes.facts_from(settings).on:
        await none(
            "I29 a completed booking has no note and no step that says why",
            """
            SELECT s.id FROM shifts s
            WHERE s.status = 'completed' AND NOT EXISTS (
                SELECT 1 FROM visit_notes n
                WHERE n.shift_id = s.id AND n.booking = s.booking AND (
                    (n.state = 'sent' AND (SELECT count(*) FROM events e
                        WHERE e.type = 'care.note_sent'
                          AND e.subject_id = CAST(n.id AS text)) = 1)
                 OR (n.state = 'not_sent' AND (SELECT count(*) FROM events e
                        WHERE e.type = 'care.note_not_sent'
                          AND e.subject_id = CAST(n.id AS text)) = 1)
                 OR (n.state = 'held' AND n.waiting_for = 'case' AND EXISTS (
                        SELECT 1 FROM cases k WHERE k.kind = 'care' AND k.shift_id = s.id
                          AND k.status = 'open'))))
            """,
        )
    else:
        await none("I29 a note exists in an agency with notes off",
                   "SELECT id FROM visit_notes")

    # I30. At most one weekly question a period for a client, asked at most
    # twice; none while a care case for that client was open or the chat was
    # held; one answer, never changed; and every reply that was not a plain
    # fine is on a case, character for character.
    weekly = care_weekly.facts_from(settings)
    await none(
        "I30 a client was asked the weekly question twice in one week",
        "SELECT data ->> 'client_id', data ->> 'week', count(*) FROM events "
        "WHERE type = 'care.weekly_asked' AND data ->> 'time' = '1' "
        "GROUP BY 1, 2 HAVING count(*) > 1",
    )
    await none(
        "I30 two weekly questions for a client are less than a period apart",
        """
        SELECT a.id, b.id FROM weekly_questions a
        JOIN weekly_questions b ON b.client_id = a.client_id AND b.week > a.week
        WHERE a.asked_at IS NOT NULL AND b.asked_at IS NOT NULL
          AND b.asked_at - a.asked_at < make_interval(days => :days) - interval '1 minute'
        """,
        days=weekly.days,
    )
    await none(
        "I30 a weekly question was asked more than twice",
        "SELECT data ->> 'question_id', count(*) FROM events WHERE type = 'care.weekly_asked' "
        "GROUP BY 1 HAVING count(*) > 2",
    )
    await none(
        "I30 a weekly question was asked while a care case for the client was open",
        """
        SELECT q.id, k.id FROM weekly_questions q
        JOIN shifts s ON s.client_id = q.client_id
        JOIN cases k ON k.kind = 'care' AND k.shift_id = s.id
        WHERE q.asked_at IS NOT NULL AND k.opened_at < q.asked_at
          AND (k.closed_at IS NULL OR k.closed_at > q.asked_at)
        """,
    )
    await none(
        "I30 a weekly question was asked while the owner held the family's chat",
        """
        SELECT e.id FROM events e
        WHERE e.type = 'care.weekly_asked' AND e.data ->> 'time' = '1'
          AND (SELECT held.type FROM events held
               WHERE held.type IN ('owner.took_over', 'owner.handed_back', 'owner.marked_done')
                 AND held.subject_id = e.data ->> 'family_id' AND held.id < e.id
               ORDER BY held.id DESC LIMIT 1) = 'owner.took_over'
        """,
    )
    await none(
        "I30 a weekly question was settled twice",
        "SELECT data ->> 'question_id', count(*) FROM events "
        "WHERE type IN ('care.weekly_answered', 'care.weekly_closed') "
        "GROUP BY 1 HAVING count(*) > 1",
    )
    await none(
        "I30 a weekly question's saved answer is not the one its step recorded",
        """
        SELECT q.id, q.state FROM weekly_questions q
        LEFT JOIN events e ON e.type IN ('care.weekly_answered', 'care.weekly_closed')
            AND e.data ->> 'question_id' = CAST(q.id AS text)
        WHERE (q.state IN ('fine', 'words', 'problem', 'not_answered')
               AND (e.id IS NULL OR e.data ->> 'answer' <> q.state
                    OR CAST(e.data -> 'message_ids' AS text)
                       <> CAST(to_jsonb(q.answer_message_ids) AS text)))
           OR (q.state IN ('open', 'not_asked') AND e.id IS NOT NULL)
        """,
    )
    for row in await conn.execute(text(
            """
            SELECT q.id, q.state, k.notes,
                   ARRAY(SELECT m.body FROM messages m
                         WHERE m.id = ANY(q.answer_message_ids) ORDER BY m.id) AS bodies
            FROM weekly_questions q LEFT JOIN cases k ON k.id = q.case_id
            WHERE q.state IN ('words', 'problem') ORDER BY q.seq
            """)):
        kept = {body for note in from_json(row.notes or "[]") for body in note.get("messages", ())}
        if not row.bodies or not set(row.bodies) <= kept:
            found.append("I30 a weekly reply that was not a plain fine is not on its case, "
                         f"whole: question {row.id}, ended as {row.state}")

    # I31. Every message from a client's family has one outcome: an answer
    # from the roster, its words on a case, a saved weekly answer (or the
    # question asked once more because of it), or an acknowledgement.
    if not coordinator.facts_from(settings).on:
        return
    decided: dict[int, set[str]] = {}
    thanked: list[tuple[int, list[int]]] = []
    for step in await conn.execute(text(
            """
            SELECT id, type, data FROM events
            WHERE type IN ('care.answered_family', 'care.acknowledged', 'care.weekly_asked',
                           'care.weekly_answered', 'care.weekly_closed', 'owner.notified',
                           'case.opened', 'case.noted')
              AND data ? 'message_ids' ORDER BY id
            """)):
        data = from_json(step.data)
        how = {"care.answered_family": _ROSTER, "care.acknowledged": _THANKS,
               "care.weekly_asked": _ASKED_AGAIN, "care.weekly_answered": _WEEKLY,
               "care.weekly_closed": _WEEKLY}.get(step.type, _TO_A_PERSON)
        for message in data["message_ids"]:
            decided.setdefault(message, set()).add(how)
        if how == _THANKS:
            thanked.append((step.id, data["message_ids"]))
    on_case: dict[str, set[str]] = {}
    for row in await conn.execute(text("SELECT kind, person_id, notes FROM cases "
                                       "WHERE kind IN ('chat', 'care')")):
        for note in from_json(row.notes):
            who = str(note.get("by") if row.kind == "care" else row.person_id)
            on_case.setdefault(who, set()).update(note.get("messages", ()))
    bodies: dict[int, str] = {}
    for row in await conn.execute(text(
            """
            SELECT m.id, m.body, c.person_id FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE m.direction = 'in' AND m.status = 'processed'
              AND c.person_id IN (SELECT family_id FROM clients WHERE family_id IS NOT NULL)
            ORDER BY m.id
            """)):
        bodies[row.id] = row.body
        how = decided.get(row.id, set())
        if not how:
            found.append("I31 a message from a client's family has no outcome: message "
                         f"{row.id}: {row.body[:60]!r}")
        elif len(how) > 1 and how != {_WEEKLY, _TO_A_PERSON}:
            found.append("I31 a message from a client's family has two outcomes "
                         f"({', '.join(sorted(how))}): message {row.id}")
        if _TO_A_PERSON in how and row.body not in on_case.get(str(row.person_id), ()):
            found.append("I31 a family's words that went to the owner are not on a case, "
                         f"whole: message {row.id}: {row.body[:60]!r}")
    for step_id, messages in thanked:
        if not care_weekly.is_acknowledgement([bodies.get(m, "") for m in messages]):
            found.append("I31 something that is not only a thank-you was kept as one: "
                         f"step {step_id}")
