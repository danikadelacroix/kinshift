"""Simulated applicants, and the four rules checked after every scenario
(spec 008, section 3.10; checks 181 to 183).

Three kinds of test, as for the simulated families:

- the applicants themselves: fixed habits from a seed, and phrases that mean
  what the simulator says they mean;
- whole scenarios: the same seed twice, and seeded days that must break no rule;
- each new rule, shown to notice the thing it is there to notice. A rule that
  has never been seen to fail proves nothing by passing.
"""

from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from kinshift import (
    applications,
    front_desk,
    gateway,
    jobs,
    owner,
    recruiter,
    sim_applicants,
    templates,
)
from kinshift.applications import FACTS, QUESTIONS, Answer
from kinshift.db import Database, from_json, to_json
from kinshift.interpreter import interpret_applicant
from kinshift.jobs import Job
from kinshift.llm import KeywordApplicantReader, language_of
from kinshift.sim_applicants import Habits
from kinshift.simulator import Outcome, check, measure_recruiter, run_scenario
from tests.agency import Agency
from tests.desk import new_family
from tests.recruit import answers_of, application_of, build_recruiter, new_applicant, says

AREAS = front_desk.DEMO_FACTS["areas_served"]
SETTINGS = {"sim_seed": 7, "areas_served": AREAS, **recruiter.DEMO_FACTS}
FACTS_OF_AGENCY = recruiter.facts_from(SETTINGS)
SKILLS = [skill.key for skill in FACTS_OF_AGENCY.skills]


@pytest.fixture
async def pooled(database_urls):
    """Scenarios run thousands of transactions, so they reuse connections."""
    database = Database(database_urls["app"])
    yield database
    await database.dispose()


def applicant(**habits) -> Habits:
    """A plain applicant: answers one question at a time, and every one."""
    plain = dict(language="hinglish", experience=5, skills=("bedridden", "post_surgery"),
                 areas=("DLF Phase 2", "Sector 45"), shifts=("day", "night"),
                 pay={"amount": 15000, "per": "month"}, style="each", short_first=False,
                 stubborn=False, unclear=None, sends_id=None, id_at=0, quiet_after=None,
                 asks_after=False, reply_delay=120.0)
    return Habits(**{**plain, **habits})


def said(habits: Habits, turn: int, **about) -> list[tuple[str, dict]]:
    return sim_applicants.says(habits, turn, SETTINGS, **about)


def context(asked: str | None, *have: str) -> dict:
    held = applications.Application(
        asked=asked, answers={question: Answer(True, message_ids=(1,)) for question in have})
    return recruiter.context_for(held, FACTS_OF_AGENCY)


# --- the applicants -----------------------------------------------------------------


def test_an_applicants_habits_come_from_the_seed_and_their_phone_number() -> None:
    first = sim_applicants.habits(SETTINGS, "+91 00000 70001")

    assert sim_applicants.habits(SETTINGS, "+91 00000 70001") == first
    assert sim_applicants.habits({**SETTINGS, "sim_seed": 8}, "+91 00000 70001") != first
    many = [sim_applicants.habits(SETTINGS, f"+91 00000 7{n:04d}") for n in range(400)]
    assert {who.language for who in many} == {"hinglish", "english", "hindi"}
    assert {who.style for who in many} == {"each", "pairs", "all"}
    assert {who.sends_id for who in many} == {None, "aadhaar", "phone", "pan"}
    assert any(who.short_first for who in many) and any(who.stubborn for who in many)
    assert any(who.quiet_after is not None for who in many)
    assert any(who.unclear for who in many) and any(who.asks_after for who in many)
    assert any(who.skills == () for who in many) and any(who.experience == 0 for who in many)
    assert {who.pay["per"] for who in many} == {"shift", "month"}
    # Most of them answer everything: they are whom the measure is about.
    assert 0.6 < sum(who.answers_everything for who in many) / len(many) < 0.95


