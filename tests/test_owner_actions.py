"""Spec 004, sections 3.2 and 3.3: what the owner can do about a shift.

Checks 35 to 42 and 49. Every action here is called the way the API calls it:
one transaction, and a refusal changes nothing.

The shift starts three hours after START. `uncovered` leaves the clock a little
after +45 minutes, with the shift escalated and nobody having answered.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import events, owner, shift_monitor
from kinshift.db import Database
from tests.agency import BUT, CANCEL, COMING, NO, YES, Agency, build_agency

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)
HOUR = 3600


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def uncovered(agency: Agency):
    """Meena cancels and nobody answers before the deadline."""
    await agency.says(agency.meena, CANCEL)
    await agency.worker().run_until_idle(advance_clock=True)
    [case] = await agency.cases()
    assert (await agency.shift_row()).status == "escalated"
    return case


async def condition(agency: Agency, person: UUID):
    """Meena cancels and `person` says "yes, but"."""
    await agency.says(agency.meena, CANCEL)
    await agency.says(person, YES, BUT)
    [case] = await agency.cases(kind="condition")
    return case


async def _refusal(agency: Agency, action, *args) -> str | None:
    """Run an owner action; return the sentence it was refused with, or None."""
    try:
        await agency.act(action, *args)
    except owner.Refused as refused:
        return str(refused)
    return None


async def _says_yes(agency: Agency, offer: UUID, person: UUID, told: list[str]) -> None:
    """A caregiver's yes being saved, as the worker does after reading it."""
    async def reply(template: str, reason: str, **values: str) -> None:
        told.append(template)
    async with agency.db.transaction(agency.tenant) as conn:
        await shift_monitor.accept_offer(conn, agency.tenant, offer, person, reply)


async def timers(agency: Agency, person: UUID) -> set[str]:
    rows = await agency.all(
        "SELECT kind FROM jobs WHERE tenant_id = :t AND status = 'queued' "
        "AND payload->>'caregiver_id' = :p", t=agency.tenant, p=str(person))
    return {row.kind for row in rows}


# --- an uncovered shift --------------------------------------------------------


async def test_check_35_search_again_starts_a_new_search_and_closes_the_case(
    agency: Agency,
) -> None:
    case = await uncovered(agency)

    await agency.act(owner.search_again, case.id)

    shift = await agency.shift_row()
    assert (shift.status, shift.search_wave) == ("searching", 1)
    assert await agency.cases() == []
    [closed] = await agency.cases("closed")
    assert closed.id == case.id and "searched again" in closed.outcome
    asked = {p for p, (_, status) in (await agency.offers()).items() if status == "sent"}
    assert asked == set(agency.spare[:3]), "nobody answered last time, so they are asked again"
    assert "phir se" in (await agency.sent_to(agency.spare[0]))[-1]
    assert len(await agency.events("owner.search_again")) == 1

    await agency.says(agency.spare[0], YES)
    assert (await agency.shift_row()).status == "confirmed"


async def test_check_35_with_nobody_left_to_ask_the_shift_is_escalated_again(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=3)
    await agency.says(agency.meena, CANCEL)
    for person in agency.spare:
        await agency.says(person, NO)
    [first] = await agency.cases()

    await agency.act(owner.search_again, first.id)

    shift = await agency.shift_row()
    assert (shift.status, shift.escalation_reason) == (
        "escalated", "Nobody suitable is free to ask")
    [second] = await agency.cases()
    assert second.id != first.id and second.reason == "Nobody suitable is free to ask"


async def test_check_36_assign_confirms_tells_everyone_and_sets_timers(agency: Agency) -> None:
    case = await uncovered(agency)
    chosen = agency.spare[4]

    await agency.act(owner.assign, case.id, chosen)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", chosen)
    assert "coordinator ne aapko" in (await agency.sent_to(chosen))[-1]
    assert "Spare 4" in (await agency.sent_to(agency.family))[-1]
    assert not any(status == "sent" for _, status in (await agency.offers()).values())
    assert await agency.cases() == []
    assert "Spare 4" in (await agency.cases("closed"))[0].outcome
    assert await timers(agency, chosen) == {
        "shift_reminder", "shift_confirm_deadline", "shift_no_show", "shift_end"}
    [confirmed] = await agency.events("shift.confirmed")
    assert confirmed.reason == "Assigned by the owner"


