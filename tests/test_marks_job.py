"""Spec 009, section 3.3: marking a finished interview, through the real job
queue and the database. Checks 190 to 198.

The marker here is a stand-in for a model: it returns the form the test gives
it and remembers what it was shown.
"""

import json
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import applications, gateway, jobs, marks, owner, recruiter, spend, tenants
from kinshift import db as database
from kinshift.db import Database
from kinshift.marks import FOUND, NO_ANSWER, NOT_FOUND, ScriptedMarker
from tests.agency import Agency
from tests.desk import TooMany
from tests.recruit import (
    AREAS,
    BREATH,
    FALL,
    HELLO,
    PAY,
    SAVED,
    SHIFTS,
    SHORT,
    SKILLS,
    START,
    YEARS,
    answers_of,
    application_of,
    build_recruiter,
    interviewed,
    marks_of,
    new_applicant,
    says,
)

# What the stand-in model says of FALL (items 1 to 4) and BREATH (5 to 8).
# The last one quotes words the applicant never wrote.
FORM = json.dumps({"marks": [
    {"item": 1, "found": True, "quote": "dekhungi ki chot kahan lagi hai"},
    {"item": 2, "found": False},
    {"item": 3, "found": False},
    {"item": 4, "found": True, "quote": "Family ko call karungi"},
    {"item": 5, "found": True, "quote": "turant ambulance bulaungi"},
    {"item": 6, "found": False},
    {"item": 7, "found": True, "quote": "family ko bataungi"},
    {"item": 8, "found": True, "quote": "agency ko bataungi"},
]})
AS_MARKED = {
    "checks_for_injury": FOUND, "gets_help": NOT_FOUND, "calls_doctor": NOT_FOUND,
    "tells_family_or_agency": FOUND, "calls_ambulance": FOUND, "stays_with_them": NOT_FOUND,
    "calls_family": FOUND, "tells_agency": NOT_FOUND,
}
# What keyword matching finds in the same two answers.
BY_KEYWORDS = dict(AS_MARKED)
NOTHING = '{"marks": []}'


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_recruiter(db, tenant)


async def kinds(agency: Agency, person: UUID) -> dict[str, str]:
    return {item: mark.mark for item, mark in (await marks_of(agency, person)).items()}


async def mark_jobs(agency: Agency) -> list:
    return await agency.all("SELECT status, attempts FROM jobs WHERE kind = 'mark_application' "
                            "AND tenant_id = :t ORDER BY id", t=agency.tenant)


async def ask_again(agency: Agency, person: UUID) -> None:
    """Queue one more marking of this person's application, and run it."""
    application = await application_of(agency, person)
    async with agency.db.transaction(agency.tenant) as conn:
        await jobs.enqueue(conn, agency.tenant, "mark_application",
                           {"application_id": str(application.id)})
    await agency.worker().run_until_idle()


# --- check 190 ------------------------------------------------------------------------


async def test_check_190_finishing_an_interview_queues_the_marking_in_the_same_transaction(
        agency: Agency) -> None:
    person = await new_applicant(agency)
    for body in (HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY, FALL):
        await agency.says(person, body)
    await agency.say(person, BREATH)   # the last answer, not yet read
    async with agency.db.transaction(agency.tenant) as conn:
        messages = (await conn.execute(text(
            "SELECT m.id, m.body, m.sim, m.conversation_id FROM messages m "
            "WHERE m.direction = 'in' AND m.status = 'received'"))).all()
        seen = await recruiter.look(conn, agency.tenant, person)
    step = await recruiter.read(agency.recruit, seen, agency.tenant,
                                messages[0].conversation_id, person, messages)

    class Undone(Exception):
        pass

    queued = "SELECT count(*) FROM jobs WHERE kind = 'mark_application' AND tenant_id = :t"
    with pytest.raises(Undone):
        async with agency.db.transaction(agency.tenant) as conn:
            await step(conn)
            inside = (await conn.execute(text(queued), {"t": agency.tenant})).scalar_one()
            raise Undone

    assert inside == 1, "queued by the step that finished the interview"
    assert await mark_jobs(agency) == [], "and undone with it"
    assert (await application_of(agency, person)).stage == "interviewing"


