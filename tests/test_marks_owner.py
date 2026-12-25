"""Spec 009, section 3.6 and rule 47: the owner asks for an application to be
checked again, and marks change nothing the owner may do. Checks 199 and 200.
"""

import asyncio
from functools import partial
from uuid import UUID

import pytest

from kinshift import console, owner
from kinshift.db import Database
from kinshift.locks import lock_person
from kinshift.marks import ScriptedMarker
from tests.agency import Agency
from tests.recruit import (
    FALL,
    HELLO,
    SHORT,
    YEARS,
    application_of,
    build_recruiter,
    interviewed,
    marks_of,
    new_applicant,
)
from tests.test_marks_job import AS_MARKED, FORM, kinds, mark_jobs

MODEL_ALREADY = "A model has already checked these answers. It is not asked a second time."
NOT_FINISHED = "This interview is not finished, so there is nothing to check yet."
NOTHING_TO_CHECK = "Neither situation was answered, so there is nothing to check."
NO_MODEL = "These answers were checked by keyword matching, and there is no model to ask."


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_recruiter(db, tenant)


def down(shown) -> str:
    raise RuntimeError("the model is down")


async def gave_up_on(agency: Agency) -> UUID:
    """An applicant whose marking failed on every attempt."""
    agency.marker = ScriptedMarker(down)
    person = await interviewed(agency)
    for _ in range(8):
        await agency.advance(120)
        await agency.worker().run_until_idle()
    return person


async def shown_as(agency: Agency, person: UUID, *, model: bool) -> dict:
    """The application as the API would give it to a screen."""
    application = await application_of(agency, person)
    async with agency.db.transaction(agency.tenant) as conn:
        return await console.one_application(conn, agency.tenant, application.id, model=model)


async def check_again(agency: Agency, person: UUID, *, model: bool) -> None:
    application = await application_of(agency, person)
    await agency.act(partial(owner.check_again, model=model), application.id)
    await agency.deliver()


# --- check 199 ------------------------------------------------------------------------


@pytest.mark.parametrize("finished,marked_by,model,offered", [
    (False, None, False, False),          # the interview is still going
    (False, None, True, False),
    (True, None, False, True),            # not checked yet, or it could not be
    (True, None, True, True),
    (True, "keywords", False, False),     # keywords again would say the same
    (True, "keywords", True, True),       # a model can now be asked
    (True, "model", True, False),         # a model's marks are never asked for twice
    (True, "model", False, False),
    (True, "nobody", True, False),        # there was no answer to look in
])
def test_check_199_check_again_is_offered_exactly_when_it_would_do_something(
        finished: bool, marked_by: str | None, model: bool, offered: bool) -> None:
    for stage in ("ready", "shortlisted", "closed"):
        actions = owner.allowed_for_application(stage, finished=finished, marked_by=marked_by,
                                                model=model)
        assert ("check_again" in actions) == offered, stage


def test_check_199_an_interview_still_going_is_never_offered_it() -> None:
    assert owner.allowed_for_application("interviewing", finished=False, marked_by=None,
                                         model=True) == ["shortlist", "close"]


async def test_check_199_after_a_failure_the_owner_asks_again_and_it_is_marked(
        agency: Agency) -> None:
    person = await gave_up_on(agency)
    before = await shown_as(agency, person, model=True)
    assert before["checked"] == {
        "state": "failed", "by": None, "at": None, "caution": None,
        "label": "The answers could not be checked. You can ask again."}
    assert before["actions"] == ["shortlist", "close", "check_again"]
    async with agency.db.transaction(agency.tenant) as conn:
        used = await console.actions_used(conn)

    agency.marker = ScriptedMarker(FORM)
    await check_again(agency, person, model=True)

    assert await kinds(agency, person) == AS_MARKED
    application = await application_of(agency, person)
    assert (application.marked_by, application.mark_failed_at) == ("model", None)
    [asked] = await agency.events("owner.asked_to_check")
    assert asked.reason == "The owner asked for the answers to be checked again"
    async with agency.db.transaction(agency.tenant) as conn:
        assert await console.actions_used(conn) == used + 1, "it counts as an owner action"
    after = await shown_as(agency, person, model=True)
    assert after["actions"] == ["shortlist", "close"]
    assert (after["checked"]["state"], after["checked"]["by"]) == ("checked", "model")


