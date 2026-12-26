"""Spec 010, section 3.3: which of a caregiver's messages belong to the report.

One chat can hold an offer, a reminder and a report question at once. A
question about a shift comes first, and words about a shift stay the shift
monitor's. Checks 232 to 236.
"""

from datetime import timedelta
from uuid import UUID

import pytest
from sqlalchemy import text

from kinshift import coordinator, gateway, owner, shift_monitor
from kinshift.db import Database
from kinshift.llm import RuleBasedReader
from tests.agency import CANCEL, COMING, YES, Agency
from tests.care import ENDS, RAISED, START, TASKS, USUAL, answers, at, care_agency, report, visit

WILL_REPLY = "Aapka message mil gaya hai. Coordinator aapse jald baat karenge."


async def new_for(agency: Agency, person: UUID, *bodies: str) -> list[str]:
    before = len(await agency.sent_to(person))
    await agency.says(person, *bodies)
    return (await agency.sent_to(person))[before:]


async def untouched(agency: Agency) -> None:
    """The report is exactly as it was when its first question was asked."""
    still = await report(agency)
    assert (still.state, still.asked, still.asked_twice) == ("open", "usual", False)
    assert await answers(agency) == {}
    assert await agency.cases(kind="care") == []
    assert len(await agency.events("report.asked")) == 1


async def another_shift(agency: Agency, hours: float, caregiver: UUID) -> UUID:
    return await agency.add_shift(START + timedelta(hours=hours), caregiver)


async def test_check_232_with_an_offer_waiting_haan_accepts_the_offer(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant, spares=1)
    await visit(agency)
    other = await another_shift(agency, 40, agency.spare[0])
    await agency.says(agency.spare[0], CANCEL)
    assert (await agency.offers(other))[agency.meena][1] == "sent"

    said = await new_for(agency, agency.meena, YES)

    shift = await agency.shift_row(other)
    assert (shift.status, shift.caregiver_id) == ("confirmed", agency.meena)
    assert len(said) == 1 and said[0].startswith("Dhanyavaad Meena ji")
    await untouched(agency)
    # And with nothing about a shift waiting any more, the same word is the report's.
    assert await new_for(agency, agency.meena, YES) == [TASKS]


async def test_check_261_a_simulated_answer_whose_report_just_closed_touches_no_offer(
        db: Database, tenant: UUID, monkeypatch: pytest.MonkeyPatch) -> None:
    """A simulated report answer is about its report and about no shift. If
    the report closed while the answer was being read, the words go to the
    owner as a message with nothing open, and the offer waiting in the same
    chat is neither answered nor asked about: a report message must leave
    every shift's own steps as they were (check 261). (Found by a deliberate
    break, 26 Dec 2026: the fall-back was only ever tested with a stand-in.)"""
    agency = await care_agency(db, tenant, spares=1)
    await visit(agency)
    other = await another_shift(agency, 40, agency.spare[0])
    await agency.says(agency.spare[0], CANCEL)
    assert (await agency.offers(other))[agency.meena][1] == "sent"
    opened = await report(agency)
    look = coordinator.look

    async def look_and_then_the_report_closes(conn, tenant_id, person_id):
        seen = await look(conn, tenant_id, person_id)
        async with db.transaction(tenant) as elsewhere:
            await coordinator.close_report(elsewhere, tenant, opened.id)
        return seen

    monkeypatch.setattr(coordinator, "look", look_and_then_the_report_closes)
    steps = [step.type for step in await agency.events() if step.type.startswith("offer.")]
    sent = len(await agency.sent_to(agency.meena))

    async with db.transaction(tenant) as conn:
        await gateway.receive(conn, gateway.Inbound(
            tenant_id=tenant, person_id=agency.meena, channel="sim",
            external_conversation_id=str(agency.meena), external_message_id="sim-report-late",
            body="Haan",
            sim={"kind": "report", "answer": "yes", "question": "usual",
                 "shift_id": str(agency.shift)}))
    await agency.deliver()

    assert (await report(agency)).state == "finished" and await answers(agency) == {
        "usual": "not_answered", "tasks": "not_answered", "more": "not_answered"}
    assert (await agency.offers(other))[agency.meena][1] == "sent"
    assert [step.type for step in await agency.events()
            if step.type.startswith("offer.")] == steps
    assert (await agency.sent_to(agency.meena))[sent:] == [WILL_REPLY]
    (chat,) = await agency.cases(kind="chat")
    assert chat.notes[-1]["messages"] == ["Haan"]


async def test_check_232_an_offer_that_closed_after_the_question_gets_the_filled_reply(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant, spares=2)
    await visit(agency)
    other = await another_shift(agency, 40, agency.spare[0])
    await agency.says(agency.spare[0], CANCEL)
    await agency.says(agency.spare[1], YES)
    assert (await agency.offers(other))[agency.meena][1] == "withdrawn"
    # She was told it was filled when it was; a minute on, a late yes is told again.
    await agency.advance(120)

    said = await new_for(agency, agency.meena, YES)

    assert len(said) == 1 and "bhar gayi hai" in said[0]
    await untouched(agency)


