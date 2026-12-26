"""Spec 002, sections 3.1 to 3.3: reminders, confirmation, arrival and no-shows.

The shift starts three hours after START and lasts twelve hours, so:
reminder at +1h, confirmation deadline at +2h, no-show check at +3h15, end at +15h.
"""

from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import seed, shift_monitor, simulator
from kinshift.db import Database
from kinshift.interpreter import interpret
from kinshift.llm import RuleBasedReader
from kinshift.router import OpenItem
from tests.agency import ARRIVED, CANCEL, COMING, LEAVING, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
HOUR = 3600


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START, timers=True)


async def at(agency: Agency, hours: float) -> None:
    """Move the clock to `hours` after START and run whatever is due."""
    now = (await agency.one("SELECT tenant_now(:t) AS now", t=agency.tenant)).now
    await agency.advance(hours * HOUR - (now - START).total_seconds())
    await agency.worker().run_until_idle()


async def test_check_1_the_caregiver_is_reminded_two_hours_before(agency: Agency) -> None:
    await at(agency, 0.9)
    assert await agency.sent_to(agency.meena) == []

    await at(agency, 1)

    assert len(await agency.sent_to(agency.meena)) == 1
    assert (await agency.shift_row()).reminded_at is not None


async def test_check_2_a_confirmed_reminder_starts_no_search(agency: Agency) -> None:
    await at(agency, 1)
    await agency.says(agency.meena, COMING)
    assert (await agency.shift_row()).confirmed_at is not None

    await at(agency, 2.1)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("scheduled", agency.meena)
    assert await agency.offers() == {}


async def test_check_3_silence_until_an_hour_before_starts_a_search(agency: Agency) -> None:
    await at(agency, 2)

    shift = await agency.shift_row()
    assert (shift.status, shift.opened_because) == ("searching", "no_confirmation")
    assert len(await agency.offers()) == 3
    opened = await agency.events("shift.opened")
    assert len(opened) == 1 and "did not confirm" in opened[0].reason
    assert len(await agency.sent_to(agency.meena)) == 2, "the reminder, then 'being covered'"


async def test_check_4_confirming_during_the_search_gives_the_shift_back(agency: Agency) -> None:
    await at(agency, 2)
    asked = list(await agency.offers())

    await agency.says(agency.meena, COMING)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("scheduled", agency.meena)
    assert {status for _, status in (await agency.offers()).values()} == {"withdrawn"}
    assert len(await agency.sent_to(asked[0])) == 2, "the offer, then 'no longer needed'"

    await at(agency, 3.5)  # and she is still expected to arrive
    assert (await agency.shift_row()).opened_because == "no_show"


async def test_check_4_arriving_during_the_search_gives_the_shift_back(agency: Agency) -> None:
    await at(agency, 2.8)

    await agency.says(agency.meena, ARRIVED)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("checked_in", agency.meena)
    assert {status for _, status in (await agency.offers()).values()} == {"withdrawn"}


async def test_check_5_turning_up_after_a_replacement_was_confirmed_displaces_nobody(
    agency: Agency,
) -> None:
    await at(agency, 2)
    replacement = next(iter(await agency.offers()))
    await agency.says(replacement, YES)

    await at(agency, 2.8)
    await agency.says(agency.meena, ARRIVED)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", replacement)
    assert "kisi aur" in (await agency.sent_to(agency.meena))[-1], "told it has been covered"
    assert any("already covered" in e.reason for e in await agency.events("owner.notified"))


async def test_check_6_pahunch_gayi_checks_the_caregiver_in(agency: Agency) -> None:
    await at(agency, 1)
    await agency.says(agency.meena, COMING)
    await at(agency, 2.9)

    await agency.says(agency.meena, ARRIVED)

    shift = await agency.shift_row()
    assert shift.status == "checked_in" and shift.checked_in_at is not None
    await at(agency, 3.5)
    assert (await agency.shift_row()).status == "checked_in", "the no-show timer does nothing"


async def test_a_check_in_hours_early_is_not_accepted(agency: Agency) -> None:
    await at(agency, 1)
    await agency.says(agency.meena, ARRIVED)
    assert (await agency.shift_row()).status == "scheduled"


