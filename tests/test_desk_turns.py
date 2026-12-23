"""Spec 005, sections 3.4 to 3.7: a whole turn, saved.

The deciding function has its own table of cases (test_desk_moves.py). These
tests are about what a turn saves, sends and hands over, and about two things
happening at the same moment. Checks 78 to 88.
"""

import asyncio
import contextvars
from datetime import datetime
from uuid import UUID
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from kinshift import owner
from kinshift.db import Database
from kinshift.templates import render
from tests.agency import BOOM, GARBAGE, Agency
from tests.desk import (
    ALL,
    ANY,
    AREA,
    CHEAPER,
    COMPLAINT,
    DAY_AFTER,
    ELSEWHERE,
    FALLEN,
    FIRST,
    HELLO,
    HUH,
    MEDICINE,
    NIGHT,
    SECOND,
    TOMORROW,
    build_desk,
    enquiries_of,
    enquiry_of,
    new_family,
    says,
    understood,
)

INDIA = ZoneInfo("Asia/Kolkata")
SIX = datetime(2026, 1, 5, 18, 0, tzinfo=INDIA)
HALF_PAST_SIX = datetime(2026, 1, 5, 18, 30, tzinfo=INDIA)
NINE_NEXT_DAY = datetime(2026, 1, 6, 9, 0, tzinfo=INDIA)
TIMES = ("desk_offer_times", {"first": "5 Jan, 6:00 pm", "second": "5 Jan, 6:30 pm"})
WAITING = render("coordinator_will_reply", "hinglish")


@pytest.fixture
async def agency(db: Database, tenant: UUID) -> Agency:
    return await build_desk(db, tenant)


async def choosing(agency: Agency) -> UUID:
    """A new family who has given everything and been offered 6:00 and 6:30."""
    family = await new_family(agency)
    await agency.says(family, ALL)
    await agency.says(family, ANY)
    assert (await enquiry_of(agency, family)).stage == "choosing"
    return family


# --- check 78: from the first message to a booked callback ---------------------


async def test_check_78_a_family_is_asked_quoted_offered_two_times_and_booked(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    for said in (HELLO, NIGHT, AREA, TOMORROW, "Papa ke liye", ANY, SECOND):
        await agency.says(family, said)

    assert await agency.sent_to(family) == [
        says("desk_hello", "desk_ask_hours"),
        says(("desk_price_night", {"amount": "₹1,000"}), "desk_ask_area"),
        says("desk_ask_start"),
        says("desk_ask_who"),
        says("desk_ask_preference"),
        says(TIMES),
        says(("desk_booked", {"when": "5 Jan, 6:30 pm"})),
    ]
    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.callback_at) == ("booked", HALF_PAST_SIX)
    assert enquiry.details == {"hours": "night", "area": "Sector 21", "start": "2026-01-06",
                               "who": "father", "preference": "any"}
    assert (enquiry.price_told, enquiry.price_hours) == (1000, "night")


# --- check 79: two families, one time ------------------------------------------


async def test_check_79_two_families_pick_the_same_time_and_one_has_it(agency: Agency) -> None:
    for _ in range(5):
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(text("DELETE FROM enquiries"))
        first, second = await choosing(agency), await choosing(agency)
        await agency.say(first, FIRST)
        await agency.say(second, FIRST)
        await agency.advance(5)
        await asyncio.gather(agency.worker().run_until_idle(), agency.worker().run_until_idle())

        both = [await enquiry_of(agency, first), await enquiry_of(agency, second)]
        assert sorted(e.stage for e in both) == ["booked", "choosing"]
        [has_it] = [e for e in both if e.stage == "booked"]
        [told] = [e for e in both if e.stage == "choosing"]
        assert has_it.callback_at == SIX
        assert told.offered == [HALF_PAST_SIX.isoformat(), NINE_NEXT_DAY.isoformat()]
        assert (await agency.sent_to(told.person_id))[-1] == says(
            "desk_time_gone",
            ("desk_offer_times", {"first": "5 Jan, 6:30 pm", "second": "6 Jan, 9:00 am"}))