async def test_check_190_the_marks_the_step_and_the_cost_are_saved_together(
        agency: Agency) -> None:
    agency.marker = ScriptedMarker(FORM)

    person = await interviewed(agency)

    assert await kinds(agency, person) == AS_MARKED
    found = (await marks_of(agency, person))["tells_family_or_agency"]
    said = await agency.one("SELECT body FROM messages WHERE id = :id", id=found.message_id)
    assert said.body == FALL
    assert found.quote == "family ko call karungi" == FALL[found.starts:found.ends], (
        "the applicant's text as they wrote it, not as the model copied it")
    application = await application_of(agency, person)
    assert application.marked_by == "model" and application.marked_at is not None
    [step] = await agency.events("application.checked")
    assert (step.data["by"], step.data["found"], step.data["of"]) == ("model", 4, 8)
    assert step.reason == "Held the answers against the checklist: 4 of 8 found, by a model"
    calls = await agency.all("SELECT kind, model, outcome FROM model_calls")
    assert [(call.kind, call.outcome) for call in calls] == [("marker", "ok")]
    assert [(job.status, job.attempts) for job in await mark_jobs(agency)] == [("done", 1)]


async def test_check_190_marking_sends_nothing_and_changes_nothing_else(agency: Agency) -> None:
    """Rule 47."""
    before: dict = {}

    async def while_marking(shown) -> str:
        [person] = [row.id for row in await agency.all(
            "SELECT id FROM people WHERE role = 'applicant'")]
        before["sent"] = await agency.sent_to(person)
        before["application"] = await application_of(agency, person)
        before["answers"] = await answers_of(agency, person)
        return FORM

    agency.marker = ScriptedMarker(while_marking)
    person = await interviewed(agency)

    assert before["sent"][-1] == says("recruit_done")
    assert await agency.sent_to(person) == before["sent"], "nothing is sent because of a mark"
    after = await application_of(agency, person)
    assert (after.stage, after.asked, after.finished_at, after.decided_at) == (
        "ready", None, before["application"].finished_at, None)
    assert await answers_of(agency, person) == before["answers"]
    answers = await answers_of(agency, person)
    assert {question: answers[question].value for question in SAVED} == SAVED
    assert await agency.cases() == []


# --- check 191 ------------------------------------------------------------------------


async def test_check_191_the_model_is_asked_with_no_transaction_open(agency: Agency) -> None:
    open_when_asked = []

    def marker(shown) -> str:
        open_when_asked.append(database.in_transaction())
        return FORM

    agency.marker = ScriptedMarker(marker)
    await interviewed(agency)

    assert open_when_asked == [False]


async def test_check_191_the_model_is_shown_the_two_answers_and_nothing_else(
        agency: Agency) -> None:
    """Rule 50."""
    agency.marker = ScriptedMarker(NOTHING)
    other = await interviewed(agency, "Main unhe uthane ki koshish karungi dheere se",
                              "Paani pilaungi aur pankha chala dungi")
    person = await new_applicant(agency, phone="+91 98765 00321")
    for body in (HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY,
                 FALL + ". Mera aadhaar 1234 5678 9012 hai"):
        await agency.says(person, body)
    await agency.says(person, BREATH, "Phir agency ko bataungi")

    assert len(agency.marker.seen) == 2, "one call for an interview, both situations in it"
    shown = agency.marker.seen[-1]
    assert [situation.question for situation in shown] == ["situation_1", "situation_2"]
    assert [[body for _, body in situation.messages] for situation in shown] == [
        [FALL + ". Mera aadhaar [number] hai"], [BREATH, "Phir agency ko bataungi"]]
    words = marks.prompt(shown)
    assert not applications.holds_id_number(words), "the number was taken out at the door"
    for kept_back in ("98765", "00321", "Applicant", "5 saal", "15000", "mahina", "Sector 45",
                      "DLF", "raat", "uthane ki koshish", "pankha", str(person), str(other)):
        assert kept_back not in words, kept_back


