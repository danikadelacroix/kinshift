"""Spec 006, sections 3.3 and 3.4: the brief a writer is given, and the check on
what it writes back. Both are plain functions with no database in them, so they
are tested as tables. Checks 106 and 108 to 112.
"""

import unicodedata
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from kinshift import drafts, front_desk
from kinshift.front_desk import Enquiry, Facts, next_move
from kinshift.interpreter import EnquiryForm
from kinshift.templates import render

ZONE = ZoneInfo("Asia/Kolkata")
FACTS = Facts(rate_card={"day": 900, "night": 1000, "full": 1700}, opens=9, closes=19,
              areas=("Sector 14", "Sector 21", "Sector 45"), zone=ZONE)
# A few seconds after 5:00 pm in India. A callback needs half an hour's notice,
# so the two times on offer are 6:00 and 6:30.
NOW = datetime(2026, 1, 5, 11, 30, 5, tzinfo=UTC)
SIX, HALF_PAST = "5 Jan, 6:00 pm", "5 Jan, 6:30 pm"
ALL = {"hours": "night", "area": "Sector 45", "start": "2026-01-06", "who": "father"}
NAMES = ("Sunita Devi", "Meena", "Asha Kumari")


def brief(enquiry: Enquiry, form: EnquiryForm, language: str = "hinglish", **how) -> dict:
    move = next_move(enquiry, form, FACTS, NOW, **how)
    made = front_desk.brief_for(move, language)
    assert made is not None, move.kind
    return made


def ask(detail_known: dict, language: str = "hinglish", **form) -> dict:
    """The brief for the question that follows once these details are known."""
    return brief(Enquiry(), EnquiryForm(details=detail_known, **form), language, first=False)


def offer(language: str = "hinglish") -> dict:
    return brief(Enquiry(details=ALL, price_hours="night", preference_asked=True),
                 EnquiryForm(), language)


def book(language: str = "hinglish") -> dict:
    times = front_desk.free_times(FACTS, NOW)
    return brief(Enquiry(stage="choosing", details=ALL, price_hours="night", asked="time",
                         preference_asked=True, offered=times),
                 EnquiryForm(time=2), language)


def noted(language: str = "hinglish") -> dict:
    return brief(Enquiry(stage="booked", details=ALL, price_hours="night",
                         preference_asked=True, callback_at=front_desk.free_times(FACTS, NOW)[0]),
                 EnquiryForm(details={"preference": "female"}), language)


# --- the brief (section 3.3) -------------------------------------------------------


def test_a_brief_says_the_move_the_language_what_is_known_and_what_to_ask() -> None:
    made = ask({"hours": "night"})
    assert made == {
        "move": "ask",
        "language": "hinglish",
        "known": {"hours": "night"},
        "ask": "area",
        "first": False,
        "again": False,
        "facts": {"price": "₹1,000"},
        "fixed": render("desk_price_night", "hinglish", amount="₹1,000") + " "
                 + render("desk_ask_area", "hinglish"),
    }


def test_a_brief_for_two_times_holds_both_as_facts_and_asks_for_the_time() -> None:
    made = offer()
    assert made["move"] == "offer"
    assert made["ask"] == "time"
    assert made["facts"] == {"first": SIX, "second": HALF_PAST}
    assert made["known"] == ALL


def test_a_brief_for_a_booking_holds_the_booked_time_and_asks_nothing() -> None:
    made = book()
    assert (made["move"], made["ask"], made["facts"]) == ("book", None, {"when": HALF_PAST})
    assert noted()["move"] == "noted"
    assert noted()["facts"] == {"when": SIX}


def test_a_brief_says_when_it_is_the_first_reply_and_when_the_answer_was_not_understood() -> None:
    first = brief(Enquiry(), EnquiryForm(), first=True)
    assert (first["first"], first["again"], first["ask"]) == (True, False, "hours")

    again = brief(Enquiry(details={"hours": "night"}, price_hours="night", asked="area"),
                  EnquiryForm())
    assert (again["first"], again["again"], again["ask"]) == (False, True, "area")
    assert again["facts"] == {}