async def test_check_199_asking_again_clears_could_not_be_checked_at_once(
        agency: Agency) -> None:
    person = await gave_up_on(agency)
    application = await application_of(agency, person)

    await agency.act(partial(owner.check_again, model=True), application.id)   # not yet run

    assert (await shown_as(agency, person, model=True))["checked"] == {
        "state": "waiting", "by": None, "at": None, "caution": None,
        "label": "Not checked yet"}


async def test_check_199_keyword_marks_are_checked_again_by_a_model(agency: Agency) -> None:
    person = await interviewed(agency)                      # no model: keywords marked it
    assert (await shown_as(agency, person, model=False))["actions"] == ["shortlist", "close"]
    assert "check_again" in (await shown_as(agency, person, model=True))["actions"]

    agency.marker = ScriptedMarker('{"marks": []}')
    await check_again(agency, person, model=True)

    assert (await application_of(agency, person)).marked_by == "model"
    assert set((await kinds(agency, person)).values()) == {"not_found"}


async def test_check_199_asked_twice_before_it_runs_it_is_still_one_marking(
        agency: Agency) -> None:
    person = await gave_up_on(agency)
    application = await application_of(agency, person)
    agency.marker = ScriptedMarker(FORM)

    await agency.act(partial(owner.check_again, model=True), application.id)
    await agency.act(partial(owner.check_again, model=True), application.id)
    await agency.deliver()

    assert len(agency.marker.seen) == 1
    assert len(await agency.events("application.checked")) == 1


async def refused(agency: Agency, person: UUID, *, model: bool) -> str:
    application = await application_of(agency, person)
    queued = len(await mark_jobs(agency))
    with pytest.raises(owner.Refused) as refusal:
        await agency.act(partial(owner.check_again, model=model), application.id)
    assert len(await mark_jobs(agency)) == queued, "nothing was queued"
    assert await agency.events("owner.asked_to_check") == []
    return str(refusal.value)


async def test_check_199_it_is_refused_while_the_interview_is_going(agency: Agency) -> None:
    person = await new_applicant(agency)
    await agency.says(person, HELLO)
    await agency.says(person, YEARS)

    assert await refused(agency, person, model=True) == NOT_FINISHED


async def test_check_199_it_is_refused_once_a_model_has_marked(agency: Agency) -> None:
    agency.marker = ScriptedMarker(FORM)
    person = await interviewed(agency)

    assert await refused(agency, person, model=True) == MODEL_ALREADY


async def test_check_199_it_is_refused_when_there_was_no_answer_to_check(agency: Agency) -> None:
    person = await interviewed(agency, (SHORT, SHORT), (SHORT, SHORT))

    assert await refused(agency, person, model=True) == NOTHING_TO_CHECK


async def test_check_199_it_is_refused_for_keyword_marks_with_no_model(agency: Agency) -> None:
    person = await interviewed(agency)

    assert await refused(agency, person, model=False) == NO_MODEL


async def test_check_199_it_is_refused_when_the_marks_changed_since_the_screen_was_drawn(
        agency: Agency) -> None:
    """What the owner may do is checked twice: the list is a courtesy."""
    person = await interviewed(agency)
    screen = await shown_as(agency, person, model=True)
    assert "check_again" in screen["actions"]
    agency.marker = ScriptedMarker(FORM)
    await check_again(agency, person, model=True)           # another tab asked first

    assert await refused_after(agency, person) == MODEL_ALREADY