# --- check 192 ------------------------------------------------------------------------


async def test_check_192_a_situation_not_answered_gets_no_answer_and_is_not_shown(
        agency: Agency) -> None:
    agency.marker = ScriptedMarker(json.dumps({"marks": [
        {"item": 1, "found": True, "quote": "chot kahan lagi hai"}]}))

    person = await interviewed(agency, FALL, (SHORT, SHORT))

    [shown] = agency.marker.seen
    assert [situation.question for situation in shown] == ["situation_1"]
    assert await kinds(agency, person) == {
        "checks_for_injury": FOUND, "gets_help": NOT_FOUND, "calls_doctor": NOT_FOUND,
        "tells_family_or_agency": NOT_FOUND, "calls_ambulance": NO_ANSWER,
        "stays_with_them": NO_ANSWER, "calls_family": NO_ANSWER, "tells_agency": NO_ANSWER}
    [step] = await agency.events("application.checked")
    assert (step.data["found"], step.data["of"]) == (1, 4), "counted over what was answered"


async def test_check_192_with_both_unanswered_no_call_is_made(agency: Agency) -> None:
    agency.marker = ScriptedMarker(FORM)

    person = await interviewed(agency, (SHORT, SHORT), (SHORT, SHORT))

    assert agency.marker.seen == []
    assert set((await kinds(agency, person)).values()) == {NO_ANSWER}
    assert len(await marks_of(agency, person)) == 8
    assert (await application_of(agency, person)).marked_by == "nobody"
    # Every call counted was a reading of the five facts: none was taken to mark.
    assert (await agency.one("SELECT model_calls FROM tenants WHERE id = :t",
                             t=agency.tenant)).model_calls == len(agency.recruit.calls) == 6
    [step] = await agency.events("application.checked")
    assert step.reason == "Neither situation was answered, so there was nothing to check"


# --- check 193 and 198 ----------------------------------------------------------------


async def test_rule_53_a_simulated_applicants_answers_are_marked_by_keywords_with_no_call(
        agency: Agency) -> None:
    """Found by a deliberate break, 24 Dec 2026: with a marker set, nothing
    noticed when a simulated applicant's answers were sent to it. The whole
    simulated days run with no marker, so they could not."""
    agency.marker = ScriptedMarker(NOTHING)
    person = await new_applicant(agency)
    for body in (HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY):
        await agency.says(person, body)
    for turn, body in enumerate((FALL, BREATH)):
        async with agency.db.transaction(agency.tenant) as conn:
            await gateway.receive(conn, gateway.Inbound(
                tenant_id=agency.tenant, person_id=person, channel="sim",
                external_conversation_id=str(person), external_message_id=f"sim-{turn}",
                body=body, sim={"turn": turn, "facts": {}, "language": "hinglish"}))
        await agency.deliver()

    assert agency.marker.seen == [], "the simulator's words are never shown to a model"
    assert (await application_of(agency, person)).marked_by == "keywords"
    assert await kinds(agency, person) == BY_KEYWORDS
    assert await agency.all("SELECT 1 FROM model_calls WHERE kind = 'marker'") == []


async def test_a_typed_answer_beside_a_simulated_one_is_shown_to_the_model(
        agency: Agency) -> None:
    """The other side of rule 53: one typed answer and the model is asked."""
    agency.marker = ScriptedMarker(FORM)
    person = await new_applicant(agency)
    for body in (HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY, FALL):
        await agency.says(person, body)
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=agency.tenant, person_id=person, channel="sim",
            external_conversation_id=str(person), external_message_id="sim-1",
            body=BREATH, sim={"turn": 1, "facts": {}, "language": "hinglish"}))
    await agency.deliver()

    assert len(agency.marker.seen) == 1
    assert (await application_of(agency, person)).marked_by == "model"


