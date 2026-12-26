"""Simulated families and the note, the weekly question and the thank-you; the
four rules checked after every scenario (spec 011, section 3.8; checks 316 to
318).

Three kinds of test, as for the simulated reports:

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

from kinshift import care_weekly, events, gateway, owner, sim, sim_reports, tenants
from kinshift.care_family import Visit, Weekly, family_move
from kinshift.db import Database, from_json
from kinshift.simulator import Outcome, check, measure_coordinator, run_scenario
from tests.agency import Agency
from tests.care import START, at, care_agency, settings, visit

LANGUAGES = ("hinglish", "english", "hindi")
ASKED = ("Is hafte Mr Sharma ki dekhbhaal kaisi rahi? Theek likh dijiye, ya jo hamein pata "
         "hona chahiye woh yahin likh dijiye.")
AGAIN = "Ek shabd kaafi hai: Theek. Ya jo hamein pata hona chahiye woh likh dijiye."
NOTED = "Dhanyavaad, humne note kar liya hai."
# With a week of three days the first question is due 65.5 hours after START.
DAYS, DUE = 3, 65.5
BOOKED = Visit(uuid4(), "scheduled", START, uuid4(), "Meena")
SHIFT_MEASURES = ("shifts", "needed_cover", "covered", "fillable", "covered_when_fillable",
                  "minutes_to_fill", "duplicate_deliveries", "final_statuses")
REPORT_MEASURES = ("reports", "reports_ended", "report_asked_twice", "report_given_up",
                   "problems_planted", "problems_said", "problems_reached",
                   "problems_never_said")


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


# --- the people themselves ---------------------------------------------------------


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("says,kind,settles", [
    ("fine", "fine", "fine"), ("words", "words", "words"),
    ("complaint", "problem", "problem"), ("nothing", "ask_again", None),
])
def test_code_reads_every_simulated_weekly_answer_as_what_it_means(
        says: str, kind: str, settles: str | None, language: str) -> None:
    move = family_move([sim_reports.WEEKLY_SAYS[says][language]], clients=1, visit=BOOKED,
                       weekly=Weekly(last=True))

    assert (move.kind, move.weekly) == (kind, settles)


@pytest.mark.parametrize("language", LANGUAGES)
def test_a_simulated_thank_you_is_only_a_thank_you(language: str) -> None:
    assert care_weekly.is_acknowledgement([sim_reports.THANKS[language]])
    assert family_move([sim_reports.THANKS[language]], clients=1,
                       visit=BOOKED).kind == "acknowledged"


@pytest.mark.parametrize("language", LANGUAGES)
def test_what_all_is_going_well_means_after_the_weekly_question_is_what_code_reads(
        language: str) -> None:
    said = sim_reports.FAMILY_SAYS["other"][language]

    assert family_move([said], clients=1, visit=BOOKED,
                       weekly=Weekly(last=True)).weekly == sim_reports.OTHER_AFTER_WEEKLY[language]
    for after, meaning in ((True, sim_reports.OTHER_AFTER_WEEKLY[language]), (False, "other")):
        assert sim_reports.owed({"kind": "care_family", "asks": "other"}, language,
                                after) == (meaning != "fine")
    # Nothing else changes its meaning with the question before it.
    for what in ("complaint", "change", "money", "medicine", "emergency"):
        assert sim_reports.owed({"kind": "care_family", "asks": what}, language, True)
    for what in ("who", "arrived", "thanks"):
        assert not sim_reports.owed({"kind": "care_family", "asks": what}, language, True)
    assert sim_reports.owed({"kind": "care_weekly", "says": "words"}, language, True)
    assert not sim_reports.owed({"kind": "care_weekly", "says": "fine"}, language, True)


def test_everything_a_family_means_that_must_reach_the_owner_has_words() -> None:
    assert set(sim_reports.MUST_REACH["care_family"]) <= set(sim_reports.FAMILY_SAYS)
    assert set(sim_reports.MUST_REACH["care_weekly"]) <= set(sim_reports.WEEKLY_SAYS)
    # A question about the roster, a thank-you and a plain fine are not owed to anyone.
    assert not {"who", "arrived", "thanks", "fine", "nothing"} & {
        meant for kinds in sim_reports.MUST_REACH.values() for meant in kinds}


def test_a_weekly_habit_comes_from_the_seed_the_phone_and_the_week() -> None:
    def habits(seed: int) -> list[str | None]:
        return [sim_reports.weekly_habit({"sim_seed": seed}, f"+9190000{n:05d}", week)
                for n in range(300) for week in (1, 2)]

    assert habits(7) == habits(7)
    assert habits(7) != habits(8)
    shares = Counter(habits(7))
    assert set(shares) == {"fine", "words", "complaint", "mumbles", None}
    assert shares["fine"] > shares[None] > shares["words"] > shares["complaint"]
    one = [sim_reports.weekly_habit({"sim_seed": 7}, "+919000000001", week)
           for week in range(1, 40)]
    assert len(set(one)) > 1, "the same family does not answer every week alike"


@pytest.mark.parametrize("way,first,second", [
    ("fine", "fine", None), ("words", "words", None), ("complaint", "complaint", None),
    ("mumbles", "nothing", "fine"), (None, None, None),
])
def test_what_each_weekly_habit_says_to_each_asking(way, first, second) -> None:
    assert sim_reports.weekly_reply(way, again=False) == first
    assert sim_reports.weekly_reply(way, again=True) == second


def test_one_family_in_four_thanks_for_a_note() -> None:
    thanked = sum(sim_reports.thanks({"sim_seed": 3}, f"+9190000{n:05d}", "Mr Sharma@180")
                  for n in range(2000))

    assert 400 < thanked < 600
    assert sim_reports.thanks({"sim_seed": 3}, "+919000000001", "Mr Sharma@180") == (
        sim_reports.thanks({"sim_seed": 3}, "+919000000001", "Mr Sharma@180"))


# --- one simulated family, through the product ---------------------------------------


async def keys(agency: Agency) -> tuple[str, str]:
    async with agency.db.transaction(agency.tenant) as conn:
        return (await sim.person_key(conn, agency.family),
                await sim.shift_key(conn, agency.shift))


async def from_family(agency: Agency) -> list[SimpleNamespace]:
    rows = await agency.all(
        "SELECT m.body, m.sim FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in' ORDER BY m.id", p=agency.family)
    return [SimpleNamespace(body=row.body, **from_json(row.sim or "{}")) for row in rows]


async def hours_pass(agency: Agency, start: float, hours: float) -> None:
    """A quarter of an hour at a time, so a message sent is also read."""
    for quarter in range(1, int(hours * 4) + 1):
        await at(agency, start + quarter / 4)


async def noted_visit(db: Database, tenant: UUID, *, thanks: bool, **more) -> Agency:
    """Meena's visit is over, its report is three plain answers, and the
    family, simulated, does or does not thank us for the note."""
    agency = await care_agency(db, tenant)
    who, which = await keys(agency)
    seed = next(n for n in range(10_000)
                if sim_reports.thanks({"sim_seed": n}, who, which) == thanks)
    await settings(db, tenant, care_notes=True, sim_seed=seed, **more)
    await visit(agency)
    for answer in ("Haan", "Haan", "Nahi"):
        await agency.says(agency.meena, answer)
    assert len(await agency.sent_to(agency.family)) == 1
    await hours_pass(agency, 14, 1.25)
    return agency


async def test_a_simulated_family_thanks_for_a_note_and_nothing_more_is_sent(
        db: Database, tenant: UUID) -> None:
    agency = await noted_visit(db, tenant, thanks=True, sim_care_families=True)

    (said,) = await from_family(agency)
    assert (said.body, said.kind, said.asks) == ("Dhanyavaad", "care_thanks", "thanks")
    assert len(await agency.events("care.acknowledged")) == 1
    assert len(await agency.sent_to(agency.family)) == 1
    assert await agency.cases() == []


async def test_a_family_whose_dice_say_no_thanks_writes_nothing(
        db: Database, tenant: UUID) -> None:
    agency = await noted_visit(db, tenant, thanks=False, sim_care_families=True)

    assert await from_family(agency) == []


async def test_in_a_sandbox_no_simulated_family_writes(db: Database, tenant: UUID) -> None:
    """A sandbox simulates its caregivers and nobody else: the visitor plays
    the family. Only a scenario sets `sim_care_families`."""
    agency = await noted_visit(db, tenant, thanks=True)

    assert await from_family(agency) == []
    assert await agency.all(
        "SELECT id FROM jobs WHERE tenant_id = :t AND kind IN ('sim_care_family', "
        "'sim_care_weekly')", t=agency.tenant) == []


async def asked_family(db: Database, tenant: UUID, way: str | None) -> Agency:
    """The weekly question has just gone to a simulated family with this habit."""
    agency = await care_agency(db, tenant)
    who, _ = await keys(agency)
    seed = next(n for n in range(10_000)
                if sim_reports.weekly_habit({"sim_seed": n}, who, 1) == way)
    await settings(db, tenant, care_weekly=True, care_weekly_days=DAYS, sim_seed=seed,
                   sim_care_families=True)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await visit(agency)
    await at(agency, DUE)
    assert await agency.sent_to(agency.family) == [ASKED]
    return agency


async def weekly_state(agency: Agency) -> str:
    return (await agency.one("SELECT state FROM weekly_questions")).state


@pytest.mark.parametrize("way,said,state", [
    ("fine", [("Theek hai", "fine")], "fine"),
    ("words", [(sim_reports.WEEKLY_SAYS["words"]["hinglish"], "words")], "words"),
    ("complaint", [(sim_reports.WEEKLY_SAYS["complaint"]["hinglish"], "complaint")],
     "problem"),
    ("mumbles", [("Kya?", "nothing"), ("Theek hai", "fine")], "fine"),
    (None, [], "open"),
])
async def test_a_simulated_family_answers_the_weekly_question_by_its_habit(
        db: Database, tenant: UUID, way: str | None, said: list, state: str) -> None:
    agency = await asked_family(db, tenant, way)

    await hours_pass(agency, DUE, 7.5)

    assert [(one.body, one.says) for one in await from_family(agency)] == said
    assert all(one.kind == "care_weekly" and one.week == 1
               for one in await from_family(agency))
    assert await weekly_state(agency) == state
    if way == "mumbles":
        assert await agency.sent_to(agency.family) == [ASKED, AGAIN, NOTED]
    if state in ("words", "problem"):
        (case,) = await agency.cases()
        assert case.notes[0]["messages"] == [said[0][0]]


async def test_a_simulated_family_only_sends_messages(db: Database, tenant: UUID) -> None:
    """Rule 22: it changes no shift, no timer and no question itself."""
    agency = await asked_family(db, tenant, "fine")
    before = await agency.one("SELECT state, asked_twice, case_id FROM weekly_questions")
    job = await agency.one(
        "SELECT id, tenant_id, kind, payload FROM jobs WHERE tenant_id = :t "
        "AND kind = 'sim_care_weekly'", t=agency.tenant)

    from kinshift.jobs import Job

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_reports.weekly_writes(
            conn, Job(job.id, job.tenant_id, job.kind, from_json(job.payload), 0, 5))

    assert await agency.one("SELECT state, asked_twice, case_id FROM weekly_questions") == before
    (said,) = await from_family(agency)
    assert said.body == "Theek hai"


# --- whole scenarios ---------------------------------------------------------------


async def test_check_316_the_same_seed_gives_the_same_notes_and_questions_twice(
        pooled: Database) -> None:
    first = await run_scenario(pooled, seed=41, care=True)
    again = await run_scenario(pooled, seed=41, care=True)

    assert first.summary() == again.summary()
    assert first.notes_told_us + first.notes_plain > 5, "the scenario exercises something"
    assert first.weekly_asked > 0
    assert first.violations == []


@pytest.mark.parametrize("seed", range(200, 208))
async def test_check_317_a_seeded_day_with_notes_and_weekly_questions_breaks_no_rule(
        pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed, care=True)

    assert outcome.violations == [], f"seed {seed}"
    assert outcome.family_reached == outcome.family_owed, "check 318"
    assert outcome.problems_reached == outcome.problems_said
    assert outcome.model_calls == 0


@pytest.mark.parametrize("seed", range(210, 214))
async def test_check_317_with_three_workers_and_an_owner_acting_as_well(
        pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed, care=True, owner=True, families=6,
                                 workers=3)

    assert outcome.violations == [], f"seed {seed}"
    assert outcome.family_reached == outcome.family_owed


async def test_check_317_the_simulated_people_really_do_what_the_rules_are_about(
        pooled: Database) -> None:
    """A rule that nothing in the run could break has not been tested by the
    run. Over a few agencies every kind of thing the rules look at happens."""
    total: Counter[str] = Counter()
    ended: Counter[str] = Counter()
    for seed in range(220, 232):
        outcome = await run_scenario(pooled, seed=seed, care=True)
        assert outcome.violations == [], f"seed {seed}"
        for name in ("notes_told_us", "notes_plain", "notes_held", "notes_moved",
                     "weekly_asked", "weekly_asked_twice", "acknowledgements", "family_owed",
                     "family_reached"):
            total[name] += getattr(outcome, name)
        for group in (outcome.notes_held_ended, outcome.notes_not_sent, outcome.weekly_ended,
                      outcome.weekly_not_asked):
            ended.update(group)

    assert total["notes_told_us"] > 20 and total["notes_plain"] > 20
    assert total["notes_held"] > 0 and total["notes_moved"] > 0
    assert ended["Sent once the case was closed"] > 0
    assert ended["the owner has spoken to the family"] > 0, "a note that was not sent"
    assert total["weekly_asked"] > 20 and total["weekly_asked_twice"] > 0
    for how in ("Answered: fine", "Answered in their own words, to the owner",
                "A problem or a complaint, to the owner", "Not answered"):
        assert ended[how] > 0, how
    assert ended["a care case for the client was open"] > 0
    assert total["acknowledgements"] > 5
    assert total["family_owed"] > 20 and total["family_reached"] == total["family_owed"]


@pytest.mark.parametrize("seed", [240, 241, 242])
async def test_check_320_notes_and_weekly_questions_change_nothing_about_a_shift_or_a_report(
        pooled: Database, seed: int) -> None:
    """Rule 74: nothing acts on a note, a weekly answer or a thank-you but the
    case a weekly answer opens."""
    without = await run_scenario(pooled, seed=seed, care=True, notes=False)
    with_notes = await run_scenario(pooled, seed=seed, care=True)

    assert without.notes_told_us + without.notes_plain + without.weekly_asked == 0
    assert with_notes.notes_told_us + with_notes.notes_plain > 0
    for measure in (*SHIFT_MEASURES, *REPORT_MEASURES, "family_lines", "family_messages"):
        assert getattr(with_notes, measure) == getattr(without, measure), measure


async def test_a_scenario_without_reports_has_no_notes_and_no_weekly_questions(
        pooled: Database) -> None:
    outcome = await run_scenario(pooled, seed=250)

    assert outcome.violations == []
    assert (outcome.notes_told_us, outcome.notes_plain, outcome.weekly_asked,
            outcome.acknowledgements, outcome.family_owed) == (0, 0, 0, 0, 0)


# --- a small agency with one of everything, to measure and to break ---------------------

WORDS_SAID = "Theek hai par subah thoda jaldi aa jayein"


@pytest.fixture
async def noted(db: Database, tenant: UUID) -> Agency:
    """A family asked who is coming and was answered; the owner took their
    chat and gave it back; the visit happened and its report was three plain
    answers, so the note said "told us"; the family said thank you; the
    weekly question was asked and answered in the family's own words. To
    break in one way at a time."""
    agency = await care_agency(db, tenant)
    await settings(db, tenant, care_notes=True, care_weekly=True, care_weekly_days=DAYS,
                   care_weekly_last=1)
    async with db.transaction(tenant) as conn:
        await care_weekly.start(conn, tenant)
    await at(agency, 0.5)
    await agency.says(agency.family, "Kaun aa rahi hai?")
    taken = await agency.act(owner.take_over, agency.family)
    await agency.act(owner.done, taken)
    await visit(agency)
    for answer in ("Haan", "Haan", "Nahi"):
        await agency.says(agency.meena, answer)
    await agency.says(agency.family, "Thank you")
    await at(agency, DUE + 0.1)
    await agency.says(agency.family, WORDS_SAID)
    await at(agency, DUE + 49)          # past the question's own closing time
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


async def _care_case(agency: Agency, *, open: bool, told: bool = True) -> None:
    """A care case on the visit, opened as Meena left."""
    await _do(agency, """
        INSERT INTO cases (tenant_id, kind, status, shift_id, person_id, reason, notes,
                           opened_at, closed_at, outcome, family_told_at)
        SELECT :t, 'care', :status, s.id, :p, 'Put here by a test', '[]', s.checked_out_at,
               CASE WHEN :open THEN NULL ELSE s.checked_out_at + interval '1 minute' END,
               CASE WHEN :open THEN NULL ELSE 'Put here by a test' END,
               CASE WHEN :told THEN s.checked_out_at END
        FROM shifts s WHERE s.id = :s
        """, t=agency.tenant, status="open" if open else "closed", open=open, told=told,
              p=agency.meena, s=agency.shift)


async def test_a_note_a_thank_you_and_a_weekly_answer_break_no_rule(noted: Agency) -> None:
    async with noted.db.transaction(noted.tenant) as conn:
        assert await check(conn, noted.tenant) == []
    assert len(await noted.events("care.note_sent")) == 1
    assert len(await noted.events("care.acknowledged")) == 1
    assert (await noted.one("SELECT state FROM weekly_questions")).state == "words"


# --- rule I28 ---------------------------------------------------------------------------


async def test_rule_i28_notices_a_second_note_for_a_booking(noted: Agency) -> None:
    (sent,) = await noted.events("care.note_sent")
    await _step(noted, "care.note_sent", "note", uuid4(), **sent.data)

    assert any("two notes" in found for found in await _broken(noted, "I28"))


@pytest.mark.parametrize("change", [
    # A booking the shift never had.
    "UPDATE events SET data = jsonb_set(data, '{booking}', '7') WHERE type = 'care.note_sent'",
    # The right booking, and the visit is still under way. (With the booking
    # wrong as well, nothing showed whether the visit's state was read.)
    "UPDATE shifts SET status = 'checked_in'",
])
async def test_rule_i28_notices_a_note_about_a_booking_that_did_not_complete(
        noted: Agency, change: str) -> None:
    await _do(noted, change)

    assert any("did not complete" in found for found in await _broken(noted, "I28"))


async def test_rule_i28_notices_a_note_in_someone_elses_chat(noted: Agency) -> None:
    await _do(noted, """
        UPDATE messages SET conversation_id = (SELECT id FROM conversations WHERE person_id = :p)
        WHERE id = (SELECT message_id FROM visit_notes)""", p=noted.meena)

    assert any("not that client's family" in found for found in await _broken(noted, "I28"))


@pytest.mark.parametrize("change", [
    "UPDATE shifts SET checked_in_at = checked_in_at + interval '7 minutes'",
    "UPDATE shifts SET checked_out_at = checked_out_at - interval '20 minutes'",
    "UPDATE shifts SET left_by = 'end_time'",
    "UPDATE messages SET body = replace(body, 'Meena', 'Amit') "
    "WHERE id = (SELECT message_id FROM visit_notes)",
    "UPDATE messages SET body = replace(body, ' Unhone bataya ki visit roz jaisi rahi aur "
    "bataye gaye sab kaam ho gaye.', '') WHERE id = (SELECT message_id FROM visit_notes)",
])
async def test_rule_i28_notices_a_note_that_is_not_what_the_shifts_row_says(
        noted: Agency, change: str) -> None:
    await _do(noted, change)

    assert any("as the shift's row has it" in found for found in await _broken(noted, "I28"))


async def test_rule_i28_notices_told_us_without_three_plain_answers(noted: Agency) -> None:
    await _do(noted, "UPDATE shift_report_answers SET answer = 'written' "
                     "WHERE question = 'more'")

    assert any("without yes, yes and no" in found for found in await _broken(noted, "I28"))


async def test_rule_i28_notices_told_us_with_an_answer_saved_after_the_note(
        noted: Agency) -> None:
    await _do(noted, "UPDATE shift_report_answers SET saved_at = saved_at + interval '3 hours' "
                     "WHERE question = 'tasks'")

    assert any("without yes, yes and no" in found for found in await _broken(noted, "I28"))


async def test_rule_i28_notices_told_us_about_a_visit_that_had_a_care_case(
        noted: Agency) -> None:
    await _care_case(noted, open=False, told=False)

    found = await _broken(noted, "I28")
    assert any("had a care case" in one for one in found)
    assert not any("was open" in one for one in found), "it was closed before the note"


async def test_rule_i28_notices_a_note_sent_while_the_family_was_to_hear_of_a_case(
        noted: Agency) -> None:
    await _care_case(noted, open=True)

    assert any("was to hear about was open" in found for found in await _broken(noted, "I28"))


async def test_rule_i28_allows_a_note_beside_a_case_the_family_was_never_to_hear_of(
        noted: Agency) -> None:
    await _care_case(noted, open=True, told=False)

    assert not any("was open" in found for found in await _broken(noted, "I28"))


# --- rule I29 ---------------------------------------------------------------------------


async def test_rule_i29_notices_a_completed_booking_with_no_note(noted: Agency) -> None:
    await _do(noted, "DELETE FROM visit_notes")

    assert len(await _broken(noted, "I29")) == 1


async def test_rule_i29_notices_a_note_with_no_step(noted: Agency) -> None:
    await _do(noted, "DELETE FROM events WHERE type = 'care.note_sent'")

    assert len(await _broken(noted, "I29")) == 1


async def test_rule_i29_notices_a_note_not_sent_for_no_reason_given(noted: Agency) -> None:
    await _do(noted, "UPDATE visit_notes SET state = 'not_sent', why = 'chat_held', "
                     "told_us = false")

    assert len(await _broken(noted, "I29")) == 1


async def test_rule_i29_notices_a_note_held_with_no_case_open(noted: Agency) -> None:
    await _do(noted, "UPDATE visit_notes SET state = 'held', waiting_for = 'case', "
                     "decided_at = NULL, told_us = false")

    assert len(await _broken(noted, "I29")) == 1

    await _care_case(noted, open=True)
    assert await _broken(noted, "I29") == [], "held for a case that is still open"


async def test_rule_i29_notices_a_note_still_held_after_its_case_was_closed(
        noted: Agency) -> None:
    """A case on the visit is not enough: it must still be open. (The test
    above has no case and then an open one, so nothing showed whether the
    case's state was read.)"""
    await _do(noted, "UPDATE visit_notes SET state = 'held', waiting_for = 'case', "
                     "decided_at = NULL, told_us = false")
    await _care_case(noted, open=False)

    assert len(await _broken(noted, "I29")) == 1


async def test_rule_i29_is_about_agencies_with_notes_on(noted: Agency) -> None:
    await settings(noted.db, noted.tenant, care_notes=False)

    assert any("notes off" in found for found in await _broken(noted, "I29"))

    await _do(noted, "DELETE FROM visit_notes")
    assert await _broken(noted, "I29") == []


# --- rule I30 ---------------------------------------------------------------------------


async def test_rule_i30_notices_a_client_asked_twice_in_one_week(noted: Agency) -> None:
    asked = (await noted.events("care.weekly_asked"))[0]
    await _step(noted, "care.weekly_asked", "weekly", uuid4(),
                **{**asked.data, "question_id": str(uuid4())})

    assert any("twice in one week" in found for found in await _broken(noted, "I30"))


async def test_rule_i30_notices_two_questions_less_than_a_period_apart(noted: Agency) -> None:
    await _do(noted, """
        INSERT INTO weekly_questions (tenant_id, client_id, family_id, week, state, due_at,
                                      asked_at, closes_at, ended_at)
        SELECT tenant_id, client_id, family_id, 2, 'not_answered', due_at,
               asked_at + interval '5 hours', closes_at, asked_at + interval '6 hours'
        FROM weekly_questions""")

    assert any("less than a period apart" in found for found in await _broken(noted, "I30"))


async def test_rule_i30_notices_a_question_asked_a_third_time(noted: Agency) -> None:
    asked = (await noted.events("care.weekly_asked"))[0]
    for time in (2, 3):
        await _step(noted, "care.weekly_asked", "weekly", asked.data["question_id"],
                    **{**asked.data, "time": time})

    assert any("more than twice" in found for found in await _broken(noted, "I30"))


async def test_rule_i30_notices_a_question_asked_with_a_care_case_open(noted: Agency) -> None:
    await _care_case(noted, open=True, told=False)

    assert any("care case for the client was open" in found
               for found in await _broken(noted, "I30"))


async def test_rule_i30_notices_a_question_asked_while_the_chat_was_held(noted: Agency) -> None:
    await _do(noted, "DELETE FROM events WHERE type IN ('owner.handed_back', "
                     "'owner.marked_done')")

    assert any("held the family's chat" in found for found in await _broken(noted, "I30"))


async def test_rule_i30_notices_a_question_settled_twice(noted: Agency) -> None:
    (answered,) = await noted.events("care.weekly_answered")
    await _step(noted, "care.weekly_closed", "weekly", answered.data["question_id"],
                **answered.data)

    assert any("settled twice" in found for found in await _broken(noted, "I30"))


@pytest.mark.parametrize("change", [
    "UPDATE weekly_questions SET state = 'fine'",
    "UPDATE weekly_questions SET answer_message_ids = '{}'",
    "UPDATE weekly_questions SET state = 'open', ended_at = NULL",
])
async def test_rule_i30_notices_a_saved_answer_that_was_changed(
        noted: Agency, change: str) -> None:
    await _do(noted, change)

    assert any("not the one its step recorded" in found
               for found in await _broken(noted, "I30"))


async def test_rule_i30_notices_a_step_for_an_answer_that_was_never_saved(
        noted: Agency) -> None:
    await _do(noted, "DELETE FROM events WHERE type = 'care.weekly_answered'")

    assert any("not the one its step recorded" in found
               for found in await _broken(noted, "I30"))


@pytest.mark.parametrize("change", [
    "UPDATE cases SET notes = '[]' WHERE kind = 'chat' AND status = 'open'",
    "UPDATE cases SET notes = replace(CAST(notes AS text), 'thoda', 'thodi')::jsonb "
    "WHERE kind = 'chat' AND status = 'open'",
    "UPDATE weekly_questions SET case_id = NULL",
])
async def test_rule_i30_is_character_for_character(noted: Agency, change: str) -> None:
    await _do(noted, change)

    assert any("not on its case, whole" in found for found in await _broken(noted, "I30"))


# --- rule I31 ---------------------------------------------------------------------------


async def family_messages(agency: Agency) -> list:
    return await agency.all(
        "SELECT m.id, m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in' ORDER BY m.id", p=agency.family)


async def test_rule_i31_notices_a_message_with_no_outcome(noted: Agency) -> None:
    await _do(noted, "DELETE FROM events WHERE type = 'care.acknowledged'")

    (found,) = await _broken(noted, "I31")
    assert "has no outcome" in found and "Thank you" in found


async def test_rule_i31_notices_a_roster_question_also_kept_as_a_thank_you(
        noted: Agency) -> None:
    asked, *_ = await family_messages(noted)
    await _step(noted, "care.acknowledged", "conversation", uuid4(), message_ids=[asked.id])

    found = await _broken(noted, "I31")
    assert any("two outcomes (roster, thanks)" in one for one in found)
    assert any("not only a thank-you" in one for one in found)


async def test_rule_i31_allows_a_weekly_answer_that_also_went_to_the_owner(
        noted: Agency) -> None:
    """Their own words are a saved answer and a case at once: that is one
    outcome, the one section 3.4 gives them."""
    *_, words = await family_messages(noted)
    assert words.body == WORDS_SAID

    assert await _broken(noted, "I31") == []


async def test_rule_i31_notices_words_for_the_owner_that_are_on_no_case(noted: Agency) -> None:
    await _do(noted, "UPDATE cases SET notes = replace(CAST(notes AS text), 'thoda', "
                     "'thodi')::jsonb WHERE kind = 'chat' AND status = 'open'")

    (found,) = await _broken(noted, "I31")
    assert "not on a case, whole" in found


async def test_rule_i31_notices_more_than_a_thank_you_kept_as_one(noted: Agency) -> None:
    await _do(noted, "UPDATE messages SET body = 'Thank you but she was late' "
                     "WHERE body = 'Thank you'")

    (found,) = await _broken(noted, "I31")
    assert "not only a thank-you" in found


async def test_rule_i31_leaves_what_the_owner_holds_to_the_owner(noted: Agency) -> None:
    await _do(noted, "DELETE FROM events WHERE type = 'care.acknowledged'")
    await _do(noted, "UPDATE messages SET status = 'held' WHERE body = 'Thank you'")

    assert await _broken(noted, "I31") == []


# --- check 318: the measure can be less than all of it ---------------------------------


async def measured(agency: Agency) -> Outcome:
    outcome = Outcome(0)
    async with agency.db.transaction(agency.tenant) as conn:
        await measure_coordinator(conn, await tenants.settings(conn, agency.tenant), outcome)
    return outcome


async def test_check_318_what_a_family_wrote_for_the_owner_reached_the_owner(
        db: Database, tenant: UUID) -> None:
    agency = await asked_family(db, tenant, "words")
    await hours_pass(agency, DUE, 4)

    outcome = await measured(agency)

    assert (outcome.family_owed, outcome.family_reached) == (1, 1)
    assert outcome.weekly_ended == {"Answered in their own words, to the owner": 1}


async def test_check_318_with_the_case_taken_away_the_measure_is_less(
        db: Database, tenant: UUID) -> None:
    """A measure that has only ever been all of it has not been tested."""
    agency = await asked_family(db, tenant, "complaint")
    await hours_pass(agency, DUE, 4)
    assert (await measured(agency)).family_reached == 1

    await _do(agency, "UPDATE weekly_questions SET case_id = NULL")
    await _do(agency, "DELETE FROM cases WHERE kind = 'care'")

    outcome = await measured(agency)
    assert (outcome.family_owed, outcome.family_reached) == (1, 0)


async def test_check_318_with_one_word_changed_on_the_case_the_measure_is_less(
        db: Database, tenant: UUID) -> None:
    agency = await asked_family(db, tenant, "words")
    await hours_pass(agency, DUE, 4)

    await _do(agency, "UPDATE cases SET notes = replace(CAST(notes AS text), 'subah', "
                      "'shaam')::jsonb")

    outcome = await measured(agency)
    assert (outcome.family_owed, outcome.family_reached) == (1, 0)


async def simulated_says(agency: Agency, body: str, **meant) -> None:
    """One message from the family that carries what the simulator meant by it."""
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=agency.tenant, person_id=agency.family, channel="sim",
            external_conversation_id=str(agency.family), external_message_id=str(uuid4()),
            body=body, sim=meant))
    await agency.deliver()