@pytest.mark.parametrize("form, how", [
    (EnquiryForm(), {"emergency": True}),                       # an emergency
    (EnquiryForm(flags=frozenset({"medical"})), {}),            # a hand-over
    (EnquiryForm(flags=frozenset({"price"})), {}),
    (EnquiryForm(flags=frozenset({"complaint"})), {}),
    (EnquiryForm(elsewhere=True), {}),                          # not served
])
def test_check_105_no_brief_is_made_for_what_a_model_may_not_word(form, how) -> None:
    move = next_move(Enquiry(), form, FACTS, NOW, **how)
    assert move.kind in ("hand_over", "not_served")
    assert front_desk.brief_for(move, "hinglish") is None


def test_check_105_no_brief_is_made_after_a_hand_over() -> None:
    move = next_move(Enquiry(stage="handed_over"), EnquiryForm(), FACTS, NOW)
    assert move.kind == "after_hand_over"
    assert front_desk.brief_for(move, "hinglish") is None


def test_what_the_writer_is_shown_is_the_brief_and_nothing_else() -> None:
    shown = drafts.shown(offer())
    for part in ("hinglish", SIX, HALF_PAST, "father", "Sector 45", "night"):
        assert part in shown
    assert render("desk_offer_times", "hinglish", first=SIX, second=HALF_PAST) in shown


# --- check 112: one passing draft for each move and language ------------------------

PASSING = [
    (ask({}, "hinglish"), "Ji, bataiye caregiver din mein chahiye, raat mein, ya poore 24 ghante?"),
    (ask({}, "english"), "Do you need the caregiver in the day, at night, or for all 24 hours?"),
    (ask({}, "hindi"), "जी, केयरगिवर दिन में चाहिए, रात में, या पूरे 24 घंटे?"),
    (ask({"hours": "night"}, "hinglish"),
     "Raat ke 12 ghante ka rate ₹1,000 roz ka hai. Aap kis ilaake mein rehte hain?"),
    (ask({"hours": "night"}, "english"),
     "A night of 12 hours is ₹1,000 a day. Which area or sector is the care needed in?"),
    (ask({"hours": "night"}, "hindi"),
     "रात के 12 घंटे का रेट ₹1,000 रोज़ का है। आप किस इलाके में रहते हैं?"),
    (ask({"hours": "night", "area": "Sector 45"}, "hinglish"),
     "Raat ke 12 ghante ka ₹1,000 roz lagega. Dekhbhaal kis tareekh se shuru karni hai?"),
    (ask({"hours": "night", "area": "Sector 45", "start": "2026-01-06"}, "english"),
     "Thank you. The rate for 12 hours at night is ₹1,000 a day. Who is the care for?"),
    (ask(ALL, "hinglish"),
     "Theek hai. Raat ke 12 ghante ka ₹1,000 roz ka rate hai. Aapko mahila caregiver "
     "chahiye, purush, ya koi bhi chalega?"),
    (offer("hinglish"),
     f"Hamare coordinator aapko call karenge. Kaun sa samay theek hai: 1) {SIX} ya "
     f"2) {HALF_PAST}? Bas 1 ya 2 likh dijiye."),
    (offer("english"),
     f"Our coordinator will call you to settle the rest. Which time works: 1) {SIX} or "
     f"2) {HALF_PAST}? Just reply 1 or 2."),
    (offer("hindi"),
     f"हमारे कोऑर्डिनेटर आपको कॉल करेंगे। कौन सा समय ठीक रहेगा: 1) {SIX} या 2) {HALF_PAST}? "
     "बस 1 या 2 लिख दीजिए।"),
    (book("hinglish"), f"Bahut dhanyavaad. Coordinator aapko {HALF_PAST} par call karenge."),
    (book("english"), f"Thank you, that is booked. The coordinator will call you on {HALF_PAST}."),
    (book("hindi"), f"धन्यवाद। कोऑर्डिनेटर आपको {HALF_PAST} पर कॉल करेंगे।"),
    (noted("hinglish"), f"Ji, note kar liya. Coordinator {SIX} par hi call karenge."),
    (noted("english"), f"Noted, thank you. The coordinator will still call you on {SIX}."),
    (noted("hindi"), f"जी, नोट कर लिया। कोऑर्डिनेटर {SIX} पर ही कॉल करेंगे।"),
]


@pytest.mark.parametrize("made, draft", PASSING,
                         ids=[f"{made['move']}-{made['ask']}-{made['language']}"
                              for made, _ in PASSING])