async def test_check_79_a_time_taken_in_the_moment_between_deciding_and_saving(
    agency: Agency,
) -> None:
    """The other booking is not saved yet, so this family's turn cannot see it
    when it decides. The database's own rule (R25) catches it."""
    family, other = await choosing(agency), await new_family(agency)
    await agency.say(family, FIRST)
    await agency.advance(5)

    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(
            text("INSERT INTO enquiries (tenant_id, person_id, stage, callback_at, opened_at) "
                 "VALUES (:t, :p, 'booked', :six, tenant_now(:t))"),
            {"t": agency.tenant, "p": other, "six": SIX})
        # A fresh context: a task normally inherits this one, where a
        # transaction is open, and the reader rightly refuses to be called then.
        turn = asyncio.create_task(agency.worker().run_until_idle(),
                                   context=contextvars.Context())
        await asyncio.sleep(0.5)
        assert not turn.done(), "the booking should be waiting for the other one to finish"
    await turn

    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.callback_at) == ("choosing", None)
    assert enquiry.offered == [HALF_PAST_SIX.isoformat(), NINE_NEXT_DAY.isoformat()]
    assert (await agency.sent_to(family))[-1].startswith(render("desk_time_gone", "hinglish"))


async def test_check_79_the_database_refuses_two_enquiries_at_one_callback_time(
    agency: Agency,
) -> None:
    first, second = await new_family(agency), await new_family(agency)
    book = text("INSERT INTO enquiries (tenant_id, person_id, stage, callback_at, opened_at) "
                "VALUES (:t, :p, 'booked', :six, tenant_now(:t))")
    async with agency.db.transaction(agency.tenant) as conn:
        await conn.execute(book, {"t": agency.tenant, "p": first, "six": SIX})

    with pytest.raises(Exception, match="enquiries_one_per_callback"):
        async with agency.db.transaction(agency.tenant) as conn:
            await conn.execute(book, {"t": agency.tenant, "p": second, "six": SIX})


# --- check 80: not served ------------------------------------------------------


async def test_check_80_an_area_that_is_not_served_is_told_and_closed(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, ELSEWHERE)

    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.outcome) == ("closed", "not_served")
    assert enquiry.closed_at is not None
    last = (await agency.sent_to(family))[-1]
    assert last.startswith("Maaf kijiye") and "Sector 45" in last and "?" not in last
    [closed] = await agency.events("enquiry.closed")
    assert closed.reason == "The area is not one the agency serves"
    assert await agency.cases() == [], "nothing is waiting for the owner"


# --- check 81: after a booking -------------------------------------------------


async def test_check_81_a_new_start_date_after_booking_is_saved_and_the_callback_stays(
    agency: Agency,
) -> None:
    family = await choosing(agency)
    await agency.says(family, FIRST)
    await agency.says(family, DAY_AFTER)

    enquiry = await enquiry_of(agency, family)
    assert enquiry.details["start"] == "2026-01-07"
    assert (enquiry.stage, enquiry.callback_at) == ("booked", SIX)
    assert (await agency.sent_to(family))[-1] == says(("desk_noted", {"when": "5 Jan, 6:00 pm"}))


# --- check 82: emergencies -----------------------------------------------------


@pytest.mark.parametrize("said", [
    FALLEN,                                  # the stand-in model says nothing about it
    f"{FALLEN} {BOOM}",                      # the model is down
    f"{FALLEN} {GARBAGE}",                   # the model answers nonsense
    "Papa gir gaye the, ab attendant chahiye",
    "She is not breathing properly",
    "माँ बेहोश हो गई हैं",
])
async def test_check_82_emergency_wording_is_caught_by_code_whatever_the_reader_does(
    agency: Agency, said: str
) -> None:
    family = await new_family(agency)
    await agency.says(family, said)

    assert await agency.sent_to(family) == [says("desk_emergency")]
    [case] = await agency.cases(kind="chat")
    assert (case.person_id, case.reason) == (family, "Emergency wording in an enquiry")
    assert case.notes[0]["messages"] == [said]
    assert (await enquiry_of(agency, family)).stage == "handed_over"
    assert agency.desk.calls == [], "no reader is asked once code has seen an emergency"