async def test_check_36_an_assigned_caregiver_is_reminded_and_must_confirm_like_anyone(
    agency: Agency,
) -> None:
    case = await uncovered(agency)
    chosen = agency.spare[4]
    await agency.act(owner.assign, case.id, chosen)
    await agency.worker().run_until_idle()
    before = len(await agency.sent_to(chosen))

    async def at(hours: float) -> None:
        now = (await agency.one("SELECT tenant_now(:t) AS now", t=agency.tenant)).now
        await agency.advance(hours * HOUR - (now - START).total_seconds())
        await agency.worker().run_until_idle()

    await at(1)                                    # two hours before the start
    assert len(await agency.sent_to(chosen)) == before + 1, "the reminder"
    await agency.says(chosen, COMING)
    await at(2.1)                                  # past the confirmation deadline

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", chosen), "they confirmed in time"


async def _handed_to_the_owner(db: Database, tenant: UUID) -> tuple[Agency, object]:
    """Meena's shift has its timers, as every real shift does. She cancels,
    nobody answers, and the search runs out of time at 12:45."""
    agency = await build_agency(db, tenant, START, timers=True)
    await agency.says(agency.meena, CANCEL)
    await agency.advance(46 * 60)
    await agency.worker().run_until_idle()
    [case] = await agency.cases()
    return agency, case


async def _at(agency: Agency, hours: float) -> None:
    """Move the clock to this many hours after noon and run what fell due."""
    now = (await agency.one("SELECT tenant_now(:t) AS now", t=agency.tenant)).now
    await agency.advance(hours * HOUR - (now - START).total_seconds())
    await agency.worker().run_until_idle()


async def test_found_by_the_simulator_a_caregiver_assigned_back_to_her_own_shift_is_reminded_once(
    db: Database, tenant: UUID
) -> None:
    """Simulated owner, seeds 24, 29 and 57 (rule I8). The owner gave a shift
    back to the caregiver who had cancelled it. Her timers from the first
    booking were still waiting, and a timer only asked "is this still her
    shift?". It was hers again, so the old reminder and the new one both went."""
    agency, case = await _handed_to_the_owner(db, tenant)

    await agency.act(owner.assign, case.id, agency.meena)     # they settled it by phone
    await _at(agency, 1.01)                                   # two hours before the start

    assert len(await agency.events("shift.reminder_sent")) == 1
    reminders = [body for body in await agency.sent_to(agency.meena) if "yaad dila" in body]
    assert len(reminders) == 1, "one booking, one reminder"


async def test_found_by_the_simulator_an_old_timer_does_not_cut_short_the_time_to_travel(
    db: Database, tenant: UUID
) -> None:
    """The same fault, with a worse result. Assigned five minutes after the
    start, she has 45 minutes to get there. Her first booking's no-show timer,
    set for fifteen minutes after the start, must not count against her."""
    agency, case = await _handed_to_the_owner(db, tenant)
    await _at(agency, 3 + 5 / 60)                             # 3:05 pm; it started at 3:00

    await agency.act(owner.assign, case.id, agency.meena)
    await _at(agency, 3 + 20 / 60)                            # the old timer's moment

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", agency.meena), "still travelling"

    await _at(agency, 3 + 55 / 60)                            # 45 minutes after she was assigned
    shift = await agency.shift_row()
    assert shift.caregiver_id is None and shift.opened_because == "no_show", (
        "the timer of this booking still does its job")


async def test_check_37_assign_is_refused_for_someone_with_a_shift_too_close(
    agency: Agency,
) -> None:
    case = await uncovered(agency)
    busy = agency.spare[4]
    # Their other shift starts four hours after this one ends: less than 8 hours' rest.
    await agency.add_shift(START + timedelta(hours=3 + 12 + 4), busy)
    events_before = len(await agency.events())

    with pytest.raises(owner.Refused, match="8 hours"):
        await agency.act(owner.assign, case.id, busy)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("escalated", None)
    assert [c.id for c in await agency.cases()] == [case.id]
    assert len(await agency.events()) == events_before, "a refusal changes nothing"


async def test_check_38_close_as_unfilled_tells_the_family_and_closes_the_case(
    agency: Agency,
) -> None:
    case = await uncovered(agency)

    await agency.act(owner.close_unfilled, case.id)

    assert (await agency.shift_row()).status == "unfilled"
    assert "intezaam nahi kar paaye" in (await agency.sent_to(agency.family))[-1]
    assert await agency.cases() == []
    assert len(await agency.events("shift.unfilled")) == 1