async def test_check_193_with_no_key_keywords_mark(agency: Agency) -> None:
    person = await interviewed(agency)

    assert await kinds(agency, person) == BY_KEYWORDS
    assert (await application_of(agency, person)).marked_by == "keywords"
    [step] = await agency.events("application.checked")
    assert step.reason == ("Held the answers against the checklist: 4 of 8 found, "
                           "by keyword matching")
    assert await agency.all("SELECT 1 FROM model_calls") == []


async def test_check_198_a_keyword_mark_is_the_sentence_that_holds_the_word(
        agency: Agency) -> None:
    person = await interviewed(
        agency, FALL, "Ghabraungi nahi. Turant ambulance ko phone karungi! Wahin rahungi.")

    ambulance = (await marks_of(agency, person))["calls_ambulance"]
    said = await agency.one("SELECT body FROM messages WHERE id = :id", id=ambulance.message_id)

    assert ambulance.quote == "Turant ambulance ko phone karungi"
    assert said.body[ambulance.starts:ambulance.ends] == ambulance.quote


# --- check 194 ------------------------------------------------------------------------


@pytest.mark.parametrize("limit", ["sandbox", "site", "provider"])
async def test_check_194_at_a_limit_keywords_mark_at_once(agency: Agency, limit: str) -> None:
    def refuses(shown) -> str:
        raise TooMany

    agency.marker = ScriptedMarker(refuses if limit == "provider" else FORM)
    if limit == "sandbox":
        async with agency.db.transaction() as conn:
            await conn.execute(text("UPDATE tenants SET settings = settings || "
                                    "'{\"model_call_cap\": 0}' WHERE id = :t"),
                               {"t": agency.tenant})
    if limit == "site":
        agency.budget = spend.Budget(daily_cap=0)

    person = await interviewed(agency)
    await interviewed(agency)   # a second applicant meets the same limit

    assert await kinds(agency, person) == BY_KEYWORDS
    assert (await application_of(agency, person)).marked_by == "keywords"
    assert len(agency.marker.seen) == (2 if limit == "provider" else 0)
    reached = await agency.events("model.limit_reached")
    assert [step.data["cap"] for step in reached] == [limit], "said once, not for each one"
    assert [(job.status, job.attempts) for job in await mark_jobs(agency)] == [
        ("done", 1), ("done", 1)], "a limit is not a failure: nothing is tried again"
    assert await agency.cases() == [], "and it is not a reason to open a case (rule 38)"
    steps = await agency.events("application.checked")
    assert steps[0].reason == ("Held the answers against the checklist: 4 of 8 found, by "
                               "keyword matching, because a limit on model calls was reached")


async def test_check_189_an_answer_that_is_not_a_form_is_marked_by_keywords(
        agency: Agency) -> None:
    agency.marker = ScriptedMarker("I'm sorry, but I can't help with that.")

    person = await interviewed(agency)

    assert await kinds(agency, person) == BY_KEYWORDS
    assert (await application_of(agency, person)).marked_by == "keywords"
    [step] = await agency.events("application.checked")
    assert step.reason == ("Held the answers against the checklist: 4 of 8 found, by "
                           "keyword matching, because the model's answer could not be used")
    calls = await agency.all("SELECT kind, outcome FROM model_calls")
    assert [(call.kind, call.outcome) for call in calls] == [("marker", "not a form")]
    assert [(job.status, job.attempts) for job in await mark_jobs(agency)] == [("done", 1)]
    assert len(agency.marker.seen) == 1, "a refusal in plain words is an answer: not asked again"


# --- check 195 ------------------------------------------------------------------------