def test_every_habit_is_a_value_the_recruiter_knows() -> None:
    for n in range(300):
        who = sim_applicants.habits(SETTINGS, f"+91 00000 7{n:04d}")
        assert 0 <= who.experience <= 50
        assert list(who.skills) == [key for key in SKILLS if key in who.skills]
        assert who.areas and list(who.areas) == [area for area in AREAS if area in who.areas]
        assert who.shifts and list(who.shifts) == [
            shift for shift in applications.SHIFTS if shift in who.shifts]
        low, high = (200, 3000) if who.pay["per"] == "shift" else (5000, 60000)
        assert low <= who.pay["amount"] <= high
        assert who.unclear in (None, *FACTS)


def test_one_at_a_time_an_applicant_answers_what_was_asked() -> None:
    who = applicant()

    [(hello, meant)] = said(who, 0)
    assert hello == "Namaste, mujhe caregiver ka kaam chahiye"
    assert meant["facts"] == {} and meant["turn"] == 0

    for turn, (asked, fact) in enumerate([
        ("experience", 5), ("skills", ["bedridden", "post_surgery"]),
        ("areas", ["DLF Phase 2", "Sector 45"]), ("shifts", ["day", "night"]),
        ("pay", {"amount": 15000, "per": "month"}),
    ], start=1):
        [(_, meant)] = said(who, turn, kind="ask", asked=asked)
        assert meant["facts"] == {asked: fact}

    assert said(who, 2, kind="ask", asked="skills")[0][0] == "1 aur 3"


def test_all_at_once_and_in_pairs() -> None:
    [(everything, meant)] = said(applicant(style="all"), 0)
    assert set(meant["facts"]) == set(FACTS)
    assert "5 saal" in everything and "Sector 45" in everything and "15000" in everything

    pair = said(applicant(style="pairs"), 1, kind="ask", asked="experience")
    assert [set(meant["facts"]) for _, meant in pair] == [{"experience"}, {"skills"}]
    # The last fact has nothing to be paired with: a situation is answered alone.
    assert len(said(applicant(style="pairs"), 3, kind="ask", asked="pay")) == 1
    assert len(said(applicant(style="pairs"), 4, kind="ask", asked="situation_1")) == 1


def test_someone_with_no_skill_on_the_list_says_so_only_when_asked() -> None:
    nothing = applicant(skills=(), style="all")

    [(everything, meant)] = said(nothing, 0)
    assert "skills" not in meant["facts"]
    [(body, meant)] = said(nothing, 1, kind="ask", asked="skills")
    assert (body, meant["facts"]) == ("Koi nahi", {"skills": []})


def test_the_two_situations_are_answered_in_their_own_words() -> None:
    who = applicant()

    [(first, meant)] = said(who, 6, kind="ask", asked="situation_1")
    [(second, _)] = said(who, 7, kind="ask", asked="situation_2")
    assert meant["facts"] == {} and first != second
    assert len(first.split()) >= 8 and len(second.split()) >= 8

    short = applicant(short_first=True)
    assert len(said(short, 6, kind="ask", asked="situation_1")[0][0].split()) < 4
    assert said(short, 7, kind="ask", asked="situation_1", again=True)[0][0] == first
    stubborn = applicant(short_first=True, stubborn=True)
    assert len(said(stubborn, 7, kind="ask", asked="situation_1", again=True)[0][0].split()) < 4


def test_unclear_quiet_and_afterwards() -> None:
    unsure = applicant(unclear="areas")
    assert said(unsure, 3, kind="ask", asked="areas")[0][1]["facts"] == {}
    assert said(unsure, 4, kind="ask", asked="areas", again=True)[0][1]["facts"] == {
        "areas": ["DLF Phase 2", "Sector 45"]}
    never = applicant(unclear="areas", stubborn=True)
    assert said(never, 4, kind="ask", asked="areas", again=True)[0][1]["facts"] == {}

    quiet = applicant(quiet_after=2)
    assert said(quiet, 2, kind="ask", asked="skills") != []
    assert said(quiet, 3, kind="ask", asked="areas") == []

    assert said(applicant(), 8, kind="finish") == []
    assert len(said(applicant(asks_after=True), 8, kind="finish")) == 1
    assert said(applicant(asks_after=True), 9, kind="received") == []


