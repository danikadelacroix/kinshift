"""Spec 008, section 3.3: reading an applicant's five facts.

A reader fills a form; code keeps only the values it knows. No database here:
the keyword reader and the check are plain functions. Checks 155 to 160.
"""

import json
from typing import Any

import pytest

from kinshift import recruiter
from kinshift.applications import Answer, Application
from kinshift.interpreter import NO_FACTS, ApplicantForm, interpret_applicant
from kinshift.llm import KeywordApplicantReader, ScriptedApplicantReader, language_of

AREAS = ["Sector 14", "DLF Phase 2", "Sector 21", "Sector 45", "Palam Vihar", "Sector 56",
         "Sohna Road", "Sector 82"]
FACTS = recruiter.facts_from(recruiter.DEMO_FACTS | {"areas_served": AREAS})
ALL_SKILLS = ["bedridden", "dementia", "post_surgery", "feeding_tube", "lifting"]


def context(asked: str | None = None, have: tuple[str, ...] = ()) -> dict[str, Any]:
    answers = {question: Answer(True, message_ids=(1,)) for question in have}
    return recruiter.context_for(Application(asked=asked, answers=answers), FACTS)


async def keywords(said: str, asked: str | None = None) -> dict[str, Any]:
    form = await interpret_applicant(KeywordApplicantReader(), [said], context(asked))
    return form.facts


async def checked(answer: Any, *said: str, asked: str | None = None) -> ApplicantForm:
    """What is kept of a reader's answer."""
    reader = ScriptedApplicantReader(answer if isinstance(answer, str) else json.dumps(answer))
    return await interpret_applicant(reader, list(said) or ["..."], context(asked))


# --- check 155: guided answers, in three languages ---------------------------------


@pytest.mark.parametrize("said,years", [
    ("5 saal", 5), ("5 years", 5), ("5 साल", 5), ("5", 5), ("0", 0),
    ("paanch saal", 5), ("do saal ka anubhav hai", 2), ("ten years", 10), ("तीन साल", 3),
    ("I have worked for 12 years", 12), ("12 saal se kaam kar rahi hoon", 12),
    ("8 mahine", 0), ("6 months", 0), ("6 महीने", 0),
    ("fresher hoon", 0), ("Koi anubhav nahi hai", 0), ("No experience", 0),
    ("कोई अनुभव नहीं है", 0), ("pehli baar kaam karungi", 0),
    ("5 saal 6 mahine", 5), ("2.5 saal", 2), ("dedh saal", 1),
])
async def test_check_155_experience_is_read_from_a_guided_answer(said: str, years: int) -> None:
    assert await keywords(said, asked="experience") == {"experience": years}


@pytest.mark.parametrize("said,skills", [
    ("1 aur 3", ["bedridden", "post_surgery"]),
    ("1,2,5", ["bedridden", "dementia", "lifting"]),
    ("3", ["post_surgery"]),
    ("2 and 4", ["dementia", "feeding_tube"]),
    ("१ और ३", ["bedridden", "post_surgery"]),
    ("bedridden aur dementia patient dekhe hain", ["bedridden", "dementia"]),
    ("Operation ke baad ki dekhbhaal ki hai", ["post_surgery"]),
    ("I have used a feeding tube and a wheelchair", ["feeding_tube", "lifting"]),
    ("बिस्तर पर रहने वाले मरीज़ की देखभाल की है", ["bedridden"]),
    ("koi nahi", []), ("none", []), ("None of these", []), ("कोई नहीं", []),
    ("inme se kuch nahi kiya", []),
    ("sab kiye hain", ALL_SKILLS), ("all of them", ALL_SKILLS), ("सभी", ALL_SKILLS),
])
async def test_check_155_skills_are_read_from_a_guided_answer(
        said: str, skills: list[str]) -> None:
    assert await keywords(said, asked="skills") == {"skills": skills}


