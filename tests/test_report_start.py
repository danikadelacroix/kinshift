"""Spec 010, section 3.2: where a report starts, and where it does not.

Checks 215 to 219, and 226 (a report nobody answered).
"""

import asyncio
from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from kinshift import shift_monitor, tenants
from kinshift.db import Database
from kinshift.locks import lock_person
from tests.agency import CANCEL, LEAVING, YES
from tests.care import (
    COMPLETE,
    ENDS,
    START,
    USUAL,
    answers,
    arrive,
    at,
    care_agency,
    report,
    reports,
    visit,
)


async def test_check_215_leaving_opens_one_report_and_asks_after_the_thank_you(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await arrive(agency)
    before = len(await agency.sent_to(agency.meena))
    await at(agency, ENDS - 1)

    await agency.says(agency.meena, LEAVING)

    opened = await report(agency)
    shift = await agency.one("SELECT booking FROM shifts WHERE id = :s", s=agency.shift)
    assert (opened.shift_id, opened.booking, opened.caregiver_id) == (
        agency.shift, shift.booking, agency.meena)
    assert (opened.state, opened.asked, opened.asked_twice) == ("open", "usual", False)
    assert opened.closes_at - opened.opened_at == timedelta(hours=6)
    assert (await agency.sent_to(agency.meena))[before:] == [COMPLETE, USUAL]
    (step,) = await agency.events("report.opened")
    assert step.data["shift_id"] == str(agency.shift)
    # One transaction: the shift's completion and the report share it, so the
    # two steps sit next to each other on the timeline with nothing between.
    types = [event.type for event in await agency.events()]
    completed = types.index("shift.completed")
    assert "report.opened" in types[completed:completed + 4]


async def test_check_215_with_reports_off_nothing_new_happens(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant, reports=False)
    await arrive(agency)
    before = len(await agency.sent_to(agency.meena))
    await at(agency, ENDS - 1)

    await agency.says(agency.meena, LEAVING)
    await at(agency, ENDS + 7)

    assert await reports(agency) == []
    assert (await agency.sent_to(agency.meena))[before:] == [COMPLETE]
    assert not [event for event in await agency.events() if event.type.startswith("report.")]
    assert not await agency.all("SELECT 1 FROM jobs WHERE tenant_id = :t AND kind = 'report_close'",
                                t=agency.tenant)


async def test_check_216_a_shift_completed_by_its_end_time_opens_its_report(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await arrive(agency)
    before = len(await agency.sent_to(agency.meena))

    await at(agency, ENDS)

    assert (await agency.shift_row()).status == "completed"
    opened = await report(agency)
    assert (opened.state, opened.asked, opened.caregiver_id) == ("open", "usual", agency.meena)
    # Nobody said they were leaving, so there is no thank-you: only the question.
    assert (await agency.sent_to(agency.meena))[before:] == [USUAL]


async def test_check_217_a_no_show_opens_no_report(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)

    await at(agency, ENDS + 1)  # never confirmed, never arrived, nobody took it

    assert (await agency.shift_row()).status != "completed"
    assert await reports(agency) == []


async def test_check_217_a_cancelled_shift_opens_no_report(db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant, spares=0)

    await agency.says(agency.meena, CANCEL)
    await at(agency, ENDS + 1)

    assert (await agency.shift_row()).status != "completed"
    assert await reports(agency) == []


async def test_check_217_a_shift_booked_again_has_one_report_for_who_completed_it(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await agency.says(agency.meena, CANCEL)
    first = agency.spare[0]
    await agency.says(first, YES)
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) != ("searching", agency.meena)
    assert shift.caregiver_id == first

    await at(agency, 3)
    await agency.says(first, "Pahunch gayi")
    await at(agency, ENDS)

    assert (await agency.shift_row()).status == "completed"
    opened = await report(agency)
    booking = (await agency.one("SELECT booking FROM shifts WHERE id = :s", s=agency.shift)).booking
    assert (opened.caregiver_id, opened.booking) == (first, booking)
    assert booking > 0, "the shift was booked a second time"


async def test_check_218_the_database_refuses_a_second_report_for_a_booking(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)
    opened = await report(agency)

    with pytest.raises(IntegrityError, match="shift_reports_one_per_booking"):
        async with db.transaction(tenant) as conn:
            await conn.execute(
                text("INSERT INTO shift_reports (tenant_id, shift_id, booking, caregiver_id, "
                     "state, opened_at, said_at, closes_at, ended_at) VALUES (:t, :s, :b, :p, "
                     "'finished', tenant_now(:t), tenant_now(:t), tenant_now(:t), tenant_now(:t))"),
                {"t": tenant, "s": agency.shift, "b": opened.booking, "p": agency.meena})


async def test_check_218_the_message_and_the_timer_at_the_same_moment_make_one_report(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await arrive(agency)
    # Up to the last second of the shift, then both at once: her message is
    # waiting to be read when the end-of-shift timer comes due.
    await at(agency, ENDS - 0.01)
    await agency.say(agency.meena, LEAVING)
    await agency.advance(0.01 * 3600)

    await agency.deliver()

    assert (await agency.shift_row()).status == "completed"
    assert len(await reports(agency)) == 1
    assert len(await agency.events("report.opened")) == 1
    assert (await agency.sent_to(agency.meena)).count(USUAL) == 1


async def test_check_218_completing_a_booking_twice_makes_one_report(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)
    assert len(await reports(agency)) == 1

    # The same completion arriving again must find the report and add nothing.
    from kinshift import coordinator

    async with db.transaction(tenant) as conn:
        shift = await shift_monitor.lock_shift(conn, agency.shift)
        await coordinator.open_report(conn, tenant, shift)

    assert len(await reports(agency)) == 1
    assert (await agency.sent_to(agency.meena)).count(USUAL) == 1


async def test_check_219_another_agency_sees_no_report_answer_or_care_case(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    assert len(await reports(agency)) == 1 and await answers(agency) == {"usual": "no"}
    assert len(await agency.cases(kind="care")) == 1

    async with db.transaction() as conn:
        other = await tenants.create(conn, name="Other agency", kind="test",
                                     clock_mode="manual", manual_now=START)
    try:
        async with db.transaction(other) as conn:
            for table in ("shift_reports", "shift_report_answers", "cases"):
                rows = (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
                assert rows == 0, table
    finally:
        async with db.transaction() as conn:
            await tenants.delete(conn, other)


async def test_check_226_a_report_nobody_answered_is_finished_at_its_closing_time(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await arrive(agency)
    await at(agency, ENDS)
    sent = len(await agency.sent_to(agency.meena))

    await at(agency, ENDS + 5.9)
    assert (await report(agency)).state == "open"
    await at(agency, ENDS + 6)

    closed = await report(agency)
    assert (closed.state, closed.asked, closed.case_id) == ("finished", None, None)
    assert closed.ended_at is not None
    assert await answers(agency) == {
        "usual": "not_answered", "tasks": "not_answered", "more": "not_answered"}
    assert len(await agency.sent_to(agency.meena)) == sent, "nothing is sent for silence"
    assert await agency.cases(kind="care") == []
    (step,) = await agency.events("report.finished")
    assert "closing time" in step.reason


async def test_a_caregiver_has_one_open_report_and_an_older_one_is_closed_first(
        db: Database, tenant: UUID) -> None:
    """Section 3.2: one open report for a caregiver. The database keeps it."""
    agency = await care_agency(db, tenant)
    await visit(agency)
    first = await report(agency)
    second_shift = await agency.add_shift(START + timedelta(hours=16), agency.meena)
    from kinshift import coordinator

    async with db.transaction(tenant) as conn:
        await conn.execute(text("UPDATE shifts SET status = 'completed' WHERE id = :s"),
                           {"s": second_shift})
        shift = await shift_monitor.lock_shift(conn, second_shift)
        await coordinator.open_report(conn, tenant, shift)

    older, newer = await reports(agency)
    assert older.id == first.id and older.state == "finished"
    assert (newer.shift_id, newer.state) == (second_shift, "open")
    with pytest.raises(IntegrityError, match="shift_reports_one_open_per_caregiver"):
        async with db.transaction(tenant) as conn:
            await conn.execute(text("UPDATE shift_reports SET state = 'open', ended_at = NULL, "
                                    "asked = 'usual' WHERE id = :r"), {"r": first.id})


async def test_a_visits_end_waits_for_whoever_holds_its_caregiver(
        db: Database, tenant: UUID) -> None:
    """A report is only touched while its caregiver is locked, and the one
    lock order is the person, then the shift. The timer that ends a visit
    opens its report, so it takes the caregiver first: it cannot open a new
    report while an answer to her older one is being saved."""
    agency = await care_agency(db, tenant)
    await arrive(agency)

    async with agency.db.transaction(agency.tenant) as holder:
        await lock_person(holder, agency.meena)
        ending = asyncio.create_task(at(agency, ENDS))
        finished, _ = await asyncio.wait({ending}, timeout=0.5)
        assert not finished, "it waits while the caregiver is held"
        assert (await agency.shift_row()).status == "checked_in"
        assert await reports(agency) == []
    await asyncio.wait_for(ending, timeout=10)

    assert (await agency.shift_row()).status == "completed"
    assert len(await reports(agency)) == 1