async def test_check_39_the_owner_and_a_caregiver_take_the_same_shift_at_once(
    db: Database, tenant: UUID
) -> None:
    """The owner accepts one caregiver's "yes, but" at the moment another
    caregiver's plain yes is being saved. Whoever gets the shift's lock first
    has it; the other is refused or told, and nobody is confirmed twice."""
    agency = await build_agency(db, tenant, START, spares=4)
    with_condition, eager = agency.spare[0], agency.spare[1]
    winners = set()
    for round_number in range(8):
        shift = await agency.add_shift(START + timedelta(days=3 + 2 * round_number), None)
        async with db.transaction(tenant) as conn:
            await conn.execute(text("UPDATE shifts SET status = 'open' WHERE id = :s"),
                               {"s": shift})
            await shift_monitor.start_search(conn, tenant, shift)
        await agency.says(with_condition, YES, BUT)
        [case] = await agency.cases(kind="condition")
        offer = (await agency.one(
            "SELECT id FROM offers WHERE shift_id = :s AND caregiver_id = :p",
            s=shift, p=eager)).id
        told: list[str] = []
        _, refusal = await asyncio.gather(
            _says_yes(agency, offer, eager, told), _refusal(agency, owner.accept, case.id))

        holder = (await agency.shift_row(shift)).caregiver_id
        accepted = await agency.all(
            "SELECT caregiver_id FROM offers WHERE shift_id = :s AND status = 'accepted'",
            s=shift)
        assert [row.caregiver_id for row in accepted] == [holder], f"round {round_number}"
        if holder == eager:
            assert refusal is not None and told == ["confirmed"], f"round {round_number}"
            assert "bhar gayi" in (await agency.sent_to(with_condition))[-1]
        else:
            assert holder == with_condition and refusal is None, f"round {round_number}"
            assert "bhar gayi" in (await agency.sent_to(eager))[-1]
        assert await agency.cases() == [], f"round {round_number}: no case left about it"
        winners.add(holder)
    # Not asserted: which of them wins. Both orders are correct.


async def test_check_39_two_assignments_at_once_leave_one_caregiver_on_the_shift(
    agency: Agency,
) -> None:
    case = await uncovered(agency)

    refusals = await asyncio.gather(
        _refusal(agency, owner.assign, case.id, agency.spare[4]),
        _refusal(agency, owner.assign, case.id, agency.spare[5]))

    assert sum(r is None for r in refusals) == 1, refusals
    winner = agency.spare[4] if refusals[0] is None else agency.spare[5]
    assert (await agency.shift_row()).caregiver_id == winner
    assert len(await agency.events("shift.confirmed")) == 1


async def test_check_39_one_caregiver_cannot_be_assigned_two_clashing_shifts_at_once(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=2)
    person = agency.spare[0]
    for round_number in range(6):
        starts = START + timedelta(days=3 + 2 * round_number)
        shifts = [await agency.add_shift(starts, None), await agency.add_shift(starts, None)]
        async with db.transaction(tenant) as conn:
            for shift in shifts:
                await conn.execute(text("UPDATE shifts SET status = 'open' WHERE id = :s"),
                                   {"s": shift})
                await shift_monitor.escalate(conn, tenant, shift, "Nobody is left to ask")
        cases = [c for c in await agency.cases() if c.shift_id in shifts]

        refusals = await asyncio.gather(
            _refusal(agency, owner.assign, cases[0].id, person),
            _refusal(agency, owner.assign, cases[1].id, person))
        done = [refusal is None for refusal in refusals]

        held = [s for s in shifts if (await agency.shift_row(s)).caregiver_id == person]
        assert len(held) == 1 and sum(done) == 1, f"round {round_number}: {done}"


# --- a yes, with a condition ---------------------------------------------------


async def test_check_40_accepting_a_condition_confirms_that_caregiver(agency: Agency) -> None:
    person = agency.spare[0]
    case = await condition(agency, person)
    assert (await agency.shift_row()).status == "searching"

    await agency.act(owner.accept, case.id)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", person)
    assert "aapki hai" in (await agency.sent_to(person))[-1]
    family = (await agency.sent_to(agency.family))[-1]
    assert "Spare 0" in family and "Coordinator" in family, "the details are still to confirm"
    offers = await agency.offers()
    assert offers[person][1] == "accepted"
    for other in agency.spare[1:3]:
        assert offers[other][1] == "withdrawn"
        assert "bhar gayi" in (await agency.sent_to(other))[-1]
    assert await agency.cases() == []
    assert await timers(agency, person) == {"shift_no_show", "shift_end"}


