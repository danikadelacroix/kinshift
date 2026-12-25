"""Simulated families, and the four rules checked after every scenario
(spec 005, section 3.9; checks 91 to 94).

Three kinds of test:

- the families themselves: fixed habits from a seed, and phrases that mean what
  the simulator says they mean;
- whole scenarios: the same seed twice, and a dozen seeded days that must break
  no rule;
- each new rule, shown to notice the thing it is there to notice. A rule that
  has never been seen to fail proves nothing by passing.
"""

from datetime import date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import cases, enquiries, events, front_desk, sim_families
from kinshift.db import Database, to_json
from kinshift.interpreter import interpret_enquiry
from kinshift.llm import KeywordDeskReader
from kinshift.sim_families import Habits
from kinshift.simulator import check, run_scenario
from kinshift.templates import render
from tests.desk import build_desk

TODAY = date(2026, 1, 5)
AREAS = front_desk.DEMO_FACTS["areas_served"]
SETTINGS = {"sim_seed": 7, "areas_served": AREAS}


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


def family(**habits) -> Habits:
    """A plain family: says one thing at a time, raises nothing, answers everything."""
    plain = dict(language="hinglish", hours="night", area="Sector 21", start_days=1,
                 who="father", preference="any", style="each", raises=None, raises_at=1,
                 quiet_after=None, unclear_at=None, stubborn=False, persists=False,
                 afterwards=None, picks=1, reply_delay=120.0)
    return Habits(**{**plain, **habits})


def says(habits: Habits, turn: int, **about) -> list[tuple[str, dict]]:
    return sim_families.says(habits, turn, today=TODAY, first_day=TODAY, **about)


# --- the families ---------------------------------------------------------------


def test_a_familys_habits_come_from_the_seed_and_their_phone_number() -> None:
    first = sim_families.habits(SETTINGS, "+91 00000 90001")

    assert first == sim_families.habits(SETTINGS, "+91 00000 90001")
    everyone = [sim_families.habits(SETTINGS, f"+91 00000 9{n:04d}") for n in range(300)]
    assert {h.style for h in everyone} == {"all", "each", "pairs"}
    assert {h.language for h in everyone} == {"hinglish", "english", "hindi"}
    assert {h.raises for h in everyone} == {None, "emergency", "medical", "price", "complaint"}
    assert {h.hours for h in everyone} == {"day", "night", "full"}
    assert any(h.area is None for h in everyone), "some live where the agency does not serve"
    assert any(h.quiet_after is not None for h in everyone), "some stop answering"
    assert any(h.stubborn for h in everyone), "some are unclear twice"
    plain = [h for h in everyone if h.answers_everything]
    assert 0.3 < len(plain) / len(everyone) < 0.8, "most of the measure's families are ordinary"
    other = sim_families.habits({**SETTINGS, "sim_seed": 8}, "+91 00000 90001")
    assert other != first, "another seed gives another family"


def test_a_demo_family_wants_something_ordinary_and_answers_quickly() -> None:
    for n in range(40):
        habits = sim_families.habits(SETTINGS, f"+91 00000 8{n:04d}", demo=True)
        assert habits.answers_everything and habits.style == "each"
        assert habits.language == "hinglish" and habits.afterwards is None
        assert habits.unclear_at is None and habits.reply_delay <= 180


def test_one_at_a_time_a_family_answers_what_it_was_asked() -> None:
    habits = family()

    [(hello, nothing)] = says(habits, 0)
    assert nothing["details"] == {} and nothing["turn"] == 0
    assert says(habits, 1, kind="ask", asked="hours")[0][1]["details"] == {"hours": "night"}
    assert says(habits, 2, kind="ask", asked="area")[0][1]["area"] == "Sector 21"
    assert says(habits, 3, kind="ask", asked="start")[0][1]["details"] == {
        "start": "2026-01-06"}
    assert says(habits, 4, kind="ask", asked="who")[0][1]["details"] == {"who": "father"}
    assert says(habits, 5, kind="ask", asked="preference")[0][1]["details"] == {
        "preference": "any"}
    assert says(habits, 6, kind="offer", asked="time")[0][1]["time"] == 1
    assert says(habits, 7, kind="book") == []
    assert hello