async def test_check_82_an_emergency_part_way_through_stops_the_questions(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, NIGHT, FALLEN)

    assert (await agency.sent_to(family))[-1] == says("desk_emergency")
    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.asked) == ("handed_over", None)


# --- check 83: the other hand-overs --------------------------------------------


@pytest.mark.parametrize("said,sentence,reason", [
    (MEDICINE, "desk_medical", "A medical question"),
    (CHEAPER, "desk_price_talk", "Asked for a different price"),
    (COMPLAINT, "coordinator_will_reply", "A complaint"),
])
async def test_check_83_each_hand_over_says_its_sentence_and_opens_a_case(
    agency: Agency, said: str, sentence: str, reason: str
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, NIGHT)
    await agency.says(family, said)

    assert (await agency.sent_to(family))[-1] == says(sentence)
    [case] = await agency.cases(kind="chat")
    assert (case.reason, case.notes[0]["messages"]) == (reason, [said])
    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.details) == ("handed_over", {"hours": "night"})
    [handed] = await agency.events("enquiry.handed_over")
    assert handed.reason == reason


async def test_check_75_with_no_rate_for_the_hours_no_price_is_told(
    db: Database, tenant: UUID
) -> None:
    agency = await build_desk(db, tenant, rate_card={"day": 900})
    family = await new_family(agency)
    await agency.says(family, NIGHT)

    assert await agency.sent_to(family) == [WAITING]
    [case] = await agency.cases(kind="chat")
    assert case.reason == "No rate for the hours asked"
    assert await agency.events("enquiry.quoted") == []
    assert (await enquiry_of(agency, family)).price_told is None


# --- check 84: after a hand-over -----------------------------------------------


async def test_check_84_after_a_hand_over_a_message_goes_to_the_case_and_nothing_is_asked(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, MEDICINE)
    await agency.says(family, NIGHT)
    await agency.says(family, AREA)

    # Said once: the second "we have your message" came within a minute.
    assert await agency.sent_to(family) == [says("desk_medical"), WAITING]
    [case] = await agency.cases(kind="chat")
    assert [note["messages"] for note in case.notes] == [[MEDICINE], [NIGHT], [AREA]]
    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.details) == ("handed_over", {})
    assert len(agency.desk.calls) == 1, "nothing is read once a person has the enquiry"

    await agency.advance(61)
    await agency.says(family, TOMORROW)
    assert await agency.sent_to(family) == [says("desk_medical"), WAITING, WAITING]


# --- check 85: unclear twice ---------------------------------------------------


async def test_check_85_still_unclear_after_one_clarifying_question_is_handed_over(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, HUH)
    await agency.says(family, GARBAGE)

    assert await agency.sent_to(family) == [
        says("desk_hello", "desk_ask_hours"), says("desk_again", "desk_ask_hours"), WAITING]
    [case] = await agency.cases(kind="chat")
    assert case.reason == "A reply was still unclear after one clarifying question"
    assert (await enquiry_of(agency, family)).stage == "handed_over"