@pytest.mark.parametrize("kind,holds", [("aadhaar", "0000 1111 2222"),
                                        ("phone", "00000 12345"), ("pan", "ABCDE1234F")])
def test_an_id_number_is_sent_unasked_as_a_message_of_its_own(kind: str, holds: str) -> None:
    who = applicant(sends_id=kind, id_at=1)

    answer, extra = said(who, 1, kind="ask", asked="experience")

    assert answer[1]["facts"] == {"experience": 5}
    assert holds in extra[0] and extra[1]["facts"] == {}
    assert applications.holds_id_number(extra[0])
    # What the message carries as its meaning never holds the number.
    assert not applications.holds_id_number(to_json(extra[1]))
    assert len(said(who, 2, kind="ask", asked="skills")) == 1, "once"


def test_what_an_applicant_told_us_is_what_the_application_should_hold() -> None:
    who = applicant(style="pairs", unclear="pay", stubborn=True)
    meant = [meaning for turn, about in enumerate([
        {}, {"kind": "ask", "asked": "experience"}, {"kind": "ask", "asked": "areas"},
        {"kind": "ask", "asked": "pay"}, {"kind": "ask", "asked": "pay", "again": True},
    ]) for _, meaning in said(who, turn, **about)]

    assert sim_applicants.told(meant) == {
        "experience": 5, "skills": ["bedridden", "post_surgery"],
        "areas": ["DLF Phase 2", "Sector 45"], "shifts": ["day", "night"]}


WANTS = [
    dict(experience=5, skills=("bedridden", "post_surgery"), areas=("DLF Phase 2", "Sector 45"),
         shifts=("day", "night"), pay={"amount": 15000, "per": "month"}),
    dict(experience=0, skills=(), areas=("Sohna Road",), shifts=("full",),
         pay={"amount": 800, "per": "shift"}),
    dict(experience=12, skills=("dementia", "feeding_tube", "lifting"),
         areas=("Sector 14", "Sector 21", "Palam Vihar"), shifts=("night",),
         pay={"amount": 22000, "per": "month"}),
    dict(experience=1, skills=tuple(SKILLS), areas=("Sector 56", "Sector 82"),
         shifts=("day", "night", "full"), pay={"amount": 1200, "per": "shift"}),
    dict(experience=24, skills=("lifting",), areas=("Sector 45",), shifts=("day",),
         pay={"amount": 9000, "per": "month"}),
]
TURNS = [{}, *({"kind": "ask", "asked": asked} for asked in FACTS)]


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
@pytest.mark.parametrize("style", ["all", "each", "pairs"])
@pytest.mark.parametrize("wants", WANTS, ids=lambda wants: f"{wants['experience']}-years")
async def test_keywords_read_every_simulated_phrase_as_what_it_means(
    language: str, style: str, wants: dict
) -> None:
    """A simulated message carries its meaning, so no reader is asked. If a
    visitor writes in the same chat the keyword reader reads those words
    instead, and it has to find the same thing in them."""
    who = applicant(language=language, style=style, **wants)
    for turn, about in enumerate(TURNS):
        shown = context(about.get("asked"))
        sent = said(who, turn, **about)
        bodies = [body for body, _ in sent]
        read = await interpret_applicant(KeywordApplicantReader(), bodies, shown)
        meant = sim_applicants.meaning([meaning for _, meaning in sent], shown)
        assert read.facts == meant.facts, bodies
        assert read.language in (language, None), bodies


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
def test_a_situation_answer_is_long_enough_and_in_its_language(language: str) -> None:
    who = applicant(language=language)
    for turn, asked in ((6, "situation_1"), (7, "situation_2")):
        [(body, _)] = said(who, turn, kind="ask", asked=asked)
        assert len(body.split()) >= recruiter.SITUATION_WORDS
        assert language_of(body) == language


