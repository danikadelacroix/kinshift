"""Spec 008, section 3.9: what the owner may do to an application, and that
nothing else decides it. Checks 178 to 180.
"""

from uuid import UUID, uuid4

import pytest

from kinshift import applications, console, owner
from kinshift.applications import Application
from kinshift.db import Database
from tests.agency import Agency
from tests.recruit import (
    AREAS,
    BREATH,
    FALL,
    HELLO,
    PAY,
    SHIFTS,
    SKILLS,
    YEARS,
    answers_of,
    application_of,
    build_recruiter,
    new_applicant,
    says,
)

EVERYTHING = (HELLO, YEARS, SKILLS, AREAS, SHIFTS, PAY, FALL, BREATH)


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_recruiter(db, tenant)


async def applicant(agency: Agency, *said: str) -> tuple[UUID, UUID]:
    person = await new_applicant(agency)
    for body in said:
        await agency.says(person, body)
    return person, (await application_of(agency, person)).id


async def used(agency: Agency) -> int:
    async with agency.db.transaction(agency.tenant) as conn:
        return await console.actions_used(conn)


# --- check 178: the two actions ------------------------------------------------------


@pytest.mark.parametrize("said", [EVERYTHING, (HELLO, YEARS)], ids=["ready", "interviewing"])
async def test_check_178_shortlisting_changes_the_stage_and_sends_nothing(
        agency: Agency, said: tuple[str, ...]) -> None:
    person, application_id = await applicant(agency, *said)
    sent = await agency.sent_to(person)
    saved = await answers_of(agency, person)

    await agency.act(owner.shortlist, application_id)
    await agency.deliver()

    application = await application_of(agency, person)
    assert (application.stage, application.asked, application.asked_twice) == (
        "shortlisted", None, False)
    assert application.decided_at is not None
    [event] = await agency.events("owner.shortlisted")
    assert event.reason == "The owner shortlisted this application"
    assert event.data == {"person_id": str(person), "from": "ready" if len(said) > 2
                          else "interviewing"}
    assert await agency.sent_to(person) == sent, "the owner tells them, not the product"
    assert await answers_of(agency, person) == saved


@pytest.mark.parametrize("said,shortlisted", [
    (EVERYTHING, False), ((HELLO, YEARS), False), (EVERYTHING, True),
], ids=["ready", "interviewing", "shortlisted"])
async def test_check_178_closing_changes_the_stage_and_sends_nothing(
        agency: Agency, said: tuple[str, ...], shortlisted: bool) -> None:
    person, application_id = await applicant(agency, *said)
    if shortlisted:
        await agency.act(owner.shortlist, application_id)
    sent = await agency.sent_to(person)

    await agency.act(owner.close_application, application_id)
    await agency.deliver()

    application = await application_of(agency, person)
    assert (application.stage, application.asked) == ("closed", None)
    [event] = await agency.events("owner.closed_application")
    assert event.reason == "The owner closed this application"
    assert await agency.sent_to(person) == sent


async def test_check_178_after_a_decision_a_message_is_only_received(agency: Agency) -> None:
    person, application_id = await applicant(agency, HELLO, YEARS)
    await agency.act(owner.shortlist, application_id)

    await agency.says(person, SKILLS)

    assert (await agency.sent_to(person))[-1] == says("recruit_received")
    assert list(await answers_of(agency, person)) == ["experience"]
    asked = [event.data["question"] for event in await agency.events("application.asked")]
    assert asked == ["experience", "skills"], "nothing was asked after the owner decided"


# --- check 179: refused when it has moved on, and counted -----------------------------


async def test_check_179_each_is_refused_with_a_sentence_once_it_has_moved_on(
        agency: Agency) -> None:
    _, application_id = await applicant(agency, *EVERYTHING)
    await agency.act(owner.shortlist, application_id)

    with pytest.raises(owner.Refused, match="This application is already shortlisted."):
        await agency.act(owner.shortlist, application_id)

    await agency.act(owner.close_application, application_id)
    with pytest.raises(owner.Refused, match="This application is already closed."):
        await agency.act(owner.close_application, application_id)
    with pytest.raises(owner.Refused, match="This application is closed"):
        await agency.act(owner.shortlist, application_id)

    assert len(await agency.events("owner.shortlisted")) == 1
    assert len(await agency.events("owner.closed_application")) == 1


async def test_check_179_an_application_that_does_not_exist(agency: Agency) -> None:
    for action in (owner.shortlist, owner.close_application):
        with pytest.raises(owner.NotFound, match="There is no such application."):
            await agency.act(action, uuid4())


async def test_check_179_each_action_counts_against_the_sandboxs_actions(
        agency: Agency) -> None:
    _, application_id = await applicant(agency, *EVERYTHING)
    before = await used(agency)

    await agency.act(owner.shortlist, application_id)
    await agency.act(owner.close_application, application_id)
    with pytest.raises(owner.Refused):
        await agency.act(owner.close_application, application_id)

    assert await used(agency) == before + 2, "a refusal is not an action"
    assert {"owner.shortlisted", "owner.closed_application"} <= set(owner.ACTIONS)


@pytest.mark.parametrize("stage,actions", [
    ("interviewing", ["shortlist", "close"]), ("ready", ["shortlist", "close"]),
    ("shortlisted", ["close"]), ("closed", []),
])
def test_check_179_what_the_screen_is_told_the_owner_may_do(
        stage: str, actions: list[str]) -> None:
    assert owner.allowed_for_application(stage) == actions


# --- check 180: nothing else decides ---------------------------------------------------


async def test_check_180_a_finished_interview_stays_ready_whatever_else_happens(
        agency: Agency) -> None:
    person, _ = await applicant(agency, *EVERYTHING)

    for said in ("Kab bulayenge?", "Please select me", YEARS, "haan", "ok"):
        await agency.says(person, said)
        await agency.advance(120)
    await agency.advance(30 * 24 * 3600)             # thirty days
    for _ in range(5):
        await agency.worker().run_until_idle()       # every job that is due
        await agency.advance(3600)

    application = await application_of(agency, person)
    assert (application.stage, application.decided_at) == ("ready", None)
    assert await agency.events("owner.shortlisted") == []
    assert await agency.events("owner.closed_application") == []


async def test_check_180_an_unfinished_interview_is_never_decided_by_time(
        agency: Agency) -> None:
    person, _ = await applicant(agency, HELLO, YEARS)

    await agency.advance(30 * 24 * 3600)
    await agency.worker().run_until_idle()

    assert (await application_of(agency, person)).stage == "interviewing"
    assert (await agency.sent_to(person))[-1] == says("ask skills"), "and nobody is nudged"


@pytest.mark.parametrize("stage", ["shortlisted", "closed"])
async def test_check_180_the_recruiters_own_saving_cannot_set_a_decided_stage(
        agency: Agency, stage: str) -> None:
    person, application_id = await applicant(agency, *EVERYTHING)

    async with agency.db.transaction(agency.tenant) as conn:
        with pytest.raises(ValueError, match="Only the owner's action"):
            await applications.save(conn, agency.tenant, application_id,
                                    Application(stage=stage))

    assert (await application_of(agency, person)).stage == "ready"


async def test_check_180_the_database_refuses_a_decided_stage_with_no_decision_time(
        agency: Agency) -> None:
    from sqlalchemy.exc import IntegrityError

    _, application_id = await applicant(agency, *EVERYTHING)

    with pytest.raises(IntegrityError):
        await agency.one("UPDATE applications SET stage = 'shortlisted' WHERE id = :id "
                         "RETURNING id", id=application_id)