@pytest.mark.parametrize("said,areas", [
    ("Sector 45 aur DLF Phase 2", ["DLF Phase 2", "Sector 45"]),
    ("sec 45, sector 21, palam vihar", ["Sector 21", "Sector 45", "Palam Vihar"]),
    ("Sohna Road", ["Sohna Road"]),
    ("सेक्टर 45 और सेक्टर 56", ["Sector 45", "Sector 56"]),
    ("I can work in Sector 14 or DLF 2", ["Sector 14", "DLF Phase 2"]),
    ("koi nahi", []), ("none of them", []), ("कोई नहीं", []),
    ("kahin bhi", AREAS), ("anywhere", AREAS), ("sab jagah", AREAS), ("कहीं भी", AREAS),
])
async def test_check_155_areas_are_read_from_a_guided_answer(
        said: str, areas: list[str]) -> None:
    assert await keywords(said, asked="areas") == {"areas": areas}


@pytest.mark.parametrize("said,shifts", [
    ("raat aur din dono", ["day", "night"]),
    ("din", ["day"]), ("Raat ki", ["night"]), ("night only", ["night"]),
    ("24 ghante", ["full"]), ("24 hours live in", ["full"]),
    ("day and night both", ["day", "night"]),
    ("दिन और रात", ["day", "night"]), ("रात", ["night"]), ("24 घंटे", ["full"]),
    ("din ya 24 ghante", ["day", "full"]),
    ("koi bhi", ["day", "night", "full"]), ("any shift", ["day", "night", "full"]),
    ("teeno", ["day", "night", "full"]), ("कोई भी", ["day", "night", "full"]),
])
async def test_check_155_shift_types_are_read_from_a_guided_answer(
        said: str, shifts: list[str]) -> None:
    assert await keywords(said, asked="shifts") == {"shifts": shifts}


@pytest.mark.parametrize("said,amount,per", [
    ("15000 mahina", 15000, "month"), ("15000", 15000, "month"), ("800", 800, "shift"),
    ("800 per shift", 800, "shift"), ("Rs 18,000 per month", 18000, "month"),
    ("15k", 15000, "month"), ("15 hazaar", 15000, "month"), ("₹900 roz", 900, "shift"),
    ("१५००० महीना", 15000, "month"), ("15000 रुपये महीना", 15000, "month"),
    ("mahine ka 20000 chahiye", 20000, "month"), ("ek shift ka 1200", 1200, "shift"),
    ("I expect 22,000 a month", 22000, "month"), ("1000 per day", 1000, "shift"),
    ("4000 per shift", 4000, "shift"), ("12 hazaar mahina", 12000, "month"),
])
async def test_check_155_pay_is_read_from_a_guided_answer(
        said: str, amount: int, per: str) -> None:
    assert await keywords(said, asked="pay") == {"pay": {"amount": amount, "per": per}}


@pytest.mark.parametrize("said", ["kya?", "pata nahi", "hmm", "ji", "aap bataiye", "?"])
@pytest.mark.parametrize("asked", ["experience", "skills", "areas", "shifts", "pay"])
async def test_check_155_an_answer_that_says_nothing_reads_as_nothing(
        said: str, asked: str) -> None:
    assert await keywords(said, asked=asked) == {}


# --- check 156: several questions answered at once ---------------------------------


@pytest.mark.parametrize("said,facts", [
    ("5 saal ka anubhav hai, bedridden aur dementia patient dekhe hain, Sector 45 mein kaam "
     "kar sakti hoon",
     {"experience": 5, "skills": ["bedridden", "dementia"], "areas": ["Sector 45"]}),
    ("I have 8 years of experience with dementia care. I can work nights in Sector 21 or "
     "Palam Vihar and I expect 18000 a month.",
     {"experience": 8, "skills": ["dementia"], "areas": ["Sector 21", "Palam Vihar"],
      "shifts": ["night"], "pay": {"amount": 18000, "per": "month"}}),
    ("मुझे 3 साल का अनुभव है, रात की शिफ्ट कर सकती हूँ, सेक्टर 56 में",
     {"experience": 3, "shifts": ["night"], "areas": ["Sector 56"]}),
    ("Namaste, kaam chahiye", {}),
])
async def test_check_156_a_first_message_may_answer_several_questions(
        said: str, facts: dict) -> None:
    assert await keywords(said) == facts


@pytest.mark.parametrize("said", [
    "Sector 45",          # an area, not 45 years and not pay
    "24 ghante",          # a shift type, not 24 years
    "DLF Phase 2",        # not two years, not skill number 2
])
async def test_check_156_a_number_inside_a_name_is_not_a_fact_of_its_own(said: str) -> None:
    facts = await keywords(said)

    assert "experience" not in facts and "pay" not in facts and "skills" not in facts


