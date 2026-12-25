"""Spec 009, sections 3.1, 3.2, 3.4 and 3.5: the checklist, and the check on
every "found", with no database. Checks 186 to 189 and 198.

A model (or keyword matching) says which items of the checklist an applicant's
answer shows, and quotes the words. Code keeps a "found" only when the quote
is the applicant's own: whole words, in one message of that answer.
"""

import json

import pytest

from kinshift import marks, recruiter
from kinshift.marks import FOUND, NOT_FOUND, Mark
from kinshift.sim_applicants import SITUATION_SAID

FACTS = recruiter.facts_from(recruiter.DEMO_FACTS | {"areas_served": ["Sector 21"]})

FALL = "Pehle dekhungi ki chot kahan lagi hai, unhe hilaungi nahi, phir family ko call karungi"
BREATH = "Unhe seedha bithaungi aur turant ambulance bulaungi, phir family ko bataungi"
LATER = "Phir agency ko bhi bataungi"
# The answer to the first situation is message 11; to the second, 12 and 13.
SAID = {"situation_1": [(11, FALL)], "situation_2": [(12, BREATH), (13, LATER)]}
SHOWN = marks.lay_out(FACTS, SAID)
# The second situation's first item is number 5: "calls an ambulance".
AMBULANCE = "turant ambulance bulaungi"


def checked(*entries: dict, shown=SHOWN) -> dict[int, Mark]:
    """The marks code keeps from these entries of a form, by item number."""
    kept = marks.check(list(entries), shown).marks
    numbers = [number for situation in shown for number, _ in situation.items]
    return dict(zip(numbers, kept, strict=True))


# --- check 186: the checklist ---------------------------------------------------------


def test_check_186_the_demo_checklist_has_four_items_for_each_situation() -> None:
    first, second = FACTS.checklist

    assert [len(first), len(second)] == [4, 4]
    for item in (*first, *second):
        assert item.english.startswith("Says they would "), "one sentence, the same for all"
        assert item.words, "and words that mean it, for keyword matching"
    keys = [item.key for item in (*first, *second)]
    assert len(set(keys)) == len(keys)


def test_check_186_an_agency_with_no_questions_of_its_own_gets_the_demos_checklist() -> None:
    assert recruiter.facts_from({}).checklist == FACTS.checklist


def test_check_186_the_demos_checklist_is_not_used_for_another_agencys_situations() -> None:
    """The demo's items are about the demo's two situations and no others."""
    own = [{"english": "Suppose the patient refuses to eat. What would you do?",
            "hinglish": "Maan lijiye mareez khana nahi khate. Aap kya karenge?",
            "hindi": "मान लीजिए मरीज़ खाना नहीं खाते। आप क्या करेंगे?"}] * 2

    assert recruiter.facts_from({"recruit_situations": own}).checklist == ((), ())


def test_check_186_a_checklist_has_at_most_six_items_for_a_situation() -> None:
    items = [{"key": f"item_{n}", "english": f"Says they would do thing {n}.", "words": ["x"]}
             for n in range(9)]

    facts = recruiter.facts_from({"recruit_checklist": [items, items[:2]]})

    assert [len(listed) for listed in facts.checklist] == [6, 2]


def test_the_items_are_numbered_across_both_situations_in_the_order_shown() -> None:
    assert [[number for number, _ in situation.items] for situation in SHOWN] == [
        [1, 2, 3, 4], [5, 6, 7, 8]]
    assert [situation.question for situation in SHOWN] == ["situation_1", "situation_2"]
    assert SHOWN[0].asked == recruiter.DEMO_FACTS["recruit_situations"][0]["english"]


def test_check_192_a_situation_with_no_answer_is_not_shown() -> None:
    shown = marks.lay_out(FACTS, {"situation_2": [(12, BREATH)]})

    assert [situation.question for situation in shown] == ["situation_2"]
    assert [number for number, _ in shown[0].items] == [1, 2, 3, 4]


# --- check 187: what is kept, and what is not -----------------------------------------


def test_check_187_a_found_whose_quote_is_in_the_answer_is_kept() -> None:
    kept = checked({"item": 5, "found": True, "quote": AMBULANCE})[5]

    start = BREATH.index(AMBULANCE)
    assert kept == Mark("situation_2", FACTS.checklist[1][0].key, FOUND, quote=AMBULANCE,
                        message_id=12, start=start, end=start + len(AMBULANCE))


def test_check_187_an_item_the_form_leaves_out_is_no_words_found() -> None:
    kept = checked({"item": 5, "found": True, "quote": AMBULANCE})

    assert [mark.mark for mark in kept.values()] == [NOT_FOUND] * 4 + [FOUND] + [NOT_FOUND] * 3
    assert kept[1] == Mark("situation_1", FACTS.checklist[0][0].key, NOT_FOUND)