async def test_check_7_a_no_show_starts_a_search_and_tells_the_family_at_once(
    agency: Agency,
) -> None:
    await at(agency, 1)
    await agency.says(agency.meena, COMING)

    await at(agency, 3.25)

    shift = await agency.shift_row()
    assert (shift.status, shift.opened_because) == ("searching", "no_show")
    assert 29 * 60 < shift.deadline_in <= 30 * 60, "a thirty-minute deadline"
    assert len(await agency.sent_to(agency.family)) == 1, "told now, not only once it is settled"
    assert "had not arrived" in (await agency.events("shift.opened"))[0].reason

    await agency.worker().run_until_idle(advance_clock=True)  # nobody replies
    assert (await agency.shift_row()).status == "escalated"


async def test_check_8_checking_out_completes_the_shift(agency: Agency) -> None:
    await at(agency, 2.9)
    await agency.says(agency.meena, COMING)
    await agency.says(agency.meena, ARRIVED)

    await agency.says(agency.meena, LEAVING)

    shift = await agency.shift_row()
    assert shift.status == "completed" and shift.checked_out_at is not None


async def test_check_8_the_end_time_completes_a_shift_nobody_checked_out_of(
    agency: Agency,
) -> None:
    await at(agency, 1)
    await agency.says(agency.meena, COMING)
    await at(agency, 2.9)
    await agency.says(agency.meena, ARRIVED)

    await at(agency, 15)

    assert (await agency.shift_row()).status == "completed"


async def test_check_9_a_timer_for_someone_no_longer_on_the_shift_does_nothing(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)
    replacement = agency.spare[0]
    await agency.says(replacement, YES)

    await at(agency, 2.5)  # Meena's reminder and confirmation timers both pass

    assert len(await agency.sent_to(agency.meena)) == 1, "only the cancellation was acknowledged"
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", replacement)
    assert await agency.events("shift.opened") == []


async def test_check_10_a_replacement_gets_their_own_no_show_timer(agency: Agency) -> None:
    await agency.says(agency.meena, CANCEL)
    replacement = agency.spare[0]
    await agency.says(replacement, YES)

    await at(agency, 3.25)  # the replacement never arrives either

    shift = await agency.shift_row()
    assert (shift.status, shift.opened_because) == ("searching", "no_show")
    assert (await agency.offers())[replacement][1] == "cancelled"


async def test_check_11_haan_with_an_offer_and_an_unanswered_reminder_is_unclear() -> None:
    offer = OpenItem("offer", UUID(int=1), UUID(int=2), "offer: night shift, 6 Jan, 8:00 pm")
    reminder = OpenItem("own_shift", UUID(int=3), None,
                        "your shift (reminder not yet answered): day shift, 5 Jan, 8:30 pm")

    both = await interpret(RuleBasedReader(), ["Haan"], [offer, reminder])
    only_reminder = await interpret(RuleBasedReader(), ["Haan"], [reminder])
    only_offer = await interpret(RuleBasedReader(), ["Haan"], [offer])

    assert both.intent == "unclear"
    assert (only_reminder.intent, only_offer.intent) == ("confirm", "accept")


async def test_found_by_the_simulator_a_shift_is_not_given_back_if_it_now_clashes(
    agency: Agency,
) -> None:
    """While her shift was being covered, she took another one right next to it.
    Turning up for the first must not leave her holding both."""
    await at(agency, 2)                                         # her shift is being covered
    await agency.add_shift(START + __import__("datetime").timedelta(hours=4), agency.meena)

    await agency.says(agency.meena, COMING)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("searching", None)
    assert any("another shift" in e.reason for e in await agency.events("owner.notified"))


async def test_found_by_the_simulator_a_late_replacement_is_given_time_to_travel(
    agency: Agency,
) -> None:
    """Confirmed after the shift had already started, the replacement was being
    declared a no-show within the same minute."""
    await at(agency, 1)
    await agency.says(agency.meena, COMING)
    await at(agency, 3.25)                              # Meena does not arrive
    replacement = next(iter(await agency.offers()))
    await agency.says(replacement, YES)

    await at(agency, 3.6)                               # twenty minutes later
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", replacement)

    await at(agency, 4.2)                               # still not there after 45 minutes
    assert len(await agency.events("shift.opened")) == 2


