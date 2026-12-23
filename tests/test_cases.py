"""Spec 004, section 3.1: a case is one thing waiting for the owner.

Checks 31 to 34. Until now "the owner is told" was a line on the timeline that
nobody could act on. Each of those moments now opens a case as well.
"""

import re
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import console, handlers, tenants
from kinshift.db import Database
from kinshift.worker import Worker
from tests.agency import BOOM, BUT, CANCEL, HUH, NO, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def test_check_31_everyone_saying_no_opens_one_case_with_that_reason(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=3)
    await agency.says(agency.meena, CANCEL)
    for person in agency.spare:
        await agency.says(person, NO)

    [case] = await agency.cases()
    assert (case.kind, case.shift_id) == ("uncovered_shift", agency.shift)
    assert case.reason == "Everyone who was asked has declined"
    opened = await agency.events("case.opened")
    assert [e.reason for e in opened] == [case.reason], "the case is on the timeline too"


async def test_check_31_a_search_that_runs_out_of_time_opens_one_case(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    await agency.worker().run_until_idle(advance_clock=True)

    [case] = await agency.cases()
    assert (case.kind, case.reason) == ("uncovered_shift", "Nobody accepted before the deadline")


async def test_check_31_nobody_to_ask_opens_one_case(db: Database, tenant: UUID) -> None:
    agency = await build_agency(db, tenant, START, spares=0)
    await agency.says(agency.meena, CANCEL)

    [case] = await agency.cases()
    assert (case.kind, case.reason) == ("uncovered_shift", "Nobody suitable is free to ask")


async def test_check_31_a_search_timer_that_keeps_failing_opens_one_case(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)

    async def broken(conn, job) -> None:
        raise RuntimeError("the deadline timer is broken")

    plain, staged, on_failure = handlers.build(agency.reader)
    plain["search_deadline"] = broken
    worker = Worker(agency.db, plain, staged=staged, on_failure=on_failure,
                    only_tenant=agency.tenant)
    await worker.run_until_idle(advance_clock=True)

    [case] = await agency.cases()
    assert case.kind == "uncovered_shift" and "failed" in case.reason


async def test_check_32_a_yes_but_opens_a_case_with_the_caregivers_own_words(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]

    await agency.says(person, YES, BUT)

    [case] = await agency.cases()
    assert (case.kind, case.shift_id, case.person_id) == ("condition", agency.shift, person)
    assert case.offer_id is not None
    assert case.notes[-1]["messages"] == [YES, BUT], "what they wrote, not a summary"
    assert (await agency.shift_row()).status == "searching", "nobody was confirmed"


async def test_check_33_a_message_from_someone_with_nothing_open_opens_a_chat_case(
    agency: Agency,
) -> None:
    person = agency.spare[5]

    await agency.says(person, "meri salary kab aayegi")

    [case] = await agency.cases()
    assert (case.kind, case.person_id) == ("chat", person)
    assert case.reason == "A message arrived from someone with nothing open"
    assert case.notes[0]["messages"] == ["meri salary kab aayegi"]


async def test_check_33_a_second_moment_in_the_same_chat_adds_to_the_open_case(
    agency: Agency,
) -> None:
    person = agency.spare[5]
    await agency.says(person, "meri salary kab aayegi")
    await agency.advance(120)

    await agency.says(person, "koi hai?")

    [case] = await agency.cases()
    assert [note["messages"] for note in case.notes] == [["meri salary kab aayegi"],
                                                         ["koi hai?"]]
    assert len(await agency.events("case.opened")) == 1
    assert len(await agency.events("case.noted")) == 1


async def test_check_33_a_reply_still_unclear_after_one_question_opens_a_chat_case(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]
    await agency.says(person, HUH)
    assert await agency.cases() == [], "the first time, the agent only asks again"

    await agency.says(person, HUH)

    [case] = await agency.cases()
    assert (case.kind, case.person_id) == ("chat", person)
    assert case.reason == "A reply was still unclear after one clarifying question"


async def test_check_33_a_chat_that_could_not_be_read_opens_a_chat_case(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]

    await agency.say(person, f"{YES} {BOOM}")        # the reader fails every time
    for _ in range(8):                               # let every retry happen
        await agency.advance(120)
        await agency.worker().run_until_idle()

    [case] = await agency.cases(kind="chat")
    assert case.person_id == person and "could not be read" in case.reason
    assert case.notes[0]["messages"] == [f"{YES} {BOOM}"]


async def test_check_34_another_tenant_sees_none_of_these_cases(
    agency: Agency, db: Database
) -> None:
    await agency.says(agency.meena, CANCEL)
    await agency.says(agency.spare[0], YES, BUT)
    assert len(await agency.cases()) == 1

    async with db.transaction() as conn:
        other = await tenants.create(conn, name="Another agency", kind="test",
                                     clock_mode="manual", manual_now=START)
    try:
        async with db.transaction(other) as conn:
            assert (await conn.execute(text("SELECT count(*) FROM cases"))).scalar_one() == 0
        async with db.transaction() as conn:   # and with no tenant set at all
            assert (await conn.execute(text("SELECT count(*) FROM cases"))).scalar_one() == 0
    finally:
        async with db.transaction() as conn:
            await tenants.delete(conn, other)


async def test_every_answer_an_offer_can_end_with_has_words_for_the_owner(db: Database) -> None:
    """The case screen says what each person asked did. A status with no words
    made the whole case fail to load."""
    async with db.transaction() as conn:
        rule = (await conn.execute(text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'offers'::regclass AND contype = 'c' "
            "AND pg_get_constraintdef(oid) LIKE '%status%'"))).scalar_one()
    allowed = set(re.findall(r"'(\w+)'", rule))
    assert "sent" in allowed, rule
    assert set(console.SAID) == allowed


async def test_seen_in_the_sandbox_a_case_loads_when_a_replacement_dropped_out(
    db: Database, tenant: UUID
) -> None:
    """A replacement said yes, was confirmed, then cancelled. The next search
    found nobody, and the owner's case for it would not open."""
    agency = await build_agency(db, tenant, START, spares=3)
    replacement = agency.spare[0]
    await agency.says(agency.meena, CANCEL)
    await agency.says(replacement, YES)
    await agency.says(replacement, CANCEL)
    for person in agency.spare[1:]:
        await agency.says(person, NO)
    [case] = await agency.cases(kind="uncovered_shift")

    async with db.transaction(tenant) as conn:
        found = await console.case_in_full(conn, tenant, case.id)

    said = {person["id"]: person["said"] for person in found["asked"]}
    assert said[str(replacement)] == "Said yes, then dropped out"
