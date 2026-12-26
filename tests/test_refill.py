"""Spec 001: the shift monitor refills a cancelled shift.

Each test is named after the acceptance check it covers.
"""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import gateway, shift_monitor, simulator, spend, tenants
from kinshift.db import Database, from_json
from kinshift.llm import ScriptedReader
from kinshift.templates import render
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


# --- a limit and a caregiver (spec 007, section 3.3; replaces check 13) ---------------------


async def _cap(db: Database, tenant: UUID, calls: int) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            text("UPDATE tenants SET settings = settings || :cap WHERE id = :t"),
            {"cap": f'{{"model_call_cap": {calls}}}', "t": tenant})


async def test_check_144_past_the_sandboxs_cap_keywords_read_a_caregivers_reply(
    db: Database, tenant: UUID,
) -> None:
    """A limit used to give the reply to the owner: "the coordinator will
    reply", and a shift left searching. With no key at all the same "Haan"
    is read by keywords and confirms. A limit must not be worse than no key."""
    await _cap(db, tenant, 1)
    agency = await build_agency(db, tenant, START)
    await cancelled(agency)  # uses the one allowed call
    assert len(agency.reader.calls) == 1

    await agency.says(agency.spare[0], YES)

    assert len(agency.reader.calls) == 1, "no model was asked past the cap"
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", agency.spare[0])
    assert await agency.events("owner.notified") == []
    assert await agency.cases() == []
    assert await agency.events("job.failed") == []


async def test_check_145_with_the_days_cap_spent_keywords_read_a_caregivers_reply(
    db: Database, tenant: UUID,
) -> None:
    agency = await build_agency(db, tenant, START)
    agency.budget = spend.Budget(daily_cap=1)
    await cancelled(agency)  # the day's one call

    await agency.says(agency.spare[0], YES)

    assert len(agency.reader.calls) == 1
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", agency.spare[0])
    [said] = await agency.events("model.limit_reached")
    assert from_json(said.data)["cap"] == spend.SITE
    assert await agency.events("owner.notified") == []


async def test_check_145_a_provider_at_its_limit_and_keywords_read_a_caregivers_reply(
    db: Database, tenant: UUID,
) -> None:
    """A refusal for rate is a limit, not a failure (spec 006, section 7): the
    model is asked once, keywords read the same reply at once, and the job is
    not tried again."""
    def refuses(messages: list[str], items: list[str]) -> str:
        raise TooMany()

    agency = await build_agency(db, tenant, START)
    await cancelled(agency)
    agency.reader = ScriptedReader(refuses)

    await agency.says(agency.spare[0], YES)

    assert len(agency.reader.calls) == 1, "asked once, not again"
    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", agency.spare[0])
    [said] = await agency.events("model.limit_reached")
    assert from_json(said.data)["cap"] == spend.PROVIDER
    assert await agency.events("owner.notified") == []
    assert await agency.events("job.failed") == []


async def test_check_146_the_timeline_says_which_limit_it_was_once(
    db: Database, tenant: UUID,
) -> None:
    await _cap(db, tenant, 1)
    agency = await build_agency(db, tenant, START)
    await cancelled(agency)

    # Two replies past the cap. Keywords cannot read the first, so it gets
    # the one clarifying question, as an unclear reply always has.
    await agency.says(agency.spare[0], HUH)
    await agency.says(agency.spare[0], YES)

    [said] = await agency.events("model.limit_reached")
    assert from_json(said.data)["cap"] == spend.SANDBOX and "keywords" in said.reason
    assert (await agency.shift_row()).status == "confirmed"
    assert len(agency.reader.calls) == 1