async def _timers_made(db: Database, tenant: UUID, after: int = 0) -> list[tuple]:
    """Every job made for a shift since job `after`, oldest first: its kind,
    the booked caregiver's phone and the shift's start. Jobs due at the same
    moment run in this order."""
    async with db.transaction(tenant) as conn:
        rows = await conn.execute(
            text("SELECT j.kind, p.phone, s.starts_at FROM jobs j "
                 "JOIN shifts s ON s.id = CAST(j.payload->>'shift_id' AS uuid) "
                 "JOIN people p ON p.id = s.caregiver_id "
                 "WHERE j.tenant_id = :t AND j.id > :after ORDER BY j.id"),
            {"t": tenant, "after": after})
        return [tuple(row) for row in rows]


async def test_found_by_the_simulator_timers_are_set_in_one_order_wherever_the_rows_sit(
        db: Database, tenant: UUID) -> None:
    """Found on 24 Dec 2026 by running 300 simulated agencies on a busy
    machine: two of them came out differently. Jobs due at the same moment
    run in the order they were made, and the timers for a whole agency were
    made in whatever order the database handed back its shifts. That is the
    order the rows sit in, and the database moves rows when it reuses space."""
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || CAST(:more AS jsonb) WHERE id = :t"),
            {"t": tenant, "more": '{"simulate_replies": true}'})
    async with db.transaction(tenant) as conn:
        await seed.seed_demo_agency(conn, tenant, caregivers=14, clients=6, days=2)
        await shift_monitor.schedule_shift_timers(conn, tenant)
    as_seeded = await _timers_made(db, tenant)
    assert len({kind for kind, _, _ in as_seeded}) == 5, "the four timers and the arrival"

    # Take every shift out and put the same rows back, last first: the same
    # shifts, now sitting in the table (and in its indexes) the other way round.
    async with db.transaction(tenant) as conn:
        last = (await conn.execute(text("SELECT max(id) FROM jobs"))).scalar_one()
        moved = await conn.execute(
            text("WITH gone AS (DELETE FROM shifts RETURNING *) "
                 "INSERT INTO shifts SELECT gone.* FROM gone "
                 "JOIN people p ON p.id = gone.caregiver_id "
                 "ORDER BY gone.starts_at DESC, p.phone DESC"))
        assert moved.rowcount == 12
        await shift_monitor.schedule_shift_timers(conn, tenant)

    again = await _timers_made(db, tenant, after=last)
    assert again == as_seeded
    arrivals = [(start, phone) for kind, phone, start in again if kind == "sim_say"]
    assert arrivals == sorted(arrivals), "by the shift's start, then the caregiver's phone"


async def test_found_by_the_simulator_arrived_said_twice_is_acknowledged_once_in_a_minute(
    agency: Agency,
) -> None:
    """Rule I8 broke once, in seed 1273 with three workers on 26 Dec 2026: a
    caregiver was told twice within a minute that her attendance was marked.
    It did not happen again in 1,248 more runs, so how her "arrived" came to
    be answered twice there is not known. This is the plain way to the same
    two messages: "arrived" written twice, a few seconds apart, and read as
    two batches."""
    await at(agency, 3)
    await agency.says(agency.meena, ARRIVED)
    told = await agency.sent_to(agency.meena)
    assert (await agency.shift_row()).status == "checked_in"

    await agency.says(agency.meena, ARRIVED)             # a few seconds later

    assert await agency.sent_to(agency.meena) == told
    assert (await agency.shift_row()).status == "checked_in"
    async with agency.db.transaction(agency.tenant) as conn:
        broken = await simulator.check(conn, agency.tenant)
    assert not [rule for rule in broken if rule.startswith("I8")]

    # The rule is about a minute. Later, the same words are answered again.
    await agency.advance(120)
    await agency.says(agency.meena, ARRIVED)
    assert await agency.sent_to(agency.meena) == [*told, told[-1]]


@pytest.mark.parametrize("hours, words", [(1.5, COMING), (0.5, ARRIVED)],
                         ids=["coming, after the reminder", "arrived, hours too early"])
async def test_the_other_acknowledgements_are_not_repeated_within_a_minute_either(
    agency: Agency, hours: float, words: str,
) -> None:
    """The same shape as the one the simulator found, seen by reading the code:
    "coming" said twice, and "arrived" said twice long before the shift."""
    await at(agency, hours)
    await agency.says(agency.meena, words)
    told = await agency.sent_to(agency.meena)

    await agency.says(agency.meena, words)               # a few seconds later

    assert await agency.sent_to(agency.meena) == told