async def refused_after(agency: Agency, person: UUID) -> str:
    application = await application_of(agency, person)
    with pytest.raises(owner.Refused) as refusal:
        await agency.act(partial(owner.check_again, model=True), application.id)
    assert len(await agency.events("owner.asked_to_check")) == 1
    return str(refusal.value)


async def test_check_199_there_is_no_such_application(agency: Agency) -> None:
    with pytest.raises(owner.NotFound):
        await agency.act(partial(owner.check_again, model=True),
                         UUID("00000000-0000-4000-8000-000000000000"))


# --- check 200: marks change nothing the owner may do (rule 47) -----------------------


@pytest.mark.parametrize("marked_by", [None, "model", "keywords", "nobody"])
@pytest.mark.parametrize("finished", [True, False])
@pytest.mark.parametrize("model", [True, False])
def test_check_200_shortlist_and_close_are_offered_as_before_whatever_the_marks(
        marked_by: str | None, finished: bool, model: bool) -> None:
    for stage, as_before in (("interviewing", ["shortlist", "close"]),
                             ("ready", ["shortlist", "close"]),
                             ("shortlisted", ["close"]), ("closed", [])):
        if stage == "interviewing" and (finished or marked_by):
            continue    # cannot be: an interview still going has no marks
        actions = owner.allowed_for_application(stage, finished=finished, marked_by=marked_by,
                                                model=model)
        assert [action for action in actions if action != "check_again"] == as_before
        assert owner.allowed_for_application(stage) == as_before


@pytest.mark.parametrize("marking", ["model", "keywords", "failed", "nothing found"])
async def test_check_200_an_application_is_shortlisted_and_closed_whatever_its_marks(
        agency: Agency, marking: str) -> None:
    if marking == "failed":
        person = await gave_up_on(agency)
    else:
        agency.marker = {"model": ScriptedMarker(FORM), "keywords": None,
                         "nothing found": ScriptedMarker('{"marks": []}')}[marking]
        person = await interviewed(agency, FALL)
    application = await application_of(agency, person)
    marks_before = await marks_of(agency, person)

    await agency.act(owner.shortlist, application.id)
    with pytest.raises(owner.Refused, match="already shortlisted"):
        await agency.act(owner.shortlist, application.id)
    await agency.act(owner.close_application, application.id)
    with pytest.raises(owner.Refused, match="already closed"):
        await agency.act(owner.close_application, application.id)

    assert (await application_of(agency, person)).stage == "closed"
    assert await marks_of(agency, person) == marks_before, "and a decision changes no mark"


async def test_check_200_no_list_is_ordered_or_filtered_by_marks(agency: Agency) -> None:
    """Rule 47 and rule 49: newest first, whatever was found."""
    agency.marker = ScriptedMarker([FORM, '{"marks": []}', FORM])
    people = [await interviewed(agency) for _ in range(3)]

    async with agency.db.transaction(agency.tenant) as conn:
        listed = await console.list_applications(conn, agency.tenant)

    assert [entry["person"]["id"] for entry in listed] == [str(p) for p in reversed(people)]


async def test_check_again_waits_for_whoever_holds_the_person(agency: Agency) -> None:
    """One lock order, the person first (`locks.py`): the owner's asking and
    a marking that is saving happen one at a time. Found by a deliberate
    break, 24 Dec 2026: with the lock taken out, every test still passed."""
    person = await interviewed(agency)                 # marked, by keywords
    application = await application_of(agency, person)

    async def ask() -> None:
        async with agency.db.transaction(agency.tenant) as conn:
            await owner.check_again(conn, agency.tenant, application.id, model=True)

    async with agency.db.transaction(agency.tenant) as holder:
        await lock_person(holder, person)
        asking = asyncio.create_task(ask())
        finished, _ = await asyncio.wait({asking}, timeout=0.5)
        assert not finished, "it waits while the person is held"
        assert await agency.events("owner.asked_to_check") == []
    await asyncio.wait_for(asking, timeout=10)

    assert len(await agency.events("owner.asked_to_check")) == 1