def test_a_simulated_meaning_is_held_to_the_same_checks_as_a_readers() -> None:
    wild = {"turn": 0, "language": "klingon",
            "facts": {"experience": 80, "skills": ["bedridden", "juggling"],
                      "areas": ["Sector 99"], "shifts": ["evening", "night"],
                      "pay": {"amount": 50, "per": "shift"}}}

    form = sim_applicants.meaning([wild], context(None))

    assert form.facts == {"skills": ["bedridden"], "shifts": ["night"]}
    assert form.language is None


# --- check 181: they only send messages, and a seed is a run ---------------------------


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    made = await build_recruiter(db, tenant)
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || CAST(:more AS jsonb) WHERE id = :t"),
            {"more": to_json({"simulate_replies": True, "sim_seed": 7}), "t": tenant})
    return made


async def _counts(agency: Agency) -> dict[str, int]:
    return {table: (await agency.one(f"SELECT count(*) AS n FROM {table}")).n
            for table in ("applications", "application_answers", "cases", "people", "shifts",
                          "offers", "enquiries")}


async def test_check_181_a_simulated_applicant_only_sends_messages(agency: Agency) -> None:
    person = await new_applicant(agency, phone="+91 00000 70003", made_by="simulator")
    before = await _counts(agency)
    job = Job(id=1, tenant_id=agency.tenant, kind="sim_applicant",
              payload={"person_id": str(person), "turn": 0}, attempts=1, max_attempts=5)

    async with agency.db.transaction(agency.tenant) as conn:
        await sim_applicants.act(conn, job)

    assert await _counts(agency) == before, "nothing but a message"
    [message] = await agency.all(
        "SELECT m.direction, m.status, m.sim FROM messages m JOIN conversations c "
        "ON c.id = m.conversation_id WHERE c.person_id = :p", p=person)
    assert (message.direction, message.status) == ("in", "received")
    assert from_json(message.sim)["turn"] == 0


async def _interviewed(agency: Agency, wanted) -> tuple[Habits, UUID]:
    """Add the first simulated applicant with this habit and let them and the
    recruiter talk until neither has anything left to say."""
    settings = from_json((await agency.one(
        "SELECT settings FROM tenants WHERE id = :t", t=agency.tenant)).settings)
    phone, who = next(
        (phone, who) for phone in (f"+91 00000 7{n:04d}" for n in range(400))
        if wanted(who := sim_applicants.habits(settings, phone)))
    person = await new_applicant(agency, phone=phone, language=who.language,
                                 made_by="simulator")
    async with agency.db.transaction(agency.tenant) as conn:
        await jobs.enqueue(conn, agency.tenant, "sim_applicant",
                           {"person_id": str(person), "turn": 0})
    for _ in range(30):
        await agency.advance(900)
        await agency.worker().run_until_idle()
    return who, person


@pytest.mark.parametrize("style", ["each", "pairs", "all"])
async def test_check_181_a_simulated_applicant_answers_until_the_interview_is_done(
        agency: Agency, style: str) -> None:
    who, person = await _interviewed(
        agency, lambda who: who.answers_everything and who.style == style)

    assert (await application_of(agency, person)).stage == "ready"
    answers = await answers_of(agency, person)
    assert {question: answers[question].value for question in FACTS} == {
        "experience": who.experience, "skills": list(who.skills), "areas": list(who.areas),
        "shifts": list(who.shifts), "pay": dict(who.pay)}
    assert all(answers[question].answered for question in QUESTIONS)
    assert len(agency.recruit.calls) == 0, "a simulated message is never read by a reader"