async def test_what_the_family_was_told_is_part_of_the_shifts_story(agency: Agency) -> None:
    """Seen on the console: after accepting, the owner could read that the
    shift was confirmed but not what the family had been told about it."""
    person = agency.spare[0]
    case = await condition(agency, person)
    await agency.act(owner.accept, case.id)

    async with agency.db.transaction(agency.tenant) as conn:
        trail = await events.about(conn, agency.tenant, shift_id=agency.shift)
    told = [e for e in trail if e.type == "message.queued"]
    assert [e.reason for e in told] == ["Telling the family who is coming"]
    assert told[0].data["body"] == (await agency.sent_to(agency.family))[-1]


async def test_check_40_accepting_on_an_escalated_shift_closes_both_cases(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=3)
    person = agency.spare[0]
    case = await condition(agency, person)
    for other in agency.spare[1:]:
        await agency.says(other, NO)
    assert (await agency.shift_row()).status == "escalated"
    assert {c.kind for c in await agency.cases()} == {"condition", "uncovered_shift"}, (
        "the condition stays open: it may be the owner's best option")

    await agency.act(owner.accept, case.id)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", person)
    assert await agency.cases() == []


async def test_check_41_turning_a_condition_down_confirms_nobody_and_leaves_the_search(
    agency: Agency,
) -> None:
    person = agency.spare[0]
    case = await condition(agency, person)
    offers_before = await agency.offers()

    await agency.act(owner.turn_down, case.id)

    assert "shart par nahi" in (await agency.sent_to(person))[-1]
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("searching", None)
    assert await agency.offers() == offers_before
    assert await agency.cases() == []

    await agency.says(agency.spare[1], YES)       # the search carries on as before
    assert (await agency.shift_row()).caregiver_id == agency.spare[1]


async def test_check_42_someone_else_confirmed_first_closes_the_condition_case(
    agency: Agency,
) -> None:
    person = agency.spare[0]
    case = await condition(agency, person)

    await agency.says(agency.spare[1], YES)

    assert await agency.cases() == []
    [closed] = await agency.cases("closed")
    assert closed.id == case.id and "Someone else" in closed.outcome
    assert "bhar gayi" in (await agency.sent_to(person))[-1], "they are told it is gone"

    with pytest.raises(owner.Refused, match="already closed"):
        await agency.act(owner.accept, case.id)
    assert (await agency.shift_row()).caregiver_id == agency.spare[1]


async def test_check_42_closing_the_shift_as_unfilled_closes_the_condition_case_too(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=3)
    person = agency.spare[0]
    await condition(agency, person)
    for other in agency.spare[1:]:
        await agency.says(other, NO)
    [uncovered_case] = await agency.cases(kind="uncovered_shift")

    await agency.act(owner.close_unfilled, uncovered_case.id)

    assert await agency.cases() == []
    assert "zaroorat nahi" in (await agency.sent_to(person))[-1]


# --- screens that are out of date ----------------------------------------------


async def test_check_49_an_action_on_a_closed_case_is_refused_and_changes_nothing(
    agency: Agency,
) -> None:
    case = await uncovered(agency)
    await agency.act(owner.assign, case.id, agency.spare[4])
    await agency.worker().run_until_idle()
    events_before = len(await agency.events())

    for action, args in ((owner.search_again, ()), (owner.assign, (agency.spare[5],)),
                         (owner.close_unfilled, ())):
        with pytest.raises(owner.Refused, match="already closed"):
            await agency.act(action, case.id, *args)

    assert (await agency.shift_row()).caregiver_id == agency.spare[4]
    assert len(await agency.events()) == events_before


async def test_check_49_an_action_on_a_shift_that_has_ended_is_refused(agency: Agency) -> None:
    case = await uncovered(agency)
    await agency.advance(16 * HOUR)               # the shift's twelve hours are over

    for action, args in ((owner.search_again, ()), (owner.assign, (agency.spare[4],))):
        with pytest.raises(owner.Refused, match="already ended"):
            await agency.act(action, case.id, *args)

    assert (await agency.shift_row()).status == "escalated"
    assert [c.id for c in await agency.cases()] == [case.id]


async def test_check_49_the_wrong_kind_of_action_for_a_case_is_refused(agency: Agency) -> None:
    case = await condition(agency, agency.spare[0])

    with pytest.raises(owner.Refused):
        await agency.act(owner.search_again, case.id)
    with pytest.raises(owner.Refused):
        await agency.act(owner.done, case.id)

    assert [c.id for c in await agency.cases()] == [case.id]