async def test_check_147_a_reader_that_fails_for_another_reason_is_still_tried_again(
    db: Database, tenant: UUID,
) -> None:
    """Only a limit makes keywords read. A reader that is down is a failure:
    the job is tried again, and keywords do not quietly take over."""
    def down(messages: list[str], items: list[str]) -> str:
        raise RuntimeError("the provider is down")

    agency = await build_agency(db, tenant, START)
    await cancelled(agency)
    agency.reader = ScriptedReader(down)

    await agency.says(agency.spare[0], YES)

    assert (await agency.shift_row()).status == "searching", "keywords did not take over"
    assert await agency.events("model.limit_reached") == []
    assert len(agency.reader.calls) >= 1


async def test_check_147_a_simulated_reply_costs_no_call_and_meets_no_limit(
    db: Database, tenant: UUID,
) -> None:
    """A simulated person's message carries what it means, so no reader is
    asked. It must not count against a cap either, or a sandbox's own
    simulated caregivers would use up the visitor's sixty calls."""
    await _cap(db, tenant, 1)
    agency = await build_agency(db, tenant, START)
    await cancelled(agency)  # uses the one allowed call
    used = (await agency.one("SELECT model_calls FROM tenants WHERE id = :t", t=tenant))[0]

    async with db.transaction(tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=tenant, person_id=agency.spare[0], channel="sim",
            external_conversation_id=str(agency.spare[0]), external_message_id="sim-1",
            body=YES, sim={"intent": "accept", "shift_id": str(agency.shift)}))
    await agency.deliver()

    shift = await agency.shift_row()
    assert (shift.status, shift.caregiver_id) == ("confirmed", agency.spare[0])
    assert (await agency.one("SELECT model_calls FROM tenants WHERE id = :t", t=tenant))[0] == used
    assert await agency.events("model.limit_reached") == [], "no limit was met: nobody was asked"
    assert len(agency.reader.calls) == 1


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
    """A caregiver with no shift, offer or reminder waiting. Until spec 010
    this test wrote as a client's family ("kal kaun aayega?"); that question
    is now answered from the roster (`tests/test_care_family.py`)."""
    nobody_waits_for = agency.spare[0]

    await agency.says(nobody_waits_for, "Hello, kal kiski shift hai?")

    assert agency.reader.calls == [], "the model is not called"
    assert await agency.sent_to(nobody_waits_for) == [
        render("coordinator_will_reply", "hinglish")]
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


@pytest.mark.parametrize("moved", [0, 1])
async def test_found_by_the_simulator_the_others_are_told_in_one_order_wherever_the_rows_sit(
    agency: Agency, moved: int,
) -> None:
    """Found on 25 Dec 2026 by comparing 300 simulated agencies event for
    event, once quietly and once with the database's clean-up running beside
    them: 20 came out with the same events in another order. When a shift is
    filled, everyone else who was asked is told at the same moment, and they
    were told in whatever order the database handed back their offers. That
    is the order the rows sit in, and the database moves rows when it reuses
    space. Messages queued at the same moment are sent in the order they were
    queued, so the order must come from what a seed fixes: the phone."""
    await cancelled(agency)
    winner, *others = list(await agency.offers())
    assert len(others) == 2, "the first wave asks three"
    for n, person in enumerate(others):
        await agency.all("UPDATE people SET phone = :phone WHERE id = :p RETURNING id",
                         phone=f"+91 00000 0000{8 + n}", p=person)
    # One of the two offers is written again, which puts its row after the
    # other's. Run once for each, so the rows sit both ways round.
    await agency.all("UPDATE offers SET wave = wave WHERE caregiver_id = :p RETURNING id",
                     p=others[moved])

    await agency.says(winner, YES)

    async with agency.db.transaction(agency.tenant) as conn:
        filled = render("filled", "hinglish", when=await shift_monitor._when(conn, agency.shift))
    told = await agency.all(
        "SELECT p.phone FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "JOIN people p ON p.id = c.person_id WHERE m.direction = 'out' "
        "AND m.body = :filled ORDER BY m.id", filled=filled)
    assert [row.phone for row in told] == ["+91 00000 00008", "+91 00000 00009"]
