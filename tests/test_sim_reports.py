"""Simulated caregivers answering reports, simulated families of clients, a
simulated owner for care cases, and the six rules checked after every
scenario (spec 010, section 3.11; checks 257 to 259).

Three kinds of test, as for the simulated families and applicants:

- the people themselves: habits from a seed, and phrases that mean what the
  simulator says they mean;
- whole scenarios: the same seed twice, and seeded days that must break no rule;
- each new rule, shown to notice the thing it is there to notice. A rule that
  has never been seen to fail proves nothing by passing.
"""

from collections import Counter
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from sqlalchemy import text

from kinshift import (
    care_family,
    care_weekly,
    coordinator,
    events,
    front_desk,
    gateway,
    owner,
    sim,
    sim_reports,
    templates,
    tenants,
)
from kinshift.care_family import Visit, family_move
from kinshift.db import Database, from_json
from kinshift.jobs import Job
from kinshift.reports import NO, WRITTEN, YES
from kinshift.simulator import (
    TO_A_CLIENTS_FAMILY,
    Outcome,
    booked_when,
    check,
    fixed_sentence,
    measure_coordinator,
    run_scenario,
)
from tests.agency import CANCEL, LEAVING, Agency
from tests.care import ENDS, START, answers, arrive, at, care_agency, report, settings, visit

LANGUAGES = ("hinglish", "english", "hindi")
SHIFT_MEASURES = ("shifts", "needed_cover", "covered", "fillable", "covered_when_fillable",
                  "minutes_to_fill", "duplicate_deliveries", "final_statuses")


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    """Meena is booked for Mr Sharma tonight at 8:30. Amit is his family."""
    return await care_agency(db, tenant)


# --- the phrases mean what the simulator says ------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
def test_keywords_read_every_simulated_answer_as_what_it_means(language: str) -> None:
    for meant in (YES, NO, sim_reports.NOTHING, sim_reports.ALL_FINE):
        said = sim_reports.SAY[meant][language]
        # "All fine" is the one meaning keywords cannot give: typed, the same
        # words are a plain yes to the question that is open, and no more.
        read_as = YES if meant == sim_reports.ALL_FINE else meant
        assert coordinator.read_answer(said) == read_as, said
        assert not coordinator.sounds_like_problem([said])
        assert not front_desk.sounds_like_emergency([said])


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_planted_sentence_is_caught_as_what_it_is_planted_as(language: str) -> None:
    """The simulator's measure counts a planted problem as "said". If code did
    not catch the words as that, the count would be of something else."""
    words, problem, emergency, more = (
        sim_reports.PLANTED[kind][language]
        for kind in ("words", "problem", "emergency", "follow_up"))

    # Their own words: nothing on a list, and more than a plain yes or no.
    assert coordinator.read_answer(words) == WRITTEN
    assert not coordinator.sounds_like_problem([words])
    assert not front_desk.sounds_like_emergency([words])
    # Problem wording, and not an emergency.
    assert coordinator.sounds_like_problem([problem])
    assert not front_desk.sounds_like_emergency([problem])
    # An emergency.
    assert front_desk.sounds_like_emergency([emergency])
    # Written afterwards: never read as a plain yes or no.
    assert coordinator.read_answer(more) == WRITTEN


VISIT = Visit(uuid4(), "scheduled", START, uuid4(), "Meena")


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("asks,kind,say", [
    ("who", "lookup", "care_who_booked"),
    ("arrived", "lookup", "care_not_arrived"),
    ("complaint", "problem", "care_family_told"),
    ("change", "hand_over", "coordinator_will_reply"),
    ("money", "hand_over", "coordinator_will_reply"),
    ("medicine", "hand_over", "coordinator_will_reply"),
    ("other", "hand_over", "care_family_other"),
    ("emergency", "emergency", "desk_emergency"),
])
def test_code_reads_every_simulated_family_message_as_what_it_means(
        language: str, asks: str, kind: str, say: str) -> None:
    move = family_move([sim_reports.FAMILY_SAYS[asks][language]], clients=1, visit=VISIT)

    assert (move.kind, move.say) == (kind, say)


@pytest.mark.parametrize("asks,reason", [
    ("complaint", "A client's family complained"),
    ("change", "Asked to change a visit"),
    ("money", "Asked about money"),
    ("medicine", "Asked a medical question"),
])
def test_a_simulated_familys_hand_over_is_for_the_reason_it_was_written_for(
        asks: str, reason: str) -> None:
    for language in LANGUAGES:
        said = sim_reports.FAMILY_SAYS[asks][language]
        assert family_move([said], clients=1, visit=VISIT).reason == reason, said


# --- habits ---------------------------------------------------------------------


def test_a_habit_comes_from_the_seed_the_phone_and_the_shifts_time() -> None:
    plain = {"sim_seed": 7}

    first = sim_reports.habit(plain, "+91 00000 10001", "Mr Rao@1767643200")

    assert sim_reports.habit(plain, "+91 00000 10001", "Mr Rao@1767643200") == first
    ways = Counter(sim_reports.habit(plain, f"+91 00000 1{n:04d}", "Mr Rao@1767643200")
                   for n in range(2000))
    assert set(ways) == {name for name, _ in sim_reports.HABITS}, "every habit is drawn"
    assert ways["answers"] > ways["late"] > ways["emergency"]
    assert sum(share for _, share in sim_reports.HABITS) == pytest.approx(1.0)
    # The same person does not have the same habit on every visit.
    assert len({sim_reports.habit(plain, "+91 00000 10001", f"Mr Rao@{n}")
                for n in range(40)}) > 3