async def test_check_195_any_other_failure_is_tried_again_and_then_given_up_on(
        agency: Agency) -> None:
    def down(shown) -> str:
        raise RuntimeError("the model is down")

    agency.marker = ScriptedMarker(down)
    person = await interviewed(agency)
    for _ in range(8):                               # let every retry happen
        await agency.advance(120)
        await agency.worker().run_until_idle()

    assert len(agency.marker.seen) == 5, "every attempt the job has"
    assert await marks_of(agency, person) == {}
    application = await application_of(agency, person)
    assert application.marked_by is None and application.mark_failed_at is not None
    assert application.stage == "ready"
    assert await agency.cases() == [], "the application is already waiting for a person"
    [step] = await agency.events("application.unchecked")
    assert step.reason == "The answers could not be checked after several attempts"
    calls = await agency.all("SELECT kind, outcome FROM model_calls")
    assert [(call.kind, call.outcome) for call in calls] == [("marker", "error")] * 5


async def test_giving_up_says_nothing_of_an_application_that_has_its_marks(
        agency: Agency) -> None:
    """Two jobs for one application can both be running. If one saves the
    marks and the other then fails for the last time, the marks stand and the
    application is not told it could not be checked."""
    person = await interviewed(agency)                 # marked, by keywords
    application = await application_of(agency, person)
    job = SimpleNamespace(tenant_id=agency.tenant,
                          payload={"application_id": str(application.id)})

    async with agency.db.transaction(agency.tenant) as conn:
        await marks.gave_up(conn, job)

    after = await application_of(agency, person)
    assert (after.marked_by, after.mark_failed_at) == ("keywords", None)
    assert await agency.events("application.unchecked") == []
    assert await kinds(agency, person) == BY_KEYWORDS


async def test_check_195_a_failure_followed_by_an_answer_is_marked(agency: Agency) -> None:
    answers = iter([RuntimeError("the model is down"), FORM])

    def marker(shown) -> str:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    agency.marker = ScriptedMarker(marker)
    person = await interviewed(agency)
    for _ in range(3):
        await agency.advance(120)
        await agency.worker().run_until_idle()

    assert await kinds(agency, person) == AS_MARKED
    application = await application_of(agency, person)
    assert (application.marked_by, application.mark_failed_at) == ("model", None)


# --- check 196 ------------------------------------------------------------------------


@pytest.mark.parametrize("decision,stage", [(owner.shortlist, "shortlisted"),
                                            (owner.close_application, "closed")])
async def test_check_196_the_owner_decides_while_marking_is_under_way(
        agency: Agency, decision, stage: str) -> None:
    async def meanwhile(shown) -> str:
        [row] = await agency.all("SELECT id FROM applications")
        await agency.act(decision, row.id)
        return FORM

    agency.marker = ScriptedMarker(meanwhile)
    person = await interviewed(agency)

    application = await application_of(agency, person)
    assert (application.stage, application.marked_by) == (stage, "model")
    assert await kinds(agency, person) == AS_MARKED


async def test_check_196_the_owner_decides_before_the_marking_is_done(agency: Agency) -> None:
    answers = iter([RuntimeError("the model is down"), FORM])

    def marker(shown) -> str:
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    agency.marker = ScriptedMarker(marker)
    person = await interviewed(agency)           # the first marking failed
    await agency.act(owner.close_application, (await application_of(agency, person)).id)
    for _ in range(3):
        await agency.advance(120)
        await agency.worker().run_until_idle()

    application = await application_of(agency, person)
    assert (application.stage, application.marked_by) == ("closed", "model")
    assert await kinds(agency, person) == AS_MARKED