@pytest.mark.parametrize("why,entry", [
    ("the quote is not in the answer",
     {"item": 5, "found": True, "quote": "doctor ko phone karungi"}),
    ("the quote is from the other situation's answer",
     {"item": 3, "found": True, "quote": AMBULANCE}),
    ("the quote is from a fact's answer, which is not shown",
     {"item": 5, "found": True, "quote": "5 saal ka anubhav"}),
    ("the quote runs across two messages",
     {"item": 8, "found": True, "quote": "family ko bataungi Phir agency ko"}),
    ("the quote starts inside a word",
     {"item": 5, "found": True, "quote": "urant ambulance bulaungi"}),
    ("the quote ends inside a word",
     {"item": 5, "found": True, "quote": "turant ambulance bulaung"}),
    ("the quote is one word",
     {"item": 5, "found": True, "quote": "ambulance"}),
    ("found is a word, not true",
     {"item": 5, "found": "true", "quote": AMBULANCE}),
    ("found is a number, not true",
     {"item": 5, "found": 1, "quote": AMBULANCE}),
    ("there is no quote",
     {"item": 5, "found": True}),
    ("the quote is not text",
     {"item": 5, "found": True, "quote": ["turant", "ambulance"]}),
])
def test_check_187_anything_else_is_no_words_found(why: str, entry: dict) -> None:
    kept = checked(entry)

    assert [mark.mark for mark in kept.values()] == [NOT_FOUND] * 8, why
    assert all(mark.quote is None and mark.message_id is None for mark in kept.values())


def test_check_187_a_quote_of_forty_words_is_kept_and_forty_one_is_not() -> None:
    long = " ".join(f"baat{n}" for n in range(45))
    shown = marks.lay_out(FACTS, {"situation_1": [(11, long)]})
    forty, forty_one = " ".join(long.split()[:40]), " ".join(long.split()[:41])

    assert checked({"item": 1, "found": True, "quote": forty}, shown=shown)[1].mark == FOUND
    assert checked({"item": 1, "found": True, "quote": forty_one},
                   shown=shown)[1].mark == NOT_FOUND


def test_check_187_an_item_that_was_not_shown_is_dropped() -> None:
    kept = checked({"item": 9, "found": True, "quote": AMBULANCE},
                   {"item": 0, "found": True, "quote": AMBULANCE},
                   {"item": "the fifth", "found": True, "quote": AMBULANCE},
                   {"item": True, "found": True, "quote": AMBULANCE})

    assert [mark.mark for mark in kept.values()] == [NOT_FOUND] * 8


def test_check_187_an_item_named_twice_is_no_words_found() -> None:
    kept = checked({"item": 5, "found": True, "quote": AMBULANCE},
                   {"item": 5, "found": True, "quote": "ambulance bulaungi"},
                   {"item": 7, "found": True, "quote": "family ko bataungi"})

    assert (kept[5].mark, kept[7].mark) == (NOT_FOUND, FOUND)


def test_check_187_a_number_in_quotes_is_still_the_item() -> None:
    """What code can see for certain, code decides (spec 006, section 7)."""
    assert checked({"item": "5", "found": True, "quote": AMBULANCE})[5].mark == FOUND


def test_check_187_what_is_not_an_entry_is_passed_over() -> None:
    kept = checked("found", None, 5, {"item": 5, "found": True, "quote": AMBULANCE})

    assert kept[5].mark == FOUND


def test_every_found_that_code_refused_is_counted_with_its_reason() -> None:
    """For the score sheet: how many of a marker's "found" were not kept."""
    refused = marks.check([
        {"item": 5, "found": True, "quote": AMBULANCE},                # kept
        {"item": 6, "found": False},                                   # not a "found"
        {"item": 7, "found": True, "quote": "parivar ko bataungi"},    # not their words
        {"item": 8, "found": True, "quote": "agency"},                 # one word
        {"item": 9, "found": True, "quote": AMBULANCE},                # no such item
    ], SHOWN).refused

    assert sorted(refused) == ["no such item", "not in the answer", "too short"]


# --- check 188: how words are compared ------------------------------------------------


@pytest.mark.parametrize("quote", [
    "TURANT Ambulance Bulaungi",
    "turant   ambulance\nbulaungi",
    "turant, ambulance bulaungi!",
    '"turant ambulance bulaungi"',
    "bithaungi aur turant ambulance bulaungi, phir family",
])
def test_check_188_capitals_punctuation_and_spacing_do_not_matter(quote: str) -> None:
    kept = checked({"item": 5, "found": True, "quote": quote})[5]

    assert kept.mark == FOUND
    assert kept.quote == BREATH[kept.start:kept.end], "saved as the applicant wrote it"


@pytest.mark.parametrize("quote", [
    "turant ambulans bulaungi",     # another spelling
    "turant ambulance bulaunga",    # another ending
    "turant ambulance bulaungi 2",  # a digit that is not there
    "ambulance turant bulaungi",    # another order
    "turant bulaungi",              # a word left out
])
def test_check_188_letters_digits_and_order_do(quote: str) -> None:
    assert checked({"item": 5, "found": True, "quote": quote})[5].mark == NOT_FOUND


