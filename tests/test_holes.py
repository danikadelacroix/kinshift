"""Spec 001, section 6: the holes found when week 2 was reviewed.

Each test reproduces one hole. They were written, and seen failing, before the fix.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import handlers, shift_monitor
from kinshift.db import Database
from kinshift.llm import RuleBasedReader
from kinshift.worker import Worker
from tests.agency import BOOM, CANCEL, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def test_check_18_a_replacement_who_cancels_is_replaced_again(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    first = agency.spare[0]
    await agency.says(first, YES)
    assert (await agency.shift_row()).caregiver_id == first

    await agency.says(first, CANCEL)

    offers = await agency.offers()
    assert offers[first][1] == "cancelled"
    # Amended by spec 004, section 3.5: someone who never got to answer the
    # first time is asked again; the two who gave the shift up are not.
    second = agency.spare[1]
    assert offers[second][1] == "sent"
    assert agency.meena not in offers, "the caregiver who cancelled in the first place"

    await agency.says(second, YES)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", second)


async def test_check_18_a_timer_from_the_first_search_does_not_cut_the_second_short(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)          # first search: deadline at 45 minutes
    await agency.advance(40 * 60)
    await agency.worker().run_until_idle()
    await agency.says(agency.spare[0], YES)
    await agency.says(agency.spare[0], CANCEL)       # second search starts at about 40 minutes

    await agency.advance(6 * 60)                     # the first search's deadline passes
    await agency.worker().run_until_idle()

    assert (await agency.shift_row()).status == "searching"


async def test_check_19_one_caregiver_cannot_take_two_clashing_shifts(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=4)
    person = agency.spare[0]
    for round_number in range(6):
        starts = START + timedelta(days=3 + round_number)
        shifts = [await agency.add_shift(starts, None), await agency.add_shift(starts, None)]
        offer_ids = []
        async with db.transaction(tenant) as conn:
            for shift in shifts:
                await conn.execute(
                    text("UPDATE shifts SET status = 'open' WHERE id = :s"), {"s": shift})
                await shift_monitor.start_search(conn, tenant, shift)
                offer_ids.append((await conn.execute(
                    text("SELECT id FROM offers WHERE shift_id = :s AND caregiver_id = :p"),
                    {"s": shift, "p": person})).scalar_one())

        async def accept(offer_id: UUID) -> None:
            async with db.transaction(tenant) as conn:
                async def reply(*args, **kwargs) -> None:
                    return None
                await shift_monitor.accept_offer(conn, tenant, offer_id, person, reply)

        await asyncio.gather(accept(offer_ids[0]), accept(offer_ids[1]))

        held = [s for s in shifts if (await agency.shift_row(s)).caregiver_id == person]
        assert len(held) == 1, f"round {round_number}: confirmed for {len(held)} clashing shifts"


async def test_check_20_a_chat_that_cannot_be_read_is_not_left_in_silence(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    person = agency.spare[0]

    await agency.say(person, f"{YES} {BOOM}")        # the reader fails every time
    for _ in range(8):                               # let every retry happen
        await agency.advance(120)
        await agency.worker().run_until_idle()

    assert "Coordinator" in (await agency.sent_to(person))[-1]
    assert len(await agency.events("job.failed")) == 1
    notified = await agency.events("owner.notified")
    assert len(notified) == 1 and "could not be read" in notified[0].reason


async def test_check_20_a_search_timer_that_keeps_failing_escalates_the_shift(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)

    async def broken(conn, job) -> None:
        raise RuntimeError("timer handler is broken")

    plain, staged, on_failure = handlers.build(agency.reader)
    plain["search_deadline"] = broken
    worker = Worker(agency.db, plain, staged=staged, on_failure=on_failure,
                    only_tenant=agency.tenant)
    await worker.run_until_idle(advance_clock=True)

    shift = await agency.shift_row()
    assert shift.status == "escalated" and "failed" in shift.escalation_reason


async def test_check_21_already_filled_is_only_said_while_it_is_still_relevant(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    late = agency.spare[1]
    await agency.says(agency.spare[0], YES)

    await agency.says(late, YES)
    assert "bhar gayi" in (await agency.sent_to(late))[-1]

    # A day passes, with its timers going off in order as they would on a real
    # day: the replacement never arrives, a second search asks `late` again
    # (spec 004, section 3.5), nobody answers and it ends.
    await agency.worker().run_until_idle(advance_clock=True)
    await agency.advance(24 * 3600)
    await agency.says(late, "meri salary kab aayegi")
    assert "Coordinator" in (await agency.sent_to(late))[-1]


async def test_check_22_a_phone_number_in_a_message_does_not_reach_the_reader(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)

    await agency.says(agency.spare[0], "Haan, mujhe 98765 43210 par call karna")

    seen = " ".join(agency.reader.calls[-1][0])
    assert "98765" not in seen and "43210" not in seen
    assert "Haan" in seen, "the rest of the message is passed as typed"


async def test_check_23_keyword_reading_does_not_use_up_the_model_limit(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START)
    agency.reader = RuleBasedReader()

    await agency.says(agency.meena, CANCEL)
    await agency.says(agency.spare[0], "Haan")

    assert (await agency.shift_row()).status == "confirmed"
    assert (await agency.one("SELECT model_calls FROM tenants WHERE id = :t",
                             t=tenant)).model_calls == 0