async def test_check_196_two_markings_at_the_same_moment_leave_one_set_of_marks(
        agency: Agency) -> None:
    second = json.dumps({"marks": [{"item": 5, "found": True,
                                    "quote": "turant ambulance bulaungi"}]})
    asked = []

    async def marker(shown) -> str:
        asked.append(len(asked))
        if len(asked) == 1:
            # While the first marking waits for its model, a second one of the
            # same application runs from start to finish.
            [row] = await agency.all("SELECT person_id FROM applications")
            await ask_again(agency, row.person_id)
            return FORM
        return second

    agency.marker = ScriptedMarker(marker)
    person = await interviewed(agency)

    assert asked == [0, 1]
    saved = await kinds(agency, person)
    assert len(saved) == 8 and [item for item, mark in saved.items() if mark == FOUND] == [
        "calls_ambulance"], "the marking that finished first stands, whole"
    assert len(await agency.events("application.checked")) == 1


async def test_a_models_own_marks_are_never_asked_for_again(agency: Agency) -> None:
    """Section 3.6: asking until the marks look better is not checking."""
    agency.marker = ScriptedMarker([FORM, NOTHING])
    person = await interviewed(agency)

    await ask_again(agency, person)

    assert len(agency.marker.seen) == 1
    assert await kinds(agency, person) == AS_MARKED


async def test_keyword_marks_are_replaced_once_a_model_can_be_asked(agency: Agency) -> None:
    person = await interviewed(agency, FALL, "Main ambulance nahi bulaungi, darr lagta hai")
    assert (await kinds(agency, person))["calls_ambulance"] == FOUND, "keywords cannot read not"

    agency.marker = ScriptedMarker(NOTHING)
    await ask_again(agency, person)

    application = await application_of(agency, person)
    assert application.marked_by == "model"
    assert set((await kinds(agency, person)).values()) == {NOT_FOUND}
    assert len(await marks_of(agency, person)) == 8
    assert len(await agency.events("application.checked")) == 2


async def test_keyword_marks_stand_when_the_model_still_cannot_be_asked(agency: Agency) -> None:
    person = await interviewed(agency)
    agency.marker = ScriptedMarker(FORM)
    agency.budget = spend.Budget(daily_cap=0)

    await ask_again(agency, person)

    assert (await application_of(agency, person)).marked_by == "keywords"
    assert len(await agency.events("application.checked")) == 1, "nothing was marked twice"
    assert agency.marker.seen == []


# --- check 197 ------------------------------------------------------------------------


@pytest.mark.parametrize("decision", [None, owner.shortlist, owner.close_application])
async def test_check_197_an_interview_that_never_finished_is_never_marked(
        agency: Agency, decision) -> None:
    agency.marker = ScriptedMarker(FORM)
    person = await new_applicant(agency)
    for body in (HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY, FALL):
        await agency.says(person, body)           # one situation is still open
    if decision is not None:
        await agency.act(decision, (await application_of(agency, person)).id)

    await ask_again(agency, person)

    assert await marks_of(agency, person) == {}
    assert (await application_of(agency, person)).marked_by is None
    assert agency.marker.seen == []
    assert await agency.events("application.checked") == []


async def test_another_agency_cannot_see_a_mark(agency: Agency, db: Database) -> None:
    await interviewed(agency)

    async with db.transaction() as conn:
        other = await tenants.create(conn, name="Another agency", kind="test",
                                     clock_mode="manual", manual_now=START, settings={})
    try:
        async with db.transaction(other) as conn:
            seen = (await conn.execute(
                text("SELECT count(*) FROM application_marks"))).scalar_one()
            changed = await conn.execute(text("UPDATE application_marks SET mark = 'no_answer', "
                                              "quote = NULL, message_id = NULL, starts = NULL, "
                                              "ends = NULL"))
        async with db.transaction(agency.tenant) as conn:
            own = (await conn.execute(
                text("SELECT count(*) FROM application_marks WHERE mark = 'found'"))
            ).scalar_one()
    finally:
        async with db.transaction() as conn:
            await tenants.delete(conn, other)

    assert (seen, changed.rowcount, own) == (0, 0, 4)
