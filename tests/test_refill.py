"""Spec 001: the shift monitor refills a cancelled shift.

Each test is named after the acceptance check it covers.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import shift_monitor, simulator, tenants
from kinshift.db import Database
from kinshift.llm import ScriptedReader
from tests.agency import BUT, CANCEL, GARBAGE, HUH, NO, YES, Agency, build_agency
from tests.desk import TooMany

START = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)  # 5:30 pm in India: not quiet hours


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_agency(db, tenant, START)


async def cancelled(agency: Agency) -> Agency:
    await agency.says(agency.meena, CANCEL)
    return agency


async def test_check_1_a_cancel_message_opens_the_shift_and_starts_a_search(
    agency: Agency,
) -> None:
    await agency.says(agency.meena, CANCEL)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id, shift.cancelled_by) == (
        "searching", None, agency.meena)
    assert len(await agency.sent_to(agency.meena)) == 1, "the canceller gets an acknowledgement"
    types = [e.type for e in await agency.events()]
    assert types.index("shift.cancelled") < types.index("shift.search_started")


async def test_check_2_the_canceller_and_anyone_busy_is_never_asked(agency: Agency) -> None:
    busy = agency.spare[0]  # the best-ranked spare is working an overlapping shift
    await agency.add_shift(START + timedelta(hours=4), busy)

    await cancelled(agency)
    for _ in range(3):  # run every wave
        await agency.advance(600)
        await agency.worker().run_until_idle()

    asked = set(await agency.offers())
    assert agency.meena not in asked and busy not in asked
    assert asked == set(agency.spare[1:])


async def test_check_17_nobody_is_asked_to_work_back_to_back_shifts(agency: Agency) -> None:
    # The shift runs from hour 3 to hour 15. These two do not overlap it, but
    # they leave no rest: one ends as it starts, one starts as it ends.
    before, after, rested = agency.spare[0], agency.spare[1], agency.spare[2]
    await agency.add_shift(START - timedelta(hours=9), before)
    await agency.add_shift(START + timedelta(hours=15), after)
    await agency.add_shift(START + timedelta(hours=24), rested)  # nine hours' rest: fine

    await cancelled(agency)

    asked = set(await agency.offers())
    assert before not in asked and after not in asked
    assert rested in asked


async def test_found_by_the_simulator_a_shift_just_finished_also_counts_for_rest(
    agency: Agency,
) -> None:
    tired = agency.spare[0]
    finished = await agency.add_shift(START - timedelta(hours=10), tired)  # ends in two hours
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(text("UPDATE shifts SET status = 'completed' WHERE id = :s"),
                           {"s": finished})

    await cancelled(agency)

    assert tired not in await agency.offers()


async def test_check_3_waves_ask_three_then_five_and_earlier_offers_stay_open(
    agency: Agency,
) -> None:
    await cancelled(agency)
    assert await agency.offers() == {p: (1, "sent") for p in agency.spare[:3]}

    await agency.advance(599)
    await agency.worker().run_until_idle()
    assert len(await agency.offers()) == 3, "wave 2 waits the full ten minutes"

    await agency.advance(1)
    await agency.worker().run_until_idle()
    offers = await agency.offers()
    assert {p for p, (wave, _) in offers.items() if wave == 2} == set(agency.spare[3:8])
    assert all(status == "sent" for _, status in offers.values())


async def test_check_4_the_first_yes_is_confirmed(agency: Agency) -> None:
    await cancelled(agency)
    winner = agency.spare[1]

    await agency.says(winner, YES)

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", winner)
    assert (await agency.offers())[winner] == (1, "accepted")


async def test_check_5_two_yeses_at_the_same_moment_confirm_exactly_one(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=3)
    first, second = agency.spare[0], agency.spare[1]

    for round_number in range(8):
        shift = await agency.add_shift(START + timedelta(days=2 + round_number), None)
        async with db.transaction(tenant) as conn:
            await conn.execute(text("UPDATE shifts SET status = 'open' WHERE id = :s"),
                               {"s": shift})
            await shift_monitor.start_search(conn, tenant, shift)
        await agency.worker().run_until_idle()

        await agency.say(first, YES)
        await agency.say(second, YES)
        await agency.advance(5)
        await asyncio.gather(agency.worker().run_until_idle(), agency.worker().run_until_idle())
        await agency.worker().run_until_idle()

        row = await agency.shift_row(shift)
        statuses = sorted(status for _, status in (await agency.offers(shift)).values())
        assert row.status == "confirmed" and row.caregiver_id in (first, second)
        assert statuses == ["accepted", "withdrawn", "withdrawn"], f"round {round_number}"

    told_filled = [m for m in await agency.sent_to(first) + await agency.sent_to(second)
                   if "bhar gayi" in m]
    assert len(told_filled) == 8, "every loser was told the shift is filled"


async def test_check_6_the_family_is_told_and_other_offers_are_withdrawn(
    agency: Agency,
) -> None:
    await cancelled(agency)
    winner, others = agency.spare[0], agency.spare[1:3]
    assert await agency.sent_to(agency.family) == [], "nothing is said until it is definite"

    await agency.says(winner, YES)

    offers = await agency.offers()
    assert [offers[p][1] for p in others] == ["withdrawn", "withdrawn"]
    for person in others:
        assert "bhar gayi" in (await agency.sent_to(person))[-1]
    family_messages = await agency.sent_to(agency.family)
    assert len(family_messages) == 1 and "Spare 0" in family_messages[0]
    assert len(await agency.sent_to(winner)) == 2, "the offer, then the confirmation"


async def test_check_7_yes_but_is_one_conditional_reply_and_confirms_nobody(
    agency: Agency,
) -> None:
    await cancelled(agency)
    person = agency.spare[0]

    await agency.says(person, YES, BUT)

    assert agency.reader.calls[-1][0] == [YES, BUT], "both messages were read together"
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("searching", None)
    assert (await agency.offers())[person][1] == "conditional"
    notified = await agency.events("owner.notified")
    assert len(notified) == 1 and "condition" in notified[0].reason


async def test_check_8_unclear_gets_one_question_then_goes_to_the_owner(
    agency: Agency,
) -> None:
    await cancelled(agency)
    person = agency.spare[0]

    await agency.says(person, HUH)
    assert len(await agency.sent_to(person)) == 2, "the offer, then one clarifying question"
    assert await agency.events("owner.notified") == []

    await agency.says(person, HUH)
    assert len(await agency.events("owner.notified")) == 1
    assert (await agency.offers())[person][1] == "sent", "the offer itself is untouched"


async def test_check_9_when_time_runs_out_the_shift_is_escalated(agency: Agency) -> None:
    await cancelled(agency)

    await agency.worker().run_until_idle(advance_clock=True)  # nobody ever replies

    shift = await agency.shift_row()
    assert shift.status == "escalated" and "deadline" in shift.escalation_reason
    assert {status for _, status in (await agency.offers()).values()} == {"expired"}
    assert (await agency.events("shift.escalated"))[0].reason == shift.escalation_reason
    assert len(await agency.sent_to(agency.spare[0])) == 2, "the offer, then 'no longer needed'"


async def test_check_9_with_nobody_to_ask_the_shift_is_escalated_at_once(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=0)

    await agency.says(agency.meena, CANCEL)

    shift = await agency.shift_row()
    assert shift.status == "escalated" and "Nobody suitable" in shift.escalation_reason


async def test_check_9_when_everyone_asked_declines_the_shift_is_escalated(
    db: Database, tenant: UUID
) -> None:
    agency = await build_agency(db, tenant, START, spares=2)
    await cancelled(agency)

    await agency.says(agency.spare[0], NO)
    assert (await agency.shift_row()).status == "searching"
    await agency.says(agency.spare[1], NO)

    shift = await agency.shift_row()
    assert shift.status == "escalated" and "declined" in shift.escalation_reason


async def test_check_10_a_late_yes_confirms_nobody(agency: Agency) -> None:
    await cancelled(agency)
    winner, late = agency.spare[0], agency.spare[1]
    await agency.says(winner, YES)
    calls_before = len(agency.reader.calls)

    await agency.says(late, YES)

    assert (await agency.shift_row()).caregiver_id == winner
    assert "bhar gayi" in (await agency.sent_to(late))[-1]
    assert len(agency.reader.calls) == calls_before, "no model call was spent on it"


async def test_check_12_a_bad_form_from_the_model_is_never_acted_on(agency: Agency) -> None:
    await cancelled(agency)
    person = agency.spare[0]

    await agency.says(person, f"{YES} {GARBAGE}")

    assert (await agency.shift_row()).status == "searching"
    assert (await agency.offers())[person][1] == "sent"
    assert len(await agency.sent_to(person)) == 2, "treated as unclear: one question"


async def test_check_13_past_the_model_limit_no_call_is_made(db: Database, tenant: UUID) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || '{\"model_call_cap\": 1}' "
                 "WHERE id = :t"), {"t": tenant})
    agency = await build_agency(db, tenant, START)
    await cancelled(agency)  # uses the one allowed call
    assert len(agency.reader.calls) == 1

    await agency.says(agency.spare[0], YES)

    assert len(agency.reader.calls) == 1
    assert (await agency.shift_row()).status == "searching", "nothing was decided"
    notified = await agency.events("owner.notified")
    assert len(notified) == 1 and "limit" in notified[0].reason


async def test_a_provider_at_its_limit_is_handled_like_our_own_limit_for_a_caregiver(
    db: Database, tenant: UUID,
) -> None:
    """Spec 006, section 7: a refusal for rate is a limit, not a failure. The
    reply is not tried again for half a minute and then called unreadable."""
    def refuses(messages: list[str], items: list[str]) -> str:
        raise TooMany()

    agency = await build_agency(db, tenant, START)
    await cancelled(agency)
    agency.reader = ScriptedReader(refuses)

    await agency.says(agency.spare[0], YES)

    assert len(agency.reader.calls) == 1, "asked once, not again"
    assert (await agency.shift_row()).status == "searching", "nothing was decided"
    notified = await agency.events("owner.notified")
    assert len(notified) == 1 and "limit" in notified[0].reason
    assert await agency.events("job.failed") == []


async def test_check_14_every_step_has_a_reason_and_other_tenants_see_nothing(
    db: Database, agency: Agency
) -> None:
    await cancelled(agency)
    await agency.says(agency.spare[0], YES)

    decisions = [e for e in await agency.events()
                 if e.type.startswith(("shift.", "offer.", "owner.", "family."))]
    assert {e.type for e in decisions} >= {
        "shift.cancelled", "shift.search_started", "offer.sent", "shift.confirmed"}
    assert all(e.reason for e in decisions)

    async with db.transaction() as conn:
        other = await tenants.create(conn, name="Other", kind="test", clock_mode="manual",
                                     manual_now=START)
    async with db.transaction(other) as conn:
        for table in ("offers", "shifts", "events", "messages"):
            count = (await conn.execute(text(f"SELECT count(*) FROM {table}"))).scalar_one()
            assert count == 0, table
    async with db.transaction() as conn:
        await tenants.delete(conn, other)


async def test_check_15_someone_with_nothing_open_gets_a_neutral_reply(agency: Agency) -> None:
    await agency.says(agency.family, "Hello, kal kaun aayega?")

    assert agency.reader.calls == [], "the model is not called"
    assert len(await agency.sent_to(agency.family)) == 1
    assert len(await agency.events("owner.notified")) == 1


async def test_found_by_the_simulator_nobody_is_told_the_same_thing_twice_in_a_minute(
    agency: Agency,
) -> None:
    await cancelled(agency)
    late = agency.spare[1]
    await agency.says(agency.spare[0], YES)      # `late` is told the shift is filled
    told = len(await agency.sent_to(late))

    await agency.says(late, YES)                 # five seconds later she says yes

    assert len(await agency.sent_to(late)) == told, "not told 'filled' a second time"


async def test_found_by_the_simulator_two_offers_at_the_same_hour_can_be_told_apart(
    agency: Agency,
) -> None:
    """Two shifts starting together in the same area produced two identical
    messages, so the caregiver could not tell they were separate offers."""
    async with agency.db.transaction(agency.tenant) as conn:
        other_client = (await conn.execute(text(
            "INSERT INTO clients (tenant_id, name, pincode, prefs) VALUES "
            "(:t, 'Mrs Gupta', '122016', "
            "'{\"caregiver_gender\": \"any\", \"area\": \"Sector 21\"}')"
            " RETURNING id"), {"t": agency.tenant})).scalar_one()
        other_shift = (await conn.execute(text(
            "INSERT INTO shifts (tenant_id, client_id, starts_at, ends_at, status) "
            "SELECT tenant_id, :c, starts_at, ends_at, 'open' FROM shifts WHERE id = :s "
            "RETURNING id"), {"c": other_client, "s": agency.shift})).scalar_one()
        await shift_monitor.start_search(conn, agency.tenant, other_shift)
    await cancelled(agency)

    offers = [m for m in await agency.sent_to(agency.spare[0]) if "khaali hai" in m]
    assert len(offers) == 2 and offers[0] != offers[1]


async def test_found_by_the_simulator_two_shifts_closing_at_once_tell_a_caregiver_once(
    agency: Agency,
) -> None:
    """Two shifts that start at the same hour were closed in the same moment by
    two workers. Each told the same caregiver "that shift no longer needs
    cover", in the same words. Neither could see the other's message, because
    neither had been saved yet, so the check made while deciding let both through.

    The second decision here starts and finishes while the first is still open."""
    async with agency.db.transaction(agency.tenant) as conn:
        other_client = (await conn.execute(text(
            "INSERT INTO clients (tenant_id, name, pincode, prefs) VALUES "
            "(:t, 'Mrs Gupta', '122016', "
            "'{\"caregiver_gender\": \"any\", \"area\": \"Sector 21\"}')"
            " RETURNING id"), {"t": agency.tenant})).scalar_one()
        other_shift = (await conn.execute(text(
            "INSERT INTO shifts (tenant_id, client_id, starts_at, ends_at, status) "
            "SELECT tenant_id, :c, starts_at, ends_at, 'open' FROM shifts WHERE id = :s "
            "RETURNING id"), {"c": other_client, "s": agency.shift})).scalar_one()
        await shift_monitor.start_search(conn, agency.tenant, other_shift)
    await cancelled(agency)
    asked = agency.spare[0]
    assert (await agency.offers())[asked][1] == "sent"
    assert (await agency.offers(other_shift))[asked][1] == "sent"

    async with agency.db.transaction(agency.tenant) as first:
        await shift_monitor.escalate(first, agency.tenant, agency.shift, "Nobody is left to ask")
        async with agency.db.transaction(agency.tenant) as second:
            await shift_monitor.escalate(second, agency.tenant, other_shift,
                                         "Nobody is left to ask")
    await agency.worker().run_until_idle()

    told = await agency.all(
        "SELECT m.status FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'out' AND m.body LIKE '%zaroorat nahi%' "
        "ORDER BY m.id", p=asked)
    assert [m.status for m in told].count("sent") == 1, "the same words reached her once"
    async with agency.db.transaction(agency.tenant) as conn:
        broken = await simulator.check(conn, agency.tenant)
    assert not [rule for rule in broken if rule.startswith("I8")]


async def test_found_by_the_simulator_the_holding_reply_is_not_repeated_within_a_minute(
    agency: Agency,
) -> None:
    someone = agency.spare[5]                    # nothing is open for her
    await agency.says(someone, HUH)
    assert len(await agency.sent_to(someone)) == 1

    await agency.says(someone, HUH)              # a few seconds later

    assert len(await agency.sent_to(someone)) == 1
    assert len(await agency.events("owner.notified")) == 2, "the owner still hears about both"