async def test_check_181_one_who_never_answers_a_question_still_finishes(
        agency: Agency) -> None:
    who, person = await _interviewed(
        agency, lambda who: who.quiet_after is None and who.stubborn
        and who.unclear is not None and not who.short_first and who.style == "each")

    assert (await application_of(agency, person)).stage == "ready"
    answers = await answers_of(agency, person)
    assert [question for question in QUESTIONS if not answers[question].answered] == [
        who.unclear]


async def test_check_181_one_who_goes_quiet_is_left_interviewing(agency: Agency) -> None:
    who, person = await _interviewed(agency, lambda who: who.quiet_after == 2)

    assert (await application_of(agency, person)).stage == "interviewing"
    assert len(agency.recruit.calls) == 0


async def test_check_181_an_id_number_a_simulated_applicant_sends_is_never_stored(
        agency: Agency) -> None:
    who, person = await _interviewed(
        agency, lambda who: who.sends_id is not None and who.quiet_after is None)

    bodies = [row.body for row in await agency.all(
        "SELECT m.body FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p ORDER BY m.id", p=person)]
    assert sum(applications.REPLACED in body for body in bodies) == 1
    assert not any(applications.holds_id_number(body) for body in bodies)
    told = says("recruit_no_ids", language=who.language)
    assert sum(told in body for body in bodies) == 1, "told once not to send them"


async def test_check_181_a_visitor_writing_as_them_silences_the_simulator(
        agency: Agency) -> None:
    person = await new_applicant(agency, phone="+91 00000 70002", made_by="simulator")
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=agency.tenant, person_id=person, channel="web",
            external_conversation_id=str(person), external_message_id="typed-1",
            body="Namaste"))
        await sim_applicants.act(conn, Job(
            id=1, tenant_id=agency.tenant, kind="sim_applicant",
            payload={"person_id": str(person), "turn": 0}, attempts=1, max_attempts=5))

    sent = await agency.all("SELECT m.body FROM messages m WHERE m.direction = 'in'")
    assert [row.body for row in sent] == ["Namaste"]


async def test_check_181_the_same_seed_gives_the_same_applicants_and_outcomes_twice(
    pooled: Database,
) -> None:
    first = await run_scenario(pooled, seed=11, applicants=8)
    again = await run_scenario(pooled, seed=11, applicants=8)

    assert first.summary() == again.summary()
    assert first.applications == 8 and first.could_finish > 0


# --- check 182: seeded days break no rule ----------------------------------------------


@pytest.mark.parametrize("seed", range(80, 90))
async def test_check_182_a_seeded_day_with_applicants_breaks_no_rule(
    pooled: Database, seed: int
) -> None:
    outcome = await run_scenario(pooled, seed=seed, applicants=10, workers=3)
    assert outcome.violations == [], f"seed {seed}"


@pytest.mark.parametrize("seed", range(90, 96))
async def test_check_182_with_families_and_an_owner_acting_as_well(
    pooled: Database, seed: int
) -> None:
    outcome = await run_scenario(pooled, seed=seed, applicants=10, families=6, workers=3,
                                 owner=True)
    assert outcome.violations == [], f"seed {seed}"


async def test_check_182_the_applicants_really_do_what_the_rules_are_about(
    pooled: Database,
) -> None:
    """The rules are only tested if applicants really do finish, stop part-way,
    send ID numbers, get asked twice, and are decided by an owner."""
    plain = [await run_scenario(pooled, seed=seed, applicants=10, workers=3)
             for seed in range(80, 86)]
    owned = [await run_scenario(pooled, seed=seed, applicants=10, workers=3, owner=True)
             for seed in range(90, 96)]

    def ended(days) -> dict[str, int]:
        total: dict[str, int] = {}
        for day in days:
            for how, count in day.applications_ended.items():
                total[how] = total.get(how, 0) + count
        return total

    assert all(day.violations == [] for day in plain + owned)
    assert ended(plain).keys() == {"Ready for you", "Interviewing"}
    assert {"Shortlisted", "Closed"} <= ended(owned).keys()
    assert sum(day.ids_replaced for day in plain) > 0, "nobody sent an ID number"
    assert sum(day.asked_twice for day in plain) > 0, "nobody was asked twice"
    assert sum(day.questions_given_up for day in plain) > 0, "no question was given up on"
    assert sum(day.owner_refused for day in owned) > 0