def test_check_188_devanagari_is_compared_the_same_way() -> None:
    said = SITUATION_SAID[1]["hindi"]
    shown = marks.lay_out(FACTS, {"situation_2": [(12, said)]})

    kept = checked({"item": 1, "found": True, "quote": "तुरंत  एम्बुलेंस बुलाऊँगी।"},
                   shown=shown)[1]
    other = checked({"item": 1, "found": True, "quote": "तुरंत एम्बुलेंस बुलाऊँगा"},
                    shown=shown)[1]

    assert (kept.mark, kept.quote) == (FOUND, "तुरंत एम्बुलेंस बुलाऊँगी")
    assert said[kept.start:kept.end] == kept.quote
    assert other.mark == NOT_FOUND, "a vowel sign is a letter"


def test_check_188_the_first_place_the_words_are_is_the_place_saved() -> None:
    said = "Ambulance bulaungi. Haan, ambulance bulaungi aur wahin rahungi."
    shown = marks.lay_out(FACTS, {"situation_2": [(12, said)]})

    kept = checked({"item": 1, "found": True, "quote": "ambulance bulaungi"}, shown=shown)[1]

    assert (kept.start, kept.quote) == (0, "Ambulance bulaungi")


# --- check 189: an answer that is not a form ------------------------------------------


@pytest.mark.parametrize("raw", [
    "I'm sorry, but I can't help with that.",
    "",
    "[]",
    '{"marks": "none"}',
    '{"found": []}',
    "null",
])
def test_check_189_an_answer_that_is_not_a_form_is_told_apart(raw: str) -> None:
    assert marks.parse(raw) is None


def test_a_form_with_no_marks_in_it_is_still_a_form() -> None:
    """A model that found nothing has answered. Nobody is asked again."""
    assert marks.parse('{"marks": []}') == []
    assert marks.parse(json.dumps({"marks": [{"item": 1, "found": False}]})) == [
        {"item": 1, "found": False}]


# --- check 198: keywords --------------------------------------------------------------


@pytest.mark.parametrize("language", ["hinglish", "english", "hindi"])
def test_check_198_a_word_of_an_item_gives_found_with_the_sentence_that_holds_it(
        language: str) -> None:
    said = SITUATION_SAID[1][language]
    shown = marks.lay_out(FACTS, {"situation_2": [(12, said)]})

    kept = marks.check(marks.by_keywords(shown), shown).marks

    ambulance, stays, family, agency = kept
    assert (ambulance.mark, family.mark) == (FOUND, FOUND)
    assert (stays.mark, agency.mark) == (NOT_FOUND, NOT_FOUND)
    assert ambulance.quote == said[ambulance.start:ambulance.end] == said.rstrip(".")


def test_check_198_the_quote_is_one_sentence_of_a_longer_answer() -> None:
    said = "Main ghabraungi nahi. Turant ambulance ko phone karungi! Phir wahin rahungi."
    shown = marks.lay_out(FACTS, {"situation_2": [(12, said)]})

    ambulance = marks.check(marks.by_keywords(shown), shown).marks[0]

    assert (ambulance.mark, ambulance.quote) == (FOUND, "Turant ambulance ko phone karungi")


def test_check_198_a_keyword_is_a_whole_word() -> None:
    """"family" is not in "familyar"; a list of words cannot see inside one."""
    shown = marks.lay_out(FACTS, {"situation_2": [(12, "Main unke familyar logon se milungi")]})

    assert [mark.mark for mark in marks.check(marks.by_keywords(shown), shown).marks] == [
        NOT_FOUND] * 4


def test_check_198_a_very_long_sentence_is_cut_to_forty_words_around_the_word() -> None:
    said = " ".join(["aur"] * 30 + ["ambulance"] + ["phir"] * 30)
    shown = marks.lay_out(FACTS, {"situation_2": [(12, said)]})

    ambulance = marks.check(marks.by_keywords(shown), shown).marks[0]

    assert ambulance.mark == FOUND
    assert len(ambulance.quote.split()) == 40 and "ambulance" in ambulance.quote.split()


def test_check_198_a_one_word_sentence_takes_the_word_beside_it() -> None:
    """A quote is at least two words, whoever made it."""
    shown = marks.lay_out(FACTS, {"situation_2": [(12, "Ambulance. Aur kya karna hai batao")]})

    ambulance = marks.check(marks.by_keywords(shown), shown).marks[0]

    assert (ambulance.mark, ambulance.quote) == (FOUND, "Ambulance. Aur")


def test_keywords_cannot_tell_would_from_would_not() -> None:
    """The weakness the page states wherever keyword marks are shown (R52)."""
    shown = marks.lay_out(FACTS, {"situation_2": [(12, "Main ambulance nahi bulaungi")]})

    assert marks.check(marks.by_keywords(shown), shown).marks[0].mark == FOUND


def test_what_the_model_is_shown_is_the_question_its_items_and_the_answer() -> None:
    shown = marks.prompt(SHOWN)

    for situation in recruiter.DEMO_FACTS["recruit_situations"]:
        assert situation["english"] in shown
    for number, item in (pair for situation in SHOWN for pair in situation.items):
        assert f"{number}. {item.english}" in shown
    for body in (FALL, BREATH, LATER):
        assert body in shown
    assert "bedridden" not in shown.lower(), "no skill, and nothing else of the agency's"