@pytest.mark.parametrize("language", LANGUAGES)
async def test_found_by_the_simulator_all_is_well_after_the_weekly_question_is_its_answer(
        db: Database, tenant: UUID, language: str) -> None:
    """Found by the simulator, 26 Dec 2026 (seed 200): the family's "Hello, all
    is going well" about a visit was written straight after the weekly
    question. The product saved a fine, which is what those words are there.
    The measure had called them owed to the owner, and came out 3 of 4."""
    agency = await asked_family(db, tenant, None)
    await _do(agency, "UPDATE people SET language = :l WHERE id = :p", l=language,
              p=agency.family)

    await simulated_says(agency, sim_reports.FAMILY_SAYS["other"][language],
                         kind="care_family", asks="other", shift_id=str(agency.shift))

    # The rule counts words: five in English, six in the other two.
    means = sim_reports.OTHER_AFTER_WEEKLY[language]
    assert await weekly_state(agency) == means
    outcome = await measured(agency)
    assert (outcome.family_owed, outcome.family_reached) == (
        (0, 0) if means == "fine" else (1, 1))
    assert await _broken(agency, "I3") == []
    if means == "words":
        await _do(agency, "DELETE FROM cases")
        assert (await measured(agency)).family_reached == 0


async def test_all_is_going_well_at_any_other_time_is_owed_to_the_owner(
        db: Database, tenant: UUID) -> None:
    """The same words with something else said since the question: rule 9,
    a case for the owner. The measure counts it, and counts it as reached."""
    agency = await asked_family(db, tenant, None)
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.notify(conn, agency.tenant, agency.family, "Something said since",
                             reason="Put here by a test")
    await agency.deliver()

    await simulated_says(agency, sim_reports.FAMILY_SAYS["other"]["hinglish"],
                         kind="care_family", asks="other", shift_id=str(agency.shift))

    assert await weekly_state(agency) == "open"
    assert (await measured(agency)).family_owed == 1
    assert (await measured(agency)).family_reached == 1

    await _do(agency, "DELETE FROM cases")
    assert ((await measured(agency)).family_owed,
            (await measured(agency)).family_reached) == (1, 0)


async def test_a_complaint_right_after_the_weekly_question_is_still_owed(
        db: Database, tenant: UUID) -> None:
    """Only "all is going well" changes its meaning with the question before
    it. A complaint about a visit is owed wherever it is written."""
    agency = await asked_family(db, tenant, None)

    await simulated_says(agency, sim_reports.FAMILY_SAYS["complaint"]["hinglish"],
                         kind="care_family", asks="complaint", shift_id=str(agency.shift))

    assert await weekly_state(agency) == "problem"
    outcome = await measured(agency)
    assert (outcome.family_owed, outcome.family_reached) == (1, 1)


async def test_a_plain_fine_and_a_thank_you_are_owed_to_nobody(
        db: Database, tenant: UUID) -> None:
    agency = await asked_family(db, tenant, "fine")
    await hours_pass(agency, DUE, 4)

    outcome = await measured(agency)

    assert (outcome.family_owed, outcome.family_reached) == (0, 0)
    assert outcome.weekly_ended == {"Answered: fine": 1}
    assert outcome.weekly_asked == 1