async def test_check_183_a_day_without_applicants_has_no_applications(
    pooled: Database,
) -> None:
    outcome = await run_scenario(pooled, seed=5)

    assert (outcome.applications, outcome.could_finish, outcome.finished_as_meant) == (0, 0, 0)
    assert outcome.applications_ended == {} and outcome.interview_messages == []


async def test_check_183_the_runner_reports_the_share_finished_with_the_facts_meant(
    pooled: Database,
) -> None:
    days = [await run_scenario(pooled, seed=seed, applicants=10) for seed in range(80, 86)]
    could, finished = (sum(day.could_finish for day in days),
                       sum(day.finished_as_meant for day in days))
    took = [messages for day in days for messages in day.interview_messages]

    assert could >= 25, "too few ordinary applicants to measure anything"
    assert all(day.finished_as_meant <= day.could_finish <= day.applications for day in days)
    assert finished == could, f"{finished} of {could} finished with the facts they meant"
    assert len(took) == finished and 3 <= min(took) and max(took) <= 12


# --- each rule notices what it is for ----------------------------------------------------


async def test_check_183_an_interview_that_saved_another_fact_is_not_counted_as_meant(
        agency: Agency) -> None:
    """The measure compares what was saved with what the applicant meant. In
    every simulated day so far the two have matched, so only a case where they
    do not can show that the comparison is made at all (found by removing it:
    no other test noticed)."""
    who, _ = await _interviewed(agency, lambda who: who.answers_everything)
    settings = from_json((await agency.one(
        "SELECT settings FROM tenants WHERE id = :t", t=agency.tenant)).settings)

    async def measured() -> Outcome:
        outcome = Outcome(seed=0)
        async with agency.db.transaction(agency.tenant) as conn:
            await measure_recruiter(conn, settings, outcome)
        return outcome

    as_meant = await measured()
    assert (as_meant.could_finish, as_meant.finished_as_meant) == (1, 1)
    assert len(as_meant.interview_messages) == 1

    # As if the recruiter had saved a year too many.
    await _do(agency, "UPDATE application_answers SET value = CAST(:value AS jsonb) "
                      "WHERE question = 'experience'", value=to_json(who.experience + 1))

    wrong = await measured()
    assert (wrong.could_finish, wrong.finished_as_meant) == (1, 0)
    assert wrong.interview_messages == []


@pytest.fixture
async def interviewed(db: Database, tenant: UUID) -> tuple[Agency, UUID, UUID]:
    """A finished interview, to break in one way at a time."""
    agency = await build_recruiter(db, tenant)
    person = await new_applicant(agency)
    for body in ("Namaste, kaam chahiye", "5 saal", "1 aur 3", "Sector 45 aur DLF Phase 2",
                 "raat aur din dono", "15000 mahina",
                 "Pehle dekhungi ki chot kahan lagi hai, phir family ko call karungi",
                 "pata nahi", "kya?"):
        await agency.says(person, body)
    return agency, person, (await application_of(agency, person)).id


async def _broken(agency: Agency, rule: str) -> list[str]:
    async with agency.db.transaction(agency.tenant) as conn:
        return [found for found in await check(conn, agency.tenant) if found.startswith(rule)]


async def _do(agency: Agency, sql: str, **params) -> None:
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text(sql), params)