async def test_check_232_an_offer_that_closed_before_the_question_is_not_in_the_way(
        db: Database, tenant: UUID) -> None:
    """Found while building: a late yes is answered "already filled" for
    twelve hours after an offer closes. An offer older than the report's
    question must not swallow the answers to it for that long."""
    agency = await care_agency(db, tenant, spares=2)
    await visit(agency)
    await another_shift(agency, 40, agency.spare[0])
    await agency.says(agency.spare[0], CANCEL)
    await agency.says(agency.spare[1], YES)
    # The coordinator speaks after that offer came and went.
    async with db.transaction(tenant) as conn:
        await conn.execute(text("UPDATE shift_reports SET said_at = tenant_now(:t) "
                                "+ interval '1 second'"), {"t": tenant})

    assert await new_for(agency, agency.meena, YES) == [TASKS]


async def test_check_232_an_unconfirmed_reminder_comes_before_an_open_care_case(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)
    await agency.says(agency.meena, "Nahi")
    (case,) = await agency.cases(kind="care")
    later = await another_shift(agency, 24, agency.meena)
    async with db.transaction(tenant) as conn:
        await shift_monitor.schedule_shift_timers(conn, tenant, later)
    await at(agency, 22)
    assert (await agency.shift_row(later)).reminded_at is not None

    await agency.says(agency.meena, COMING)

    assert (await agency.shift_row(later)).confirmed_at is not None
    (still,) = await agency.cases(kind="care")
    assert still.notes == case.notes, "her yes to the reminder is not a note on the case"


async def test_check_233_nahi_answers_the_report_and_cancels_nothing(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    # The reader the app has with no key: with nothing else open it takes any
    # "no" as cancelling the caregiver's next shift.
    agency.reader = RuleBasedReader()
    await visit(agency)
    tomorrow = await another_shift(agency, 30, agency.meena)

    assert await new_for(agency, agency.meena, "Nahi") == [RAISED]

    shift = await agency.shift_row(tomorrow)
    assert (shift.status, shift.caregiver_id) == ("scheduled", agency.meena)
    assert await answers(agency) == {"usual": "no"}
    assert len(await agency.cases(kind="care")) == 1
    assert await agency.events("shift.cancelled") == []


async def test_check_234_cannot_come_cancels_the_shift_and_the_question_stands(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    agency.reader = RuleBasedReader()
    await visit(agency)
    tomorrow = await another_shift(agency, 30, agency.meena)

    said = await new_for(agency, agency.meena, "Kal nahi aa paungi")

    shift = await agency.shift_row(tomorrow)
    assert shift.cancelled_by == agency.meena and shift.status != "scheduled"
    assert USUAL not in said and RAISED not in said
    await untouched(agency)


async def test_check_234_cannot_come_beside_an_answer_does_both(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    agency.reader = RuleBasedReader()
    await visit(agency)
    tomorrow = await another_shift(agency, 30, agency.meena)

    said = await new_for(agency, agency.meena, "Haan sab theek", "Kal nahi aa paungi")

    assert (await agency.shift_row(tomorrow)).cancelled_by == agency.meena
    assert await answers(agency) == {"usual": "yes"}
    assert said[-1] == TASKS
    assert await agency.cases(kind="care") == []


@pytest.mark.parametrize("reports", [True, False], ids=["reports on", "reports off"])
@pytest.mark.parametrize("words", ["Pahunch gayi", "Nikal rahi hoon"])
async def test_check_235_arrived_and_leaving_are_handled_as_they_are_today(
        db: Database, tenant: UUID, words: str, reports: bool) -> None:
    agency = await care_agency(db, tenant, reports=reports)
    agency.reader = RuleBasedReader()
    await visit(agency)
    tomorrow = await another_shift(agency, 30, agency.meena)

    said = await new_for(agency, agency.meena, words)

    # The same sentence with reports on as with them off: that is "as today".
    expected = {"Pahunch gayi": "shift shuru hone mein abhi time hai",
                "Nikal rahi hoon": WILL_REPLY}[words]
    assert len(said) == 1 and expected in said[0], said
    assert (await agency.shift_row(tomorrow)).status == "scheduled"
    if reports:
        await untouched(agency)


async def test_check_236_while_the_owner_holds_the_chat_nothing_is_read_asked_or_sent(
        db: Database, tenant: UUID) -> None:
    agency = await care_agency(db, tenant)
    await visit(agency)
    await agency.act(owner.take_over, agency.meena)

    assert await new_for(agency, agency.meena, "Nahi") == []

    still = await report(agency)
    assert (still.state, still.asked) == ("open", "usual")
    assert await answers(agency) == {} and await agency.cases(kind="care") == []
    held = await agency.one(
        "SELECT m.status FROM messages m JOIN conversations c ON c.id = m.conversation_id "
        "WHERE c.person_id = :p AND m.direction = 'in' ORDER BY m.id DESC LIMIT 1",
        p=agency.meena)
    assert held.status == "held"
    # The owner has her words on the chat's own case, and the report closes on time.
    (chat,) = await agency.cases(kind="chat")
    assert chat.notes[-1]["messages"] == ["Nahi"]
    await at(agency, ENDS + 6)
    assert (await report(agency)).state == "finished"
    assert await answers(agency) == {
        "usual": "not_answered", "tasks": "not_answered", "more": "not_answered"}


async def test_check_236_a_report_that_opens_while_the_chat_is_held_asks_nothing(
        db: Database, tenant: UUID) -> None:
    from tests.care import arrive

    agency = await care_agency(db, tenant)
    await arrive(agency)
    await agency.act(owner.take_over, agency.meena)
    before = len(await agency.sent_to(agency.meena))

    await at(agency, ENDS)

    assert (await report(agency)).state == "open", "the booking still has its report"
    assert (await agency.sent_to(agency.meena))[before:] == []
    assert await agency.events("report.asked") == []