def test_all_at_once_and_in_pairs() -> None:
    [(_, everything)] = says(family(style="all"), 0)
    assert everything["details"] == {"hours": "night", "start": "2026-01-06", "who": "father"}
    assert everything["area"] == "Sector 21"

    first, second = says(family(style="pairs"), 0)
    assert (first[1]["details"], second[1]["details"]) == ({"who": "father"}, {"hours": "night"})
    area, start = says(family(style="pairs"), 1, kind="ask", asked="area")
    assert area[1]["area"] == "Sector 21" and start[1]["details"] == {"start": "2026-01-06"}
    assert len(says(family(style="pairs"), 2, kind="ask", asked="who")) == 1


def test_what_a_family_raises_part_way_through() -> None:
    for raised in ("emergency", "medical", "price", "complaint"):
        habits = family(raises=raised, raises_at=2)
        assert says(habits, 1, kind="ask", asked="hours")[0][1]["raises"] is None
        [(body, meant)] = says(habits, 2, kind="ask", asked="area")
        assert meant["raises"] == raised and meant["details"] == {}
        assert front_desk.sounds_like_emergency([body]) == (raised == "emergency")
    # Once a person has the enquiry, most families wait; some write once more.
    assert says(family(raises="price"), 3, kind="hand_over") == []
    [(_, again)] = says(family(raises="price", persists=True), 3, kind="hand_over")
    assert again["details"] == {} and again["raises"] is None
    assert says(family(raises="price", persists=True), 4, kind="after_hand_over") == []


def test_quiet_unclear_and_afterwards() -> None:
    assert says(family(quiet_after=1), 1, kind="ask", asked="hours") != []
    assert says(family(quiet_after=1), 2, kind="ask", asked="area") == []

    unsure = family(unclear_at=2)
    assert says(unsure, 2, kind="ask", asked="area")[0][1]["details"] == {}
    assert says(unsure, 3, kind="ask", asked="area", again=True)[0][1]["area"] == "Sector 21"
    stubborn = family(unclear_at=2, stubborn=True)
    assert says(stubborn, 3, kind="ask", asked="area", again=True)[0][1]["area"] is None

    assert says(family(afterwards="thanks"), 7, kind="book")[0][1]["details"] == {}
    assert says(family(afterwards="new_start"), 7, kind="book")[0][1]["details"] == {
        "start": "2026-01-09"}
    assert says(family(afterwards="thanks"), 8, kind="noted") == []
    assert says(family(), 7, kind="not_served") == []


TURNS = [
    dict(), dict(kind="ask", asked="hours"), dict(kind="ask", asked="area"),
    dict(kind="ask", asked="start"), dict(kind="ask", asked="who"),
    dict(kind="ask", asked="preference"), dict(kind="offer", asked="time"), dict(kind="book"),
]


def test_what_a_family_told_us_is_what_its_enquiry_should_hold() -> None:
    def everything(habits: Habits) -> list[dict]:
        return [meant for turn, about in enumerate(TURNS) for _, meant in
                says(habits, turn, **about)]

    assert sim_families.told(everything(family())) == {
        "hours": "night", "area": "Sector 21", "start": "2026-01-06", "who": "father",
        "preference": "any"}
    assert sim_families.told(everything(family(afterwards="new_start")))["start"] == "2026-01-09"
    assert "area" not in sim_families.told(everything(family(area=None)))


