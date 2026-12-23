"""Rules I9 and I10 (spec 004, section 3.7).

`simulator.check` runs after every simulated day. A check that can never fail
proves nothing, so each of the new rules is shown catching a planted fault,
and shown staying quiet on the honest version of the same story.
"""

import asyncio
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import gateway, owner, shift_monitor, simulator
from kinshift.db import Database
from tests.agency import CANCEL, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
BUT = "Haan par 9 baje ke baad"


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def give_up(agency: Agency) -> None:
    """The search ends with nobody, as it does when its deadline passes."""
    async with agency.db.transaction(agency.tenant) as conn:
        await shift_monitor.escalate(conn, agency.tenant, agency.shift,
                                     "Nobody accepted before the deadline")


async def broken(agency: Agency, rule: str) -> list[str]:
    async with agency.db.transaction(agency.tenant) as conn:
        return [found for found in await simulator.check(conn, agency.tenant)
                if found.startswith(rule)]


async def tamper(agency: Agency, sql: str, **values) -> None:
    """Change a row behind the system's back, the way a bug would."""
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text(sql), values)


async def test_i9_is_quiet_while_cases_and_shifts_agree(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    await agency.says(agency.spare[0], BUT)
    await give_up(agency)
    await agency.act(owner.take_over, agency.spare[5])

    assert await broken(agency, "I9") == []


async def test_i9_catches_an_open_case_about_a_shift_that_is_settled(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    await agency.says(agency.spare[0], BUT)
    await give_up(agency)

    await tamper(agency, "UPDATE shifts SET status = 'completed' WHERE id = :s",
                 s=agency.shift)

    found = await broken(agency, "I9")
    assert len(found) == 2, found            # the uncovered case and the yes-but case
    assert any("uncovered" in line for line in found)
    assert any("condition" in line for line in found)


async def test_i9_catches_an_escalated_shift_nobody_was_told_about(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    await give_up(agency)

    await tamper(agency, "UPDATE cases SET status = 'closed', closed_at = opened_at "
                         "WHERE kind = 'uncovered_shift'")

    assert len(await broken(agency, "I9")) == 1


async def test_i9_catches_a_held_chat_with_no_case(agency: Agency) -> None:
    await agency.act(owner.take_over, agency.spare[0])

    await tamper(agency, "UPDATE cases SET status = 'closed', closed_at = opened_at "
                         "WHERE kind = 'chat'")

    assert len(await broken(agency, "I9")) == 1


async def test_i10_is_quiet_when_only_the_owner_wrote_to_a_held_chat(agency: Agency) -> None:
    person = agency.spare[0]
    await agency.says(agency.meena, CANCEL)        # the agent sends them an offer first
    case_id = await agency.act(owner.take_over, person)
    await agency.act(owner.write, person, "Namaste, ek minute baat karni hai.", "console-10")
    await agency.says(person, YES)                 # arrives while held: kept, not read
    await agency.worker().run_until_idle()
    await agency.act(owner.done, case_id)
    await agency.says(person, "Namaste")           # after the hand-back the agent answers
    await agency.worker().run_until_idle()

    assert await broken(agency, "I10") == []


async def test_i10_catches_an_agent_message_sent_to_a_held_chat(agency: Agency) -> None:
    person = agency.spare[0]
    await agency.act(owner.take_over, person)
    await agency.act(owner.write, person, "Namaste", "console-11")
    await agency.worker().run_until_idle()

    # The same message, but as if the agent had written it.
    await tamper(agency, "UPDATE messages SET by_owner = false WHERE by_owner")

    found = await broken(agency, "I10")
    assert len(found) == 1 and "sent" in found[0]


async def test_i10_catches_a_message_acted_on_although_it_arrived_in_a_held_chat(
    agency: Agency,
) -> None:
    person = agency.spare[0]
    case_id = await agency.act(owner.take_over, person)
    await agency.says(person, YES)
    await agency.act(owner.done, case_id)

    await tamper(agency, "UPDATE messages SET status = 'processed' WHERE status = 'held'")

    found = await broken(agency, "I10")
    assert len(found) == 1 and "acted on" in found[0]


async def test_a_reply_on_its_way_out_as_the_owner_takes_over_waits_and_is_cancelled(
    agency: Agency,
) -> None:
    """Rule 17 at the last instant. The takeover has begun but is not saved yet
    when the worker picks up a reply to send. The send must wait for the
    takeover to finish and then see it, not slip out in the gap."""
    person = agency.spare[0]
    async with agency.db.transaction(agency.tenant) as conn:
        await gateway.notify(conn, agency.tenant, person, "Namaste", reason="A queued reply")

    async with agency.db.transaction(agency.tenant) as conn:
        await owner.take_over(conn, agency.tenant, person)       # begun, not yet saved
        sending = asyncio.create_task(agency.worker().run_until_idle())
        await asyncio.sleep(0.3)
        assert not sending.done(), "the send waits for the takeover to finish"
    await sending

    async with agency.db.transaction(agency.tenant) as conn:
        statuses = (await conn.execute(text(
            "SELECT status FROM messages WHERE direction = 'out' AND NOT by_owner"
        ))).scalars().all()
    assert statuses == ["cancelled"]
    assert await broken(agency, "I10") == []