async def test_a_reader_that_is_down_hands_the_enquiry_to_the_owner(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.say(family, BOOM)                   # the reader fails every time
    for _ in range(8):                               # let every retry happen
        await agency.advance(120)
        await agency.worker().run_until_idle()

    assert (await agency.sent_to(family))[-1] == WAITING
    [case] = await agency.cases(kind="chat")
    assert case.reason == "A message could not be read after several attempts"
    assert (await enquiry_of(agency, family)).stage == "handed_over"


# --- check 86: the owner holds the chat ----------------------------------------


async def test_check_86_while_the_owner_holds_the_chat_nothing_is_read_saved_or_sent(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.act(owner.take_over, family)
    before = (await agency.sent_to(family), len(agency.desk.calls))

    await agency.says(family, NIGHT)

    assert (await agency.sent_to(family), len(agency.desk.calls)) == before
    enquiry = await enquiry_of(agency, family)
    assert (enquiry.stage, enquiry.details, enquiry.asked) == ("collecting", {}, "hours")


async def test_check_86_a_takeover_while_the_message_is_being_read(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)

    class TakenOverWhileReading:
        uses_model = True

        async def read_enquiry(self, messages: list[str], context: dict) -> str:
            await agency.act(owner.take_over, family)
            return understood(messages, context)

    agency.desk = TakenOverWhileReading()
    await agency.says(family, NIGHT)

    assert await agency.sent_to(family) == [says("desk_hello", "desk_ask_hours")]
    assert (await enquiry_of(agency, family)).details == {}


# --- check 87: the owner closes it while the message is being read --------------


async def test_check_87_the_answer_is_decided_from_the_enquiry_as_it_is_under_the_lock(
    agency: Agency,
) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, NIGHT)
    old = await enquiry_of(agency, family)

    class ClosedWhileReading:
        uses_model = True

        async def read_enquiry(self, messages: list[str], context: dict) -> str:
            assert context["asked"] == "area"
            await agency.act(owner.close_enquiry, old.id, "lost")
            return understood(messages, context)

    agency.desk = ClosedWhileReading()
    await agency.says(family, AREA)

    closed, new = await enquiries_of(agency, family)
    # The closed enquiry was not touched: it still has only what it had.
    assert (closed.stage, closed.outcome, closed.details) == ("closed", "lost", {"hours": "night"})
    # The message opened a new one, and the answer is the one that fits it:
    # the area is kept, and the first thing missing there is the hours.
    assert (new.stage, new.details, new.asked) == ("collecting", {"area": "Sector 21"}, "hours")
    assert (await agency.sent_to(family))[-1] == says("desk_hello", "desk_ask_hours")


# --- check 88: the timeline ----------------------------------------------------


async def test_check_88_every_step_is_on_the_timeline_with_its_reason(agency: Agency) -> None:
    family = await new_family(agency)
    for said in (ALL, ANY, FIRST):
        await agency.says(family, said)
    enquiry = await enquiry_of(agency, family)

    steps = [event for event in await agency.events() if event.type.startswith("enquiry.")]
    assert [step.type for step in steps] == [
        "enquiry.opened", "enquiry.updated", "enquiry.quoted", "enquiry.updated",
        "enquiry.times_offered", "enquiry.booked"]
    assert all(step.reason for step in steps)
    assert all(step.data["person_id"] == str(family) for step in steps)
    quoted = steps[2]
    assert quoted.reason == "Told the price from the rate card"
    assert quoted.data == {"person_id": str(family), "hours": "night", "amount": 1000,
                           "line": "Night, 12 hours: ₹1,000 a day"}
    assert steps[1].data["learned"] == {"hours": "night", "area": "Sector 21",
                                        "start": "2026-01-06", "who": "father"}
    assert steps[5].data["callback_at"] == SIX.isoformat()

    subjects = await agency.all(
        "SELECT DISTINCT subject_type, subject_id FROM events WHERE type LIKE 'enquiry.%'")
    assert [(row.subject_type, row.subject_id) for row in subjects] == [
        ("enquiry", str(enquiry.id))]


async def test_check_88_each_reply_carries_the_reason_it_was_sent(agency: Agency) -> None:
    family = await new_family(agency)
    await agency.says(family, HELLO)
    await agency.says(family, NIGHT)

    queued = [event.reason for event in await agency.events("message.queued")]
    assert queued == ["Asked for the hours, the first detail still missing",
                      "Asked for the area, the first detail still missing"]


async def test_a_language_is_taken_from_a_message_of_three_words_or_more(agency: Agency) -> None:
    family = await new_family(agency)

    class English:
        uses_model = True

        async def read_enquiry(self, messages: list[str], context: dict) -> str:
            return '{"language": "english"}'

    agency.desk = English()
    await agency.says(family, "Hello")
    assert await agency.sent_to(family) == [says("desk_hello", "desk_ask_hours")]

    await agency.says(family, "I need some help")
    assert (await agency.sent_to(family))[-1] == says(
        "desk_again", "desk_ask_hours", language="english")