def test_in_a_sandbox_every_report_is_one_all_fine_message() -> None:
    sandbox = {"sim_seed": 7, "sim_reliable": True}

    assert {sim_reports.habit(sandbox, f"+91 00000 1{n:04d}", "x") for n in range(50)} == {
        "fine"}
    assert sim_reports.reply("fine", "usual", False) == (sim_reports.ALL_FINE, None)
    assert sim_reports.reply("demo", "usual", False) == (WRITTEN, "problem")


@pytest.mark.parametrize("way,said", [
    ("answers", [(YES, None), (YES, None), (NO, None)]),
    ("late", [(YES, None), (YES, None), (NO, None)]),
    ("halfway", [(YES, None), None, None]),
    ("never", [None, None, None]),
    ("no_first", [(NO, "no"), (YES, None), (NO, None)]),
    ("no_second", [(YES, None), (NO, "no"), (NO, None)]),
    ("words_third", [(YES, None), (YES, None), (WRITTEN, "words")]),
    ("problem_middle", [(YES, None), (WRITTEN, "problem"), (NO, None)]),
    ("emergency", [(WRITTEN, "emergency"), (YES, None), (NO, None)]),
])
def test_what_each_habit_answers_to_each_question(way: str, said: list) -> None:
    assert [sim_reports.reply(way, asked, False) for asked in coordinator.QUESTIONS] == said


def test_one_who_says_nothing_useful_once_answers_the_second_asking() -> None:
    assert sim_reports.reply("mumbles", "usual", False) == (sim_reports.NOTHING, None)
    assert sim_reports.reply("mumbles", "usual", True) == (YES, None)
    assert sim_reports.reply("mumbles", "tasks", False) == (YES, None)


def test_every_planting_habit_plants_exactly_one_problem() -> None:
    for way, what in sim_reports.PLANTS.items():
        planted = [said[1] for asked in coordinator.QUESTIONS
                   if (said := sim_reports.reply(way, asked, False)) and said[1]]
        assert planted == [what], way


# --- one simulated caregiver, in a small agency ---------------------------------


async def seed_for(agency: Agency, way: str, *, more: bool = False) -> int:
    """A seed with which Meena has this habit for this visit, and does or does
    not write once more after a problem."""
    async with agency.db.transaction(agency.tenant) as conn:
        who = await sim.person_key(conn, agency.meena)
        which = await sim.shift_key(conn, agency.shift)
    return next(n for n in range(10_000)
                if sim_reports.habit({"sim_seed": n}, who, which) == way
                and (sim.roll(n, who, which, "report-more") < 0.3) == more)


async def simulated_after_arriving(agency: Agency, way: str, *, hours: float = 7,
                                   more: bool = False) -> None:
    """From just before she leaves Meena is simulated, with the habit asked
    for, and time passes until her report's closing time is behind us."""
    await at(agency, ENDS - 1)
    await settings(agency.db, agency.tenant, simulate_replies=True,
                   sim_seed=await seed_for(agency, way, more=more))
    await agency.says(agency.meena, LEAVING)
    for quarter in range(1, int(hours * 4) + 1):
        await at(agency, ENDS - 1 + quarter / 4)


async def simulated(agency: Agency, way: str, *, hours: float = 7, more: bool = False) -> None:
    """Meena works the shift as herself, then answers her report as simulated."""
    await arrive(agency)
    await simulated_after_arriving(agency, way, hours=hours, more=more)


async def simulated_messages(agency: Agency) -> list[SimpleNamespace]:
    rows = await agency.all(
        "SELECT m.body, m.sim FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in' AND m.sim IS NOT NULL ORDER BY m.id",
        p=agency.meena)
    return [SimpleNamespace(body=row.body, **from_json(row.sim)) for row in rows]


async def counts(agency: Agency) -> dict[str, int]:
    row = await agency.one(
        "SELECT (SELECT count(*) FROM offers) AS offers, "
        "(SELECT count(*) FROM shifts WHERE status = 'completed') AS completed, "
        "(SELECT count(*) FROM jobs WHERE kind LIKE 'shift%' AND status = 'queued' "
        "AND tenant_id = :t) AS timers", t=agency.tenant)
    return dict(row._mapping)


async def test_check_257_a_simulated_caregiver_answers_each_question_in_turn(
        agency: Agency) -> None:
    await simulated(agency, "answers")

    said = await simulated_messages(agency)
    assert [(one.question, one.answer) for one in said] == [
        ("usual", YES), ("tasks", YES), ("more", NO)]
    assert all(one.kind == "report" and one.shift_id == str(agency.shift) for one in said)
    assert (await report(agency)).state == "finished"
    assert await answers(agency) == {"usual": "yes", "tasks": "yes", "more": "no"}
    assert await agency.cases(kind="care") == []
    # A simulated message carries what it means: no reader was shown one.
    shown = [body for messages, _ in agency.reader.calls for body in messages]
    assert not {one.body for one in said} & set(shown)


async def test_check_257_a_simulated_caregiver_only_sends_messages(agency: Agency) -> None:
    await arrive(agency)
    await at(agency, ENDS - 1)
    before = await counts(agency)
    read_before = len(agency.reader.calls)

    await simulated_after_arriving(agency, "problem_middle")

    after = await counts(agency)
    assert after["offers"] == before["offers"]
    assert after["completed"] == before["completed"] + 1, "by her own typed message"
    # One typed message was read (the one that says she is leaving); nothing
    # the simulator sent was.
    assert len(agency.reader.calls) == read_before + 1