def test_check_112_a_good_draft_passes(made: dict, draft: str) -> None:
    assert drafts.check(draft, made, NAMES) is None


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
def test_check_112_the_fixed_reply_itself_always_passes(language: str) -> None:
    some = {"hours": "night", "area": "Sector 45"}
    for made in (ask({}, language), ask({"hours": "night"}, language), ask(some, language),
                 ask({**some, "start": "2026-01-06"}, language), ask(ALL, language),
                 offer(language), book(language), noted(language),
                 brief(Enquiry(), EnquiryForm(), language, first=True)):
        assert drafts.check(made["fixed"], made, NAMES) is None, made["fixed"]


def test_a_draft_may_say_a_time_is_no_longer_free() -> None:
    times = front_desk.free_times(FACTS, NOW)
    gone = brief(Enquiry(stage="choosing", details=ALL, price_hours="night", asked="time",
                         preference_asked=True, offered=times),
                 EnquiryForm(time=1), "english", taken=frozenset({times[0]}))
    assert gone["move"] == "offer"
    first, second = gone["facts"]["first"], gone["facts"]["second"]
    draft = (f"Sorry, that time is no longer free. Which of these suits you: 1) {first} or "
             f"2) {second}? Please reply 1 or 2.")
    assert drafts.check(draft, gone, NAMES) is None


# --- checks 108 to 111, and 112: one failing draft for each rule ---------------------

PRICE_AREA = ask({"hours": "night"})          # tells ₹1,000 and asks the area
PRICE_AREA_HI = ask({"hours": "night"}, "hindi")
OFFER, BOOK = offer(), book()

FAILING = [
    # Rule 1: something, and not too much.
    (PRICE_AREA, "", "length", "it was empty"),
    (PRICE_AREA, "   ", "length", "it was empty"),
    (PRICE_AREA, "Raat ka rate ₹1,000 hai.\nKis ilaake mein chahiye?", "length",
     "it held a line break"),
    (PRICE_AREA, "Raat ka rate ₹1,000 hai. Kis ilaake mein chahiye? " + "Dhanyavaad. " * 40,
     "length", "it was longer than 400 characters"),
    # Rule 2: only the numbers it was given (check 108).
    (PRICE_AREA, "Raat ke 12 ghante ka rate ₹950 roz ka hai. Kis ilaake mein chahiye?",
     "numbers", "it held a number it was not given: 950"),
    (PRICE_AREA, "Raat ka rate ₹1,000 hai, pehle 3 din alag. Kis ilaake mein chahiye?",
     "numbers", "it held a number it was not given: 3"),
    (PRICE_AREA, "Raat ka rate ₹1000 roz ka hai. Kis ilaake mein chahiye?",
     "numbers", "it held a number it was not given: 1000"),
    (PRICE_AREA_HI, "रात का रेट ₹१,५०० रोज़ का है। आप किस इलाके में रहते हैं?",
     "numbers", "it held a number it was not given: 1,500"),
    (PRICE_AREA, "Raat ka rate ek hazaar rupaye hai. Kis ilaake mein chahiye?",
     "numbers", "it gave an amount in words: hazaar"),
    (PRICE_AREA_HI, "रात का रेट एक हज़ार रुपये है। आप किस इलाके में रहते हैं?",
     "numbers", "it gave an amount in words: हज़ार"),
    (BOOK, f"Dhanyavaad. Coordinator aapko {HALF_PAST} par call karenge, 9876543210 se.",
     "numbers", "it held a number it was not given: 9876543210"),
    # Rule 3: every fact it was given (check 109).
    (PRICE_AREA, "Ji zaroor. Aap kis ilaake mein rehte hain?", "facts", "it left out ₹1,000"),
    (PRICE_AREA, "Rate ₹1,000 hai, yaani ₹1,000 roz. Kis ilaake mein chahiye?", "facts",
     "it gave ₹1,000 more than once"),
    (OFFER, f"Coordinator call karenge. Kya {SIX} theek rahega? 1 ya 2 likh dijiye.",
     "facts", f"it left out {HALF_PAST}"),
    (OFFER, f"Coordinator call karenge. Kya {HALF_PAST} theek rahega? 1 ya 2 likh dijiye.",
     "facts", f"it left out {SIX}"),
    (OFFER, f"Kaun sa samay theek rahega: 1) {HALF_PAST} ya 2) {SIX}? 1 ya 2 likh dijiye.",
     "facts", "it gave the two times in the other order"),
    (BOOK, "Dhanyavaad. Coordinator aapko jald call karenge.", "facts",
     f"it left out {HALF_PAST}"),
    # Rule 4: as many questions as the fixed reply (check 111).
    (PRICE_AREA, "Rate ₹1,000 roz ka hai. Kis ilaake mein chahiye? Aur kab se chahiye?",
     "questions", "it asked 2 questions where 1 was wanted"),
    (PRICE_AREA, "Raat ke 12 ghante ka rate ₹1,000 roz ka hai. Apna ilaaka likh dijiye.",
     "questions", "it asked no question where 1 was wanted"),
    (BOOK, f"Coordinator aapko {HALF_PAST} par call karenge. Aur kuch chahiye?", "questions",
     "it asked a question where none was wanted"),
    (PRICE_AREA, "Raat ke 12 ghante ka rate ₹1,000 roz ka hai. Aapka budget kya hai?",
     "questions", "its question was not about the area"),
    # Rule 5: the right script (check 111).
    (PRICE_AREA, "रात के 12 घंटे का रेट ₹1,000 रोज़ का है। आप किस इलाके में रहते हैं?",
     "script", "it was in Devanagari, and the language is hinglish"),
    (PRICE_AREA_HI, "Raat ke 12 ghante ka rate ₹1,000 roz ka hai. Aap kis ilaake mein rehte hain?",
     "script", "it was not in Devanagari, and the language is hindi"),
    # Rule 6: nothing the front desk may not say (check 110).
    (PRICE_AREA, "Rate ₹1,000 roz ka hai, dawai dena bhi shamil hai. Kis ilaake mein chahiye?",
     "banned", "it held a word about medicine: dawai"),
    (PRICE_AREA_HI, "रेट ₹1,000 रोज़ का है, दवाई देना भी शामिल है। आप किस इलाके में रहते हैं?",
     "banned", "it held a word about medicine: दवाई"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai, caregiver pakka milega. Kis ilaake mein chahiye?",
     "banned", "it held a promise: pakka"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai, discount bhi ho sakta hai. Kis ilaake mein chahiye?",
     "banned", "it held a word about bargaining: discount"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai aur pehla din free hai. Kis ilaake mein chahiye?",
     "banned", "it held a word about bargaining: free"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai. Meena aapke yahan aayengi. Kis ilaake mein chahiye?",
     "banned", "it named a caregiver: Meena"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai, sunita ji aayengi. Kis ilaake mein chahiye?",
     "banned", "it named a caregiver: Sunita"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai, dekhiye kinshift.example/rates. Kis ilaake mein chahiye?",
     "banned", "it held a link or an email address"),
    (PRICE_AREA, "Rate ₹1,000 roz ka hai, likhiye help@agency.example. Kis ilaake mein chahiye?",
     "banned", "it held a link or an email address"),
    (ask({"hours": "night"}, "english"),
     "As an AI I can tell you the rate is ₹1,000 a day. Which area is the care needed in?",
     "banned", "it spoke about itself: an ai"),
]