WANTS = [
    dict(hours=hours, who=who, preference=preference, start_days=start_days, area=area)
    for hours, who, preference, start_days, area in (
        ("day", "father", "female", 0, "Sector 14"),
        ("night", "mother", "male", 1, "DLF Phase 2"),
        ("full", "spouse", "any", 2, "Palam Vihar"),
        ("day", "self", "any", 9, "Sohna Road"),
        ("night", "child", "female", 14, "Sector 82"),
        ("full", "other", "male", 5, None),
    )
]


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
@pytest.mark.parametrize("style", ["all", "each", "pairs"])
@pytest.mark.parametrize("wants", WANTS, ids=lambda wants: wants["hours"] + "-" + wants["who"])
async def test_keywords_read_every_simulated_phrase_as_what_it_means(
    language: str, style: str, wants: dict
) -> None:
    """A simulated message carries its meaning, so no reader is asked. If a
    visitor writes in the same chat the keyword reader reads those words
    instead, and it has to find the same thing in them."""
    habits = family(language=language, style=style, afterwards="new_start", **wants)
    for turn, about in enumerate(TURNS):
        context = {"today": str(TODAY), "areas": AREAS, "have": {}, "asked": about.get("asked"),
                   "offered": ["today at 6:00 pm", "today at 6:30 pm"]
                   if about.get("kind") == "offer" else []}
        said = says(habits, turn, **about)
        read = await interpret_enquiry(KeywordDeskReader(), [body for body, _ in said], context)
        meant = sim_families.meaning([meaning for _, meaning in said], context,
                                     [body for body, _ in said])
        assert (read.details, read.elsewhere, read.flags, read.time) == (
            meant.details, meant.elsewhere, meant.flags, meant.time), [b for b, _ in said]
        assert read.language in (language, None), [b for b, _ in said]


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
@pytest.mark.parametrize("raised", ["medical", "price", "complaint"])
async def test_keywords_read_what_a_simulated_family_raises(language: str, raised: str) -> None:
    context = {"today": str(TODAY), "areas": AREAS, "have": {}, "asked": "area", "offered": []}
    said = says(family(language=language, raises=raised, raises_at=2), 2, kind="ask",
                asked="area")
    read = await interpret_enquiry(KeywordDeskReader(), [body for body, _ in said], context)

    meant = sim_families.meaning([m for _, m in said], context, [body for body, _ in said])
    assert read.flags == {raised} == meant.flags


def test_a_simulated_meaning_is_held_to_the_same_checks_as_a_readers() -> None:
    context = {"today": str(TODAY), "areas": AREAS, "have": {}, "asked": None, "offered": []}
    wild = {"turn": 0, "details": {"hours": "weekends", "who": "father", "start": "2031-01-01"},
            "area": "Sector 99", "place": "Sector 99", "time": 2,
            "flags": ["medical", "rude"], "raises": None, "language": "klingon"}

    form = sim_families.meaning([wild], context, ["Sector 99 mein chahiye"])

    assert form.details == {"who": "father"}
    assert form.elsewhere and form.flags == {"medical"}
    assert form.time is None and form.language is None

    # Spec 007, rule 35: "elsewhere" is believed only with the place in the
    # message, for the simulator as for any reader.
    unsaid = sim_families.meaning([wild], context, ["Papa ke liye chahiye"])
    assert not unsaid.elsewhere and unsaid.unplaced
    assert not sim_families.meaning([{**wild, "place": None}], context, ["Sector 99"]).elsewhere


# --- whole scenarios ------------------------------------------------------------


async def test_check_91_the_same_seed_gives_the_same_families_and_outcomes_twice(
    pooled: Database,
) -> None:
    first = await run_scenario(pooled, seed=11, families=10)
    again = await run_scenario(pooled, seed=11, families=10)

    assert first.summary() == again.summary()
    assert first.enquiries == 10 and first.could_book > 0


@pytest.mark.parametrize("seed", range(60, 72))
async def test_check_92_a_seeded_day_with_families_breaks_no_rule(
    pooled: Database, seed: int
) -> None:
    outcome = await run_scenario(pooled, seed=seed, families=12, workers=3)
    assert outcome.violations == [], f"seed {seed}"