async def test_a_no_to_the_first_question_reaches_the_owner_and_nothing_more_is_asked(
        agency: Agency) -> None:
    await simulated(agency, "no_first")

    (said,) = await simulated_messages(agency)
    assert (said.question, said.answer, said.planted, said.body) == (
        "usual", NO, "no", "Nahi")
    (case,) = await agency.cases(kind="care")
    assert case.notes[0]["messages"] == ["Nahi"]
    assert (await report(agency)).state == "problem"
    assert len(await agency.events("report.asked")) == 1


async def test_problem_wording_in_the_middle_reaches_the_owner_whole(agency: Agency) -> None:
    await simulated(agency, "problem_middle", more=True)

    first, second, *more = await simulated_messages(agency)
    assert (first.question, first.answer) == ("usual", YES)
    assert (second.question, second.planted) == ("tasks", "problem")
    assert second.body == sim_reports.PLANTED["problem"]["hinglish"]
    cases = await agency.cases(kind="care") + await agency.cases("closed", kind="care")
    written = [message for case in cases for note in case.notes for message in note["messages"]]
    assert written[0] == second.body, "the caregiver's own words, whole"
    # Some write once more after the thanks: that is added to the case too.
    assert [one.planted for one in more] == ["follow_up"]
    assert written[1:] == [sim_reports.PLANTED["follow_up"]["hinglish"]]


async def test_one_who_never_answers_is_left_alone_and_the_report_closes(
        agency: Agency) -> None:
    await simulated(agency, "never")

    assert await simulated_messages(agency) == []
    assert (await report(agency)).state == "finished"
    assert set((await answers(agency)).values()) == {"not_answered"}
    assert await agency.cases(kind="care") == []
    assert len(await agency.events("report.asked")) == 1, "silence is not asked again"


async def test_one_who_says_nothing_useful_is_asked_once_more_and_then_answers(
        agency: Agency) -> None:
    await simulated(agency, "mumbles")

    said = await simulated_messages(agency)
    assert [(one.question, one.answer) for one in said] == [
        ("usual", sim_reports.NOTHING), ("usual", YES), ("tasks", YES), ("more", NO)]
    assert [step.data["time"] for step in await agency.events("report.asked")] == [1, 2, 1, 1]
    assert (await report(agency)).state == "finished"


async def test_a_late_answer_still_lands_on_its_question(agency: Agency) -> None:
    await simulated(agency, "late", hours=13)

    said = await simulated_messages(agency)
    assert [(one.question, one.answer) for one in said][:1] == [("usual", YES)]
    saved = await answers(agency)
    assert saved["usual"] == "yes"
    # Whatever came after the report's closing time was not saved as an answer.
    assert set(saved.values()) <= {"yes", "no", "not_answered"}


async def test_a_visitor_playing_the_caregiver_silences_the_simulator(agency: Agency) -> None:
    await arrive(agency)
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=agency.tenant, person_id=agency.meena, channel="web",
            external_conversation_id=f"web-{agency.meena}", external_message_id=str(uuid4()),
            body="Haan aa rahi hoon"))
    await agency.deliver()

    await simulated_after_arriving(agency, "answers")

    assert await simulated_messages(agency) == []


