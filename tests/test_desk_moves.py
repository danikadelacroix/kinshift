"""Spec 005, section 3.4: what the front desk does next, as a table of cases.

`front_desk.next_move` is plain code with no database in it: the enquiry as it
stands and the checked form go in, one move comes out. Checks 73 to 85.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from kinshift import front_desk
from kinshift.enquiries import Enquiry
from kinshift.front_desk import Move, free_times, next_move
from kinshift.interpreter import NOTHING, EnquiryForm

INDIA = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 1, 5, 12, 0, tzinfo=UTC)  # 5:30 pm in India
FACTS = front_desk.facts_from(front_desk.DEMO_FACTS, "Asia/Kolkata")
FOUR = {"hours": "night", "area": "Sector 21", "start": "2026-01-06", "who": "father"}
SIX, HALF_PAST_SIX = (datetime(2026, 1, 5, 18, 0, tzinfo=INDIA),
                      datetime(2026, 1, 5, 18, 30, tzinfo=INDIA))


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 1, day, hour, minute, tzinfo=INDIA)


def have(details: dict | None = None, **fields) -> Enquiry:
    details = details or {}
    # Unless a test is about the price, it has been told already.
    fields.setdefault("price_hours", details.get("hours"))
    return Enquiry(details=details, **fields)


def form(**fields) -> EnquiryForm:
    known = {key: fields.pop(key) for key in list(fields)
             if key in ("hours", "area", "start", "who", "preference")}
    return EnquiryForm(details=known, **fields)


def move(enquiry: Enquiry, read: EnquiryForm = NOTHING, now: datetime = NOW, **more) -> Move:
    return next_move(enquiry, read, FACTS, now, **more)


def sentences(made: Move) -> list[str]:
    return [name for name, _ in made.say]


def choosing(**fields) -> Enquiry:
    return have(FOUR, stage="choosing", asked="time", preference_asked=True,
                offered=(SIX, HALF_PAST_SIX), **fields)


# --- check 73: asking ----------------------------------------------------------


def test_check_73_the_first_reply_says_hello_and_asks_the_hours() -> None:
    made = move(have(), first=True)

    assert (made.kind, sentences(made)) == ("ask", ["desk_hello", "desk_ask_hours"])
    assert (made.enquiry.stage, made.enquiry.asked) == ("collecting", "hours")


@pytest.mark.parametrize("known,asked", [
    ([], "hours"), (["hours"], "area"), (["hours", "area"], "start"),
    (["hours", "area", "start"], "who"),
    (["area", "who"], "hours"), (["hours", "who"], "area"), (["hours", "area", "who"], "start"),
])
def test_check_73_it_asks_for_the_first_missing_detail_and_never_one_it_has(
    known: list[str], asked: str
) -> None:
    made = move(have({key: FOUR[key] for key in known}))

    assert (made.kind, sentences(made)) == ("ask", [f"desk_ask_{asked}"])
    assert made.enquiry.asked == asked


def test_check_73_a_detail_given_in_this_message_is_not_asked_for() -> None:
    made = move(have({"hours": "night"}, asked="area"), form(area="Sector 21", who="father"))

    assert sentences(made) == ["desk_ask_start"]
    assert made.learned == {"area": "Sector 21", "who": "father"}
    assert made.enquiry.details == {"hours": "night", "area": "Sector 21", "who": "father"}


# --- checks 74 and 75: the price -----------------------------------------------


def test_check_74_the_price_is_told_the_first_time_the_hours_are_known() -> None:
    made = move(Enquiry(asked="hours"), form(hours="night"))

    assert made.say == (("desk_price_night", {"amount": "₹1,000"}), ("desk_ask_area", {}))
    assert made.quote == ("night", 1000) and made.enquiry.price_hours == "night"


def test_check_74_the_price_is_told_once() -> None:
    made = move(Enquiry(details={"hours": "night"}, price_hours="night", asked="area"),
                form(area="Sector 21"))

    assert made.quote is None and sentences(made) == ["desk_ask_start"]


@pytest.mark.parametrize("hours,amount", [("day", "₹900"), ("full", "₹1,700")])
def test_check_74_a_change_of_hours_tells_the_new_price(hours: str, amount: str) -> None:
    made = move(Enquiry(details={"hours": "night"}, price_hours="night", asked="area"),
                form(hours=hours))

    assert made.say[0] == (f"desk_price_{hours}", {"amount": amount})
    assert made.quote == (hours, FACTS.rate_card[hours])
    assert sentences(made)[1:] == ["desk_ask_area"]


def test_check_75_with_no_rate_card_line_no_price_is_told_and_it_is_handed_over() -> None:
    day_only = replace(FACTS, rate_card={"day": 900})

    made = next_move(Enquiry(asked="hours"), form(hours="night"), day_only, NOW)

    assert (made.kind, sentences(made)) == ("hand_over", ["coordinator_will_reply"])
    assert made.reason == "No rate for the hours asked" and made.quote is None
    assert made.enquiry.stage == "handed_over"


# --- check 76: the preference --------------------------------------------------


def test_check_76_the_preference_is_asked_once_all_four_are_known() -> None:
    made = move(have(FOUR))

    assert (made.kind, sentences(made)) == ("ask", ["desk_ask_preference"])
    assert made.enquiry.preference_asked and made.enquiry.asked == "preference"


@pytest.mark.parametrize("read", [NOTHING, form(preference="any"), form(preference="female")])
def test_check_76_any_answer_or_none_does_not_hold_the_enquiry_up(read: EnquiryForm) -> None:
    made = move(have(FOUR, asked="preference", preference_asked=True), read)

    assert (made.kind, sentences(made)) == ("offer", ["desk_offer_times"])


def test_check_76_a_preference_already_given_is_never_asked_for() -> None:
    made = move(have({**FOUR, "preference": "female"}))
    assert made.kind == "offer"


# --- check 77: callback times --------------------------------------------------


def test_check_77_with_all_four_details_two_times_are_offered() -> None:
    made = move(have(FOUR, preference_asked=True))

    assert made.kind == "offer"
    assert made.say == (("desk_offer_times",
                         {"first": "5 Jan, 6:00 pm", "second": "5 Jan, 6:30 pm"}),)
    assert made.enquiry.offered == (SIX, HALF_PAST_SIX)
    assert (made.enquiry.stage, made.enquiry.asked) == ("choosing", "time")


@pytest.mark.parametrize("now,taken,expected", [
    (at(5, 17, 30), [], [at(5, 18), at(5, 18, 30)]),
    # Half an hour's notice exactly is enough; a minute less is not.
    (at(5, 17, 31), [], [at(5, 18, 30), at(6, 9)]),
    (at(5, 17, 30), [at(5, 18)], [at(5, 18, 30), at(6, 9)]),
    (at(5, 17, 30), [at(5, 18), at(5, 18, 30), at(6, 9)], [at(6, 9, 30), at(6, 10)]),
    # The office shuts at 7: the last call starts at 6:30.
    (at(5, 18, 1), [], [at(6, 9), at(6, 9, 30)]),
    (at(5, 3), [], [at(5, 9), at(5, 9, 30)]),
    (at(5, 8, 45), [], [at(5, 9, 30), at(5, 10)]),
])
def test_check_77_times_are_in_office_hours_half_an_hour_ahead_and_not_booked(
    now: datetime, taken: list[datetime], expected: list[datetime]
) -> None:
    assert list(free_times(FACTS, now, frozenset(taken))) == expected


def test_check_77_with_no_time_free_in_a_week_it_is_handed_over() -> None:
    never_open = replace(FACTS, opens=9, closes=9)

    made = next_move(have(FOUR, preference_asked=True), NOTHING, never_open, NOW)

    assert (made.kind, made.reason) == ("hand_over", "No callback time was free")


# --- check 78: booking ---------------------------------------------------------


@pytest.mark.parametrize("pick,time,words", [(1, SIX, "5 Jan, 6:00 pm"),
                                             (2, HALF_PAST_SIX, "5 Jan, 6:30 pm")])
def test_check_78_picking_a_time_books_it_and_the_reply_names_it(
    pick: int, time: datetime, words: str
) -> None:
    made = move(choosing(), form(time=pick))

    assert (made.kind, made.say) == ("book", (("desk_booked", {"when": words}),))
    assert (made.enquiry.stage, made.enquiry.callback_at) == ("booked", time)
    assert made.enquiry.asked is None and made.enquiry.offered == ()


def test_check_78_a_time_that_has_passed_is_not_booked_and_two_new_ones_are_offered() -> None:
    made = move(choosing(), form(time=1), now=SIX + timedelta(minutes=1))

    assert (made.kind, sentences(made)) == ("offer", ["desk_time_gone", "desk_offer_times"])
    assert made.enquiry.callback_at is None
    assert made.enquiry.offered == (at(6, 9), at(6, 9, 30))


def test_check_79_a_time_someone_else_has_taken_is_not_booked() -> None:
    made = move(choosing(), form(time=1), taken=frozenset({SIX}))

    assert (made.kind, sentences(made)) == ("offer", ["desk_time_gone", "desk_offer_times"])
    assert made.enquiry.offered == (HALF_PAST_SIX, at(6, 9))


def test_a_pick_means_nothing_unless_two_times_were_offered() -> None:
    made = move(have(FOUR, asked="preference", preference_asked=True), form(time=1))
    assert made.kind == "offer"


def test_a_new_detail_while_choosing_is_saved_and_the_times_offered_again() -> None:
    made = move(choosing(), form(start="2026-01-08"))

    assert (made.kind, sentences(made)) == ("offer", ["desk_offer_times"])
    assert made.enquiry.details["start"] == "2026-01-08"


# --- check 80: not served ------------------------------------------------------


def test_check_80_an_area_that_is_not_served_closes_the_enquiry_and_asks_nothing() -> None:
    made = move(have({"hours": "night"}, asked="area"), form(elsewhere=True))

    assert made.kind == "not_served"
    [(sentence, values)] = made.say
    assert sentence == "desk_not_served" and "Sector 45" in values["areas"]
    assert (made.enquiry.stage, made.enquiry.outcome) == ("closed", "not_served")
    assert made.enquiry.asked is None


# --- check 81: after a booking -------------------------------------------------


def booked(**fields) -> Enquiry:
    return have(FOUR, stage="booked", preference_asked=True, callback_at=SIX, **fields)


def test_check_81_a_change_after_booking_is_saved_and_the_callback_stays() -> None:
    made = move(booked(), form(start="2026-01-09"))

    assert (made.kind, made.say) == ("noted", (("desk_noted", {"when": "5 Jan, 6:00 pm"}),))
    assert made.enquiry.details["start"] == "2026-01-09"
    assert (made.enquiry.stage, made.enquiry.callback_at) == ("booked", SIX)


def test_check_81_new_hours_after_booking_tell_the_new_price() -> None:
    made = move(booked(), form(hours="full"))
    assert sentences(made) == ["desk_price_full", "desk_noted"] and made.quote == ("full", 1700)


def test_a_message_with_nothing_new_after_booking_is_told_the_time_again() -> None:
    made = move(booked())
    assert (made.kind, sentences(made), made.once) == ("noted", ["desk_noted"], True)


# --- checks 82 and 83: handing over --------------------------------------------

EVERY_STAGE = [have(), have({"hours": "night"}, asked="area"), choosing(), booked()]


@pytest.mark.parametrize("enquiry", EVERY_STAGE)
def test_check_82_emergency_wording_wins_over_everything(enquiry: Enquiry) -> None:
    read = form(hours="day", flags=frozenset({"price"}), time=1, elsewhere=True)

    made = move(enquiry, read, emergency=True, first=True)

    assert (made.kind, sentences(made)) == ("hand_over", ["desk_emergency"])
    assert made.reason == "Emergency wording in an enquiry"
    assert made.enquiry.stage == "handed_over" and made.enquiry.asked is None
    assert made.quote is None


def test_check_82_a_readers_emergency_flag_counts_too() -> None:
    made = move(have(), form(flags=frozenset({"emergency"})))
    assert sentences(made) == ["desk_emergency"]


@pytest.mark.parametrize("flag,sentence,reason", [
    ("medical", "desk_medical", "A medical question"),
    ("price", "desk_price_talk", "Asked for a different price"),
    ("complaint", "coordinator_will_reply", "A complaint"),
])
@pytest.mark.parametrize("enquiry", EVERY_STAGE)
def test_check_83_each_flag_gets_its_fixed_sentence_and_reason(
    enquiry: Enquiry, flag: str, sentence: str, reason: str
) -> None:
    made = move(enquiry, form(hours="day", flags=frozenset({flag}), time=1))

    assert (made.kind, sentences(made), made.reason) == ("hand_over", [sentence], reason)
    assert made.enquiry.stage == "handed_over" and made.quote is None
    # What was learned in the same message is still kept for the coordinator.
    assert made.enquiry.details["hours"] == "day"


def test_check_83_a_booked_callback_survives_a_hand_over() -> None:
    made = move(booked(), form(flags=frozenset({"complaint"})))
    assert made.enquiry.callback_at == SIX


# --- check 84: after a hand-over -----------------------------------------------


def test_check_84_after_a_hand_over_nothing_is_asked_or_saved() -> None:
    handed = have({"hours": "night"}, stage="handed_over")

    made = move(handed, form(area="Sector 21", time=1))

    assert (made.kind, sentences(made), made.once) == (
        "after_hand_over", ["coordinator_will_reply"], True)
    assert made.enquiry == handed and made.learned == {}


def test_check_84_an_emergency_after_a_hand_over_still_gets_the_112_sentence() -> None:
    made = move(have(stage="handed_over"), emergency=True)
    assert (made.kind, sentences(made)) == ("hand_over", ["desk_emergency"])


# --- check 85: a reply that answers nothing ------------------------------------


@pytest.mark.parametrize("enquiry,again", [
    (have(asked="hours"), "desk_ask_hours"),
    (have({"hours": "night"}, asked="area"), "desk_ask_area"),
    (choosing(), "desk_offer_times"),
])
def test_check_85_a_reply_that_answers_nothing_is_asked_the_same_thing_once_more(
    enquiry: Enquiry, again: str
) -> None:
    made = move(enquiry)

    assert sentences(made) == ["desk_again", again]
    assert made.enquiry.asked == enquiry.asked and made.enquiry.asked_twice


@pytest.mark.parametrize("enquiry", [have(asked="hours", asked_twice=True),
                                     choosing(asked_twice=True)])
def test_check_85_still_nothing_after_asking_again_is_handed_over(enquiry: Enquiry) -> None:
    made = move(enquiry)

    assert (made.kind, sentences(made)) == ("hand_over", ["coordinator_will_reply"])
    assert made.reason == "A reply was still unclear after one clarifying question"


def test_check_85_an_answer_after_asking_again_clears_the_count() -> None:
    made = move(have(asked="hours", asked_twice=True), form(hours="night"))

    assert sentences(made) == ["desk_price_night", "desk_ask_area"]
    assert not made.enquiry.asked_twice


def test_check_85_an_answer_to_a_different_question_is_not_nothing() -> None:
    made = move(have(asked="hours"), form(area="Sector 21"))

    assert sentences(made) == ["desk_ask_hours"] and not made.enquiry.asked_twice