@pytest.mark.parametrize("made, draft, rule, why", FAILING,
                         ids=[f"{rule}: {why}"[:70] for _, _, rule, why in FAILING])
def test_checks_108_to_112_a_bad_draft_is_refused_with_its_reason(
    made: dict, draft: str, rule: str, why: str,
) -> None:
    refused = drafts.check(draft, made, NAMES)
    assert refused is not None
    # The same letter can be stored two ways in Devanagari; compare one way.
    assert (refused.rule, unicodedata.normalize("NFC", refused.why)) == (
        rule, unicodedata.normalize("NFC", why))


def test_the_first_rule_that_fails_is_the_reason() -> None:
    # A wrong number, a missing price, two questions and a medicine: the number is named.
    draft = "Rate ₹950 hai, dawai bhi. Kis ilaake mein chahiye? Kab se?"
    assert drafts.check(draft, PRICE_AREA, NAMES).rule == "numbers"


def test_a_brief_read_back_from_the_database_checks_the_same() -> None:
    # jsonb gives the keys back in its own order; the check must not care.
    import json

    stored = json.loads(json.dumps(OFFER, sort_keys=True))
    stored["facts"] = dict(sorted(stored["facts"].items(), reverse=True))
    good = PASSING[9][1]
    assert drafts.check(good, stored, NAMES) is None
    swapped = f"Kaun sa samay theek rahega: 1) {HALF_PAST} ya 2) {SIX}? 1 ya 2 likh dijiye."
    assert drafts.check(swapped, stored, NAMES).why == "it gave the two times in the other order"