async def test_a_report_answer_waits_while_something_of_theirs_is_unread(
        agency: Agency) -> None:
    """A question about a shift comes first, and a report message must never
    move the moment a shift reply is read (check 261)."""
    await visit(agency)
    found = await report(agency)
    await settings(agency.db, agency.tenant, simulate_replies=True, sim_seed=1)
    await agency.say(agency.meena, "Ek minute")        # typed, and not read yet
    job = Job(1, agency.tenant, "sim_report",
              {"report_id": str(found.id), "asked": "usual", "again": False, "later": 0}, 0, 5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.act(conn, job)

    assert await simulated_messages(agency) == []
    # `jobs` is not fenced by agency: every other test's rows are in it.
    (put_off,) = await agency.all(
        "SELECT payload FROM jobs WHERE kind = 'sim_report' AND status = 'queued' "
        "AND tenant_id = :t", t=agency.tenant)
    assert from_json(put_off.payload)["later"] == 1


async def test_an_answer_is_given_up_after_waiting_long_enough(agency: Agency) -> None:
    await visit(agency)
    found = await report(agency)
    await settings(agency.db, agency.tenant, simulate_replies=True, sim_seed=1)
    await agency.say(agency.meena, "Ek minute")
    job = Job(1, agency.tenant, "sim_report",
              {"report_id": str(found.id), "asked": "usual", "again": False,
               "later": sim_reports.MAX_LATER}, 0, 5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.act(conn, job)

    assert await agency.all(
        "SELECT 1 FROM jobs WHERE kind = 'sim_report' AND status = 'queued' "
        "AND tenant_id = :t", t=agency.tenant) == []


async def test_an_answer_to_a_question_that_has_moved_on_is_not_sent(agency: Agency) -> None:
    await visit(agency)
    found = await report(agency)
    await agency.says(agency.meena, "Haan")            # the report now asks "tasks"
    await settings(agency.db, agency.tenant, simulate_replies=True, sim_seed=1)
    job = Job(1, agency.tenant, "sim_report",
              {"report_id": str(found.id), "asked": "usual", "again": False, "later": 0}, 0, 5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.act(conn, job)

    assert await simulated_messages(agency) == []


async def test_a_simulated_caregiver_adds_nothing_once_the_owner_has_closed_the_case(
        agency: Agency) -> None:
    """Some write once more after a problem (a test above). If the owner has
    closed the case by the time that message is due, they stay quiet: the
    words would be a stray message for the owner that no seed meant to
    plant. (Found by a deliberate break, 26 Dec 2026.)"""
    await visit(agency)
    found = await report(agency)
    await agency.says(agency.meena, "Nahi")
    (case,) = await agency.cases(kind="care")
    await agency.act(owner.nothing_wrong, case.id)
    await settings(agency.db, agency.tenant, simulate_replies=True, sim_seed=1)
    job = Job(1, agency.tenant, "sim_report",
              {"report_id": str(found.id), "follow_up": True, "later": 0}, 0, 5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.act(conn, job)

    assert await simulated_messages(agency) == []


# --- a simulated owner, for care cases only -------------------------------------


async def test_the_simulated_care_owner_presses_the_owners_own_buttons(agency: Agency) -> None:
    await visit(agency)
    await settings(agency.db, agency.tenant, sim_care_owner=True, sim_seed=3)
    await agency.says(agency.meena, "Nahi")
    (case,) = await agency.cases(kind="care")
    job = Job(1, agency.tenant, "sim_care_owner",
              {"do": "nothing-wrong", "case_id": str(case.id)}, 0, 5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.owner_acts(conn, job)
    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.owner_acts(conn, job)         # a screen that is out of date

    (closed,) = await agency.cases("closed", kind="care")
    assert closed.outcome == owner.CARE_OUTCOMES["owner.nothing_wrong"]
    (refused,) = await agency.events("sim.owner_refused")
    assert "already closed" in refused.reason
    assert len(await agency.events("owner.nothing_wrong")) == 1


async def test_what_the_simulated_care_owner_does_comes_from_the_seed_and_the_shift(
        agency: Agency) -> None:
    async def planned(seed: int) -> list[tuple[str, int]]:
        await settings(agency.db, agency.tenant, sim_care_owner=True, sim_seed=seed)
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(text("DELETE FROM jobs WHERE kind = 'sim_care_owner' "
                                    "AND tenant_id = :t"), {"t": agency.tenant})
            await sim_reports.on_care_case(conn, agency.tenant, uuid4(), agency.shift)
            rows = await conn.execute(text(
                "SELECT payload ->> 'do' AS does, round(extract(epoch FROM run_at - "
                "tenant_now(:t))) AS wait FROM jobs WHERE kind = 'sim_care_owner' "
                "AND tenant_id = :t ORDER BY run_at"), {"t": agency.tenant})
            return [(row.does, int(row.wait)) for row in rows]

    plans = {seed: await planned(seed) for seed in range(40)}

    assert await planned(5) == plans[5], "the same seed plans the same thing"
    presses = Counter(len(plan) for plan in plans.values())
    assert presses[0] and presses[1] and presses[2], "left alone, pressed once, pressed twice"
    line = coordinator.FAMILY_LINE_SECONDS
    assert any(plan and plan[0][1] < line for plan in plans.values()), "before the line"
    assert any(plan and plan[0][1] > line for plan in plans.values()), "and after it"
    assert {plan[0][0] for plan in plans.values() if plan} == {"spoke-to-family",
                                                               "nothing-wrong"}


async def test_with_no_simulated_owner_a_care_case_is_left_to_a_person(agency: Agency) -> None:
    await visit(agency)

    await agency.says(agency.meena, "Nahi")

    assert await agency.all("SELECT 1 FROM jobs WHERE kind = 'sim_care_owner' "
                            "AND tenant_id = :t", t=agency.tenant) == []


# --- simulated families of clients -----------------------------------------------


async def test_what_a_simulated_family_writes_comes_from_the_seed(agency: Agency) -> None:
    async def planned(seed: int) -> list[tuple[str, int]]:
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(text("DELETE FROM jobs WHERE kind = 'sim_care_family' "
                                    "AND tenant_id = :t"), {"t": agency.tenant})
            await sim_reports.add_families(conn, agency.tenant, {"sim_seed": seed})
            rows = await conn.execute(text(
                "SELECT payload ->> 'asks' AS asks, round(extract(epoch FROM run_at - "
                "tenant_now(:t))) AS wait FROM jobs WHERE kind = 'sim_care_family' "
                "AND tenant_id = :t"), {"t": agency.tenant})
            return [(row.asks, int(row.wait)) for row in rows]

    plans = {seed: await planned(seed) for seed in range(120)}

    assert await planned(9) == plans[9]
    asked = Counter(plan[0][0] for plan in plans.values() if plan)
    assert set(asked) >= {"who", "arrived", "complaint", "change", "money", "medicine"}
    assert asked["who"] > asked["money"]
    assert [] in plans.values(), "most families write nothing about a visit"


async def test_a_simulated_family_sends_one_message_and_is_answered_from_the_roster(
        agency: Agency) -> None:
    job = Job(1, agency.tenant, "sim_care_family",
              {"person_id": str(agency.family), "shift_id": str(agency.shift), "asks": "who"},
              0, 5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.family_writes(conn, job)
    await agency.deliver()

    (sent,) = await agency.all(
        "SELECT m.body, m.sim FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in'", p=agency.family)
    assert sent.body == "Aaj kaun aa rahi hai?"
    assert from_json(sent.sim) == {"kind": "care_family", "asks": "who",
                                   "shift_id": str(agency.shift)}
    assert (await agency.sent_to(agency.family))[-1] == (
        "5 Jan, 8:30 pm se shuru hone wali visit ke liye Meena booked hain.")


# --- whole scenarios -------------------------------------------------------------


async def test_check_257_the_same_seed_gives_the_same_reports_twice(pooled: Database) -> None:
    first = await run_scenario(pooled, seed=41, care=True)
    again = await run_scenario(pooled, seed=41, care=True)

    assert first.summary() == again.summary()
    assert first.reports > 5 and first.family_messages > 0, "the scenario exercises something"
    assert first.violations == []


@pytest.mark.parametrize("seed", range(100, 110))
async def test_check_258_a_seeded_day_with_reports_breaks_no_rule(
        pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed, care=True)

    assert outcome.violations == [], f"seed {seed}"
    assert outcome.problems_reached == outcome.problems_said, "check 259"
    assert outcome.model_calls == 0


@pytest.mark.parametrize("seed", range(110, 116))
async def test_check_258_with_three_workers_families_and_an_owner_acting_as_well(
        pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed, care=True, owner=True, families=6,
                                 workers=3)

    assert outcome.violations == [], f"seed {seed}"
    assert outcome.problems_reached == outcome.problems_said


async def test_check_258_the_simulated_people_really_do_what_the_rules_are_about(
        pooled: Database) -> None:
    """A rule that nothing in the run could break has not been tested by the
    run. Over a few agencies every kind of thing the rules look at happens."""
    total: Counter[str] = Counter()
    ended: Counter[str] = Counter()
    for seed in range(120, 128):
        outcome = await run_scenario(pooled, seed=seed, care=True)
        assert outcome.violations == [], f"seed {seed}"
        for name in ("reports", "report_asked_twice", "report_given_up", "problems_planted",
                     "problems_said", "problems_reached", "care_cases", "family_lines",
                     "family_messages"):
            total[name] += getattr(outcome, name)
        for group in (outcome.reports_ended, outcome.care_cases_ended,
                      outcome.family_lines_held, outcome.family_answers):
            ended.update(group)

    assert total["reports"] > 60
    assert total["report_asked_twice"] > 0 and total["report_given_up"] > 0
    assert total["problems_said"] > 5 and total["problems_reached"] == total["problems_said"]
    assert total["care_cases"] >= total["problems_said"] > 0
    assert total["family_lines"] > 0, "a case was left open and the family was told"
    assert ended["the case was closed first"] > 0, "and one was closed in time"
    assert ended["Finished, every question answered"] > 0
    assert ended["Passed to the owner"] > 0
    assert ended["Closed with nothing answered"] > 0
    assert ended[owner.CARE_OUTCOMES["owner.spoke_to_family"]] > 0
    assert ended[owner.CARE_OUTCOMES["owner.nothing_wrong"]] > 0
    assert ended["care_who_booked"] + ended["care_who_now"] > 0, "answered from the roster"
    assert ended["A client's family complained"] > 0
    assert total["family_messages"] > 20


@pytest.mark.parametrize("seed", [130, 131, 132])
async def test_check_261_reports_change_nothing_about_a_shift(
        pooled: Database, seed: int) -> None:
    """Nothing acts on a report but the case it opens: with reports on, every
    shift measure ends number for number as it does with them off."""
    without = await run_scenario(pooled, seed=seed)
    with_reports = await run_scenario(pooled, seed=seed, care=True)

    assert without.reports == 0 and without.care_cases == 0 and without.family_messages == 0
    assert with_reports.reports > 0
    for measure in SHIFT_MEASURES:
        assert getattr(with_reports, measure) == getattr(without, measure), measure


# --- check 259: the measure can be less than 100% -----------------------------------


async def measured(agency: Agency) -> Outcome:
    outcome = Outcome(0)
    async with agency.db.transaction(agency.tenant) as conn:
        await measure_coordinator(conn, await tenants.settings(conn, agency.tenant), outcome)
    return outcome


async def test_check_259_a_planted_problem_that_was_said_and_reached_the_owner(
        agency: Agency) -> None:
    await simulated(agency, "problem_middle")

    outcome = await measured(agency)

    assert (outcome.problems_planted, outcome.problems_said, outcome.problems_reached,
            outcome.problems_never_said) == (1, 1, 1, 0)
    assert outcome.reports == 1 and outcome.reports_ended == {"Passed to the owner": 1}
    assert outcome.care_cases == 1


async def test_check_259_with_the_case_taken_away_the_measure_is_less(agency: Agency) -> None:
    """A measure that has only ever been 100% has not been tested."""
    await simulated(agency, "problem_middle")
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE shift_reports SET case_id = NULL"))
        await conn.execute(text("DELETE FROM cases WHERE kind = 'care'"))

    outcome = await measured(agency)

    assert (outcome.problems_said, outcome.problems_reached) == (1, 0)


async def test_check_259_with_one_word_changed_on_the_case_the_measure_is_less(
        agency: Agency) -> None:
    await simulated(agency, "no_second")
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text(
            "UPDATE cases SET notes = replace(CAST(notes AS text), 'Nahi', 'Nahin')::jsonb "
            "WHERE kind = 'care'"))

    outcome = await measured(agency)

    assert (outcome.problems_said, outcome.problems_reached) == (1, 0)


async def test_check_259_a_problem_planted_on_one_who_stopped_answering_has_its_own_line(
        agency: Agency) -> None:
    """Meena's habit is to say no to the second question, and she never gets
    to it: a visitor starts writing as her after the first."""
    await arrive(agency)
    await at(agency, ENDS - 1)
    await settings(agency.db, agency.tenant, simulate_replies=True,
                   sim_seed=await seed_for(agency, "no_second"))
    await agency.says(agency.meena, LEAVING)
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("DELETE FROM jobs WHERE kind = 'sim_report' "
                                "AND tenant_id = :t"), {"t": agency.tenant})
    for hour in range(1, 8):
        await at(agency, ENDS - 1 + hour)

    outcome = await measured(agency)

    assert (outcome.problems_planted, outcome.problems_said, outcome.problems_reached,
            outcome.problems_never_said) == (1, 0, 0, 1)
    assert outcome.reports_ended == {"Closed with nothing answered": 1}


async def test_a_day_without_reports_has_none_to_measure(agency: Agency) -> None:
    await settings(agency.db, agency.tenant, care_reports=False)
    await visit(agency)

    outcome = await measured(agency)

    assert (outcome.reports, outcome.care_cases, outcome.problems_planted) == (0, 0, 0)


# --- each rule, shown failing on data broken on purpose (check 258) --------------------

LINE = "Mr Sharma ki 5 Jan, 8:30 pm ki visit ke baare mein coordinator aapko call karenge."


@pytest.fixture
async def reported(agency: Agency) -> Agency:
    """A family asked who is coming and was answered; the visit happened; its
    caregiver said no to the first question; the owner did nothing for an
    hour, so the family was sent the one line. To break in one way at a time."""
    await at(agency, 0.5)
    await agency.says(agency.family, "Kaun aa rahi hai?")
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    await at(agency, ENDS + 1)
    assert (await agency.sent_to(agency.family))[-1] == LINE
    await at(agency, ENDS + 7)          # past the report's own closing time
    return agency


async def _broken(agency: Agency, rule: str) -> list[str]:
    async with agency.db.transaction(agency.tenant) as conn:
        return [found for found in await check(conn, agency.tenant) if found.startswith(rule)]


async def _do(agency: Agency, sql: str, **params) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text(sql), params)


async def _step(agency: Agency, type: str, subject_type: str, subject_id, **data) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await events.record(conn, agency.tenant, type, subject_type=subject_type,
                            subject_id=str(subject_id), reason="Put here by a test",
                            data={key: (str(value) if isinstance(value, UUID) else value)
                                  for key, value in data.items()})


async def test_a_report_a_case_and_the_familys_line_break_no_rule(reported: Agency) -> None:
    async with reported.db.transaction(reported.tenant) as conn:
        assert await check(conn, reported.tenant) == []


async def test_rule_i22_notices_a_completed_booking_with_no_report(reported: Agency) -> None:
    await _do(reported, "DELETE FROM shift_report_answers")
    await _do(reported, "DELETE FROM shift_reports")

    (found,) = await _broken(reported, "I22")
    assert "a completed booking has no report" in found


async def test_rule_i22_is_about_agencies_with_reports_on(reported: Agency) -> None:
    await _do(reported, "DELETE FROM shift_report_answers")
    await _do(reported, "DELETE FROM shift_reports")
    await settings(reported.db, reported.tenant, care_reports=False)

    assert await _broken(reported, "I22") == []


async def test_rule_i22_notices_a_report_for_a_booking_that_did_not_complete(
        reported: Agency) -> None:
    await _do(reported, "UPDATE shifts SET status = 'confirmed' WHERE id = :s",
              s=reported.shift)

    (found,) = await _broken(reported, "I22")
    assert "a booking that did not complete" in found


async def test_rule_i22_notices_a_report_for_another_booking_of_the_shift(
        reported: Agency) -> None:
    await _do(reported, "UPDATE shift_reports SET booking = booking + 1")

    found = await _broken(reported, "I22")
    assert any("did not complete" in one for one in found)
    assert any("has no report" in one for one in found)


async def test_rule_i23_notices_a_no_that_is_on_no_case(reported: Agency) -> None:
    await _do(reported, "UPDATE cases SET notes = '[]' WHERE kind = 'care'")

    found = await _broken(reported, "I23")
    assert any('an answer of "no" to "usual"' in one for one in found)
    assert any("words the coordinator read" in one for one in found)


async def test_rule_i23_is_character_for_character(reported: Agency) -> None:
    await _do(reported, "UPDATE cases SET notes = replace(CAST(notes AS text), 'Nahi', "
                        "'Nahi.')::jsonb WHERE kind = 'care'")

    assert len(await _broken(reported, "I23")) == 2


async def test_rule_i23_notices_problem_wording_that_reached_no_case(agency: Agency) -> None:
    await visit(agency)
    await agency.says(agency.meena, "Haan")
    await agency.says(agency.meena, "Dopahar ko unhe chakkar aaya tha")
    assert await _broken(agency, "I23") == []

    # As if the words had been read as a plain answer and the report gone on.
    await _do(agency, "UPDATE shift_reports SET case_id = NULL")
    await _do(agency, "DELETE FROM cases WHERE kind = 'care'")
    await _do(agency, "UPDATE events SET data = jsonb_set(data, '{move}', '\"ask\"') "
                      "WHERE type = 'conversation.read' AND data ->> 'move' = 'raise'")
    await _do(agency, "UPDATE shift_report_answers SET answer = 'yes' WHERE answer = 'written'")

    (found,) = await _broken(agency, "I23")
    assert "words the coordinator read" in found


async def test_rule_i24_notices_a_question_asked_a_third_time(agency: Agency) -> None:
    await visit(agency)
    found = await report(agency)
    await agency.says(agency.meena, "?")               # asked a second time
    assert await _broken(agency, "I24") == []

    await _step(agency, "report.asked", "report", found.id, question="usual", time=2)

    (broken,) = await _broken(agency, "I24")
    assert "asked more than twice" in broken


async def test_rule_i24_notices_a_question_asked_after_a_problem(reported: Agency) -> None:
    found = await report(reported)

    await _step(reported, "report.asked", "report", found.id, question="tasks", time=1)

    (broken,) = await _broken(reported, "I24")
    assert "after the report was over" in broken


async def test_rule_i24_notices_an_answer_saved_twice(reported: Agency) -> None:
    found = await report(reported)

    await _step(reported, "report.answered", "report", found.id, question="usual",
                answer="yes")

    (broken,) = await _broken(reported, "I24")
    assert "saved twice" in broken


async def test_rule_i25_notices_the_line_going_twice(reported: Agency) -> None:
    (case,) = await reported.cases(kind="care")

    await _step(reported, "care.family_told", "case", case.id, case_id=case.id,
                shift_id=reported.shift, family_id=reported.family)

    (broken,) = await _broken(reported, "I25")
    assert "more than once" in broken


async def test_rule_i25_notices_the_line_going_after_the_case_was_closed(
        agency: Agency) -> None:
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    (case,) = await agency.cases(kind="care")
    await agency.act(owner.nothing_wrong, case.id)
    await at(agency, ENDS + 1)
    assert await _broken(agency, "I25") == [], "closed in time: the line did not go"

    await _step(agency, "care.family_told", "case", case.id, case_id=case.id,
                shift_id=agency.shift, family_id=agency.family)

    (broken,) = await _broken(agency, "I25")
    assert "after its case was closed" in broken


async def test_rule_i25_notices_the_line_going_to_someone_elses_family(
        reported: Agency) -> None:
    await _do(reported, "UPDATE events SET data = jsonb_set(data, '{family_id}', "
                        "to_jsonb(CAST(:other AS text))) WHERE type = 'care.family_told'",
              other=str(reported.spare[0]))

    (broken,) = await _broken(reported, "I25")
    assert "not that client's family" in broken


async def test_rule_i25_notices_the_line_in_someone_elses_chat(reported: Agency) -> None:
    theirs = (await reported.one(
        "SELECT max(m.id) AS id FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p AND m.direction = 'out'",
        p=reported.meena)).id

    await _do(reported, "UPDATE events SET data = jsonb_set(data, '{message_id}', "
                        "to_jsonb(CAST(:m AS bigint))) WHERE type = 'care.family_told'",
              m=theirs)

    (broken,) = await _broken(reported, "I25")
    assert "not that client's family" in broken


async def test_rule_i26_notices_free_words_sent_to_a_clients_family(reported: Agency) -> None:
    async with reported.db.transaction(reported.tenant) as conn:
        await gateway.notify(conn, reported.tenant, reported.family,
                             "Aaj Mr Sharma ko chakkar aaya tha.", reason="Put here by a test")

    (broken,) = await _broken(reported, "I26")
    assert "not a fixed sentence" in broken and "chakkar" in broken


async def test_rule_i26_notices_a_fixed_sentence_with_something_else_in_its_blank(
        reported: Agency) -> None:
    async with reported.db.transaction(reported.tenant) as conn:
        await gateway.notify(
            conn, reported.tenant, reported.family,
            templates.render("care_not_arrived", "hinglish", caregiver="Jo kal giri thi, unka"),
            reason="Put here by a test")

    (broken,) = await _broken(reported, "I26")
    assert "not a fixed sentence" in broken


async def test_rule_i26_leaves_the_owners_own_words_alone(reported: Agency) -> None:
    await reported.act(owner.take_over, reported.family)
    await reported.act(owner.write, reported.family, "Main abhi call karta hoon.",
                       str(uuid4()))

    assert await _broken(reported, "I26") == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_every_sentence_for_a_family_passes_with_a_name_and_a_time(language: str) -> None:
    names = {"Meena", "Mr Sharma"}
    values = {"caregiver": "Meena", "client": "Mr Sharma", "when": "5 Jan, 8:30 pm",
              "time": "8:05 am", "arrived": "8:05 am", "left": "7:55 pm", "end": "8:00 pm"}
    for sentence in TO_A_CLIENTS_FAMILY:
        written = templates.TEMPLATES[sentence][language]
        said = written.format(**{key: value for key, value in values.items()
                                 if "{" + key + "}" in written})
        assert fixed_sentence(said, names, TO_A_CLIENTS_FAMILY), said
        assert not fixed_sentence(said + " Unhe bukhar hai.", names, TO_A_CLIENTS_FAMILY)
    assert not fixed_sentence(
        templates.render("care_who_booked", language, caregiver="Someone", when="5 Jan, 8:30 pm"),
        names, TO_A_CLIENTS_FAMILY), "a name that is not on file"
    assert not fixed_sentence(
        templates.render("care_arrived", language, caregiver="Meena", time="after she fell"),
        names, TO_A_CLIENTS_FAMILY), "something that is not a time"
    # Spec 011: two names side by side, one ending in an initial, and the
    # agency's own weekly question.
    note = templates.render("care_note", language, caregiver="Pooja U.", client="Mrs Arora",
                            when="5 Jan, 8:00 am", arrived="7:55 am", left="7:40 pm")
    assert fixed_sentence(note, {"Pooja U.", "Mrs Arora"}, TO_A_CLIENTS_FAMILY)
    assert not fixed_sentence(note, {"Pooja U.", "Mrs Gupta"}, TO_A_CLIENTS_FAMILY)
    assert not fixed_sentence(note.replace("7:40 pm", "late"), {"Pooja U.", "Mrs Arora"},
                              TO_A_CLIENTS_FAMILY)
    asking = care_weekly.DEMO_FACTS["care_weekly_question"]
    for form in (asking[language], asking["again"][language]):
        said = form.format(client="Mrs Arora")
        assert fixed_sentence(said, {"Mrs Arora"}, (), (form,))
        assert not fixed_sentence(said, {"Mrs Arora"}, TO_A_CLIENTS_FAMILY)
        assert not fixed_sentence(said + " Aur dawa?", {"Mrs Arora"}, (), (form,))


def test_no_sentence_for_a_family_is_outside_the_coordinators_list() -> None:
    assert set(care_family.SENTENCES) <= set(TO_A_CLIENTS_FAMILY)
    assert all(sentence in templates.TEMPLATES for sentence in TO_A_CLIENTS_FAMILY)


async def test_rule_i27_notices_an_answer_about_someone_elses_client(reported: Agency) -> None:
    await _do(reported, "UPDATE events SET data = jsonb_set(data, '{family_id}', "
                        "to_jsonb(CAST(:other AS text))) WHERE type = 'care.answered_family'",
              other=str(reported.spare[0]))

    (broken,) = await _broken(reported, "I27")
    assert "not their own client's" in broken


async def test_rule_i27_notices_an_answer_naming_someone_who_was_not_booked(
        reported: Agency) -> None:
    await _do(reported, "UPDATE events SET data = jsonb_set(data, '{caregiver_id}', "
                        "to_jsonb(CAST(:other AS text))) WHERE type = 'care.answered_family'",
              other=str(reported.spare[0]))

    (broken,) = await _broken(reported, "I27")
    assert "not the one booked when it was sent" in broken


async def test_rule_i27_notices_an_answer_that_does_not_carry_the_caregivers_name(
        reported: Agency) -> None:
    await _do(reported, "UPDATE messages SET body = replace(body, 'Meena', 'Koi') WHERE id = "
                        "(SELECT CAST(data ->> 'message_id' AS bigint) FROM events "
                        "WHERE type = 'care.answered_family')")

    found = await _broken(reported, "I27")
    assert any("does not name the booked caregiver" in one for one in found)


async def test_rule_i27_follows_the_booking_through_a_cancellation_and_a_refill(
        db: Database, tenant: UUID) -> None:
    """Who was booked when each answer was sent, not who is booked now."""
    agency = await care_agency(db, tenant)
    asked = "Kaun aa rahi hai?"
    await at(agency, 0.25)
    await agency.says(agency.family, asked)                 # Meena is booked
    await agency.says(agency.meena, CANCEL)
    await agency.advance(120)
    await agency.says(agency.family, asked)                 # nobody yet
    taker = next(iter(await agency.offers()))
    await agency.says(taker, "Haan")
    await agency.advance(120)
    await agency.says(agency.family, asked)                 # the replacement

    told = [step.data for step in await agency.events("care.answered_family")]

    assert [one["sentence"] for one in told] == [
        "care_who_booked", "care_who_arranging", "care_who_booked"]
    assert [one["caregiver_id"] for one in told] == [str(agency.meena), None, str(taker)]
    assert await _broken(agency, "I27") == []

    # The first answer rewritten to name who is booked now, as a lookup of
    # the present would have it.
    await _do(agency, "UPDATE events SET data = jsonb_set(data, '{caregiver_id}', "
                      "to_jsonb(CAST(:now AS text))) WHERE id = (SELECT min(id) FROM events "
                      "WHERE type = 'care.answered_family')", now=str(taker))
    assert len(await _broken(agency, "I27")) == 1


def test_who_was_booked_is_read_from_the_shifts_own_steps() -> None:
    def step(id: int, type: str, caregiver: str | None) -> SimpleNamespace:
        return SimpleNamespace(id=id, type=type, caregiver=caregiver)

    story = [step(10, "shift.cancelled", "meena"), step(20, "shift.confirmed", "rekha"),
             step(30, "shift.opened", "rekha"), step(40, "shift.reclaimed", "rekha")]
    now_on = uuid4()

    assert booked_when([], 5, now_on) == str(now_on), "nothing ever happened to the booking"
    assert booked_when([], 5, None) is None
    assert booked_when(story, 5, now_on) == "meena", "whoever left first had it"
    assert booked_when(story, 15, now_on) is None, "being searched for"
    assert booked_when(story, 25, now_on) == "rekha"
    assert booked_when(story, 35, now_on) is None
    assert booked_when(story, 45, now_on) == "rekha"
    assert booked_when(story[1:], 5, now_on) is None, "it began with nobody on it"