# --- check 157: values code does not know are dropped ------------------------------


@pytest.mark.parametrize("answer", [
    {"years": 80}, {"years": 51}, {"years": -1}, {"years": 2.5}, {"years": True},
    {"years": "five"}, {"years": None}, {"years": [5]},
    {"skills": [9]}, {"skills": [0]}, {"skills": "all"}, {"skills": 3}, {"skills": ["x"]},
    {"skills": []},
    {"areas": [12]}, {"areas": [0]}, {"areas": "Sector 45"}, {"areas": []},
    {"shifts": ["evening"]}, {"shifts": "night"}, {"shifts": []},
    {"pay": {"amount": 50}}, {"pay": {"amount": 50, "per": "shift"}},
    {"pay": {"amount": 70000, "per": "month"}}, {"pay": {"amount": 4000}},
    {"pay": {"amount": "lots"}}, {"pay": {"per": "month"}}, {"pay": {"amount": 800.5}},
    {"pay": "good"}, {"pay": None},
    {"salary": 15000}, {"experience": 5}, [], "5", 5,
])
async def test_check_157_a_value_code_does_not_know_is_dropped(answer: Any) -> None:
    assert (await checked(answer)).facts == {}


async def test_check_157_an_answer_that_is_not_a_form_reads_as_nothing() -> None:
    assert await checked("this is not a form") == NO_FACTS


@pytest.mark.parametrize("answer,kept", [
    ({"years": 5, "skills": [9]}, {"experience": 5}),
    ({"skills": [1, 9]}, {"skills": ["bedridden"]}),
    ({"skills": [3, 1, 3]}, {"skills": ["bedridden", "post_surgery"]}),
    ({"skills": "none"}, {"skills": []}),
    ({"areas": [4, 12]}, {"areas": ["Sector 45"]}),
    ({"areas": [4, 2]}, {"areas": ["DLF Phase 2", "Sector 45"]}),
    ({"areas": "none"}, {"areas": []}),
    ({"shifts": ["night", "evening", "day"]}, {"shifts": ["day", "night"]}),
    ({"years": "5"}, {"experience": 5}),
    ({"skills": ["1", "3"]}, {"skills": ["bedridden", "post_surgery"]}),
    ({"pay": {"amount": "15000", "per": "month"}}, {"pay": {"amount": 15000, "per": "month"}}),
    ({"pay": 15000}, {"pay": {"amount": 15000, "per": "month"}}),
    ({"years": 0}, {"experience": 0}), ({"years": 50}, {"experience": 50}),
])
async def test_check_157_what_code_knows_is_kept_beside_what_it_drops(
        answer: Any, kept: dict) -> None:
    assert (await checked(answer)).facts == kept


# --- check 158: a bare number is read by what was asked ----------------------------


@pytest.mark.parametrize("asked,facts", [
    ("experience", {"experience": 5}),
    ("skills", {"skills": ["lifting"]}),
    ("pay", {}),        # too small to be pay
    ("areas", {}),
    ("shifts", {}),
    (None, {}),
])
async def test_check_158_a_bare_five_is_read_by_what_was_asked(
        asked: str | None, facts: dict) -> None:
    assert await keywords("5", asked=asked) == facts


@pytest.mark.parametrize("asked,facts", [
    ("pay", {"pay": {"amount": 15000, "per": "month"}}),
    ("experience", {}),   # nobody has worked 15,000 years
    ("skills", {}),
    (None, {}),
])
async def test_check_158_a_bare_fifteen_thousand_is_read_by_what_was_asked(
        asked: str | None, facts: dict) -> None:
    assert await keywords("15000", asked=asked) == facts


# --- check 159: pay, by its size or by its unit ------------------------------------