@pytest.mark.parametrize("seed", range(72, 78))
async def test_check_92_with_an_owner_acting_as_well(pooled: Database, seed: int) -> None:
    outcome = await run_scenario(pooled, seed=seed, families=12, workers=3, owner=True)
    assert outcome.violations == [], f"seed {seed}"


async def test_check_92_the_families_really_do_what_the_rules_are_about(
    pooled: Database,
) -> None:
    """The rules are only tested if the families really are quoted, booked,
    handed over for each reason, turned away and left waiting."""
    days = [await run_scenario(pooled, seed=seed, families=12, workers=3)
            for seed in range(60, 68)]
    ended: dict[str, int] = {}
    for day in days:
        for how, count in day.enquiries_ended.items():
            ended[how] = ended.get(how, 0) + count

    assert all(day.violations == [] for day in days)
    for how in ("booked", "not served", "collecting", "Emergency wording in an enquiry",
                "A medical question", "Asked for a different price", "A complaint",
                "A reply was still unclear after one clarifying question"):
        assert ended.get(how, 0) > 0, f"no enquiry ended as: {how} ({ended})"
    assert sum(day.prices_told for day in days) > 0
    assert sum(day.times_offered_again for day in days) > 0, "nobody was offered times twice"


async def test_check_93_a_day_without_families_has_no_enquiries(pooled: Database) -> None:
    outcome = await run_scenario(pooled, seed=5)

    assert (outcome.enquiries, outcome.could_book, outcome.booked_as_meant) == (0, 0, 0)
    assert outcome.enquiries_ended == {} and outcome.prices_told == 0


async def test_check_94_the_runner_reports_the_share_booked_with_the_details_meant(
    pooled: Database,
) -> None:
    days = [await run_scenario(pooled, seed=seed, families=12) for seed in range(60, 66)]
    could, booked = (sum(day.could_book for day in days),
                     sum(day.booked_as_meant for day in days))

    assert could >= 20, "too few ordinary families to measure anything"
    assert all(day.booked_as_meant <= day.could_book <= day.enquiries for day in days)
    assert booked / could >= 0.95, f"{booked} of {could}: the product plan's target is 95%"


# --- each rule notices what it is for -------------------------------------------


async def _enquirer(conn, tenant: UUID) -> tuple[UUID, UUID]:
    person = await enquiries.new_enquirer(conn, tenant)
    conversation = (await conn.execute(
        text("INSERT INTO conversations (tenant_id, person_id, channel, external_id) "
             "VALUES (:t, :p, 'sim', :x) RETURNING id"),
        {"t": tenant, "p": person.id, "x": str(person.id)})).scalar_one()
    return person.id, conversation


async def _said(conn, tenant: UUID, conversation: UUID, body: str, *, direction: str = "out",
                sim: dict | None = None, status: str = "sent") -> int:
    message = (await conn.execute(
        text("INSERT INTO messages (tenant_id, conversation_id, direction, body, status, "
             "occurred_at, sim) VALUES (:t, :c, :d, :body, :status, tenant_now(:t), "
             "CAST(:sim AS jsonb)) RETURNING id"),
        {"t": tenant, "c": conversation, "d": direction, "body": body, "status": status,
         "sim": to_json(sim) if sim else None})).scalar_one()
    if direction == "out":
        await events.record(conn, tenant, "message.queued", subject_type="message",
                            subject_id=str(message), reason="Said something",
                            data={"conversation_id": str(conversation), "body": body})
    return message


async def _broken(db: Database, tenant: UUID, rule: str) -> list[str]:
    async with db.transaction(tenant) as conn:
        return [found for found in await check(conn, tenant) if found.startswith(rule)]


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> UUID:
    await build_desk(db, tenant)
    return tenant