async def test_a_finished_interview_breaks_no_rule(interviewed) -> None:
    agency, _, _ = interviewed
    async with agency.db.transaction(agency.tenant) as conn:
        assert await check(conn, agency.tenant) == []


@pytest.mark.parametrize("number", ["1234 5678 9012", "9876543210", "ABCDE1234F"])
async def test_rule_i16_notices_an_id_number_in_a_message(interviewed, number: str) -> None:
    agency, person, _ = interviewed
    assert await _broken(agency, "I16") == []

    await _do(agency, "UPDATE messages SET body = :body WHERE id = (SELECT min(m.id) "
                      "FROM messages m JOIN conversations c ON c.id = m.conversation_id "
                      "WHERE c.person_id = :p AND m.direction = 'in')",
              body=f"Mera number {number} hai", p=person)

    [found] = await _broken(agency, "I16")
    assert "a message" in found


async def test_rule_i16_notices_an_id_number_in_an_answer_a_step_and_a_case(
        interviewed) -> None:
    agency, person, application_id = interviewed
    await agency.says(person, "Kab tak call aayega?")      # opens their chat case
    assert await _broken(agency, "I16") == []

    await _do(agency, "UPDATE application_answers SET value = '\"123456789012\"' "
                      "WHERE application_id = :a AND question = 'experience'", a=application_id)
    await _do(agency, "UPDATE events SET data = data || '{\"said\": \"1234-5678-9012\"}' "
                      "WHERE type = 'application.answered' AND subject_id = :a",
              a=str(application_id))
    await _do(agency, "UPDATE cases SET notes = jsonb_set(notes, '{0,messages}', "
                      "'[\"PAN ABCDE1234F\"]') WHERE person_id = :p", p=person)

    found = await _broken(agency, "I16")
    assert len(found) == 3
    assert any("an answer" in one for one in found)
    assert any("a timeline step" in one for one in found)
    assert any("a case note" in one for one in found)


async def test_rule_i16_is_about_applicants_only(interviewed) -> None:
    """A family's own phone number in a family's chat is the front desk's
    business (it is masked for a reader, not at the door)."""
    agency, _, _ = interviewed
    family = await new_family(agency)
    await agency.says(family, "Mera number 9876543210 hai")

    assert await _broken(agency, "I16") == []


async def test_rule_i17_notices_a_sentence_that_is_not_the_recruiters(interviewed) -> None:
    agency, person, _ = interviewed
    assert await _broken(agency, "I17") == []
    conversation = (await agency.one(
        "SELECT id FROM conversations WHERE person_id = :p", p=person)).id

    await _do(agency, "INSERT INTO messages (tenant_id, conversation_id, direction, body, "
                      "status, occurred_at) VALUES (:t, :c, 'out', :body, 'sent', "
                      "tenant_now(:t))", t=agency.tenant, c=conversation,
              body="Aapka interview achha raha.")

    [found] = await _broken(agency, "I17")
    assert "Aapka interview achha raha." in found


async def test_rule_i17_allows_the_owners_own_words(interviewed) -> None:
    agency, person, _ = interviewed
    await agency.act(owner.take_over, person)
    await agency.act(owner.write, person, "Aap select ho gaye hain, kal aa jaiye.", "m-1")
    await agency.deliver()

    assert await _broken(agency, "I17") == [], "a person may tell them; the product may not"


async def test_rule_i17_notices_a_fixed_sentence_that_tells_a_decision(
        interviewed, monkeypatch: pytest.MonkeyPatch) -> None:
    agency, _, _ = interviewed
    monkeypatch.setitem(templates.TEMPLATES["recruit_done"], "hinglish",
                        "Dhanyavaad. Aap select ho gaye hain.")

    found = await _broken(agency, "I17")

    assert any("tells a decision" in one for one in found)