@pytest.mark.parametrize("pay,kept", [
    ({"amount": 200}, {"amount": 200, "per": "shift"}),
    ({"amount": 800}, {"amount": 800, "per": "shift"}),
    ({"amount": 3000}, {"amount": 3000, "per": "shift"}),
    ({"amount": 5000}, {"amount": 5000, "per": "month"}),
    ({"amount": 15000}, {"amount": 15000, "per": "month"}),
    ({"amount": 60000}, {"amount": 60000, "per": "month"}),
    # With the unit said, the unit wins over the size.
    ({"amount": 4000, "per": "shift"}, {"amount": 4000, "per": "shift"}),
    ({"amount": 2500, "per": "month"}, {"amount": 2500, "per": "month"}),
    ({"amount": 15000, "per": "shift"}, {"amount": 15000, "per": "shift"}),
    # A unit code does not know is no unit.
    ({"amount": 800, "per": "week"}, {"amount": 800, "per": "shift"}),
    ({"amount": 15000, "per": None}, {"amount": 15000, "per": "month"}),
])
async def test_check_159_pay_is_one_shifts_or_a_months(pay: dict, kept: dict) -> None:
    assert (await checked({"pay": pay})).facts == {"pay": kept}


@pytest.mark.parametrize("pay", [
    {"amount": 199}, {"amount": 3001}, {"amount": 4999}, {"amount": 60001},
    {"amount": 199, "per": "shift"}, {"amount": 60001, "per": "month"},
    {"amount": 4000, "per": "week"}, {"amount": 0}, {"amount": -800},
])
async def test_check_159_pay_outside_what_code_knows_is_dropped(pay: dict) -> None:
    assert (await checked({"pay": pay})).facts == {}


# --- check 160: the script decides Hindi -------------------------------------------


async def test_check_160_hindi_is_decided_by_the_script_whatever_the_reader_says() -> None:
    assert (await checked({"years": 5, "language": "english"}, "5 साल")).language == "hindi"
    assert (await checked({"language": "hinglish"}, "पाँच साल")).language == "hindi"
    assert (await checked({"years": 5, "language": "hindi"}, "5 saal")).language == "hinglish"
    assert (await checked({"language": "english"}, "five years")).language == "english"
    assert (await checked({"language": "klingon"}, "five years")).language is None


@pytest.mark.parametrize("said,language", [
    ("5 साल", "hindi"), ("mujhe 5 saal ka anubhav hai", "hinglish"),
    ("I have five years of experience", "english"),
])
async def test_check_160_keywords_tell_the_language_too(said: str, language: str) -> None:
    form = await interpret_applicant(KeywordApplicantReader(), [said], context("experience"))

    assert form.language == language


@pytest.mark.parametrize("said,language", [
    # A caregiver's Hinglish is full of English words, and "to" is a word in both.
    ("Agar woh gir gaye aur behosh ho gaye to turant ambulance bulaungi, 112 par call",
     "hinglish"),
    ("Pehle family ko call karungi phir doctor ko", "hinglish"),
    ("Unhe seedha bithaungi aur turant ambulance bulaungi", "hinglish"),
    ("operation ke baad ki care ki hai", "hinglish"),
    ("First I would check where it hurts, and I would not move them", "english"),
    ("I will call the ambulance and then the family", "english"),
    ("पहले देखूँगी कि चोट कहाँ लगी है", "hindi"),
    ("ok", None), ("15000", None), ("Sector 45", None),
])
def test_check_160_the_language_of_an_answer_in_their_own_words(
        said: str, language: str | None) -> None:
    assert language_of(said) == language


# --- what a reader is shown ----------------------------------------------------------


async def test_a_reader_is_told_what_is_held_by_kind_only() -> None:
    """Section 3.3: which questions are answered, never the answers, and
    nothing about who the applicant is."""
    reader = ScriptedApplicantReader("{}")
    held = Application(asked="areas", answers={
        "experience": Answer(True, 12, (4,)), "skills": Answer(False)})

    await interpret_applicant(reader, ["Sector 45"], recruiter.context_for(held, FACTS))

    [(messages, shown)] = reader.calls
    assert messages == ["Sector 45"]
    assert shown["asked"] == "areas"
    assert shown["have"] == ["experience", "skills"]
    assert shown["areas"] == AREAS
    assert shown["skills"] == [skill.english for skill in FACTS.skills]
    assert "12" not in json.dumps(shown)


async def test_a_reader_is_never_shown_a_long_number() -> None:
    """Rule 4 holds here as everywhere, whatever was done at the door."""
    reader = ScriptedApplicantReader("{}")

    await interpret_applicant(reader, ["mera number 9876543210"], context("pay"))

    assert "9876543210" not in json.dumps(reader.calls)
