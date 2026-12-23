"""Spec 004, section 3.4: the owner takes a chat over, writes, and hands it back.

Checks 43 to 48. Rule 17: while the owner holds a chat, the agent sends nothing
to it and acts on nothing in it.
"""

from datetime import UTC, datetime
from uuid import UUID

import pytest

from kinshift import gateway, jobs, owner
from kinshift.db import Database
from tests.agency import CANCEL, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def messages(agency: Agency, person: UUID) -> list[tuple[str, str, str]]:
    rows = await agency.all(
        "SELECT m.direction, m.status, m.body FROM messages m "
        "JOIN conversations c ON c.id = m.conversation_id WHERE c.person_id = :p ORDER BY m.id",
        p=person)
    return [(row.direction, row.status, row.body) for row in rows]


async def test_check_43_take_over_holds_the_chat_and_opens_a_case(agency: Agency) -> None:
    person = agency.spare[0]

    case_id = await agency.act(owner.take_over, person)

    assert await agency.held(person)
    [case] = await agency.cases()
    assert (case.id, case.kind, case.person_id) == (case_id, "chat", person)
    assert len(await agency.events("owner.took_over")) == 1

    assert await agency.act(owner.take_over, person) == case_id, "a second press does nothing"
    assert len(await agency.cases()) == 1
    assert len(await agency.events("owner.took_over")) == 1


async def test_check_43_taking_over_a_chat_that_has_a_case_uses_that_case(
    agency: Agency,
) -> None:
    person = agency.spare[5]
    await agency.says(person, "meri salary kab aayegi")
    [case] = await agency.cases()

    assert await agency.act(owner.take_over, person) == case.id

    assert len(await agency.cases()) == 1 and await agency.held(person)


async def test_check_44_a_reply_queued_before_the_takeover_is_not_sent(agency: Agency) -> None:
    person = agency.spare[0]
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.notify(conn, agency.tenant, person, "Namaste", reason="A queued reply")

    await agency.act(owner.take_over, person)
    await agency.worker().run_until_idle()

    assert await messages(agency, person) == [("out", "cancelled", "Namaste")]
    assert len(await agency.events("message.cancelled")) == 1


async def test_check_45_a_yes_in_a_held_chat_confirms_nobody_and_shows_in_the_case(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]                       # has an open offer
    await agency.act(owner.take_over, person)
    asked = len(agency.reader.calls)
    said_before = await agency.sent_to(person)

    await agency.says(person, YES)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("searching", None)
    assert (await agency.offers())[person] == (1, "sent")
    assert len(agency.reader.calls) == asked, "the agent did not read it"
    assert (await messages(agency, person))[-1] == ("in", "held", YES)
    assert await agency.sent_to(person) == said_before, "and said nothing"
    [case] = await agency.cases()
    assert case.notes[-1]["messages"] == [YES], "the owner sees it in the case"


async def test_check_45_a_yes_sent_just_before_the_takeover_is_not_acted_on(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]
    await agency.say(person, YES)                  # saved, waiting to be read

    await agency.act(owner.take_over, person)
    await agency.deliver()

    assert (await agency.shift_row()).status == "searching"
    assert (await messages(agency, person))[-1] == ("in", "held", YES)
    [case] = await agency.cases()
    assert YES in [m for note in case.notes for m in note["messages"]]


async def test_check_45_a_takeover_while_the_agent_is_reading_wins(agency: Agency) -> None:
    """The reply has been read and understood as a yes, but not yet acted on,
    when the owner takes the chat. The step that saves the decision looks again
    under the lock and does nothing."""
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]
    await agency.say(person, YES)
    await agency.advance(5)
    worker = agency.worker()
    job = await worker.claim()
    assert job is not None and job.kind == "read_conversation"
    save = await worker.staged[job.kind](agency.db, job)      # read: it is a yes

    await agency.act(owner.take_over, person)                 # at that moment
    async with agency.db.transaction(agency.tenant) as conn:
        await save(conn)
        await jobs.mark_done(conn, job.id)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("searching", None)
    assert (await messages(agency, person))[-1] == ("in", "held", YES)


async def test_check_46_a_caregiver_whose_chat_is_held_is_not_sent_an_offer(
    agency: Agency,
) -> None:
    await agency.act(owner.take_over, agency.spare[0])

    await agency.says(agency.meena, CANCEL)

    assert set(await agency.offers()) == set(agency.spare[1:4])


async def test_check_47_the_owners_message_is_sent_once_and_only_while_the_chat_is_held(
    agency: Agency,
) -> None:
    person = agency.spare[0]
    with pytest.raises(owner.Refused, match="Take over"):
        await agency.act(owner.write, person, "Namaste", "console-0001")

    await agency.act(owner.take_over, person)
    await agency.act(owner.write, person, "Kal subah 9 baje aa sakti hain?", "console-0001")
    await agency.act(owner.write, person, "Kal subah 9 baje aa sakti hain?", "console-0001")
    await agency.worker().run_until_idle()

    assert await messages(agency, person) == [
        ("out", "sent", "Kal subah 9 baje aa sakti hain?")]
    row = await agency.one(
        "SELECT m.by_owner FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p", p=person)
    assert row.by_owner is True
    assert len(await agency.events("owner.wrote")) == 1


@pytest.mark.parametrize("body", ["", "   ", "x" * 1001])
async def test_check_47_an_empty_or_overlong_message_is_refused(agency: Agency, body) -> None:
    person = agency.spare[0]
    await agency.act(owner.take_over, person)

    with pytest.raises(owner.Refused):
        await agency.act(owner.write, person, body, "console-0002")

    assert await messages(agency, person) == []


async def test_check_48_after_done_the_agent_answers_the_next_message_only(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]
    case_id = await agency.act(owner.take_over, person)
    await agency.says(person, YES)                 # arrives while held

    await agency.act(owner.done, case_id)
    await agency.deliver()

    assert not await agency.held(person)
    assert await agency.cases() == []
    assert (await agency.shift_row()).status == "searching", (
        "the yes that arrived during the takeover is never acted on")
    assert len(await agency.events("owner.handed_back")) == 1

    await agency.says(person, YES)                 # a new message, after the handback

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", person)