async def test_rule_i18_notices_a_finished_interview_with_a_question_missing(
        interviewed) -> None:
    agency, _, application_id = interviewed
    assert await _broken(agency, "I18") == []

    await _do(agency, "DELETE FROM application_answers WHERE application_id = :a "
                      "AND question = 'pay'", a=application_id)

    [found] = await _broken(agency, "I18")
    assert "finished" in found and "pay" in found


async def test_rule_i18_notices_an_answer_tied_to_someone_elses_message(interviewed) -> None:
    agency, _, application_id = interviewed
    other = await new_applicant(agency)
    await agency.says(other, "Namaste")
    theirs = (await agency.one(
        "SELECT m.id FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in'", p=other)).id

    await _do(agency, "UPDATE application_answers SET message_ids = :ids "
                      "WHERE application_id = :a AND question = 'experience'",
              ids=[theirs], a=application_id)

    [found] = await _broken(agency, "I18")
    assert "not that person's own" in found


async def test_rule_i18_notices_not_answered_without_two_askings(interviewed) -> None:
    agency, _, application_id = interviewed

    await _do(agency, "DELETE FROM events WHERE id = (SELECT max(id) FROM events "
                      "WHERE type = 'application.asked' AND subject_id = :a "
                      "AND data ->> 'question' = 'situation_2')", a=str(application_id))

    [found] = await _broken(agency, "I18")
    assert "not answered" in found and "situation_2" in found


async def test_rule_i18_notices_a_question_asked_a_third_time(interviewed) -> None:
    agency, person, application_id = interviewed

    async with agency.db.transaction(agency.tenant) as conn:
        await applications.step(conn, agency.tenant, application_id, person,
                                "application.asked", "Asked about the second situation",
                                question="situation_2", time=2)

    found = await _broken(agency, "I18")
    assert any("more than twice" in one for one in found)


async def test_rule_i18_would_notice_two_applications_if_the_database_allowed_them(
        interviewed) -> None:
    """Rule 45 is kept by a unique index, so the rule can only be shown the
    index: a second application is refused before any check could see it."""
    agency, person, _ = interviewed
    with pytest.raises(IntegrityError, match="applications_one_per_person"):
        await _do(agency, "INSERT INTO applications (tenant_id, person_id, opened_at) "
                          "VALUES (:t, :p, tenant_now(:t))", t=agency.tenant, p=person)


async def test_rule_i19_notices_a_decision_with_no_owner_action_behind_it(
        interviewed) -> None:
    agency, _, application_id = interviewed
    assert await _broken(agency, "I19") == []

    await _do(agency, "UPDATE applications SET stage = 'shortlisted', "
                      "decided_at = tenant_now(tenant_id) WHERE id = :a", a=application_id)

    [found] = await _broken(agency, "I19")
    assert "no owner's action" in found


async def test_rule_i19_notices_a_question_asked_after_the_owner_decided(interviewed) -> None:
    agency, person, application_id = interviewed
    await agency.act(owner.shortlist, application_id)
    assert await _broken(agency, "I19") == []

    async with agency.db.transaction(agency.tenant) as conn:
        await applications.step(conn, agency.tenant, application_id, person,
                                "application.asked", "Asked about expected pay",
                                question="pay", time=1)

    found = await _broken(agency, "I19")
    assert any("after the owner decided" in one for one in found)


def test_every_recruiter_reply_is_one_the_rule_knows() -> None:
    """Rule I17 compares whole messages. Every reply a move can make has to be
    in the list it compares them with."""
    known = recruiter.replies(FACTS_OF_AGENCY)

    for language in ("hinglish", "english", "hindi"):
        for parts in (("recruit_hello", "ask experience"),
                      ("recruit_hello", "recruit_no_ids", "ask skills"),
                      ("recruit_no_ids", "again pay"), ("recruit_no_ids", "recruit_done"),
                      ("recruit_received",), ("recruit_done",),
                      *((f"ask {question}",) for question in QUESTIONS),
                      *((f"again {question}",) for question in QUESTIONS)):
            assert says(*parts, language=language) in known