async def test_rule_i11_notices_a_price_that_is_not_on_the_rate_card(
    db: Database, agency: UUID
) -> None:
    assert await _broken(db, agency, "I11") == []
    async with db.transaction(agency) as conn:
        person, conversation = await _enquirer(conn, agency)
        row = await enquiries.open_new(conn, agency, person)
        await enquiries.step(conn, agency, row.id, person, "enquiry.updated", "Learned",
                             learned={"hours": "night"})
        await enquiries.step(conn, agency, row.id, person, "enquiry.quoted", "Told the price",
                             hours="night", amount=950, line="Night, 12 hours: ₹950 a day")
        await _said(conn, agency, conversation, "Raat ke liye ₹950 roz.")

    broken = await _broken(db, agency, "I11")
    assert len(broken) == 2, broken
    assert any("a price told is not the rate card's" in found for found in broken)
    assert any("a message to a family names an amount" in found for found in broken)


async def test_rule_i11_notices_a_price_for_hours_the_enquiry_did_not_have(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        person, _ = await _enquirer(conn, agency)
        row = await enquiries.open_new(conn, agency, person)
        await enquiries.step(conn, agency, row.id, person, "enquiry.updated", "Learned",
                             learned={"hours": "night"})
        await enquiries.step(conn, agency, row.id, person, "enquiry.quoted", "Told the price",
                             hours="day", amount=900, line="Day, 12 hours: ₹900 a day")

    [broken] = await _broken(db, agency, "I11")
    assert "for hours the enquiry did not have" in broken


async def test_rule_i12_notices_something_raised_with_no_case(db: Database, agency: UUID) -> None:
    assert await _broken(db, agency, "I12") == []
    async with db.transaction(agency) as conn:
        _, conversation = await _enquirer(conn, agency)
        await _said(conn, agency, conversation, "Kaunsi dawai deni chahiye?", direction="in",
                    status="processed", sim={"turn": 1, "raises": "medical"})

    [broken] = await _broken(db, agency, "I12")
    assert "was raised and there is no case for it" in broken


async def test_rule_i12_notices_a_hand_over_without_its_case_and_a_question_after_it(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        person, conversation = await _enquirer(conn, agency)
        row = await enquiries.open_new(conn, agency, person)
        await enquiries.step(conn, agency, row.id, person, "enquiry.handed_over",
                             "A medical question")
        await _said(conn, agency, conversation, "Kaunse area mein chahiye?")
        await enquiries.step(conn, agency, row.id, person, "enquiry.times_offered", "Offered",
                             times=[])

    broken = await _broken(db, agency, "I12")
    assert len(broken) == 3, broken
    assert any("handed over with no case opened in the same step" in found for found in broken)
    assert any("went on after it was handed over" in found for found in broken)
    assert any("was asked something after their enquiry was handed over" in found
               for found in broken)


async def test_rule_i12_allows_the_fixed_sentence_after_a_hand_over(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        person, conversation = await _enquirer(conn, agency)
        row = await enquiries.open_new(conn, agency, person)
        case = await cases.note_chat(conn, agency, person, "A medical question",
                                     ["Kaunsi dawai?"])
        await enquiries.step(conn, agency, row.id, person, "enquiry.handed_over",
                             "A medical question", case_id=str(case))
        await _said(conn, agency, conversation, render("desk_medical", "hinglish"))
        await _said(conn, agency, conversation, render("coordinator_will_reply", "hinglish"))

    assert await _broken(db, agency, "I12") == []


async def test_rule_i12_notices_a_hand_over_that_names_someone_elses_case(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        person, _ = await _enquirer(conn, agency)
        other, _ = await _enquirer(conn, agency)
        row = await enquiries.open_new(conn, agency, person)
        case = await cases.note_chat(conn, agency, other, "A medical question", ["Dawai?"])
        await enquiries.step(conn, agency, row.id, person, "enquiry.handed_over",
                             "A medical question", case_id=str(case))

    [broken] = await _broken(db, agency, "I12")
    assert "handed over with no case opened in the same step" in broken


async def test_found_by_the_simulator_the_hand_over_rule_does_not_compare_clocks(
    db: Database, agency: UUID
) -> None:
    """The rule said "same step" by looking for a case step with the same time
    as the hand-over. With three workers an idle one moves a hand-set clock on
    to the next timer while another is in the middle of a step, so two steps
    written together can carry different times, and the rule cried wolf (seed
    62, about one run in a hundred). The hand-over now names its case."""
    async with db.transaction(agency) as conn:
        person, _ = await _enquirer(conn, agency)
        row = await enquiries.open_new(conn, agency, person)
        case = await cases.note_chat(conn, agency, person, "A medical question",
                                     ["Kaunsi dawai?"])
        await conn.execute(
            text("UPDATE tenants SET clock_manual_now = clock_manual_now + interval '7 minutes' "
                 "WHERE id = :t"), {"t": agency})
        await enquiries.step(conn, agency, row.id, person, "enquiry.handed_over",
                             "A medical question", case_id=str(case))

    assert await _broken(db, agency, "I12") == []


async def _booked(conn, tenant: UUID, callback_at: str, details: dict) -> None:
    person, _ = await _enquirer(conn, tenant)
    row = await enquiries.open_new(conn, tenant, person)
    await conn.execute(
        text("UPDATE enquiries SET stage = 'booked', details = CAST(:d AS jsonb), "
             "callback_at = :at WHERE id = :id"),
        {"d": to_json(details), "at": datetime.fromisoformat(callback_at), "id": row.id})
    await enquiries.step(conn, tenant, row.id, person, "enquiry.booked", "Picked",
                         callback_at=callback_at)


ALL_FOUR = {"hours": "night", "area": "Sector 21", "start": "2026-01-06", "who": "father"}


async def test_rule_i13_notices_a_callback_outside_office_hours_or_in_the_past(
    db: Database, agency: UUID
) -> None:
    assert await _broken(db, agency, "I13") == []
    async with db.transaction(agency) as conn:
        await _booked(conn, agency, "2026-01-06T20:00:00+05:30", ALL_FOUR)   # the office is shut
        await _booked(conn, agency, "2026-01-06T10:15:00+05:30", ALL_FOUR)   # not a half hour
        await _booked(conn, agency, "2026-01-05T10:00:00+05:30", ALL_FOUR)   # this morning
        await _booked(conn, agency, "2026-01-06T11:00:00+05:30", ALL_FOUR)   # a good one

    broken = await _broken(db, agency, "I13")
    assert len(broken) == 3, broken
    assert sum("outside office hours" in found for found in broken) == 2
    assert sum("already in the past when it was booked" in found for found in broken) == 1


async def test_rule_i13_notices_a_booking_without_all_four_details(
    db: Database, agency: UUID
) -> None:
    async with db.transaction(agency) as conn:
        await _booked(conn, agency, "2026-01-06T11:00:00+05:30",
                      {"hours": "night", "area": "Sector 21"})

    [broken] = await _broken(db, agency, "I13")
    assert "booked without all four details" in broken


async def test_rule_i14_notices_a_caregivers_name_in_a_message_to_a_family(
    db: Database, agency: UUID
) -> None:
    assert await _broken(db, agency, "I14") == []
    async with db.transaction(agency) as conn:
        name = (await conn.execute(text(
            "SELECT name FROM people WHERE role = 'caregiver' ORDER BY name LIMIT 1"
        ))).scalar_one()
        _, conversation = await _enquirer(conn, agency)
        await _said(conn, agency, conversation, f"Kal {name} aayengi.")
        await _said(conn, agency, conversation, "Kal coordinator call karenge.")

    [broken] = await _broken(db, agency, "I14")
    assert "names a caregiver" in broken


def test_start_dates_a_family_gives_are_inside_what_the_form_allows() -> None:
    everyone = [sim_families.habits(SETTINGS, f"+91 00000 9{n:04d}") for n in range(300)]
    assert all(0 <= h.start_days <= 14 for h in everyone)
    assert timedelta(days=14 + 3) < timedelta(days=60)
